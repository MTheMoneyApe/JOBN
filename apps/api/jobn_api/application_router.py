"""
Isolated, dependency-injected FastAPI router for MISSION-06 Application Assistant
(Checkpoint D).

Security & architectural boundaries:
- Never imports global `app`, `token`, or `main.py` state.
- Enforces JOBN's local session and unlocked-storage gate on every route via the
  injected `require_storage` dependency (`dependencies=[Depends(require_storage)]`).
- Sets `Cache-Control: no-store` on all responses (including mapped errors).
- Strictly sanitized structured error payloads: `{"error": {"code": "...", "message": "..."}}`.
  Never leaks SQL, filesystem paths, stack traces, encryption material, prompts,
  raw Qwen output, question/answer bodies, tokens, or cookies.
- Enforces `SubmissionMode.manual_only` boundary: no DELETE route, no `/submit`
  proxy, no browser automation, no employer portal requests, no credential storage.
"""

from collections.abc import Callable
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from pydantic import BaseModel, ConfigDict, Field

from .application_models import (
    AnswerEvidenceRef,
    AnswerGenerationMode,
    AnswerStatus,
    ApplicationAnswer,
    ApplicationEvent,
    ApplicationPacket,
    ApplicationQuestion,
    ApplicationReadinessReport,
    ApplicationStalenessResult,
    ApplicationState,
    CreateApplicationQuestionRequest,
    ImportQuestionsRequest,
    QuestionSensitivity,
    QuestionType,
    SubmissionMode,
    SuggestAnswersResult,
    UpsertApplicationAnswerRequest,
)
from .application_repository import (
    ApplicationNotFoundError,
    ApplicationQuestionNotFoundError,
)
from .application_service import ApplicationService
from .application_validation import (
    ApplicationStateTransitionError,
    ApplicationValidationError,
)
from .repository import NotFoundError
from .storage import StorageLockedError

_NO_STORE_HEADERS = {"Cache-Control": "no-store"}

_CONFLICT_VALIDATION_MARKERS: tuple[str, ...] = (
    "does not belong",
    "lineage mismatch",
    "only approved and current",
    "stale relative to",
    "closed job",
    "expected 'resume'",
    "expected 'cover_letter'",
)


# ---------------------------------------------------------------------------
# Strict HTTP Request / Response DTOs (`extra="forbid"` on all request bodies)
# ---------------------------------------------------------------------------


class CreateApplicationHttpRequest(BaseModel):
    """
    Create a local manual-only application packet.
    Callers cannot supply arbitrary `state`, `approved`, `submitted`, or `submission_mode`.
    """

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    resume_document_id: str = Field(min_length=1, max_length=128)
    cover_letter_document_id: str | None = Field(default=None, min_length=1, max_length=128)
    match_id: str | None = Field(default=None, min_length=1, max_length=128)
    application_url: str | None = Field(default=None, max_length=2000)
    supersedes_application_id: str | None = Field(default=None, min_length=1, max_length=128)
    questions: list[CreateApplicationQuestionRequest] = Field(default_factory=list, max_length=50)


class UpdateQuestionHttpRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    prompt: str | None = Field(default=None, min_length=1, max_length=2000)
    question_type: QuestionType | None = None
    required: bool | None = None
    options: list[str] | None = None
    sensitivity: QuestionSensitivity | None = None
    ordinal: int | None = Field(default=None, ge=0, le=10000)


class SuggestAnswersHttpRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    use_ai: bool = False
    overwrite_confirmed: bool = False


class UpdateAnswerHttpRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    status: AnswerStatus
    generation_mode: AnswerGenerationMode = AnswerGenerationMode.manual
    answer_text: str | None = Field(default=None, max_length=10000)
    evidence: list[AnswerEvidenceRef] = Field(default_factory=list)
    explicit_human_confirmation: bool = False


class ConfirmAnswerHttpRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    answer_text: str | None = Field(default=None, max_length=10000)
    prefer_not_to_answer: bool = False
    explicit_confirmation: bool = False


class ExplicitConfirmationHttpRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    explicit_confirmation: bool = False


class MarkOpenedHttpRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    explicit_confirmation: bool = False
    application_url: str | None = Field(default=None, max_length=2000)


class WithdrawApplicationHttpRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    reason: str | None = Field(default=None, max_length=500)


