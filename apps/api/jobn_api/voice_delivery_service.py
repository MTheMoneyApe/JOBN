"""
Read-only phone voice delivery orchestration service for MISSION-07B (Checkpoint C).

Core architectural, privacy, consent, and human-control guarantees:
- Strictly read-only against local encrypted SQLCipher storage: reuses M07A's read-only
  `VoiceBriefingService` (`generate_match_briefing` / `generate_application_briefing`),
  ZERO database writes, ZERO application state mutations, ZERO access to raw question
  prompts (`application_questions.prompt`) or raw answer text (`application_answers.answer_text`).
- Never reads `profile.phone`, never stores user-entered phone numbers in SQLCipher,
  responses, logs, or even in-memory duplicate sets (duplicate suppression hashes the
  `(transcript_digest, phone_number)` pair with SHA-256).
- Enforces 2-step explicit consent:
  1. 100% local `preview_phone_delivery` (zero provider calls) returning exact M07A
     transcript, canonical SHA-256 `transcript_digest`, BCP-47 language, 1500-char status,
     provider disclosure, and availability flag.
  2. Explicit `place_phone_delivery_call` requiring `explicit_user_authorization=True`,
     strict E.164 `phone_number`, authoritative re-resolution + constant-time
     `reviewed_transcript_digest` verification (`stale_briefing_digest` on mismatch),
     and `<= 1500` char check (`phone_briefing_too_long` without silent truncation).
- Process-local duplicate suppression (`409 duplicate_call_in_progress`) and bounded
  concurrency (`max_concurrent_calls=2` -> `429 call_concurrency_limit_reached`),
  zero automatic retries, zero polling, graceful sanitized fallback when Vonage is
  unconfigured or fails.
"""

import hashlib
import secrets
from typing import Literal

from pydantic import BaseModel, ConfigDict

from .voice_briefing import BriefingKind, BriefingLanguage, VoiceBriefing
from .voice_briefing_service import (
    PreparedVoiceBriefing,
    VoiceBriefingNotFoundError,
    VoiceBriefingService,
)
from .voice_delivery import (
    MAX_PHONE_BRIEFING_CHARS,
    PHONE_BRIEFING_TOO_LONG_MESSAGE,
    PhoneDeliveryPreview,
    VoiceDeliveryValidationError,
    build_phone_delivery_preview,
    validate_e164_phone_number,
)
from .vonage_client import VonageClientError, VonageVoiceClient

DEFAULT_MAX_CONCURRENT_CALLS = 2
MAX_ALLOWED_CONCURRENT_CALLS = 10


class VoiceDeliveryServiceError(RuntimeError):
    """Base sanitized exception for phone delivery service errors."""

    def __init__(self, message: str, *, code: str) -> None:
        super().__init__(message)
        self.code = code

    def __repr__(self) -> str:
        return f"{self.__class__.__name__}(code={self.code!r})"


class VoiceDeliveryConsentError(VoiceDeliveryServiceError):
    """Raised when phone delivery is requested without explicit user authorization."""


class VoiceDeliveryStaleDigestError(VoiceDeliveryServiceError):
    """Raised when the reviewed transcript digest no longer matches authoritative evidence."""


class VoiceDeliveryDuplicateRequestError(VoiceDeliveryServiceError):
    """Raised when an identical phone delivery call request is already in progress."""


class VoiceDeliveryConcurrencyLimitError(VoiceDeliveryServiceError):
    """Raised when the process-local concurrent phone call limit has been reached."""


class VoiceDeliveryTooLongError(VoiceDeliveryServiceError):
    """Raised when the reviewed transcript exceeds Vonage's 1500-character talk limit."""


class VoiceDeliveryCallResult(BaseModel):
    """
    Truthful Vonage phone delivery outcome.

    `status == "call_accepted"` (`call_accepted == True`) confirms ONLY that Vonage
    accepted/created the call request — never that the call was answered or completed.
    Never contains phone numbers or raw provider response bodies.
    """

    model_config = ConfigDict(extra="forbid")

    status: Literal["call_accepted", "delivery_unavailable", "delivery_failed"]
    call_accepted: bool
    provider: Literal["vonage"] = "vonage"
    call_uuid: str | None = None
    provider_status: str | None = None
    fallback_reason: str | None = None
    fallback_message: str | None = None
    preview: PhoneDeliveryPreview


_FALLBACK_SUFFIX = "In-app transcript and audio in JOBN remain available."

