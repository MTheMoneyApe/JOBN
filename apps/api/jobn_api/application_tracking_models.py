"""Domain models for MISSION-16 Application Tracking."""

from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field


class PipelineStage(StrEnum):
    """Post-submission tracking stages. Independent of the M06 HITL packet state."""

    applied = "applied"
    screening = "screening"
    interviewing = "interviewing"
    offer = "offer"
    rejected = "rejected"


class StageOutcome(StrEnum):
    pending = "pending"
    passed = "passed"
    failed = "failed"
    cancelled = "cancelled"
    no_show = "no_show"
    offer = "offer"
    rejected = "rejected"
    other = "other"


class FollowUpStatus(StrEnum):
    pending = "pending"
    completed = "completed"
    dismissed = "dismissed"


class FollowUpDueFilter(StrEnum):
    overdue = "overdue"
    upcoming = "upcoming"
    pending = "pending"


PIPELINE_STAGES: tuple[PipelineStage, ...] = tuple(PipelineStage)
MAX_NOTE_LENGTH = 8000
MAX_FOLLOW_UP_SUMMARY_LENGTH = 500
MAX_ROUND_TYPE_LENGTH = 80
UPCOMING_WINDOW_DAYS = 7


class ApplicationStageEvent(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    id: str
    application_id: str
    stage_name: PipelineStage
    round_type: str | None = None
    scheduled_at: str | None = None
    completed_at: str | None = None
    outcome: StageOutcome | None = None
    created_at: str
    updated_at: str


class ApplicationFollowUp(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    id: str
    application_id: str
    due_at: str
    summary: str
    status: FollowUpStatus
    created_at: str
    updated_at: str
    completed_at: str | None = None
    is_overdue: bool = False
    is_upcoming: bool = False


class ApplicationNote(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    id: str
    application_id: str
    body: str
    created_at: str
    updated_at: str


class ApplicationTrackingSnapshot(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    application_id: str
    profile_id: str
    state: str
    submission_mode: str
    pipeline_stage: PipelineStage | None = None
    pipeline_stage_updated_at: str | None = None
    tracking_available: bool
    stage_events: list[ApplicationStageEvent] = Field(default_factory=list)
    follow_ups: list[ApplicationFollowUp] = Field(default_factory=list)
    notes: list[ApplicationNote] = Field(default_factory=list)
    overdue_follow_up_count: int = 0
    upcoming_follow_up_count: int = 0
    human_boundary_notice: str


class TrackingApplicationSummary(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    application_id: str
    job_id: str
    state: str
    pipeline_stage: PipelineStage | None = None
    overdue_follow_up_count: int = 0
    upcoming_follow_up_count: int = 0
    pending_follow_up_count: int = 0
    note_count: int = 0


class ApplicationTrackingOverview(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    profile_id: str
    pipeline_counts: dict[str, int] = Field(default_factory=dict)
    follow_up_overdue_count: int = 0
    follow_up_upcoming_count: int = 0
    follow_up_pending_count: int = 0
    applications: list[TrackingApplicationSummary] = Field(default_factory=list)
    human_boundary_notice: str


class SetPipelineStageRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    pipeline_stage: PipelineStage
    round_type: str | None = Field(default=None, max_length=MAX_ROUND_TYPE_LENGTH)
    scheduled_at: str | None = Field(default=None, max_length=64)
    completed_at: str | None = Field(default=None, max_length=64)
    outcome: StageOutcome | None = None


class CreateStageEventRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    stage_name: PipelineStage
    round_type: str | None = Field(default=None, max_length=MAX_ROUND_TYPE_LENGTH)
    scheduled_at: str | None = Field(default=None, max_length=64)
    completed_at: str | None = Field(default=None, max_length=64)
    outcome: StageOutcome | None = StageOutcome.pending


class UpdateStageEventRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    stage_name: PipelineStage | None = None
    round_type: str | None = Field(default=None, max_length=MAX_ROUND_TYPE_LENGTH)
    scheduled_at: str | None = Field(default=None, max_length=64)
    completed_at: str | None = Field(default=None, max_length=64)
    outcome: StageOutcome | None = None


class CreateFollowUpRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    due_at: str = Field(min_length=1, max_length=64)
    summary: str = Field(min_length=1, max_length=MAX_FOLLOW_UP_SUMMARY_LENGTH)


class UpdateFollowUpRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    due_at: str | None = Field(default=None, min_length=1, max_length=64)
    summary: str | None = Field(default=None, min_length=1, max_length=MAX_FOLLOW_UP_SUMMARY_LENGTH)
    status: FollowUpStatus | None = None


class CreateNoteRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    body: str = Field(min_length=1, max_length=MAX_NOTE_LENGTH)


class UpdateNoteRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    body: str = Field(min_length=1, max_length=MAX_NOTE_LENGTH)
