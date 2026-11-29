"""
Isolated, dependency-injected FastAPI router for MISSION-07A Evidence-Backed Voice Briefings
(Checkpoint C).

Security & architectural boundaries:
- Never imports global `app`, `token`, or `main.py` state.
- Enforces JOBN's local session and unlocked-storage gate on every route via the
  injected `require_storage` dependency (`dependencies=[Depends(require_storage)]`).
- Uses strict `extra="forbid"` request DTOs; rejects client-supplied transcripts,
  scores, evidence, privacy metadata, and oversized/malformed payloads.
- Enforces `Cache-Control: no-store` on EVERY response (transcript, audio, fallback,
  and all mapped/validation/auth/lock errors) via `_NoStoreVoiceRoute`.
- Sanitizes all error responses (`{"error": {"code": "...", "message": "..."}}`),
  including FastAPI `RequestValidationError` responses, so rejected untrusted inputs,
  secrets, SQL, paths, and raw upstream provider bodies are never echoed back.
- Separates strictly local deterministic transcript generation (zero network calls)
  from explicit user-authorized external ElevenLabs audio synthesis bound to the
  exact reviewed SHA-256 `transcript_digest`.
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
    PreparedVoiceBriefing,
    VoiceBriefingConcurrencyLimitError,
    VoiceBriefingConsentError,
    VoiceBriefingDuplicateRequestError,
    VoiceBriefingNotFoundError,
    VoiceBriefingOwnershipError,
    VoiceBriefingService,
    VoiceBriefingServiceError,
    VoiceBriefingStaleDigestError,
    VoiceBriefingSynthesisResult,
)

_NO_STORE_HEADERS = {"Cache-Control": "no-store"}
MAX_VOICE_REQUEST_BYTES = 4096

_SAFE_NOT_FOUND_MESSAGES: dict[str, str] = {
    "profile_not_found": "Profile not found.",
    "match_not_found": "Match not found.",
    "application_not_found": "Application not found.",
}


# ---------------------------------------------------------------------------
# Strict HTTP Request DTOs (`extra="forbid"`)
# ---------------------------------------------------------------------------


class MatchVoiceBriefingRequest(BaseModel):
    """Local deterministic match briefing request (strictly language selection only)."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    language: BriefingLanguage = "en"