_VONAGE_FALLBACK_MAP: dict[str, tuple[Literal["delivery_unavailable", "delivery_failed"], str, str]] = {
    "missing_credentials": (
        "delivery_unavailable",
        "provider_unconfigured",
        f"Vonage phone delivery is not configured. {_FALLBACK_SUFFIX}",
    ),
    "provider_auth_failed": (
        "delivery_unavailable",
        "provider_auth_failed",
        f"Vonage phone delivery is currently unavailable. {_FALLBACK_SUFFIX}",
    ),
    "provider_forbidden": (
        "delivery_unavailable",
        "provider_forbidden",
        f"Vonage phone delivery is currently unavailable. {_FALLBACK_SUFFIX}",
    ),
    "provider_rate_limited": (
        "delivery_failed",
        "provider_rate_limited",
        f"Vonage temporarily reached its call rate limit. {_FALLBACK_SUFFIX}",
    ),
    "provider_timeout": (
        "delivery_failed",
        "provider_timeout",
        f"Could not confirm whether Vonage created the call before timeout. {_FALLBACK_SUFFIX}",
    ),
    "provider_connection_error": (
        "delivery_failed",
        "provider_connection_error",
        f"Could not connect to Vonage Voice API. {_FALLBACK_SUFFIX}",
    ),
    "provider_unavailable": (
        "delivery_failed",
        "provider_unavailable",
        f"Vonage Voice API is temporarily unavailable. {_FALLBACK_SUFFIX}",
    ),
    "redirect_blocked": (
        "delivery_failed",
        "provider_unavailable",
        f"Vonage returned a blocked redirect. {_FALLBACK_SUFFIX}",
    ),
    "provider_resource_not_found": (
        "delivery_failed",
        "provider_unavailable",
        f"Vonage Voice API endpoint was unavailable. {_FALLBACK_SUFFIX}",
    ),
    "provider_validation_error": (
        "delivery_failed",
        "provider_validation_error",
        f"Vonage rejected the phone call request parameters. {_FALLBACK_SUFFIX}",
    ),
    "provider_unexpected_status": (
        "delivery_failed",
        "provider_unavailable",
        f"Vonage returned an unexpected error status. {_FALLBACK_SUFFIX}",
    ),
    "invalid_provider_response": (
        "delivery_failed",
        "invalid_provider_response",
        f"Could not verify the call response from Vonage. {_FALLBACK_SUFFIX}",
    ),
}


def _map_vonage_fallback(
    exc: VonageClientError,
) -> tuple[Literal["delivery_unavailable", "delivery_failed"], str, str]:
    return _VONAGE_FALLBACK_MAP.get(
        exc.code,
        (
            "delivery_failed",
            "provider_unavailable",
            f"Vonage phone delivery could not be completed. {_FALLBACK_SUFFIX}",
        ),
    )


def _hash_in_flight_key(transcript_digest: str, phone_number: str) -> str:
    """Hash `(digest, phone)` so raw destination phone numbers are never stored in memory sets."""
    return hashlib.sha256(f"{transcript_digest}:{phone_number}".encode()).hexdigest()


def _prepared_to_voice_briefing(prepared: PreparedVoiceBriefing) -> VoiceBriefing:
    return VoiceBriefing(
        kind=prepared.kind,
        language=prepared.language,
        transcript=prepared.transcript,
        character_count=prepared.character_count,
        contains_sensitive_data=False,
        metadata=prepared.metadata,
    )


