from datetime import datetime
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, HttpUrl, field_validator


class WorkExperience(BaseModel):
    employer: str = Field(min_length=1, max_length=200)
    title: str = Field(min_length=1, max_length=200)
    start_date: str | None = Field(default=None, max_length=40)
    end_date: str | None = Field(default=None, max_length=40)
    location: str | None = Field(default=None, max_length=200)
    description: str | None = Field(default=None, max_length=5000)


class Education(BaseModel):
    institution: str = Field(min_length=1, max_length=200)
    credential: str | None = Field(default=None, max_length=200)
    field_of_study: str | None = Field(default=None, max_length=200)
    start_date: str | None = Field(default=None, max_length=40)
    end_date: str | None = Field(default=None, max_length=40)


class Certification(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    issuer: str | None = Field(default=None, max_length=200)
    issued_at: str | None = Field(default=None, max_length=40)
    credential_url: HttpUrl | None = None


class Language(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    proficiency: Literal["basic", "conversational", "professional", "native"]


class Project(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=5000)
    url: HttpUrl | None = None


class ProfileBase(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    name: str = Field(min_length=1, max_length=200)
    email: EmailStr
    phone: str | None = Field(default=None, max_length=50)
    location: str | None = Field(default=None, max_length=200)
    headline: str | None = Field(default=None, max_length=300)
    summary: str | None = Field(default=None, max_length=10000)
    work_experience: list[WorkExperience] = Field(default_factory=list, max_length=100)
    education: list[Education] = Field(default_factory=list, max_length=100)
    certifications: list[Certification] = Field(default_factory=list, max_length=100)
    technical_skills: list[str] = Field(default_factory=list, max_length=500)
    nontechnical_skills: list[str] = Field(default_factory=list, max_length=500)
    languages: list[Language] = Field(default_factory=list, max_length=100)
    portfolio: HttpUrl | None = None
    professional_links: list[HttpUrl] = Field(default_factory=list, max_length=50)
    projects: list[Project] = Field(default_factory=list, max_length=100)
    freelance_experience: str | None = Field(default=None, max_length=10000)
    web3_experience: str | None = Field(default=None, max_length=10000)

    @field_validator("technical_skills", "nontechnical_skills")
    @classmethod
    def validate_skills(cls, values: list[str]) -> list[str]:
        cleaned = [value.strip() for value in values if value.strip()]
        if any(len(value) > 100 for value in cleaned):
            raise ValueError("Skills must contain at most 100 characters")
        return list(dict.fromkeys(cleaned))


class ProfileCreate(ProfileBase):
    pass


class ProfileUpdate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    name: str | None = Field(default=None, min_length=1, max_length=200)
    email: EmailStr | None = None
    phone: str | None = Field(default=None, max_length=50)
    location: str | None = Field(default=None, max_length=200)
    headline: str | None = Field(default=None, max_length=300)
    summary: str | None = Field(default=None, max_length=10000)
    work_experience: list[WorkExperience] | None = Field(default=None, max_length=100)
    education: list[Education] | None = Field(default=None, max_length=100)
    certifications: list[Certification] | None = Field(default=None, max_length=100)
    technical_skills: list[str] | None = Field(default=None, max_length=500)
    nontechnical_skills: list[str] | None = Field(default=None, max_length=500)
    languages: list[Language] | None = Field(default=None, max_length=100)
    portfolio: HttpUrl | None = None
    professional_links: list[HttpUrl] | None = Field(default=None, max_length=50)
    projects: list[Project] | None = Field(default=None, max_length=100)
    freelance_experience: str | None = Field(default=None, max_length=10000)
    web3_experience: str | None = Field(default=None, max_length=10000)


class ProfileResponse(ProfileBase):
    id: str
    created_at: datetime
    updated_at: datetime


class Preferences(BaseModel):
    desired_roles: list[str] = Field(default_factory=list, max_length=100)
    industries: list[str] = Field(default_factory=list, max_length=100)
    countries: list[str] = Field(default_factory=list, max_length=100)
    cities: list[str] = Field(default_factory=list, max_length=100)
    workplace_modes: list[Literal["remote", "hybrid", "onsite"]] = Field(default_factory=list)
    employment_types: list[
        Literal["full_time", "part_time", "contract", "freelance", "internship"]
    ] = Field(default_factory=list)
    working_hours: str | None = Field(default=None, max_length=200)
    experience_level: str | None = Field(default=None, max_length=100)
    minimum_salary: int | None = Field(default=None, ge=0, le=1_000_000_000)
    currency: str | None = Field(default=None, pattern=r"^[A-Z]{3}$")
    languages: list[str] = Field(default_factory=list, max_length=100)
    availability: str | None = Field(default=None, max_length=200)
    conventional_jobs: bool = True
    web3_jobs: bool = False
    freelance: bool = False
    excluded_employers: list[str] = Field(default_factory=list, max_length=500)
    excluded_industries: list[str] = Field(default_factory=list, max_length=100)
    mandatory_requirements: list[str] = Field(default_factory=list, max_length=100)


class PreferencesResponse(Preferences):
    profile_id: str
    created_at: datetime
    updated_at: datetime


class ReviewState(StrEnum):
    pending = "pending"
    confirmed = "confirmed"
    rejected = "rejected"


class FactCreate(BaseModel):
    fact_type: str = Field(min_length=1, max_length=100)
    value: dict[str, Any]
    source_excerpt: str | None = Field(default=None, max_length=2000)
    source_locator: str | None = Field(default=None, max_length=200)


class FactUpdate(BaseModel):
    value: dict[str, Any] | None = None
    source_excerpt: str | None = Field(default=None, max_length=2000)
    source_locator: str | None = Field(default=None, max_length=200)


class FactResponse(BaseModel):
    id: str
    profile_id: str
    fact_type: str
    value: dict[str, Any]
    source_resume_id: str | None
    source_excerpt: str | None
    source_locator: str | None
    source_content_hash: str | None
    extraction_method: str
    review_state: ReviewState
    created_at: datetime
    updated_at: datetime


class ResumeResponse(BaseModel):
    id: str
    profile_id: str
    file_name: str
    media_type: Literal[
        "application/pdf", "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    ]
    sha256: str
    extracted_text: str
    extractable: bool
    is_active: bool
    created_at: datetime
    updated_at: datetime


class ProfileDraftEvidence(BaseModel):
    field: str = Field(min_length=1, max_length=100)
    source_excerpt: str = Field(min_length=1, max_length=2000)
    source_locator: str = Field(min_length=1, max_length=200)


class ProfileDraftResponse(BaseModel):
    file_name: str
    media_type: Literal[
        "application/pdf", "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    ]
    sha256: str
    extraction_mode: Literal["deterministic", "assisted", "deterministic_fallback"]
    name: str | None = Field(default=None, max_length=200)
    email: str | None = Field(default=None, max_length=320)
    phone: str | None = Field(default=None, max_length=50)
    location: str | None = Field(default=None, max_length=200)
    headline: str | None = Field(default=None, max_length=300)
    summary: str | None = Field(default=None, max_length=10000)
    work_experience: list[WorkExperience] = Field(default_factory=list, max_length=100)
    education: list[Education] = Field(default_factory=list, max_length=100)
    certifications: list[Certification] = Field(default_factory=list, max_length=100)
    technical_skills: list[str] = Field(default_factory=list, max_length=500)
    nontechnical_skills: list[str] = Field(default_factory=list, max_length=500)
    languages: list[Language] = Field(default_factory=list, max_length=100)
    professional_links: list[HttpUrl] = Field(default_factory=list, max_length=50)
    evidence: list[ProfileDraftEvidence] = Field(default_factory=list, max_length=500)
    warnings: list[str] = Field(default_factory=list, max_length=100)


class ExtractRequest(BaseModel):
    use_ai: bool = False


class AiFact(BaseModel):
    fact_type: str = Field(min_length=1, max_length=100)
    value: dict[str, Any]
    source_excerpt: str = Field(min_length=1, max_length=2000)
    source_locator: str | None = Field(default=None, max_length=200)


class AiFactBatch(BaseModel):
    facts: list[AiFact] = Field(default_factory=list, max_length=200)
