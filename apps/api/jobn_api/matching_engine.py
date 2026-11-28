import math

import numpy as np

from .matching_models import (
    CandidateSnapshot,
    ConstraintResult,
    ConstraintState,
    EligibilityState,
    EvidenceState,
    JobSnapshot,
    MatchResult,
    PreferenceSnapshot,
    RequirementAnalysis,
    ScoreComponent,
)
from .matching_representation import (
    candidate_text,
    content_hash,
    experience_years,
    job_text,
    normalized_skills,
)
from .storage import cosine_similarity, encode_vector

WEIGHTS = {"semantic": 35, "skills": 35, "experience": 20, "preferences": 10}


def semantic_component(left: list[float] | None, right: list[float] | None) -> ScoreComponent:
    if left is None or right is None:
        return ScoreComponent(state=EvidenceState.unknown)
    if len(left) != len(right):
        raise ValueError("Embedding dimension mismatch")
    a, b = np.asarray(left, dtype=np.float32), np.asarray(right, dtype=np.float32)
    if not np.isfinite(a).all() or not np.isfinite(b).all():
        raise ValueError("Embedding contains non-finite values")
    if not float(np.linalg.norm(a) * np.linalg.norm(b)):
        raise ValueError("Embedding is a zero vector")
    similarity = max(
        -1.0,
        min(1.0, cosine_similarity(encode_vector(a), encode_vector(b))),
    )
    return ScoreComponent(
        state=EvidenceState.available,
        score=round(max(0.0, similarity) * 100, 4),
        evidence={"cosine_similarity": round(similarity, 6)},
    )


def skills_component(candidate: CandidateSnapshot, analysis: RequirementAnalysis):
    candidate_skills = normalized_skills(candidate)
    required = {item.casefold(): item for item in analysis.required_skills}
    preferred = {item.casefold(): item for item in analysis.preferred_skills}
    if not required and not preferred:
        return ScoreComponent(state=EvidenceState.unknown), [], []
    required_matches = sorted(required[key] for key in required.keys() & candidate_skills)
    preferred_matches = sorted(preferred[key] for key in preferred.keys() & candidate_skills)
    gaps = sorted(required[key] for key in required.keys() - candidate_skills)
    required_score = len(required_matches) / len(required) * 100 if required else None
    preferred_score = len(preferred_matches) / len(preferred) * 100 if preferred else None
    if required_score is not None and preferred_score is not None:
        score = required_score * 0.8 + preferred_score * 0.2
    else:
        score = required_score if required_score is not None else preferred_score
    return (
        ScoreComponent(
            state=EvidenceState.available,
            score=round(float(score), 4),
            evidence={"required": analysis.required_skills, "preferred": analysis.preferred_skills},
        ),
        required_matches + preferred_matches,
        gaps,
    )


def experience_component(candidate: CandidateSnapshot, analysis: RequirementAnalysis):
    if analysis.minimum_experience_years is None:
        return ScoreComponent(state=EvidenceState.unknown), None
    years = experience_years(candidate)
    if years is None:
        return ScoreComponent(state=EvidenceState.unknown), None
    required = analysis.minimum_experience_years
    score = 100.0 if years >= required else max(0.0, years / required * 100)
    return (
        ScoreComponent(
            state=EvidenceState.available,
            score=round(score, 4),
            evidence={"candidate_years": years, "required_years": required},
        ),
        years,
    )


def preference_component(job: JobSnapshot, preferences: PreferenceSnapshot) -> ScoreComponent:
    checks: list[bool] = []
    if preferences.workplace_modes and job.workplace_type != "unknown":
        checks.append(job.workplace_type in preferences.workplace_modes)
    if preferences.employment_types and job.employment_type:
        checks.append(_employment(job.employment_type) in {_employment(x) for x in preferences.employment_types})
    if preferences.countries and job.country:
        checks.append(job.country.casefold() in {item.casefold() for item in preferences.countries})
    if preferences.cities and job.location:
        checks.append(job.location.casefold() in {item.casefold() for item in preferences.cities})
    if (
        preferences.minimum_salary is not None
        and preferences.currency
        and job.compensation_max is not None
        and job.currency
        and preferences.currency.casefold() == job.currency.casefold()
    ):
        checks.append(job.compensation_max >= preferences.minimum_salary)
    if not checks:
        return ScoreComponent(state=EvidenceState.unknown)
    return ScoreComponent(
        state=EvidenceState.available,
        score=round(sum(checks) / len(checks) * 100, 4),
        evidence={"evaluated_preferences": len(checks), "aligned": sum(checks)},
    )


