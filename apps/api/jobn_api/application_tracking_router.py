"""
Isolated FastAPI router for MISSION-16 Application Tracking.

Security boundaries:
- Requires the injected local session + unlocked SQLCipher gate on every route.
- Sets Cache-Control: no-store on all responses.
- Note deletion requires X-JOBN-Confirm: delete-application-note.
- Never sends email, never auto-submits, never contacts employers.
- Sanitized errors never leak SQL, paths, note bodies, or tokens.
"""

from collections.abc import Callable
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Response, status

from .application_repository import ApplicationNotFoundError
from .application_tracking_models import (
    ApplicationFollowUp,
    ApplicationNote,
    ApplicationStageEvent,
    ApplicationTrackingOverview,
    ApplicationTrackingSnapshot,
    CreateFollowUpRequest,
    CreateNoteRequest,
    CreateStageEventRequest,
    FollowUpDueFilter,
    FollowUpStatus,
    PipelineStage,
    SetPipelineStageRequest,
    UpdateFollowUpRequest,
    UpdateNoteRequest,
    UpdateStageEventRequest,
)
from .application_tracking_repository import (
    ApplicationFollowUpNotFoundError,
    ApplicationNoteNotFoundError,
    ApplicationStageEventNotFoundError,
    ApplicationTrackingValidationError,
)
from .application_tracking_service import ApplicationTrackingService
from .application_validation import ApplicationValidationError
from .repository import NotFoundError
from .storage import StorageLockedError

_NO_STORE_HEADERS = {"Cache-Control": "no-store"}
DELETE_NOTE_CONFIRM = "delete-application-note"


def _http_error(status_code: int, code: str, message: str) -> HTTPException:
    return HTTPException(
        status_code=status_code,
        detail={"error": {"code": code, "message": message}},
        headers=_NO_STORE_HEADERS,
    )


def _safe_not_found_message(exc: NotFoundError) -> str:
    if isinstance(exc, ApplicationNoteNotFoundError):
        return "Application note not found."
    if isinstance(exc, ApplicationFollowUpNotFoundError):
        return "Application follow-up not found."
    if isinstance(exc, ApplicationStageEventNotFoundError):
        return "Application stage event not found."
    if isinstance(exc, ApplicationNotFoundError):
        return "Application not found."
    lower = str(exc).lower()
    if "profile" in lower:
        return "Profile not found."
    if "note" in lower:
        return "Application note not found."
    if "follow-up" in lower or "follow up" in lower:
        return "Application follow-up not found."
    if "stage" in lower:
        return "Application stage event not found."
    if "application" in lower:
        return "Application not found."
    return "Requested resource was not found."


def _map_domain_exception(exc: Exception) -> HTTPException:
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
    if isinstance(exc, (ApplicationTrackingValidationError, ApplicationValidationError)):
        lower = str(exc).lower()
        if "manual_only" in lower:
            return _http_error(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "manual_only_required",
                "Application tracking requires submission_mode manual_only.",
            )
        if "marked submitted" in lower:
            return _http_error(
                status.HTTP_409_CONFLICT,
                "pipeline_requires_submitted",
                "Pipeline tracking is available only after the application is marked submitted.",
            )
        return _http_error(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "tracking_validation_failed",
            "Application tracking request failed validation.",
        )
    return _http_error(
        status.HTTP_500_INTERNAL_SERVER_ERROR,
        "internal_error",
        "Unable to process application tracking request.",
    )


