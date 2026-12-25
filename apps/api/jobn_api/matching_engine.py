import math
import re
import unicodedata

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
    input_fingerprint,
    job_text,
    normalized_skills,
    preferences_text,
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
    required_matches = sorted(
        label
        for normalized, label in required.items()
        if _skill_supported(normalized, candidate_skills)
    )
    preferred_matches = sorted(
        label
        for normalized, label in preferred.items()
        if _skill_supported(normalized, candidate_skills)
    )
    gaps = sorted(
        label
        for normalized, label in required.items()
        if not _skill_supported(normalized, candidate_skills)
    )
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
    if preferences.desired_roles:
        checks.append(_role_matches(job.title, preferences.desired_roles))
    if preferences.workplace_modes and job.workplace_type != "unknown":
        checks.append(job.workplace_type in preferences.workplace_modes)
    if preferences.employment_types and job.employment_type:
        checks.append(_employment(job.employment_type) in {_employment(x) for x in preferences.employment_types})
    if preferences.countries and job.country:
        checks.append(_value_matches(job.country, preferences.countries))
    if preferences.cities and job.location:
        checks.append(_location_matches(job.location, preferences.cities))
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
    excluded_employers = {
        item.strip().casefold()
        for item in preferences.excluded_employers
        if item.strip()
    }
    employer = (
        ConstraintState.failed
        if job.company.casefold() in excluded_employers
        else ConstraintState.passed
    )
    workplace = ConstraintState.passed
    if preferences.workplace_modes:
        workplace = ConstraintState.unknown
        if job.workplace_type != "unknown":
            workplace = (
                ConstraintState.passed
                if job.workplace_type in preferences.workplace_modes
                else ConstraintState.failed
            )

    employment = ConstraintState.passed
    if preferences.employment_types:
        employment = ConstraintState.unknown
        if job.employment_type:
            employment = (
                ConstraintState.passed
                if _employment(job.employment_type)
                in {_employment(item) for item in preferences.employment_types}
                else ConstraintState.failed
            )

    salary = ConstraintState.passed
    if preferences.minimum_salary is not None:
        salary = ConstraintState.unknown
        if (
            preferences.currency
            and job.compensation_max is not None
            and job.currency
            and preferences.currency.casefold() == job.currency.casefold()
        ):
            salary = (
                ConstraintState.passed
                if job.compensation_max >= preferences.minimum_salary
                else ConstraintState.failed
            )

    location = ConstraintState.passed
    if preferences.countries or preferences.cities:
        location = ConstraintState.unknown
        if preferences.cities and job.location:
            location = (
                ConstraintState.passed
                if _location_matches(job.location, preferences.cities)
                else ConstraintState.failed
            )
        elif preferences.countries and job.country:
            location = (
                ConstraintState.passed
                if _value_matches(job.country, preferences.countries)
                else ConstraintState.failed
            )

    mandatory = (
        ConstraintState.passed
        if not any(item.strip() for item in preferences.mandatory_requirements)
        else ConstraintState.unknown
    )
    industry = (
        ConstraintState.passed
        if not any(item.strip() for item in preferences.excluded_industries)
        else ConstraintState.unknown
    )
    return {
        "excluded_employer": ConstraintResult(state=employer, evidence=job.company),
        "workplace_mode": ConstraintResult(state=workplace, evidence=job.workplace_type),
        "employment_type": ConstraintResult(state=employment, evidence=job.employment_type),
        "minimum_salary": ConstraintResult(state=salary, evidence=job.currency),
        "location": ConstraintResult(state=location, evidence=job.country or job.location),
        "excluded_industry": ConstraintResult(state=industry),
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
    profile_hash = content_hash(candidate_text(candidate))
    job_hash = content_hash(job_text(job))
    preferences_hash = content_hash(preferences_text(preferences))
    algorithm_version = "m08-c1"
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
        profile_content_hash=profile_hash,
        job_content_hash=job_hash,
        preferences_content_hash=preferences_hash,
        input_fingerprint=input_fingerprint(
            profile_hash,
            job_hash,
            preferences_hash,
            algorithm_version,
        ),
        embedding_model_identity=embedding_model_identity,
        algorithm_version=algorithm_version,
    )


def _role_matches(job_title: str, desired_roles: list[str]) -> bool:
    title = _role_text(job_title)
    if not title:
        return False
    padded_title = f" {title} "
    for role in desired_roles:
        normalized_role = _role_text(role)
        if not normalized_role:
            continue
        if normalized_role == title:
            return True
        padded_role = f" {normalized_role} "
        if padded_role in padded_title or padded_title in padded_role:
            return True
        role_tokens = set(normalized_role.split())
        title_tokens = set(title.split())
        denominator = min(len(role_tokens), len(title_tokens))
        if denominator and len(role_tokens & title_tokens) / denominator >= 0.6:
            return True
    return False


def _role_text(value: str) -> str:
    normalized = _normalized_text(value)
    normalized = re.sub(r"\bcustomer service\b", "customer support", normalized)
    normalized = re.sub(r"\bclient service\b", "customer support", normalized)
    normalized = re.sub(
        r"\b(?:jr|junior|sr|senior|lead|principal|specialist|officer|associate|manager|remote|hybrid|onsite)\b",
        " ",
        normalized,
    )
    return re.sub(r"\s+", " ", normalized).strip()


def _skill_supported(requirement: str, candidate_skills: set[str]) -> bool:
    required = _normalized_text(requirement)
    required = re.sub(r"\bcustomer service\b", "customer support", required)
    if not required:
        return False
    padded_required = f" {required} "
    for candidate in candidate_skills:
        normalized_candidate = _normalized_text(candidate)
        normalized_candidate = re.sub(
            r"\bcustomer service\b", "customer support", normalized_candidate
        )
        if not normalized_candidate:
            continue
        if normalized_candidate == required:
            return True
        padded_candidate = f" {normalized_candidate} "
        if padded_required in padded_candidate or padded_candidate in padded_required:
            return True
    return False


def _normalized_text(value: str) -> str:
    decomposed = unicodedata.normalize("NFKD", value)
    without_marks = "".join(char for char in decomposed if not unicodedata.combining(char))
    return re.sub(r"[^a-z0-9]+", " ", without_marks.casefold()).strip()


def _value_matches(value: str, accepted: list[str]) -> bool:
    normalized = _normalized_text(value)
    return normalized in {_normalized_text(item) for item in accepted if item.strip()}


def _location_matches(value: str, accepted: list[str]) -> bool:
    full = _normalized_text(value)
    components = {full}
    for part in re.split(r"[,;|/]|\s+-\s+", value):
        normalized = _normalized_text(part)
        if normalized:
            components.add(normalized)

    for item in accepted:
        requested = _normalized_text(item)
        if requested and requested in components:
            return True
        requested_components = {
            _normalized_text(part)
            for part in re.split(r"[,;|/]|\s+-\s+", item)
            if _normalized_text(part)
        }
        if components & requested_components:
            return True
    return False


def _employment(value: str) -> str:
    return value.casefold().replace("-", "_").replace(" ", "_")