def hard_constraints(
    job: JobSnapshot, preferences: PreferenceSnapshot, analysis: RequirementAnalysis
) -> dict[str, ConstraintResult]:
    employer = (
        ConstraintState.failed
        if job.company.casefold() in {item.casefold() for item in preferences.excluded_employers}
        else ConstraintState.passed
    )
    workplace = ConstraintState.unknown
    if preferences.workplace_modes and job.workplace_type != "unknown":
        workplace = (
            ConstraintState.passed
            if job.workplace_type in preferences.workplace_modes
            else ConstraintState.failed
        )
    employment = ConstraintState.unknown
    if preferences.employment_types and job.employment_type:
        employment = (
            ConstraintState.passed
            if _employment(job.employment_type)
            in {_employment(item) for item in preferences.employment_types}
            else ConstraintState.failed
        )
    salary = ConstraintState.unknown
    if (
        preferences.minimum_salary is not None
        and preferences.currency
        and job.compensation_max is not None
        and job.currency
        and preferences.currency.casefold() == job.currency.casefold()
    ):
        salary = (
            ConstraintState.passed
            if job.compensation_max >= preferences.minimum_salary
            else ConstraintState.failed
        )
    location = ConstraintState.unknown
    if preferences.countries and job.country:
        location = (
            ConstraintState.passed
            if job.country.casefold()
            in {item.casefold() for item in preferences.countries}
            else ConstraintState.failed
        )
    elif preferences.cities and job.location:
        location = (
            ConstraintState.passed
            if job.location.casefold() in {item.casefold() for item in preferences.cities}
            else ConstraintState.failed
        )
    mandatory = ConstraintState.passed if not preferences.mandatory_requirements else ConstraintState.unknown
    return {
        "excluded_employer": ConstraintResult(state=employer, evidence=job.company),
        "workplace_mode": ConstraintResult(state=workplace, evidence=job.workplace_type),
        "employment_type": ConstraintResult(state=employment, evidence=job.employment_type),
        "minimum_salary": ConstraintResult(state=salary, evidence=job.currency),
        "location": ConstraintResult(state=location, evidence=job.country or job.location),
        "excluded_industry": ConstraintResult(state=ConstraintState.unknown),
        "mandatory_requirements": ConstraintResult(
            state=mandatory,
            evidence=", ".join(analysis.required_skills) or None,
        ),
    }


def score_match(
    candidate: CandidateSnapshot,
    job: JobSnapshot,
    preferences: PreferenceSnapshot,
    analysis: RequirementAnalysis,
    profile_vector: list[float] | None = None,
    job_vector: list[float] | None = None,
    embedding_model_identity: str | None = None,
) -> MatchResult:
    semantic = semantic_component(profile_vector, job_vector)
    skills, matched, gaps = skills_component(candidate, analysis)
    experience, _years = experience_component(candidate, analysis)
    preference = preference_component(job, preferences)
    components = {
        "semantic": semantic,
        "skills": skills,
        "experience": experience,
        "preferences": preference,
    }
    available_weight = sum(
        WEIGHTS[name] for name, component in components.items() if component.state == EvidenceState.available
    )
    points = sum(
        WEIGHTS[name] * float(component.score) / 100
        for name, component in components.items()
        if component.state == EvidenceState.available and component.score is not None
    )
    score = round(points / available_weight * 100, 4) if available_weight else 0.0
    constraints = hard_constraints(job, preferences, analysis)
    states = {item.state for item in constraints.values()}
    eligibility = (
        EligibilityState.blocked
        if ConstraintState.failed in states
        else EligibilityState.needs_review
        if ConstraintState.unknown in states
        else EligibilityState.eligible
    )
    unknowns = [name for name, item in components.items() if item.state == EvidenceState.unknown]
    if not math.isfinite(score):
        raise ValueError("Calculated match score is not finite")
    return MatchResult(
        profile_id=candidate.profile_id,
        job_id=job.id,
        score=score,
        evidence_coverage=float(available_weight),
        semantic=semantic,
        skills=skills,
        experience=experience,
        preferences=preference,
        hard_constraints=constraints,
        eligibility_state=eligibility,
        matched_skills=matched,
        skill_gaps=gaps,
        unknowns=unknowns,
        provenance_state=job.provenance_state,
        explanation={
            "semantic_relevance": semantic.evidence,
            "matched_required_skills": matched,
            "missing_required_skills": gaps,
            "experience_evidence": experience.evidence,
            "preference_alignment": preference.evidence,
            "hard_conflicts": [name for name, item in constraints.items() if item.state == ConstraintState.failed],
            "unknowns": unknowns,
            "evidence_coverage": float(available_weight),
            "disclaimer": "Compatibility score, not a hiring probability or guarantee.",
        },
        profile_content_hash=content_hash(candidate_text(candidate)),
        job_content_hash=content_hash(job_text(job)),
        embedding_model_identity=embedding_model_identity,
    )


def _employment(value: str) -> str:
    return value.casefold().replace("-", "_").replace(" ", "_")