class ApplicationApiResponse(BaseModel):
    """Serialized application packet with explicit local-only human-boundary flags."""

    id: str
    profile_id: str
    job_id: str
    match_id: str | None = None
    resume_document_id: str | None = None
    cover_letter_document_id: str | None = None
    state: ApplicationState
    submission_mode: SubmissionMode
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
    is_locally_approved: bool
    is_manually_submitted: bool
    human_boundary_notice: str
    questions: list[ApplicationQuestion] = Field(default_factory=list)
    events: list[ApplicationEvent] = Field(default_factory=list)


class SuggestAnswersApiResponse(BaseModel):
    application_id: str
    generation_mode: AnswerGenerationMode
    requested_assisted: bool
    assisted_status: Literal[
        "deterministic_only",
        "assisted_success",
        "deterministic_fallback",
    ]
    model_name: str | None = None
    updated_count: int
    skipped_confirmed_count: int
    needs_input_count: int
    manual_only_count: int
    suggested_count: int
    assisted_count: int
    fallback_count: int
    fallback_reasons: list[str] = Field(default_factory=list)
    application: ApplicationApiResponse


# ---------------------------------------------------------------------------
# Serialization & Sanitized Error Mapping
# ---------------------------------------------------------------------------


def _human_boundary_notice(packet: ApplicationPacket) -> str:
    if packet.state == ApplicationState.submitted:
        return (
            "Marked by user as submitted externally (local user record only; "
            "JOBN did not submit this application)."
        )
    if packet.state == ApplicationState.opened_external:
        return (
            "External application URL opened by user; opening does not submit "
            "or mark the application as submitted."
        )
    if packet.state == ApplicationState.approved:
        return (
            "Local application packet approved by user; JOBN does not submit "
            "applications externally."
        )
    return "Local manual-only application packet; final submission remains a human action outside JOBN."


def _to_api_packet(packet: ApplicationPacket) -> ApplicationApiResponse:
    return ApplicationApiResponse(
        **packet.model_dump(),
        is_locally_approved=packet.is_locally_approved,
        is_manually_submitted=packet.is_manually_submitted,
        human_boundary_notice=_human_boundary_notice(packet),
    )


def _to_api_suggest_result(result: SuggestAnswersResult) -> SuggestAnswersApiResponse:
    status_val: Literal[
        "deterministic_only",
        "assisted_success",
        "deterministic_fallback",
    ] = (
        "assisted_success"
        if result.assisted_status == "assisted_success"
        else (
            "deterministic_fallback"
            if result.assisted_status == "deterministic_fallback"
            else "deterministic_only"
        )
    )
    return SuggestAnswersApiResponse(
        application_id=result.application_id,
        generation_mode=result.generation_mode,
        requested_assisted=result.requested_assisted,
        assisted_status=status_val,
        model_name=result.model_name,
        updated_count=result.updated_count,
        skipped_confirmed_count=result.skipped_confirmed_count,
        needs_input_count=result.needs_input_count,
        manual_only_count=result.manual_only_count,
        suggested_count=result.suggested_count,
        assisted_count=result.assisted_count,
        fallback_count=result.fallback_count,
        fallback_reasons=result.fallback_reasons,
        application=_to_api_packet(result.application),
    )


def _http_error(status_code: int, code: str, message: str) -> HTTPException:
    return HTTPException(
        status_code=status_code,
        detail={"error": {"code": code, "message": message}},
        headers=_NO_STORE_HEADERS,
    )


def _safe_not_found_message(exc: NotFoundError) -> str:
    if isinstance(exc, ApplicationNotFoundError):
        return "Application not found."
    if isinstance(exc, ApplicationQuestionNotFoundError):
        return "Application question not found."
    lower = str(exc).lower()
    if "profile" in lower:
        return "Profile not found."
    if "job" in lower:
        return "Job not found."
    if "match" in lower:
        return "Match not found."
    if "document" in lower:
        return "Document not found."
    if "question" in lower:
        return "Application question not found."
    if "application" in lower:
        return "Application not found."
    return "Requested resource was not found."


