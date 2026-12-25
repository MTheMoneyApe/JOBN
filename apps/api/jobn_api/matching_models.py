from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field


class EvidenceState(StrEnum):
    available = "available"
    unknown = "unknown"


class ConstraintState(StrEnum):
    passed = "PASS"
    failed = "FAIL"
    unknown = "UNKNOWN"


class EligibilityState(StrEnum):
    eligible = "eligible"
    blocked = "blocked"
    needs_review = "needs_review"


class CandidateSnapshot(BaseModel):
    profile_id: str
    headline: str | None = None
    summary: str | None = None
    technical_skills: list[str] = Field(default_factory=list)
    nontechnical_skills: list[str] = Field(default_factory=list)
    work_experience: list[dict[str, Any]] = Field(default_factory=list)
    education: list[dict[str, Any]] = Field(default_factory=list)
    certifications: list[dict[str, Any]] = Field(default_factory=list)
    languages: list[dict[str, Any]] = Field(default_factory=list)
    projects: list[dict[str, Any]] = Field(default_factory=list)
    freelance_experience: str | None = None
    web3_experience: str | None = None
    confirmed_facts: list[dict[str, Any]] = Field(default_factory=list)


class PreferenceSnapshot(BaseModel):
    desired_roles: list[str] = Field(default_factory=list)
    workplace_modes: list[str] = Field(default_factory=list)
    employment_types: list[str] = Field(default_factory=list)
    countries: list[str] = Field(default_factory=list)
    cities: list[str] = Field(default_factory=list)
    minimum_salary: float | None = None
    currency: str | None = None
    excluded_employers: list[str] = Field(default_factory=list)
    excluded_industries: list[str] = Field(default_factory=list)
    mandatory_requirements: list[str] = Field(default_factory=list)


class JobSnapshot(BaseModel):
    id: str
    title: str
    company: str
    description: str | None = None
    location: str | None = None
    country: str | None = None
    workplace_type: str = "unknown"
    employment_type: str | None = None
    department: str | None = None
    compensation_min: float | None = None
    compensation_max: float | None = None
    currency: str | None = None
    status: str
    content_hash: str
    provenance_state: str


class RequirementEvidence(BaseModel):
    kind: str
    value: str
    excerpt: str


class RequirementAnalysis(BaseModel):
    required_skills: list[str] = Field(default_factory=list)
    preferred_skills: list[str] = Field(default_factory=list)
    minimum_experience_years: float | None = None
    evidence: list[RequirementEvidence] = Field(default_factory=list)
    analyzer_identity: str = "deterministic-v1"


class ScoreComponent(BaseModel):
    state: EvidenceState
    score: float | None = Field(default=None, ge=0, le=100)
    evidence: dict[str, Any] = Field(default_factory=dict)


class ConstraintResult(BaseModel):
    state: ConstraintState
    evidence: str | None = None


class MatchResult(BaseModel):
    profile_id: str
    job_id: str
    score: float = Field(ge=0, le=100)
    evidence_coverage: float = Field(ge=0, le=100)
    semantic: ScoreComponent
    skills: ScoreComponent
    experience: ScoreComponent
    preferences: ScoreComponent
    hard_constraints: dict[str, ConstraintResult]
    eligibility_state: EligibilityState
    matched_skills: list[str]
    skill_gaps: list[str]
    unknowns: list[str]
    provenance_state: str
    explanation: dict[str, Any]
    profile_content_hash: str
    job_content_hash: str
    preferences_content_hash: str = ""
    input_fingerprint: str = ""
    embedding_model_identity: str | None = None
    algorithm_version: str = "m08-c1"
    score_is_probability: bool = False
    reference_threshold: int = 75
