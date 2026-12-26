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
    rss = "rss"
    atom = "atom"


class JobSourceCreate(BaseModel):
    source_type: SourceType
    label: str = Field(min_length=1, max_length=200)
    source_identifier: str = Field(min_length=1, max_length=2000)
    base_url: HttpUrl | None = None
    enabled: bool = True
    configuration: dict[str, Any] = Field(default_factory=dict)
    sync_interval_minutes: int = Field(default=0, ge=0, le=10080)


class JobSourceUpdate(BaseModel):
    label: str | None = Field(default=None, min_length=1, max_length=200)
    enabled: bool | None = None
    configuration: dict[str, Any] | None = None
    sync_interval_minutes: int | None = Field(default=None, ge=0, le=10080)


class JobSourceResponse(JobSourceCreate):
    id: str
    last_sync_at: datetime | None
    last_success_at: datetime | None
    last_error: str | None
    last_scheduled_sync_at: datetime | None = None
    last_scheduled_status: str | None = None
    last_scheduled_error: str | None = None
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


JobCategory = Literal["traditional", "freelance", "web3"]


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
    category: JobCategory = "traditional"
    match_score: float | None = None
    match_id: str | None = None
    match_eligibility_state: str | None = None


class CuratedJobSourceResponse(BaseModel):
    pack_id: str
    source_type: SourceType
    source_identifier: str
    label: str
    category: JobCategory
    description_es: str
    description_en: str
    activated: bool
    source_id: str | None = None
    enabled: bool = False
    last_sync_at: datetime | None = None
    last_success_at: datetime | None = None
    last_error: str | None = None


class StarterPackSyncRequest(BaseModel):
    categories: list[JobCategory] | None = None
    sync: bool = True


class StarterPackSourceResult(BaseModel):
    source_id: str
    label: str
    source_type: SourceType
    category: JobCategory
    created: bool
    status: Literal["success", "failed", "skipped"]
    fetched: int = 0
    inserted: int = 0
    updated: int = 0
    deduplicated: int = 0
    error: str | None = None


class StarterPackSyncResponse(BaseModel):
    pack_id: str
    categories: list[JobCategory]
    total_sources: int
    created_sources: int
    existing_sources: int
    succeeded_sources: int
    failed_sources: int
    total_fetched: int
    total_inserted: int
    total_updated: int
    total_deduplicated: int
    results: list[StarterPackSourceResult]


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


class JobListPage(BaseModel):
    items: list[JobResponse]
    total: int
    limit: int
    offset: int
    has_more: bool


class JobProviderStatus(BaseModel):
    superteam_configured: bool
    superteam_opt_in: bool = True
    rss_available: bool = True
    atom_available: bool = True
    scheduled_sync_opt_in: bool = True
    scheduled_sync_default_minutes: int = 0
