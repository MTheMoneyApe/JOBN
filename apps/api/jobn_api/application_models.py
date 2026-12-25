"""Domain models for MISSION-06 Application Assistant (Human-in-the-loop)."""

from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class ApplicationState(StrEnum):
    """Strict explicit human-in-the-loop lifecycle from MISSION-06 Section 6."""

    draft = "draft"
    needs_input = "needs_input"
    ready_for_review = "ready_for_review"
    approved = "approved"
    stale = "stale"
    opened_external = "opened_external"
    submitted = "submitted"
    withdrawn = "withdrawn"


class SubmissionMode(StrEnum):
    """JOBN prohibits automated external submission in M06; manual_only is invariant."""

    manual_only = "manual_only"


class QuestionType(StrEnum):
    short_text = "short_text"
    long_text = "long_text"
    yes_no = "yes_no"
    single_select = "single_select"
    multi_select = "multi_select"
    number = "number"
    date = "date"
    url = "url"
    email = "email"
    phone = "phone"
    file_request = "file_request"
    attestation = "attestation"
    unknown = "unknown"


class QuestionSource(StrEnum):
    manual = "manual"
    pasted = "pasted"
    imported = "imported"


class QuestionSensitivity(StrEnum):
    """Sensitivity classification from MISSION-06 Section 5."""

    standard = "standard"
    requires_user_confirmation = "requires_user_confirmation"
    manual_only = "manual_only"


class AnswerStatus(StrEnum):
    """Answer statuses from MISSION-06 Section 11."""

    needs_input = "needs_input"
    suggested = "suggested"
    user_confirmed = "user_confirmed"
    manual_only = "manual_only"
    not_applicable = "not_applicable"


class AnswerGenerationMode(StrEnum):
    deterministic = "deterministic"
    assisted = "assisted"
    manual = "manual"


class AnswerEvidenceKind(StrEnum):
    """
    Authoritative candidate evidence sources from MISSION-06 Section 12.
    Job requirements, pending/rejected facts, and ungrounded AI output are excluded.
    """

    profile_field = "profile_field"
    confirmed_fact = "confirmed_fact"
    approved_document = "approved_document"
    explicit_user_answer = "explicit_user_answer"


