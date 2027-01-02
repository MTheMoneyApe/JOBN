"""Loopback HITL endpoints for the MISSION-12 browser extension."""

from collections.abc import Callable

from fastapi import APIRouter, Depends, HTTPException, Response, status

from .application_repository import ApplicationNotFoundError
from .application_router import _map_domain_exception
from .extension_models import (
    AssistableApplicationSummary,
    ExtensionMarkSubmittedRequest,
    ExtensionMarkSubmittedResponse,
    FormAssistRequest,
    FormAssistResponse,
)
from .extension_service import ExtensionAssistService
from .job_capture import JobCaptureError, JobCaptureRequest, JobCaptureResponse
from .job_repository import JobRepository
from .repository import NotFoundError
from .storage import StorageLockedError

_NO_STORE = {"Cache-Control": "no-store"}


def _http_error(status_code: int, code: str, message: str) -> HTTPException:
    return HTTPException(
        status_code=status_code,
        detail={"error": {"code": code, "message": message}},
        headers=_NO_STORE,
    )


def create_extension_router(
    get_job_repository: Callable[[], JobRepository],
    get_assist_service: Callable[[], ExtensionAssistService],
    require_storage: Callable[..., None],
) -> APIRouter:
    router = APIRouter(
        prefix="/api/v1",
        dependencies=[Depends(require_storage)],
    )

    @router.post(
        "/jobs/capture",
        response_model=JobCaptureResponse,
        status_code=status.HTTP_201_CREATED,
    )
    def capture_job(request: JobCaptureRequest, response: Response) -> JobCaptureResponse:
        response.headers["Cache-Control"] = "no-store"
        try:
            job, created, deduplicated = get_job_repository().capture_browser_job(request)
        except JobCaptureError as exc:
            raise _http_error(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "invalid_job_capture",
                str(exc),
            ) from exc
        except StorageLockedError as exc:
            raise _http_error(
                status.HTTP_423_LOCKED,
                "storage_locked",
                "Encrypted storage is locked.",
            ) from exc
        if not created:
            response.status_code = status.HTTP_200_OK
        return JobCaptureResponse(
            job=job,
            created=created,
            deduplicated=deduplicated,
        )

    @router.get(
        "/extension/applications",
        response_model=list[AssistableApplicationSummary],
    )
    def list_assistable_applications(
        response: Response,
    ) -> list[AssistableApplicationSummary]:
        response.headers["Cache-Control"] = "no-store"
        try:
            return get_assist_service().list_assistable_applications()
        except StorageLockedError as exc:
            raise _http_error(
                status.HTTP_423_LOCKED,
                "storage_locked",
                "Encrypted storage is locked.",
            ) from exc

    @router.post(
        "/extension/form-assist",
        response_model=FormAssistResponse,
    )
    def form_assist(request: FormAssistRequest, response: Response) -> FormAssistResponse:
        response.headers["Cache-Control"] = "no-store"
        try:
            return get_assist_service().suggest_fields(request)
        except JobCaptureError as exc:
            raise _http_error(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "invalid_page_url",
                str(exc),
            ) from exc
        except PermissionError as exc:
            raise _http_error(
                status.HTTP_409_CONFLICT,
                "application_not_approved",
                str(exc),
            ) from exc
        except (ApplicationNotFoundError, NotFoundError) as exc:
            raise _http_error(
                status.HTTP_404_NOT_FOUND,
                "not_found",
                "Application not found.",
            ) from exc
        except StorageLockedError as exc:
            raise _http_error(
                status.HTTP_423_LOCKED,
                "storage_locked",
                "Encrypted storage is locked.",
            ) from exc

    @router.post(
        "/extension/applications/{application_id}/mark-submitted",
        response_model=ExtensionMarkSubmittedResponse,
    )
    def mark_submitted(
        application_id: str,
        request: ExtensionMarkSubmittedRequest,
        response: Response,
    ) -> ExtensionMarkSubmittedResponse:
        response.headers["Cache-Control"] = "no-store"
        if request.confirmed_by_user is not True:
            raise _http_error(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "explicit_confirmation_required",
                "Explicit user confirmation is required to record manual external submission.",
            )
        try:
            return get_assist_service().mark_submitted(
                application_id, confirmed_by_user=request.confirmed_by_user
            )
        except Exception as exc:
            raise _map_domain_exception(exc) from exc

    return router