def _map_domain_exception(exc: Exception) -> HTTPException:
    """
    Map M06 domain/storage exceptions into strictly sanitized HTTP errors.
    NEVER returns raw `str(exc)` to prevent leaking PII, SQL, paths, or model text.
    """
    if isinstance(exc, HTTPException):
        return exc
    if isinstance(exc, StorageLockedError):
        return _http_error(
            status.HTTP_423_LOCKED,
            "storage_locked",
            "Encrypted storage is locked.",
        )
    if isinstance(exc, NotFoundError):
        return _http_error(
            status.HTTP_404_NOT_FOUND,
            "not_found",
            _safe_not_found_message(exc),
        )
    if isinstance(exc, ApplicationStateTransitionError):
        lower = str(exc).lower()
        if "explicit_confirmation" in lower:
            return _http_error(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "explicit_confirmation_required",
                "Explicit human confirmation is required for this action.",
            )
        if "stale" in lower:
            return _http_error(
                status.HTTP_409_CONFLICT,
                "application_stale",
                "Application sources or documents are stale and must be refreshed before continuing.",
            )
        if "application_url" in lower:
            return _http_error(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "application_url_required",
                "A valid public http/https application URL is required for this action.",
            )
        return _http_error(
            status.HTTP_409_CONFLICT,
            "invalid_state_transition",
            "Application cannot perform this transition in its current state or readiness.",
        )
    if isinstance(exc, ApplicationValidationError):
        lower = str(exc).lower()
        if any(marker in lower for marker in _CONFLICT_VALIDATION_MARKERS):
            return _http_error(
                status.HTTP_409_CONFLICT,
                "application_association_conflict",
                "Referenced job, match, document, or question does not match this application context or eligibility requirements.",
            )
        if "explicit_human_confirmation" in lower or "explicit human confirmation" in lower:
            return _http_error(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "explicit_confirmation_required",
                "Explicit human confirmation is required for this action.",
            )
        if "application_url" in lower or "http or https" in lower or "embedded credentials" in lower:
            return _http_error(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "invalid_application_url",
                "Application URL must be a safe public http or https URL without credentials or control characters.",
            )
        if "manual_only" in lower or "prefer_not_to_answer" in lower or "sensitive" in lower:
            return _http_error(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "sensitive_question_policy_violation",
                "Request violates the sensitive or manual-only question policy.",
            )
        if "fact" in lower or "evidence" in lower or "document" in lower:
            return _http_error(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "invalid_answer_evidence",
                "Answer evidence failed authoritative provenance validation.",
            )
        return _http_error(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "application_validation_failed",
            "Application request failed validation.",
        )
    return _http_error(
        status.HTTP_500_INTERNAL_SERVER_ERROR,
        "internal_error",
        "Unable to process application request.",
    )


# ---------------------------------------------------------------------------
# Router Factory
# ---------------------------------------------------------------------------