def create_application_tracking_router(
    tracking_service: ApplicationTrackingService,
    require_storage: Callable,
) -> APIRouter:
    router = APIRouter(
        prefix="/api/v1",
        tags=["application-tracking"],
        dependencies=[Depends(require_storage)],
    )

    @router.get(
        "/profiles/{profile_id}/applications/tracking-overview",
        response_model=ApplicationTrackingOverview,
    )
    def tracking_overview(
        profile_id: str,
        response: Response,
        pipeline_stage: Annotated[PipelineStage | None, Query()] = None,
        follow_up: Annotated[FollowUpDueFilter | None, Query()] = None,
    ) -> ApplicationTrackingOverview:
        response.headers["Cache-Control"] = "no-store"
        try:
            return tracking_service.get_overview(
                profile_id, pipeline_stage=pipeline_stage, follow_up=follow_up
            )
        except Exception as exc:
            raise _map_domain_exception(exc) from exc

    @router.get(
        "/applications/{application_id}/tracking",
        response_model=ApplicationTrackingSnapshot,
    )
    def get_tracking(application_id: str, response: Response) -> ApplicationTrackingSnapshot:
        response.headers["Cache-Control"] = "no-store"
        try:
            return tracking_service.get_tracking(application_id)
        except Exception as exc:
            raise _map_domain_exception(exc) from exc

    @router.post(
        "/applications/{application_id}/pipeline-stage",
        response_model=ApplicationTrackingSnapshot,
    )
    def set_pipeline_stage(
        application_id: str,
        request: SetPipelineStageRequest,
        response: Response,
    ) -> ApplicationTrackingSnapshot:
        response.headers["Cache-Control"] = "no-store"
        try:
            return tracking_service.set_pipeline_stage(application_id, request)
        except Exception as exc:
            raise _map_domain_exception(exc) from exc

    @router.get(
        "/applications/{application_id}/stage-events",
        response_model=list[ApplicationStageEvent],
    )
    def list_stage_events(
        application_id: str, response: Response
    ) -> list[ApplicationStageEvent]:
        response.headers["Cache-Control"] = "no-store"
        try:
            return tracking_service.list_stage_events(application_id)
        except Exception as exc:
            raise _map_domain_exception(exc) from exc

    @router.post(
        "/applications/{application_id}/stage-events",
        status_code=status.HTTP_201_CREATED,
        response_model=ApplicationStageEvent,
    )
    def create_stage_event(
        application_id: str,
        request: CreateStageEventRequest,
        response: Response,
    ) -> ApplicationStageEvent:
        response.headers["Cache-Control"] = "no-store"
        try:
            return tracking_service.create_stage_event(application_id, request)
        except Exception as exc:
            raise _map_domain_exception(exc) from exc

    @router.patch(
        "/applications/{application_id}/stage-events/{event_id}",
        response_model=ApplicationStageEvent,
    )
    def update_stage_event(
        application_id: str,
        event_id: str,
        request: UpdateStageEventRequest,
        response: Response,
    ) -> ApplicationStageEvent:
        response.headers["Cache-Control"] = "no-store"
        try:
            return tracking_service.update_stage_event(application_id, event_id, request)
        except Exception as exc:
            raise _map_domain_exception(exc) from exc

    @router.get(
        "/applications/{application_id}/follow-ups",
        response_model=list[ApplicationFollowUp],
    )
    def list_follow_ups(
        application_id: str,
        response: Response,
        due: Annotated[FollowUpDueFilter | None, Query()] = None,
        follow_up_status: Annotated[FollowUpStatus | None, Query(alias="status")] = None,
    ) -> list[ApplicationFollowUp]:
        response.headers["Cache-Control"] = "no-store"
        try:
            return tracking_service.list_follow_ups(
                application_id, due=due, status=follow_up_status
            )
        except Exception as exc:
            raise _map_domain_exception(exc) from exc

    @router.post(
        "/applications/{application_id}/follow-ups",
        status_code=status.HTTP_201_CREATED,
        response_model=ApplicationFollowUp,
    )
    def create_follow_up(
        application_id: str,
        request: CreateFollowUpRequest,
        response: Response,
    ) -> ApplicationFollowUp:
        response.headers["Cache-Control"] = "no-store"
        try:
            return tracking_service.create_follow_up(application_id, request)
        except Exception as exc:
            raise _map_domain_exception(exc) from exc

    @router.patch(
        "/applications/{application_id}/follow-ups/{follow_up_id}",
        response_model=ApplicationFollowUp,
    )
    def update_follow_up(
        application_id: str,
        follow_up_id: str,
        request: UpdateFollowUpRequest,
        response: Response,
    ) -> ApplicationFollowUp:
        response.headers["Cache-Control"] = "no-store"
        try:
            return tracking_service.update_follow_up(application_id, follow_up_id, request)
        except Exception as exc:
            raise _map_domain_exception(exc) from exc

    @router.get(
        "/applications/{application_id}/notes",
        response_model=list[ApplicationNote],
    )
    def list_notes(application_id: str, response: Response) -> list[ApplicationNote]:
        response.headers["Cache-Control"] = "no-store"
        try:
            return tracking_service.list_notes(application_id)
        except Exception as exc:
            raise _map_domain_exception(exc) from exc

    @router.post(
        "/applications/{application_id}/notes",
        status_code=status.HTTP_201_CREATED,
        response_model=ApplicationNote,
    )
    def create_note(
        application_id: str,
        request: CreateNoteRequest,
        response: Response,
    ) -> ApplicationNote:
        response.headers["Cache-Control"] = "no-store"
        try:
            return tracking_service.create_note(application_id, request)
        except Exception as exc:
            raise _map_domain_exception(exc) from exc

    @router.patch(
        "/applications/{application_id}/notes/{note_id}",
        response_model=ApplicationNote,
    )
    def update_note(
        application_id: str,
        note_id: str,
        request: UpdateNoteRequest,
        response: Response,
    ) -> ApplicationNote:
        response.headers["Cache-Control"] = "no-store"
        try:
            return tracking_service.update_note(application_id, note_id, request)
        except Exception as exc:
            raise _map_domain_exception(exc) from exc

    @router.delete(
        "/applications/{application_id}/notes/{note_id}",
        status_code=status.HTTP_204_NO_CONTENT,
    )
    def delete_note(
        application_id: str,
        note_id: str,
        x_jobn_confirm: str = Header(default=""),
    ) -> Response:
        if x_jobn_confirm != DELETE_NOTE_CONFIRM:
            raise _http_error(
                status.HTTP_400_BAD_REQUEST,
                "confirmation_required",
                f"explicit confirmation required: X-JOBN-Confirm: {DELETE_NOTE_CONFIRM}",
            )
        try:
            tracking_service.delete_note(application_id, note_id)
        except Exception as exc:
            raise _map_domain_exception(exc) from exc
        return Response(
            status_code=status.HTTP_204_NO_CONTENT,
            headers={"Cache-Control": "no-store"},
        )

    return router
