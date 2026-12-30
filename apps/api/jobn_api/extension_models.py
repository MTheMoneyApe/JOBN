"""DTOs for the MISSION-12 browser extension HITL form-assist API."""

from pydantic import BaseModel, ConfigDict, Field

from .application_models import ApplicationState, QuestionSensitivity, SubmissionMode


class InspectedFormField(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    field_id: str = Field(min_length=1, max_length=200)
    label: str = Field(min_length=1, max_length=2000)
    name: str | None = Field(default=None, max_length=200)
    input_type: str | None = Field(default=None, max_length=50)
    tag: str | None = Field(default=None, max_length=30)


class FormAssistRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    application_id: str = Field(min_length=1, max_length=128)
    page_url: str | None = Field(default=None, max_length=2000)
    fields: list[InspectedFormField] = Field(default_factory=list, max_length=80)


class AssistableApplicationSummary(BaseModel):
    id: str
    profile_id: str
    profile_name: str
    job_id: str
    job_title: str
    company: str
    state: ApplicationState
    application_url: str | None = None
    public_job_url: str | None = None
    submission_mode: SubmissionMode = SubmissionMode.manual_only


class FormAssistFieldSuggestion(BaseModel):
    field_id: str
    label: str
    matched_question_id: str | None = None
    matched_prompt: str | None = None
    sensitivity: QuestionSensitivity
    action: str
    policy: str | None = None
    suggested_value: str | None = None
    manual_only: bool
    reason: str


class FormAssistResponse(BaseModel):
    application_id: str
    state: ApplicationState
    submission_mode: SubmissionMode = SubmissionMode.manual_only
    auto_submit: bool = False
    human_boundary_notice: str
    fields: list[FormAssistFieldSuggestion]