class AnswerEvidenceRef(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    kind: AnswerEvidenceKind
    source_id: str | None = Field(default=None, max_length=128)
    field_path: str | None = Field(default=None, max_length=200)
    excerpt: str | None = Field(default=None, max_length=1000)
    metadata: dict[str, Any] = Field(default_factory=dict)


class ApplicationEventType(StrEnum):
    created = "created"
    documents_updated = "documents_updated"
    question_added = "question_added"
    question_updated = "question_updated"
    answer_updated = "answer_updated"
    answer_confirmed = "answer_confirmed"
    staleness_detected = "staleness_detected"
    state_changed = "state_changed"
    opened_external = "opened_external"
    manual_submission_recorded = "manual_submission_recorded"
    withdrawn = "withdrawn"


class ApplicationAnswer(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    id: str
    question_id: str
    status: AnswerStatus
    generation_mode: AnswerGenerationMode
    answer_text: str | None = None
    evidence: list[AnswerEvidenceRef] = Field(default_factory=list)
    user_confirmed_at: str | None = None
    created_at: str
    updated_at: str


class ApplicationQuestion(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    id: str
    application_id: str
    prompt: str
    question_type: QuestionType = QuestionType.unknown
    required: bool = True
    options: list[str] = Field(default_factory=list)
    source: QuestionSource = QuestionSource.manual
    sensitivity: QuestionSensitivity = QuestionSensitivity.standard
    ordinal: int = 0
    created_at: str
    updated_at: str
    answer: ApplicationAnswer | None = None


class ApplicationEvent(BaseModel):
    """Audit event with safe non-PII metadata (MISSION-06 Section 17)."""

    model_config = ConfigDict(str_strip_whitespace=True)

    id: str
    application_id: str
    event_type: ApplicationEventType
    from_state: ApplicationState | None = None
    to_state: ApplicationState | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)
    created_at: str


class ApplicationPacket(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    id: str
    profile_id: str
    job_id: str
    match_id: str | None = None
    resume_document_id: str | None = None
    cover_letter_document_id: str | None = None
    state: ApplicationState = ApplicationState.draft
    submission_mode: SubmissionMode = SubmissionMode.manual_only
    application_url: str | None = None
    source_profile_hash: str
    source_job_hash: str
    source_resume_hash: str | None = None
    source_cover_letter_hash: str | None = None
    supersedes_application_id: str | None = None
    created_at: str
    updated_at: str
    approved_at: str | None = None
    opened_external_at: str | None = None
    submitted_at: str | None = None
    withdrawn_at: str | None = None
    pipeline_stage: str | None = None
    pipeline_stage_updated_at: str | None = None
    questions: list[ApplicationQuestion] = Field(default_factory=list)
    events: list[ApplicationEvent] = Field(default_factory=list)

    @property
    def is_locally_approved(self) -> bool:
        """Local human packet approval only; never means external submission."""
        return self.state == ApplicationState.approved

    @property
    def is_manually_submitted(self) -> bool:
        return self.state == ApplicationState.submitted


class CreateApplicationQuestionRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    prompt: str = Field(min_length=1, max_length=2000)
    question_type: QuestionType = QuestionType.unknown
    required: bool = True
    options: list[str] = Field(default_factory=list)
    source: QuestionSource = QuestionSource.manual
    sensitivity: QuestionSensitivity | None = None
    ordinal: int = Field(default=0, ge=0, le=10000)


class UpsertApplicationAnswerRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    status: AnswerStatus
    generation_mode: AnswerGenerationMode = AnswerGenerationMode.deterministic
    answer_text: str | None = Field(default=None, max_length=10000)
    evidence: list[AnswerEvidenceRef] = Field(default_factory=list)
    explicit_human_confirmation: bool = False


class CreateApplicationRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    profile_id: str = Field(min_length=1, max_length=128)
    job_id: str = Field(min_length=1, max_length=128)
    match_id: str | None = Field(default=None, min_length=1, max_length=128)
    resume_document_id: str = Field(min_length=1, max_length=128)
    cover_letter_document_id: str | None = Field(default=None, min_length=1, max_length=128)
    submission_mode: SubmissionMode = SubmissionMode.manual_only
    application_url: str | None = Field(default=None, max_length=2000)
    source_profile_hash: str = Field(min_length=1, max_length=128)
    source_job_hash: str = Field(min_length=1, max_length=128)
    supersedes_application_id: str | None = Field(default=None, min_length=1, max_length=128)
    initial_state: ApplicationState = ApplicationState.draft
    questions: list[CreateApplicationQuestionRequest] = Field(default_factory=list)


class ApplicationTransitionRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    to_state: ApplicationState
    explicit_confirmation: bool = False
    reason: str | None = Field(default=None, max_length=500)
    application_url: str | None = Field(default=None, max_length=2000)


class ApplicationStalenessResult(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    application_id: str
    is_stale: bool
    profile_stale: bool
    job_stale: bool
    job_closed: bool
    resume_stale: bool
    cover_letter_stale: bool
    provenance_stale: bool
    reasons: list[str] = Field(default_factory=list)
    source_profile_hash: str
    current_profile_hash: str | None = None
    source_job_hash: str
    current_job_hash: str | None = None


class ImportQuestionsRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    raw_text: str = Field(min_length=1, max_length=25000)
    required_default: bool = True


class ApplicationReadinessReport(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    application_id: str
    state: ApplicationState
    is_ready: bool
    is_stale: bool
    has_approved_resume: bool
    has_approved_cover_letter: bool
    job_is_open: bool
    missing_required_question_ids: list[str] = Field(default_factory=list)
    unconfirmed_sensitive_question_ids: list[str] = Field(default_factory=list)
    blocking_issues: list[str] = Field(default_factory=list)
    staleness: ApplicationStalenessResult


class SuggestAnswersResult(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    application_id: str
    generation_mode: AnswerGenerationMode = AnswerGenerationMode.deterministic
    requested_assisted: bool = False
    assisted_status: str = "deterministic_only"
    model_name: str | None = None
    updated_count: int
    skipped_confirmed_count: int
    needs_input_count: int
    manual_only_count: int
    suggested_count: int
    assisted_count: int = 0
    fallback_count: int = 0
    fallback_reasons: list[str] = Field(default_factory=list)
    application: ApplicationPacket
