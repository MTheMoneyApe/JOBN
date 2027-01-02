"""DTOs for the MISSION-12 browser extension HITL form-assist API."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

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


ReasonCode = Literal[
    "profile_field",
    "confirmed_fact",
    "package_answer",
    "checkbox_rule_auto",
    "checkbox_rule_ask_first",
    "checkbox_rule_manual",
    "sensitive_field_manual",
    "sensitive_negative_question",
    "sensitive_mixed_question",
    "no_answer_available",
    "skipped_control",
]


class FormAssistFieldSuggestion(BaseModel):
    field_id: str
    label: str
    matched_question_id: str | None = None
    matched_prompt: str | None = None
    sensitivity: QuestionSensitivity
    action: str
    suggested_value: str | None = None
    policy: Literal["auto_fill", "ask_first", "never_auto"] = "ask_first"
    rule_pattern: str | None = None
    source: Literal["application", "profile", "confirmed_fact", "checkbox_rule"] | None = None
    manual_only: bool
    reason: str
    reason_code: ReasonCode | None = None

    @model_validator(mode="after")
    def _enforce_policy_bounds(self):
        if self.policy == "never_auto":
            self.suggested_value = None
            self.source = None
        elif self.policy == "auto_fill" and (
            self.manual_only or self.sensitivity != QuestionSensitivity.standard
        ):
            self.policy = "ask_first"
            if self.reason_code == "checkbox_rule_auto":
                self.reason_code = "checkbox_rule_ask_first"
        return self


class FormAssistResponse(BaseModel):
    application_id: str
    state: ApplicationState
    submission_mode: Literal[SubmissionMode.manual_only] = SubmissionMode.manual_only
    auto_submit: Literal[False] = False
    human_boundary_notice: str
    fields: list[FormAssistFieldSuggestion]


class ExtensionMarkSubmittedRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    confirmed_by_user: bool = Field(default=False, strict=True)


class ExtensionMarkSubmittedResponse(BaseModel):
    """Minimal receipt: the extension never receives the full package."""

    id: str
    profile_id: str
    state: ApplicationState
    submission_mode: Literal[SubmissionMode.manual_only] = SubmissionMode.manual_only
    submitted_at: datetime | None = None