def create_application_router(
    application_service: ApplicationService,
    require_storage: Callable,
) -> APIRouter:
    """Create the isolated M06 Application Assistant router with injected auth/storage gate."""
    router = APIRouter(
        prefix="/api/v1",
        tags=["applications"],
        dependencies=[Depends(require_storage)],
    )

    # --- Applications ---

    @router.post(
        "/profiles/{profile_id}/jobs/{job_id}/applications",
        status_code=status.HTTP_201_CREATED,
        response_model=ApplicationApiResponse,
    )
    def create_application(
        profile_id: str,
        job_id: str,
        request: CreateApplicationHttpRequest,
        response: Response,
    ) -> ApplicationApiResponse:
        response.headers["Cache-Control"] = "no-store"
        try:
            packet = application_service.create_application_packet(
                profile_id=profile_id,
                job_id=job_id,
                resume_document_id=request.resume_document_id,
                match_id=request.match_id,
                cover_letter_document_id=request.cover_letter_document_id,
                application_url=request.application_url,
                supersedes_application_id=request.supersedes_application_id,
                questions=request.questions,
            )
            return _to_api_packet(packet)
        except Exception as exc:
            raise _map_domain_exception(exc) from exc

    @router.get(
        "/profiles/{profile_id}/applications",
        response_model=list[ApplicationApiResponse],
    )
    def list_profile_applications(
        profile_id: str,
        response: Response,
        job_id: Annotated[str | None, Query()] = None,
        state: Annotated[ApplicationState | None, Query()] = None,
    ) -> list[ApplicationApiResponse]:
        response.headers["Cache-Control"] = "no-store"
        try:
            packets = application_service.list_applications(
                profile_id, job_id=job_id, state=state
            )
            return [_to_api_packet(p) for p in packets]
        except Exception as exc:
            raise _map_domain_exception(exc) from exc

    @router.get(
        "/applications/{application_id}",
        response_model=ApplicationApiResponse,
    )
    def get_application(
        application_id: str,
        response: Response,
    ) -> ApplicationApiResponse:
        response.headers["Cache-Control"] = "no-store"
        try:
            packet = application_service.get_application(application_id)
            return _to_api_packet(packet)
        except Exception as exc:
            raise _map_domain_exception(exc) from exc

    # --- Questions ---

    @router.post(
        "/applications/{application_id}/questions",
        status_code=status.HTTP_201_CREATED,
        response_model=ApplicationQuestion,
    )
    def add_question(
        application_id: str,
        request: CreateApplicationQuestionRequest,
        response: Response,
    ) -> ApplicationQuestion:
        response.headers["Cache-Control"] = "no-store"
        try:
            return application_service.add_question(application_id, request)
        except Exception as exc:
            raise _map_domain_exception(exc) from exc

    @router.post(
        "/applications/{application_id}/questions/import",
        status_code=status.HTTP_201_CREATED,
        response_model=list[ApplicationQuestion],
    )
    def import_questions(
        application_id: str,
        request: ImportQuestionsRequest,
        response: Response,
    ) -> list[ApplicationQuestion]:
        response.headers["Cache-Control"] = "no-store"
        try:
            return application_service.import_pasted_questions(
                application_id,
                request.raw_text,
                required_default=request.required_default,
            )
        except Exception as exc:
            raise _map_domain_exception(exc) from exc

    @router.patch(
        "/applications/{application_id}/questions/{question_id}",
        response_model=ApplicationQuestion,
    )
    def update_question(
        application_id: str,
        question_id: str,
        request: UpdateQuestionHttpRequest,
        response: Response,
    ) -> ApplicationQuestion:
        response.headers["Cache-Control"] = "no-store"
        try:
            return application_service.update_question(
                application_id,
                question_id,
                prompt=request.prompt,
                question_type=request.question_type,
                required=request.required,
                options=request.options,
                sensitivity=request.sensitivity,
                ordinal=request.ordinal,
            )
        except Exception as exc:
            raise _map_domain_exception(exc) from exc

    # --- Answers ---

    @router.post(
        "/applications/{application_id}/suggest-answers",
        response_model=SuggestAnswersApiResponse,
    )
    async def suggest_answers(
        application_id: str,
        request: SuggestAnswersHttpRequest,
        response: Response,
    ) -> SuggestAnswersApiResponse:
        response.headers["Cache-Control"] = "no-store"
        try:
            result = await application_service.suggest_answers(
                application_id,
                use_ai=request.use_ai,
                overwrite_confirmed=request.overwrite_confirmed,
            )
            return _to_api_suggest_result(result)
        except Exception as exc:
            raise _map_domain_exception(exc) from exc

    @router.patch(
        "/applications/{application_id}/questions/{question_id}/answer",
        response_model=ApplicationAnswer,
    )
    def update_answer(
        application_id: str,
        question_id: str,
        request: UpdateAnswerHttpRequest,
        response: Response,
    ) -> ApplicationAnswer:
        response.headers["Cache-Control"] = "no-store"
        try:
            return application_service.update_answer(
                application_id,
                question_id,
                UpsertApplicationAnswerRequest(
                    status=request.status,
                    generation_mode=request.generation_mode,
                    answer_text=request.answer_text,
                    evidence=request.evidence,
                    explicit_human_confirmation=request.explicit_human_confirmation,
                ),
            )
        except Exception as exc:
            raise _map_domain_exception(exc) from exc

    @router.post(
        "/applications/{application_id}/questions/{question_id}/confirm",
        response_model=ApplicationAnswer,
    )
    def confirm_answer(
        application_id: str,
        question_id: str,
        request: ConfirmAnswerHttpRequest,
        response: Response,
    ) -> ApplicationAnswer:
        response.headers["Cache-Control"] = "no-store"
        try:
            if not request.explicit_confirmation:
                raise _http_error(
                    status.HTTP_422_UNPROCESSABLE_CONTENT,
                    "explicit_confirmation_required",
                    "Explicit human confirmation is required to confirm an answer.",
                )
            return application_service.confirm_answer(
                application_id,
                question_id,
                answer_text=request.answer_text,
                explicit_human_confirmation=request.explicit_confirmation,
                prefer_not_to_answer=request.prefer_not_to_answer,
            )
        except Exception as exc:
            raise _map_domain_exception(exc) from exc

    # --- Validation / Readiness ---

    @router.post(
        "/applications/{application_id}/check-staleness",
        response_model=ApplicationStalenessResult,
    )
    def check_staleness(
        application_id: str,
        response: Response,
    ) -> ApplicationStalenessResult:
        response.headers["Cache-Control"] = "no-store"
        try:
            return application_service.check_staleness(application_id)
        except Exception as exc:
            raise _map_domain_exception(exc) from exc

    @router.get(
        "/applications/{application_id}/readiness",
        response_model=ApplicationReadinessReport,
    )
    def get_readiness(
        application_id: str,
        response: Response,
    ) -> ApplicationReadinessReport:
        response.headers["Cache-Control"] = "no-store"
        try:
            return application_service.evaluate_readiness(application_id)
        except Exception as exc:
            raise _map_domain_exception(exc) from exc

    @router.post(
        "/applications/{application_id}/prepare-review",
        response_model=ApplicationApiResponse,
    )
    def prepare_review(
        application_id: str,
        response: Response,
    ) -> ApplicationApiResponse:
        response.headers["Cache-Control"] = "no-store"
        try:
            packet = application_service.prepare_for_review(application_id)
            return _to_api_packet(packet)
        except Exception as exc:
            raise _map_domain_exception(exc) from exc

    @router.post(
        "/applications/{application_id}/approve",
        response_model=ApplicationApiResponse,
    )
    def approve_application(
        application_id: str,
        request: ExplicitConfirmationHttpRequest,
        response: Response,
    ) -> ApplicationApiResponse:
        response.headers["Cache-Control"] = "no-store"
        try:
            if not request.explicit_confirmation:
                raise _http_error(
                    status.HTTP_422_UNPROCESSABLE_CONTENT,
                    "explicit_confirmation_required",
                    "Explicit human confirmation is required to approve an application packet locally.",
                )
            packet = application_service.approve_application(
                application_id,
                explicit_confirmation=request.explicit_confirmation,
            )
            return _to_api_packet(packet)
        except Exception as exc:
            raise _map_domain_exception(exc) from exc

    # --- Lifecycle (Manual Only — Never Submits Externally) ---

    @router.post(
        "/applications/{application_id}/mark-opened",
        response_model=ApplicationApiResponse,
    )
    def mark_opened(
        application_id: str,
        request: MarkOpenedHttpRequest,
        response: Response,
    ) -> ApplicationApiResponse:
        response.headers["Cache-Control"] = "no-store"
        try:
            if not request.explicit_confirmation:
                raise _http_error(
                    status.HTTP_422_UNPROCESSABLE_CONTENT,
                    "explicit_confirmation_required",
                    "Explicit user confirmation is required to record opening the external application URL.",
                )
            packet = application_service.mark_opened_external(
                application_id,
                explicit_confirmation=request.explicit_confirmation,
                application_url=request.application_url,
            )
            return _to_api_packet(packet)
        except Exception as exc:
            raise _map_domain_exception(exc) from exc

    @router.post(
        "/applications/{application_id}/mark-submitted",
        response_model=ApplicationApiResponse,
    )
    def mark_submitted(
        application_id: str,
        request: ExplicitConfirmationHttpRequest,
        response: Response,
    ) -> ApplicationApiResponse:
        response.headers["Cache-Control"] = "no-store"
        try:
            if not request.explicit_confirmation:
                raise _http_error(
                    status.HTTP_422_UNPROCESSABLE_CONTENT,
                    "explicit_confirmation_required",
                    "Explicit user confirmation is required to record manual external submission.",
                )
            packet = application_service.mark_submitted_manually(
                application_id,
                explicit_confirmation=request.explicit_confirmation,
            )
            return _to_api_packet(packet)
        except Exception as exc:
            raise _map_domain_exception(exc) from exc

    @router.post(
        "/applications/{application_id}/withdraw",
        response_model=ApplicationApiResponse,
    )
    def withdraw_application(
        application_id: str,
        request: WithdrawApplicationHttpRequest,
        response: Response,
    ) -> ApplicationApiResponse:
        response.headers["Cache-Control"] = "no-store"
        try:
            packet = application_service.withdraw_application(
                application_id,
                reason=request.reason,
            )
            return _to_api_packet(packet)
        except Exception as exc:
            raise _map_domain_exception(exc) from exc

    return router
