from datetime import datetime
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, Field, HttpUrl


class SourceType(StrEnum):
    greenhouse = "greenhouse"
    lever = "lever"
    ashby = "ashby"
    superteam = "superteam"
    firecrawl = "firecrawl"


class JobSourceCreate(BaseModel):
    source_type: SourceType
    label: str = Field(min_length=1, max_length=200)
    source_identifier: str = Field(min_length=1, max_length=300)
    base_url: HttpUrl | None = None
    enabled: bool = True
    configuration: dict[str, Any] = Field(default_factory=dict)


class JobSourceUpdate(BaseModel):
    label: str | None = Field(default=None, min_length=1, max_length=200)
    enabled: bool | None = None
    configuration: dict[str, Any] | None = None


class JobSourceResponse(JobSourceCreate):
    id: str
    last_sync_at: datetime | None
    last_success_at: datetime | None
    last_error: str | None
    created_at: datetime
    updated_at: datetime


class NormalizedJob(BaseModel):
    external_id: str
    title: str
    company: str
    description: str | None = None
    location: str | None = None
    country: str | None = None
    workplace_type: Literal["remote", "hybrid", "onsite", "unknown"] = "unknown"
    employment_type: str | None = None
    department: str | None = None
    compensation_min: float | None = None
    compensation_max: float | None = None
    currency: str | None = None
    compensation_text: str | None = None
    public_job_url: str | None = None
    application_url: str | None = None
    published_at: str | None = None
    source_updated_at: str | None = None
    deadline: str | None = None
    provenance_state: str
    payload_hash: str


class JobResponse(BaseModel):
    id: str
    title: str
    company: str
    description: str | None
    location: str | None
    country: str | None
    workplace_type: str
    employment_type: str | None
    department: str | None
    compensation_min: float | None
    compensation_max: float | None
    currency: str | None
    compensation_text: str | None
    public_job_url: str | None
    application_url: str | None
    published_at: datetime | None
    deadline: datetime | None
    first_seen: datetime
    last_seen: datetime
    last_verified: datetime
    status: str
    provenance_state: str


class FirecrawlDiscoverRequest(BaseModel):
    query: str = Field(min_length=2, max_length=300)
    location: str | None = Field(default=None, max_length=150)
    remote: bool | None = None
    limit: int = Field(default=10, ge=1, le=25)


class SyncRunResponse(BaseModel):
    id: str
    source_id: str | None
    started_at: datetime
    ended_at: datetime | None
    fetched: int
    inserted: int
    updated: int
    deduplicated: int
    rejected: int
    errors: int
    status: str
    error_message: str | None
