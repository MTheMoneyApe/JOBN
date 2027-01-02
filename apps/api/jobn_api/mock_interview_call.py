"""Optional, consent-gated phone call that reads one mock interview question.

The destination number lives only in memory for the duration of the request.
"""

from __future__ import annotations

import time
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .communications_models import CommsProvider
from .communications_repository import CommunicationsRepository
from .mock_interview_service import MockInterviewService
from .mock_interview_tts import MockInterviewTtsError
from .repository import NotFoundError
from .voice_briefing import _sanitize_field
from .voice_delivery import VoiceDeliveryValidationError, validate_e164_phone_number
from .vonage_client import (
    MAX_INTERVIEW_CALL_CHARS,
    VonageClientError,
    VonageConfigurationError,
    VonageVoiceClient,
)

MAX_CALL_REQUEST_BYTES = 4096
CALL_COOLDOWN_SECONDS = 20.0

# Process-local guards against duplicate paid calls. Keys hold IDs only.
_IN_FLIGHT: set[str] = set()
_LAST_CALL: dict[str, float] = {}


class MockCallStatus(BaseModel):
    configured: bool
    provider: Literal["vonage"] = "vonage"


class MockCallResult(BaseModel):
    status: Literal["initiated"] = "initiated"
    provider: Literal["vonage"] = "vonage"
    call_uuid: str


class MockCallRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    to_phone_e164: Any = Field(default=None, repr=False)
    consent_external_call: Any = False
    profile_id: str | None = Field(default=None, min_length=1, max_length=128)


def parse_call_request(body: bytes) -> MockCallRequest:
    if len(body) > MAX_CALL_REQUEST_BYTES:
        raise MockInterviewTtsError(413, "request_too_large", "Call request is too large.")
    if not body.strip():
        return MockCallRequest()
    try:
        return MockCallRequest.model_validate_json(body)
    except ValidationError:
        raise MockInterviewTtsError(400, "invalid_request", "Invalid call request.") from None


class MockInterviewCallService:
    def __init__(
        self,
        interviews: MockInterviewService,
        *,
        fallback_client: VonageVoiceClient | None = None,
    ):
        self.interviews = interviews
        self.comms = CommunicationsRepository(interviews.storage)
        self.fallback_client = fallback_client

    def _client(self, profile_id: str | None) -> VonageVoiceClient | None:
        with self.interviews.storage.transaction():
            row = None
            if profile_id is not None:
                self.comms.require_profile(profile_id)
                row = self.comms.get_provider_row(profile_id, CommsProvider.vonage)
        if row is not None and row["private_key_secret"]:
            try:
                client = VonageVoiceClient(
                    application_id=row["application_id"],
                    private_key=row["private_key_secret"],
                    virtual_number=row["virtual_number"],
                )
            except VonageConfigurationError:
                client = None
            if client is not None and client.is_configured:
                return client
        if self.fallback_client is not None and self.fallback_client.is_configured:
            return self.fallback_client
        return None

    def status(self, profile_id: str | None = None) -> MockCallStatus:
        return MockCallStatus(configured=self._client(profile_id) is not None)

    async def call(
        self,
        session_id: str,
        turn_index: int,
        request: MockCallRequest,
        profile_id: str | None = None,
    ) -> MockCallResult:
        if profile_id and request.profile_id and profile_id != request.profile_id:
            raise NotFoundError("Mock interview not found")
        session = self.interviews.get(session_id, profile_id or request.profile_id)
        turn = next((t for t in session.turns if t.turn_index == turn_index), None)
        if turn is None:
            raise NotFoundError("Mock interview turn not found")
        if request.consent_external_call is not True:
            raise MockInterviewTtsError(
                400, "consent_required", "Explicit consent is required for an external call."
            )
        try:
            phone = validate_e164_phone_number(request.to_phone_e164)
        except VoiceDeliveryValidationError as exc:
            raise MockInterviewTtsError(400, exc.code, str(exc)) from None
        if session.current_turn is None or session.current_turn.id != turn.id:
            raise MockInterviewTtsError(
                409, "turn_not_current", "Only the current turn can be read by phone."
            )
        client = self._client(session.profile_id)
        if client is None:
            raise MockInterviewTtsError(
                503, "call_not_configured", "Vonage calls are not configured."
            )
        now = time.monotonic()
        for key in [k for k, at in _LAST_CALL.items() if now - at >= CALL_COOLDOWN_SECONDS]:
            del _LAST_CALL[key]
        if session.profile_id in _IN_FLIGHT or turn.id in _LAST_CALL:
            raise MockInterviewTtsError(
                409, "call_in_progress", "A call was just requested. Wait before trying again."
            )
        name = self.interviews.repository.get_profile(session.profile_id).name
        text = _sanitize_field(
            turn.question_text, max_chars=MAX_INTERVIEW_CALL_CHARS, excluded_terms=(name,)
        )[0]
        _IN_FLIGHT.add(session.profile_id)
        try:
            call_uuid = await client.place_interview_question_call(
                text, language=session.locale, to_number=phone, explicit_user_authorization=True
            )
        except VonageClientError as exc:
            if exc.code == "provider_timeout":
                # The call may have been created even though no confirmation arrived.
                _LAST_CALL[turn.id] = time.monotonic()
            raise MockInterviewTtsError(
                502, "call_provider_error", "Vonage could not confirm the call."
            ) from None
        finally:
            _IN_FLIGHT.discard(session.profile_id)
        _LAST_CALL[turn.id] = time.monotonic()
        return MockCallResult(call_uuid=call_uuid)
