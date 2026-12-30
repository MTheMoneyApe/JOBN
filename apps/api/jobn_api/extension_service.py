"""Read-only HITL form-assist suggestions from approved application packages."""

from __future__ import annotations

import re

from .application_models import (
    AnswerStatus,
    ApplicationPacket,
    ApplicationState,
    QuestionSensitivity,
)
from .application_service import ApplicationService
from .application_validation import classify_question_sensitivity
from .extension_models import (
    AssistableApplicationSummary,
    FormAssistFieldSuggestion,
    FormAssistRequest,
    FormAssistResponse,
    InspectedFormField,
)
from .fact_vault_service import CheckboxPolicy, FactVaultService
from .job_capture import validate_capture_url
from .job_repository import JobRepository
from .repository import NotFoundError, Repository

ASSISTABLE_STATES = frozenset(
    {ApplicationState.approved, ApplicationState.opened_external}
)

_HUMAN_BOUNDARY = (
    "JOBN never submits applications. Review every field, copy or fill only after "
    "explicit confirmation, and click Submit yourself on the employer site."
)

_TOKEN_RE = re.compile(r"[a-z0-9]+")
_SKIP_INPUT_TYPES = frozenset(
    {"hidden", "submit", "button", "reset", "image", "file", "password"}
)
_CHECKBOX_INPUT_TYPES = frozenset({"checkbox", "boolean"})


def _tokens(value: str) -> set[str]:
    return {token for token in _TOKEN_RE.findall(value.casefold()) if len(token) > 1}


def _match_score(label: str, prompt: str) -> float:
    left = label.casefold().strip()
    right = prompt.casefold().strip()
    if not left or not right:
        return 0.0
    if left == right:
        return 1.0
    if left in right or right in left:
        return 0.92
    left_tokens = _tokens(left)
    right_tokens = _tokens(right)
    if not left_tokens or not right_tokens:
        return 0.0
    overlap = len(left_tokens & right_tokens)
    return overlap / max(len(left_tokens), len(right_tokens))


def _extension_manual_only(label: str, sensitivity: QuestionSensitivity) -> bool:
    """M12 treats legal, sponsorship, salary, and confirmation-gated items as manual-only."""
    if sensitivity in {
        QuestionSensitivity.manual_only,
        QuestionSensitivity.requires_user_confirmation,
    }:
        return True
    detected = classify_question_sensitivity(label)
    return detected in {
        QuestionSensitivity.manual_only,
        QuestionSensitivity.requires_user_confirmation,
    }