class VoiceDeliveryService:
    """Read-only phone voice delivery service orchestrating M07A briefings and optional Vonage calls."""

    def __init__(
        self,
        voice_briefing_service: VoiceBriefingService,
        *,
        vonage_client: VonageVoiceClient | None = None,
        max_concurrent_calls: int = DEFAULT_MAX_CONCURRENT_CALLS,
    ) -> None:
        if (
            isinstance(max_concurrent_calls, bool)
            or not isinstance(max_concurrent_calls, int)
            or max_concurrent_calls < 1
            or max_concurrent_calls > MAX_ALLOWED_CONCURRENT_CALLS
        ):
            raise ValueError(
                f"max_concurrent_calls must be between 1 and {MAX_ALLOWED_CONCURRENT_CALLS}."
            )
        self._briefing_service = voice_briefing_service
        self._vonage_client = vonage_client
        self._max_concurrent_calls = max_concurrent_calls
        self._in_flight_call_hashes: set[str] = set()

    @property
    def phone_delivery_available(self) -> bool:
        return self._vonage_client is not None and self._vonage_client.is_configured

    def _resolve_prepared_briefing(
        self,
        *,
        kind: BriefingKind,
        profile_id: str,
        job_id: str | None,
        application_id: str | None,
        language: BriefingLanguage,
    ) -> PreparedVoiceBriefing:
        if kind == "match":
            if not job_id:
                raise VoiceBriefingNotFoundError("Match not found.", code="match_not_found")
            return self._briefing_service.generate_match_briefing(
                profile_id,
                job_id,
                language=language,
            )
        if not application_id:
            raise VoiceBriefingNotFoundError(
                "Application not found.",
                code="application_not_found",
            )
        return self._briefing_service.generate_application_briefing(
            profile_id,
            application_id,
            language=language,
        )

    def _to_preview(self, prepared: PreparedVoiceBriefing) -> PhoneDeliveryPreview:
        return build_phone_delivery_preview(
            kind=prepared.kind,
            profile_id=prepared.profile_id,
            job_id=prepared.job_id,
            application_id=prepared.application_id,
            language=prepared.language,
            transcript=prepared.transcript,
            transcript_digest=prepared.transcript_digest,
            phone_delivery_available=self.phone_delivery_available,
        )

    def preview_phone_delivery(
        self,
        *,
        kind: BriefingKind,
        profile_id: str,
        job_id: str | None = None,
        application_id: str | None = None,
        language: BriefingLanguage = "en",
    ) -> PhoneDeliveryPreview:
        """
        Generate a 100% local deterministic phone delivery preview (zero provider calls,
        zero DB writes, exact M07A transcript and digest preserved without truncation).
        """
        prepared = self._resolve_prepared_briefing(
            kind=kind,
            profile_id=profile_id,
            job_id=job_id,
            application_id=application_id,
            language=language,
        )
        return self._to_preview(prepared)

    async def place_phone_delivery_call(
        self,
        *,
        kind: BriefingKind,
        profile_id: str,
        job_id: str | None = None,
        application_id: str | None = None,
        language: BriefingLanguage = "en",
        phone_number: str,
        reviewed_transcript_digest: str,
        explicit_user_authorization: bool = False,
    ) -> VoiceDeliveryCallResult:
        """
        Place an explicitly authorized outbound Vonage briefing call to the user's phone.

        Enforces:
        1. `explicit_user_authorization is True`
        2. Strict E.164 destination phone validation (never stored or echoed)
        3. Authoritative read-only re-resolution and deterministic M07A rebuild
        4. Constant-time `reviewed_transcript_digest` equality (`stale_briefing_digest`)
        5. Strict `<= 1500` character limit (`phone_briefing_too_long`, zero silent truncation)
        6. Graceful fallback if Vonage is unconfigured or fails
        7. Process-local duplicate suppression and bounded concurrency (zero auto-retries).
        """
        if explicit_user_authorization is not True:
            raise VoiceDeliveryConsentError(
                "Explicit user authorization is required before placing a Vonage phone call.",
                code="explicit_authorization_required",
            )

        validated_phone = validate_e164_phone_number(phone_number)

        prepared = self._resolve_prepared_briefing(
            kind=kind,
            profile_id=profile_id,
            job_id=job_id,
            application_id=application_id,
            language=language,
        )
        preview = self._to_preview(prepared)

        if not secrets.compare_digest(reviewed_transcript_digest, prepared.transcript_digest):
            raise VoiceDeliveryStaleDigestError(
                "Reviewed transcript digest does not match current authoritative evidence. "
                "Prepare and review the phone briefing again before placing a call.",
                code="stale_briefing_digest",
            )

        if len(prepared.transcript) > MAX_PHONE_BRIEFING_CHARS:
            raise VoiceDeliveryTooLongError(
                PHONE_BRIEFING_TOO_LONG_MESSAGE,
                code="phone_briefing_too_long",
            )

        if self._vonage_client is None or not self._vonage_client.is_configured:
            return VoiceDeliveryCallResult(
                status="delivery_unavailable",
                call_accepted=False,
                call_uuid=None,
                provider_status=None,
                fallback_reason="provider_unconfigured",
                fallback_message=(
                    "Vonage phone delivery is not configured. "
                    f"{_FALLBACK_SUFFIX}"
                ),
                preview=preview,
            )

        in_flight_key = _hash_in_flight_key(prepared.transcript_digest, validated_phone)
        if in_flight_key in self._in_flight_call_hashes:
            raise VoiceDeliveryDuplicateRequestError(
                "An identical phone voice delivery call request is already in progress.",
                code="duplicate_call_in_progress",
            )
        if len(self._in_flight_call_hashes) >= self._max_concurrent_calls:
            raise VoiceDeliveryConcurrencyLimitError(
                "Maximum concurrent phone voice delivery calls reached. Please try again shortly.",
                code="call_concurrency_limit_reached",
            )

        briefing = _prepared_to_voice_briefing(prepared)
        self._in_flight_call_hashes.add(in_flight_key)
        try:
            call_result = await self._vonage_client.place_briefing_call(
                briefing,
                to_number=validated_phone,
                explicit_user_authorization=True,
            )
        except VoiceDeliveryValidationError as exc:
            if exc.code == "phone_briefing_too_long":
                raise VoiceDeliveryTooLongError(
                    PHONE_BRIEFING_TOO_LONG_MESSAGE,
                    code="phone_briefing_too_long",
                ) from None
            raise
        except VonageClientError as exc:
            if exc.code == "phone_briefing_too_long":
                raise VoiceDeliveryTooLongError(
                    PHONE_BRIEFING_TOO_LONG_MESSAGE,
                    code="phone_briefing_too_long",
                ) from None
            status_value, reason_code, message = _map_vonage_fallback(exc)
            return VoiceDeliveryCallResult(
                status=status_value,
                call_accepted=False,
                call_uuid=None,
                provider_status=None,
                fallback_reason=reason_code,
                fallback_message=message,
                preview=preview,
            )
        finally:
            self._in_flight_call_hashes.discard(in_flight_key)

        return VoiceDeliveryCallResult(
            status="call_accepted",
            call_accepted=True,
            call_uuid=call_result.call_uuid,
            provider_status=call_result.provider_status,
            fallback_reason=None,
            fallback_message=None,
            preview=preview,
        )
