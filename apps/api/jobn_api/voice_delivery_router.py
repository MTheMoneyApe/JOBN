"""
Isolated, dependency-injected FastAPI router for MISSION-07B Vonage Voice Delivery
(Checkpoint C).

Security & architectural boundaries:
- Never imports global `app`, `token`, or `main.py` state.
- Enforces JOBN's local session and unlocked-storage gate on every route via the
  injected `require_storage` dependency (`dependencies=[Depends(require_storage)]`).
- Uses strict `extra="forbid"` request DTOs; rejects client-supplied raw transcripts,
  arbitrary TTS text, employer phone numbers, custom NCCOs, and custom API URLs.
- Does NOT strip whitespace on `phone_number` before E.164 validation so trailing
  newline/CRLF injection is strictly rejected.
- Enforces `Cache-Control: no-store` on EVERY response and error, bounded request size
  (`MAX_VOICE_DELIVERY_REQUEST_BYTES = 4096`), and sanitized validation/service errors
  that never echo rejected phone numbers, secrets, or raw upstream responses.
"""

from collections.abc import Callable
from typing import Annotated

from fastapi import APIRouter, Body, Depends, HTTPException, Path, Request, Response, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from pydantic import BaseModel, ConfigDict, Field, StrictBool, model_validator

from .storage import StorageLockedError
from .voice_briefing import BriefingKind, BriefingLanguage
from .voice_briefing_service import (
    VoiceBriefingNotFoundError,
    VoiceBriefingOwnershipError,
)
from .voice_delivery import (
    PHONE_BRIEFING_TOO_LONG_MESSAGE,
    PhoneDeliveryPreview,
    VoiceDeliveryValidationError,
)
from .voice_delivery_service import (
    VoiceDeliveryCallResult,
    VoiceDeliveryConcurrencyLimitError,
    VoiceDeliveryConsentError,
    VoiceDeliveryDuplicateRequestError,
    VoiceDeliveryService,
    VoiceDeliveryStaleDigestError,
    VoiceDeliveryTooLongError,
)

_NO_STORE_HEADERS = {"Cache-Control": "no-store"}
MAX_VOICE_DELIVERY_REQUEST_BYTES = 4096

_SAFE_NOT_FOUND_MESSAGES: dict[str, str] = {
    "profile_not_found": "Profile not found.",
    "match_not_found": "Match not found.",
    "application_not_found": "Application not found.",
}