class ExtensionAssistService:
    def __init__(
        self,
        application_service: ApplicationService,
        job_repository: JobRepository,
        profile_repository: Repository,
        fact_vault_service: FactVaultService | None = None,
    ):
        self.application_service = application_service
        self.job_repository = job_repository
        self.profile_repository = profile_repository
        self.fact_vault_service = fact_vault_service

    def list_assistable_applications(self) -> list[AssistableApplicationSummary]:
        summaries: list[AssistableApplicationSummary] = []
        for profile in self.profile_repository.list_profiles():
            packets = self.application_service.list_applications(profile.id)
            for packet in packets:
                if packet.state not in ASSISTABLE_STATES:
                    continue
                try:
                    job = self.job_repository.get_job(packet.job_id)
                except NotFoundError:
                    continue
                summaries.append(
                    AssistableApplicationSummary(
                        id=packet.id,
                        profile_id=profile.id,
                        profile_name=profile.name,
                        job_id=packet.job_id,
                        job_title=job.title,
                        company=job.company,
                        state=packet.state,
                        application_url=packet.application_url or job.application_url,
                        public_job_url=job.public_job_url,
                    )
                )
        return summaries

    def suggest_fields(self, request: FormAssistRequest) -> FormAssistResponse:
        packet = self.application_service.get_application(request.application_id)
        if packet.state not in ASSISTABLE_STATES:
            raise PermissionError(
                "Form assist is available only for locally approved application packages."
            )
        if request.page_url:
            validate_capture_url(request.page_url, field_name="page_url")
        suggestions = [
            self._suggest_for_field(packet, field) for field in request.fields
        ]
        return FormAssistResponse(
            application_id=packet.id,
            state=packet.state,
            auto_submit=False,
            human_boundary_notice=_HUMAN_BOUNDARY,
            fields=suggestions,
        )

    def _suggest_for_field(
        self, packet: ApplicationPacket, field: InspectedFormField
    ) -> FormAssistFieldSuggestion:
        input_type = (field.input_type or "").casefold()
        label_sensitivity = classify_question_sensitivity(field.label)
        if input_type in _SKIP_INPUT_TYPES:
            return FormAssistFieldSuggestion(
                field_id=field.field_id,
                label=field.label,
                sensitivity=QuestionSensitivity.manual_only,
                action="manual_only",
                suggested_value=None,
                manual_only=True,
                reason="This control is skipped. JOBN never fills passwords, files, or submit buttons.",
            )

        if input_type in _CHECKBOX_INPUT_TYPES and self.fact_vault_service is not None:
            evaluation = self.fact_vault_service.evaluate_checkbox_field(
                packet.profile_id,
                label=field.label,
                name=field.name,
            )
            if evaluation.policy is CheckboxPolicy.never_auto:
                return FormAssistFieldSuggestion(
                    field_id=field.field_id,
                    label=field.label,
                    sensitivity=QuestionSensitivity.manual_only,
                    action="manual_only",
                    policy=evaluation.policy.value,
                    suggested_value=None,
                    manual_only=True,
                    reason=evaluation.reason,
                )
            if evaluation.policy is CheckboxPolicy.ask_first:
                return FormAssistFieldSuggestion(
                    field_id=field.field_id,
                    label=field.label,
                    sensitivity=(
                        label_sensitivity
                        if label_sensitivity != QuestionSensitivity.standard
                        else QuestionSensitivity.requires_user_confirmation
                    ),
                    action="ask_first",
                    policy=evaluation.policy.value,
                    suggested_value=None,
                    manual_only=True,
                    reason=evaluation.reason,
                )
            # policy == auto_fill: suggest value only when verified fact/default exists
            return FormAssistFieldSuggestion(
                field_id=field.field_id,
                label=field.label,
                sensitivity=label_sensitivity,
                action="copy_or_confirm_fill" if evaluation.suggested_value is not None else "none",
                policy=evaluation.policy.value,
                suggested_value=evaluation.suggested_value,
                manual_only=False,
                reason=evaluation.reason,
            )

        best_question = None
        best_score = 0.0
        for question in packet.questions:
            score = _match_score(field.label, question.prompt)
            if field.name:
                score = max(score, _match_score(field.name.replace("_", " "), question.prompt))
            if score > best_score:
                best_score = score
                best_question = question

        matched = best_question if best_score >= 0.45 else None
        sensitivity = label_sensitivity
        if matched is not None:
            severity = {
                QuestionSensitivity.standard: 0,
                QuestionSensitivity.requires_user_confirmation: 1,
                QuestionSensitivity.manual_only: 2,
            }
            if severity[matched.sensitivity] > severity[sensitivity]:
                sensitivity = matched.sensitivity

        if _extension_manual_only(field.label, sensitivity) or (
            matched is not None and _extension_manual_only(matched.prompt, matched.sensitivity)
        ):
            return FormAssistFieldSuggestion(
                field_id=field.field_id,
                label=field.label,
                matched_question_id=matched.id if matched else None,
                matched_prompt=matched.prompt if matched else None,
                sensitivity=QuestionSensitivity.manual_only
                if sensitivity == QuestionSensitivity.standard
                else sensitivity,
                action="manual_only",
                suggested_value=None,
                manual_only=True,
                reason=(
                    "Sensitive or consequential question. Answer it yourself; "
                    "JOBN will not copy or fill this field."
                ),
            )

        answer_text = None
        if matched is not None and matched.answer is not None:
            answer = matched.answer
            confirmed = (
                answer.status == AnswerStatus.user_confirmed and answer.answer_text
            )
            suggested_standard = (
                answer.status == AnswerStatus.suggested
                and answer.answer_text
                and matched.sensitivity == QuestionSensitivity.standard
            )
            if confirmed or suggested_standard:
                answer_text = answer.answer_text

        if not answer_text:
            return FormAssistFieldSuggestion(
                field_id=field.field_id,
                label=field.label,
                matched_question_id=matched.id if matched else None,
                matched_prompt=matched.prompt if matched else None,
                sensitivity=sensitivity,
                action="none",
                suggested_value=None,
                manual_only=False,
                reason="No approved answer is available for this field.",
            )

        return FormAssistFieldSuggestion(
            field_id=field.field_id,
            label=field.label,
            matched_question_id=matched.id if matched else None,
            matched_prompt=matched.prompt if matched else None,
            sensitivity=sensitivity,
            action="copy_or_confirm_fill",
            suggested_value=answer_text,
            manual_only=False,
            reason="Approved package answer. Copy or fill only after you confirm this field.",
        )