class ApplicationVoiceBriefingRequest(BaseModel):
    """Local deterministic application briefing request (strictly language selection only)."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    language: BriefingLanguage = "en"


class SynthesizeVoiceBriefingRequest(BaseModel):
    """
    Explicit external audio synthesis request for a previously reviewed briefing.

    Never accepts arbitrary transcript text, scores, states, or privacy flags; binds
    authorization strictly to `reviewed_transcript_digest` and `explicit_user_authorization`.
    """

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    kind: BriefingKind
    job_id: str | None = Field(default=None, min_length=1, max_length=128)
    application_id: str | None = Field(default=None, min_length=1, max_length=128)
    language: BriefingLanguage = "en"
    reviewed_transcript_digest: str = Field(
        min_length=64,
        max_length=64,
        pattern=r"^[0-9a-f]{64}$",
    )
    explicit_user_authorization: StrictBool = False

    @model_validator(mode="after")
    def _validate_target_identifier(self) -> "SynthesizeVoiceBriefingRequest":
        if self.kind == "match":
            if self.job_id is None or self.application_id is not None:
                raise ValueError(
                    "Match synthesis requires job_id and forbids application_id."
                )
        elif self.application_id is None or self.job_id is not None:
            raise ValueError(
                "Application synthesis requires application_id and forbids job_id."
            )
        return self


# ---------------------------------------------------------------------------
# Sanitized Error Mapping & No-Store Route Wrapper
# ---------------------------------------------------------------------------


def _http_error(status_code: int, code: str, message: str) -> HTTPException:
    return HTTPException(
        status_code=status_code,
        detail={"error": {"code": code, "message": message}},
        headers=_NO_STORE_HEADERS,
    )


def _map_voice_exception(exc: Exception) -> HTTPException:
    """Map voice service/storage errors to fixed sanitized HTTP errors with no-store headers."""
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
    if isinstance(exc, VoiceBriefingConsentError):
        return _http_error(
            status.HTTP_403_FORBIDDEN,
            "explicit_authorization_required",
            "Explicit user authorization is required before calling ElevenLabs.",
        )
    if isinstance(exc, VoiceBriefingStaleDigestError):
        return _http_error(
            status.HTTP_409_CONFLICT,
            "stale_briefing_digest",
            "Reviewed transcript digest does not match current authoritative evidence. "
            "Generate and review the updated briefing before requesting audio synthesis.",
        )
    if isinstance(exc, VoiceBriefingDuplicateRequestError):
        return _http_error(
            status.HTTP_409_CONFLICT,
            "duplicate_synthesis_in_progress",
            "An identical voice briefing synthesis request is already in progress.",
        )
    if isinstance(exc, VoiceBriefingConcurrencyLimitError):
        return _http_error(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "synthesis_concurrency_limit_reached",
            "Maximum concurrent voice synthesis requests reached. Please try again shortly.",
        )
    return _http_error(
        status.HTTP_500_INTERNAL_SERVER_ERROR,
        "internal_error",
        "Unable to process voice briefing request.",
    )


class _NoStoreVoiceRoute(APIRoute):
    """
    Route class enforcing:
    - Bounded request body size (`<= MAX_VOICE_REQUEST_BYTES`) before JSON parsing.
    - Sanitized 422 responses for `RequestValidationError` (never echoes invalid inputs).
    - `Cache-Control: no-store` on every response, including 401/423/413/422 errors.
    """

    def get_route_handler(self) -> Callable:
        original_route_handler = super().get_route_handler()

        async def _guarded_handler(request: Request) -> Response:
            content_length = request.headers.get("content-length")
            if (
                content_length is not None
                and content_length.strip().isdigit()
                and int(content_length.strip()) > MAX_VOICE_REQUEST_BYTES
            ):
                return JSONResponse(
                    status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                    content={
                        "error": {
                            "code": "request_too_large",
                            "message": "Voice briefing request exceeds maximum allowed size.",
                        }
                    },
                    headers=_NO_STORE_HEADERS,
                )

            raw_body = await request.body()
            if len(raw_body) > MAX_VOICE_REQUEST_BYTES:
                return JSONResponse(
                    status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                    content={
                        "error": {
                            "code": "request_too_large",
                            "message": "Voice briefing request exceeds maximum allowed size.",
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
                            "message": "Voice briefing request failed validation.",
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


# ---------------------------------------------------------------------------
# Router Factory
# ---------------------------------------------------------------------------


def create_voice_router(
    voice_service: VoiceBriefingService,
    require_storage: Callable,
) -> APIRouter:
    """Create the isolated M07A Voice Briefings router with injected auth/storage security."""
    router = APIRouter(
        prefix="/api/v1",
        tags=["voice-briefings"],
        dependencies=[Depends(require_storage)],
        route_class=_NoStoreVoiceRoute,
    )

    @router.post(
        "/profiles/{profile_id}/matches/{job_id}/voice-briefing",
        response_model=PreparedVoiceBriefing,
        summary="Generate local deterministic match voice briefing",
        description=(
            "Build a strictly local, read-only, deterministic, evidence-backed voice "
            "briefing transcript for an authoritative M04 match in EN, ES, or ZH. "
            "Performs zero external network calls."
        ),
    )
    def generate_match_voice_briefing(
        profile_id: Annotated[str, Path(min_length=1, max_length=128)],
        job_id: Annotated[str, Path(min_length=1, max_length=128)],
        response: Response,
        request: Annotated[
            MatchVoiceBriefingRequest,
            Body(default_factory=MatchVoiceBriefingRequest),
        ],
    ) -> PreparedVoiceBriefing:
        response.headers["Cache-Control"] = "no-store"
        try:
            return voice_service.generate_match_briefing(
                profile_id,
                job_id,
                language=request.language,
            )
        except (
            HTTPException,
            StorageLockedError,
            VoiceBriefingServiceError,
            ValueError,
            RuntimeError,
        ) as exc:
            raise _map_voice_exception(exc) from None

    @router.post(
        "/profiles/{profile_id}/applications/{application_id}/voice-briefing",
        response_model=PreparedVoiceBriefing,
        summary="Generate local deterministic application voice briefing",
        description=(
            "Build a strictly local, read-only, deterministic, evidence-backed voice "
            "briefing transcript for an authoritative M06 application packet in EN, ES, "
            "or ZH without reading raw sensitive answers or mutating application state. "
            "Performs zero external network calls."
        ),
    )
    def generate_application_voice_briefing(
        profile_id: Annotated[str, Path(min_length=1, max_length=128)],
        application_id: Annotated[str, Path(min_length=1, max_length=128)],
        response: Response,
        request: Annotated[
            ApplicationVoiceBriefingRequest,
            Body(default_factory=ApplicationVoiceBriefingRequest),
        ],
    ) -> PreparedVoiceBriefing:
        response.headers["Cache-Control"] = "no-store"
        try:
            return voice_service.generate_application_briefing(
                profile_id,
                application_id,
                language=request.language,
            )
        except (
            HTTPException,
            StorageLockedError,
            VoiceBriefingServiceError,
            ValueError,
            RuntimeError,
        ) as exc:
            raise _map_voice_exception(exc) from None

    @router.post(
        "/profiles/{profile_id}/voice-briefings/synthesize",
        response_model=VoiceBriefingSynthesisResult,
        summary="Explicitly synthesize external audio for a reviewed briefing",
        description=(
            "Re-resolves authoritative evidence, rebuilds the deterministic briefing, "
            "verifies that `reviewed_transcript_digest` still matches, enforces explicit "
            "user authorization, and optionally calls ElevenLabs to synthesize in-memory "
            "MP3 audio with graceful transcript fallback on provider unavailability."
        ),
    )
    async def synthesize_voice_briefing(
        profile_id: Annotated[str, Path(min_length=1, max_length=128)],
        request: SynthesizeVoiceBriefingRequest,
        response: Response,
    ) -> VoiceBriefingSynthesisResult:
        response.headers["Cache-Control"] = "no-store"
        try:
            return await voice_service.synthesize_reviewed_briefing(
                kind=request.kind,
                profile_id=profile_id,
                job_id=request.job_id,
                application_id=request.application_id,
                language=request.language,
                reviewed_transcript_digest=request.reviewed_transcript_digest,
                explicit_user_authorization=request.explicit_user_authorization,
            )
        except (
            HTTPException,
            StorageLockedError,
            VoiceBriefingServiceError,
            ValueError,
            RuntimeError,
        ) as exc:
            raise _map_voice_exception(exc) from None

    return router
