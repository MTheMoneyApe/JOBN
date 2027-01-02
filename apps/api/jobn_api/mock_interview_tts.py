"""Optional, consent-gated speech for mock interview questions. Audio is never stored."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from .communications_models import CommsProvider
from .communications_repository import CommunicationsRepository
from .elevenlabs_client import (
    ALLOWED_MULTILINGUAL_MODELS,
    DEFAULT_ELEVENLABS_MODEL_ID,
    MAX_INTERVIEW_QUESTION_CHARS,
    ElevenLabsClient,
    ElevenLabsClientError,
    ElevenLabsConfigurationError,
)
from .mock_interview_service import MockInterviewService
from .repository import NotFoundError
from .voice_briefing import _sanitize_field

# One synthesis at a time per session, so double clicks cannot double-spend credits.
_IN_FLIGHT: set[str] = set()


class MockInterviewTtsError(Exception):
    def __init__(self, status_code: int, code: str, message: str):
        super().__init__(message)
        self.status_code = status_code
        self.code = code


class MockTtsStatus(BaseModel):
    configured: bool
    provider: Literal["elevenlabs"] = "elevenlabs"


class MockAudioRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # Kept loose so that any value other than JSON true yields the 400 consent error.
    consent_external_tts: Any = False
    profile_id: str | None = Field(default=None, min_length=1, max_length=128)


class MockInterviewTtsService:
    def __init__(
        self,
        interviews: MockInterviewService,
        *,
        fallback_client: ElevenLabsClient | None = None,
        model_id: str = DEFAULT_ELEVENLABS_MODEL_ID,
    ):
        self.interviews = interviews
        self.comms = CommunicationsRepository(interviews.storage)
        self.fallback_client = fallback_client
        self.model_id = (
            model_id if model_id in ALLOWED_MULTILINGUAL_MODELS else DEFAULT_ELEVENLABS_MODEL_ID
        )

    def _client(self, profile_id: str | None) -> ElevenLabsClient | None:
        with self.interviews.storage.transaction():
            row = None
            if profile_id is not None:
                self.comms.require_profile(profile_id)
                row = self.comms.get_provider_row(profile_id, CommsProvider.elevenlabs)
        if row is not None and row["api_key_secret"]:
            try:
                client = ElevenLabsClient(
                    api_key=row["api_key_secret"], voice_id=row["voice_id"], model_id=self.model_id
                )
            except ElevenLabsConfigurationError:
                client = None
            if client is not None and client.is_configured:
                return client
        if self.fallback_client is not None and self.fallback_client.is_configured:
            return self.fallback_client
        return None

    def status(self, profile_id: str | None = None) -> MockTtsStatus:
        return MockTtsStatus(configured=self._client(profile_id) is not None)

    async def synthesize(
        self,
        session_id: str,
        turn_index: int,
        request: MockAudioRequest,
        profile_id: str | None = None,
    ) -> bytes:
        if profile_id and request.profile_id and profile_id != request.profile_id:
            raise NotFoundError("Mock interview not found")
        session = self.interviews.get(session_id, profile_id or request.profile_id)
        turn = next((t for t in session.turns if t.turn_index == turn_index), None)
        if turn is None:
            raise NotFoundError("Mock interview turn not found")
        if request.consent_external_tts is not True:
            raise MockInterviewTtsError(
                400, "consent_required", "Explicit consent is required for external speech."
            )
        client = self._client(session.profile_id)
        if client is None:
            raise MockInterviewTtsError(
                503, "tts_not_configured", "ElevenLabs speech is not configured."
            )
        if session_id in _IN_FLIGHT:
            raise MockInterviewTtsError(
                409, "tts_in_progress", "Audio for this session is already being generated."
            )
        name = self.interviews.repository.get_profile(session.profile_id).name
        text = _sanitize_field(
            turn.question_text, max_chars=MAX_INTERVIEW_QUESTION_CHARS, excluded_terms=(name,)
        )[0]
        _IN_FLIGHT.add(session_id)
        try:
            return await client.synthesize_interview_question(
                text, language=session.locale, explicit_user_authorization=True
            )
        except ElevenLabsClientError:
            raise MockInterviewTtsError(
                502, "tts_provider_error", "ElevenLabs could not generate the audio."
            ) from None
        finally:
            _IN_FLIGHT.discard(session_id)