class VoiceDeliveryPreviewRequest(BaseModel):
    """100% local phone delivery preview request (strictly target and language only)."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    kind: BriefingKind
    job_id: str | None = Field(default=None, min_length=1, max_length=128)
    application_id: str | None = Field(default=None, min_length=1, max_length=128)
    language: BriefingLanguage = "en"

    @model_validator(mode="after")
    def _validate_target_identifier(self) -> "VoiceDeliveryPreviewRequest":
        if self.kind == "match":
            if self.job_id is None or self.application_id is not None:
                raise ValueError("Match preview requires job_id and forbids application_id.")
        elif self.application_id is None or self.job_id is not None:
            raise ValueError("Application preview requires application_id and forbids job_id.")
        return self


class VoiceDeliveryCallRequest(BaseModel):
    """
    Explicit outbound Vonage phone call request for a previously reviewed briefing.

    Never accepts raw transcripts, arbitrary TTS text, custom NCCOs, custom API URLs,
    or employer numbers. Intentionally disables `str_strip_whitespace` so newline or
    whitespace injection in `phone_number` is rejected strictly as `invalid_phone_number`.
    """

    model_config = ConfigDict(extra="forbid")

    kind: BriefingKind
    job_id: str | None = Field(default=None, min_length=1, max_length=128)
    application_id: str | None = Field(default=None, min_length=1, max_length=128)
    language: BriefingLanguage = "en"
    phone_number: str = Field(min_length=1, max_length=64)
    reviewed_transcript_digest: str = Field(
        min_length=64,
        max_length=64,
        pattern=r"^[0-9a-f]{64}$",
    )
    explicit_user_authorization: StrictBool = False

    @model_validator(mode="after")
    def _validate_target_identifier(self) -> "VoiceDeliveryCallRequest":
        if self.kind == "match":
            if self.job_id is None or self.application_id is not None:
                raise ValueError("Match call requires job_id and forbids application_id.")
        elif self.application_id is None or self.job_id is not None:
            raise ValueError("Application call requires application_id and forbids job_id.")
        return self


def _http_error(status_code: int, code: str, message: str) -> HTTPException:
    return HTTPException(
        status_code=status_code,
        detail={"error": {"code": code, "message": message}},
        headers=_NO_STORE_HEADERS,
    )


def _map_voice_delivery_exception(exc: Exception) -> HTTPException:
    """Map service/validation/storage errors to sanitized HTTP errors with no-store headers."""
    if isinstance(exc, HTTPException):
        merged_headers = {**(exc.headers or {}), **_NO_STORE_HEADERS}
        return HTTPException(
            status_code=exc.status_code,
            detail=exc.detail,
            headers=merged_headers,
        )
    if isinstance(exc, StorageLockedError):
        return _http_error(
            status.HTTP_423_LOCKED,
            "storage_locked",
            "Encrypted storage is locked.",
        )
    if isinstance(exc, VoiceBriefingNotFoundError):
        return _http_error(
            status.HTTP_404_NOT_FOUND,
            "not_found",
            _SAFE_NOT_FOUND_MESSAGES.get(exc.code, "Requested resource was not found."),
        )
    if isinstance(exc, VoiceBriefingOwnershipError):
        return _http_error(
            status.HTTP_403_FORBIDDEN,
            "resource_ownership_mismatch",
            "Requested resource does not belong to the specified profile.",
        )
    if isinstance(exc, VoiceDeliveryConsentError):
        return _http_error(
            status.HTTP_403_FORBIDDEN,
            "explicit_authorization_required",
            "Explicit user authorization is required before placing a Vonage phone call.",
        )
    if isinstance(exc, VoiceDeliveryStaleDigestError):
        return _http_error(
            status.HTTP_409_CONFLICT,
            "stale_briefing_digest",
            "Reviewed transcript digest does not match current authoritative evidence. "
            "Prepare and review the updated phone briefing before placing a call.",
        )
    if isinstance(exc, VoiceDeliveryDuplicateRequestError):
        return _http_error(
            status.HTTP_409_CONFLICT,
            "duplicate_call_in_progress",
            "An identical phone voice delivery call request is already in progress.",
        )
    if isinstance(exc, VoiceDeliveryConcurrencyLimitError):
        return _http_error(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "call_concurrency_limit_reached",
            "Maximum concurrent phone voice delivery calls reached. Please try again shortly.",
        )
    if isinstance(exc, VoiceDeliveryTooLongError):
        return _http_error(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "phone_briefing_too_long",
            PHONE_BRIEFING_TOO_LONG_MESSAGE,
        )
    if isinstance(exc, VoiceDeliveryValidationError):
        if exc.code == "invalid_phone_number":
            return _http_error(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "invalid_phone_number",
                "Phone number must be in strict E.164 format starting with '+' and 7 to 15 digits.",
            )
        if exc.code == "phone_briefing_too_long":
            return _http_error(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "phone_briefing_too_long",
                PHONE_BRIEFING_TOO_LONG_MESSAGE,
            )
        return _http_error(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "validation_error",
            "Voice delivery request failed validation.",
        )
    return _http_error(
        status.HTTP_500_INTERNAL_SERVER_ERROR,
        "internal_error",
        "Unable to process voice delivery request.",
    )


class _NoStoreVoiceDeliveryRoute(APIRoute):
    """
    Route class enforcing:
    - Bounded request body size (`<= MAX_VOICE_DELIVERY_REQUEST_BYTES`) before JSON parsing.
    - Sanitized 422 responses for `RequestValidationError` (never echoes phone numbers or inputs).
    - `Cache-Control: no-store` on every response, including 401/423/413/422 errors.
    """

    def get_route_handler(self) -> Callable:
        original_route_handler = super().get_route_handler()

        async def _guarded_handler(request: Request) -> Response:
            content_length = request.headers.get("content-length")
            if (
                content_length is not None
                and content_length.strip().isdigit()
                and int(content_length.strip()) > MAX_VOICE_DELIVERY_REQUEST_BYTES
            ):
                return JSONResponse(
                    status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                    content={
                        "error": {
                            "code": "request_too_large",
                            "message": "Voice delivery request exceeds maximum allowed size.",
                        }
                    },
                    headers=_NO_STORE_HEADERS,
                )

            raw_body = await request.body()
            if len(raw_body) > MAX_VOICE_DELIVERY_REQUEST_BYTES:
                return JSONResponse(
                    status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                    content={
                        "error": {
                            "code": "request_too_large",
                            "message": "Voice delivery request exceeds maximum allowed size.",
                        }
                    },
                    headers=_NO_STORE_HEADERS,
                )

            try:
                response = await original_route_handler(request)
            except RequestValidationError:
                return JSONResponse(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    content={
                        "error": {
                            "code": "validation_error",
                            "message": "Voice delivery request failed validation.",
                        }
                    },
                    headers=_NO_STORE_HEADERS,
                )
            except StorageLockedError:
                return JSONResponse(
                    status_code=status.HTTP_423_LOCKED,
                    content={
                        "error": {
                            "code": "storage_locked",
                            "message": "Encrypted storage is locked.",
                        }
                    },
                    headers=_NO_STORE_HEADERS,
                )
            except HTTPException as exc:
                merged_headers = {**(exc.headers or {}), **_NO_STORE_HEADERS}
                raise HTTPException(
                    status_code=exc.status_code,
                    detail=exc.detail,
                    headers=merged_headers,
                ) from None

            response.headers["Cache-Control"] = "no-store"
            return response

        return _guarded_handler


def create_voice_delivery_router(
    voice_delivery_service: VoiceDeliveryService,
    require_storage: Callable[[], None],
) -> APIRouter:
    """Create the isolated M07B Vonage phone voice delivery FastAPI router (2 `/api/v1` routes)."""
    router = APIRouter(
        prefix="/api/v1",
        tags=["voice-deliveries"],
        dependencies=[Depends(require_storage)],
        route_class=_NoStoreVoiceDeliveryRoute,
    )

    @router.post(
        "/profiles/{profile_id}/voice-deliveries/preview",
        response_model=PhoneDeliveryPreview,
        summary="Prepare a local deterministic phone voice delivery preview",
    )
    def preview_voice_delivery(
        profile_id: Annotated[str, Path(min_length=1, max_length=128)],
        payload: Annotated[VoiceDeliveryPreviewRequest, Body()],
    ) -> PhoneDeliveryPreview:
        try:
            return voice_delivery_service.preview_phone_delivery(
                kind=payload.kind,
                profile_id=profile_id,
                job_id=payload.job_id,
                application_id=payload.application_id,
                language=payload.language,
            )
        except Exception as exc:  # noqa: BLE001 - mapped to fixed sanitized HTTP errors
            raise _map_voice_delivery_exception(exc) from None

    @router.post(
        "/profiles/{profile_id}/voice-deliveries/call",
        response_model=VoiceDeliveryCallResult,
        summary="Place an explicitly authorized Vonage outbound briefing call",
    )
    async def place_voice_delivery_call(
        profile_id: Annotated[str, Path(min_length=1, max_length=128)],
        payload: Annotated[VoiceDeliveryCallRequest, Body()],
    ) -> VoiceDeliveryCallResult:
        try:
            return await voice_delivery_service.place_phone_delivery_call(
                kind=payload.kind,
                profile_id=profile_id,
                job_id=payload.job_id,
                application_id=payload.application_id,
                language=payload.language,
                phone_number=payload.phone_number,
                reviewed_transcript_digest=payload.reviewed_transcript_digest,
                explicit_user_authorization=payload.explicit_user_authorization,
            )
        except Exception as exc:  # noqa: BLE001 - mapped to fixed sanitized HTTP errors
            raise _map_voice_delivery_exception(exc) from None

    return router
