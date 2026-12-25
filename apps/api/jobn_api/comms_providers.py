"""Optional BYOK ElevenLabs and Vonage adapters with offline fallback for MISSION-18."""

from __future__ import annotations

from typing import Protocol

import httpx

from .communications_models import ProviderStatus
from .communications_sanitize import CommunicationsTransportError, sanitize_voice_transcript

ELEVENLABS_USER_URL = "https://api.elevenlabs.io/v1/user"
ELEVENLABS_TTS_URL = "https://api.elevenlabs.io/v1/text-to-speech/{voice_id}"
VONAGE_BALANCE_URL = "https://rest.nexmo.com/account/get-balance"
TRUSTED_ELEVENLABS_HOST = "api.elevenlabs.io"
TRUSTED_VONAGE_HOST = "rest.nexmo.com"
PROVIDER_TIMEOUT_SECONDS = 10
MAX_AUDIO_BYTES = 2 * 1024 * 1024


class CommsProviderClient(Protocol):
    def check_elevenlabs(self, api_key: str) -> ProviderStatus: ...

    def synthesize_elevenlabs(self, *, api_key: str, voice_id: str, text: str) -> bytes: ...

    def check_vonage(self, api_key: str, api_secret: str) -> ProviderStatus: ...


def build_offline_transcript(*, session_kind: str, prompt_text: str, language: str) -> str:
    prefix = {
        "interview_prep": "Preparación de entrevista (modo texto offline)",
        "tts": "Transcripción local (ElevenLabs no configurado)",
        "voice_alert_prep": "Borrador de alerta de voz (Vonage no configurado; no se realiza ninguna llamada)",
        "sms_alert_prep": "Borrador de alerta SMS (Vonage no configurado; no se envía ningún SMS)",
    }.get(session_kind, "Sesión de comunicaciones en modo texto offline")
    lang = language if language in {"es", "en", "zh"} else "es"
    body = sanitize_voice_transcript(prompt_text)
    return (
        f"{prefix}. Idioma: {lang}. JOBN no realiza llamadas ni envía SMS de forma autónoma.\n\n{body}"
    )


class HttpCommsProviderClient:
    """Live BYOK checks. Instantiation never performs network I/O."""

    def __init__(self, transport: httpx.BaseTransport | None = None) -> None:
        self._transport = transport

    def check_elevenlabs(self, api_key: str) -> ProviderStatus:
        try:
            with httpx.Client(
                transport=self._transport,
                timeout=PROVIDER_TIMEOUT_SECONDS,
                follow_redirects=False,
            ) as client:
                response = client.get(
                    ELEVENLABS_USER_URL,
                    headers={"xi-api-key": api_key, "Accept": "application/json"},
                )
        except httpx.HTTPError:
            return ProviderStatus.error
        if response.status_code == 200:
            return ProviderStatus.configured
        return ProviderStatus.error

    def synthesize_elevenlabs(self, *, api_key: str, voice_id: str, text: str) -> bytes:
        url = ELEVENLABS_TTS_URL.format(voice_id=voice_id)
        try:
            with httpx.Client(
                transport=self._transport,
                timeout=PROVIDER_TIMEOUT_SECONDS,
                follow_redirects=False,
            ) as client:
                response = client.post(
                    url,
                    headers={
                        "xi-api-key": api_key,
                        "Accept": "audio/mpeg",
                        "Content-Type": "application/json",
                    },
                    json={"text": text, "model_id": "eleven_multilingual_v2"},
                )
        except Exception as exc:
            raise CommunicationsTransportError(
                "ElevenLabs synthesis failed.",
                code="elevenlabs_tts_failed",
            ) from exc
        if response.status_code >= 400:
            raise CommunicationsTransportError(
                "ElevenLabs synthesis was rejected.",
                code="elevenlabs_tts_rejected",
            )
        audio = response.content or b""
        if not audio or len(audio) > MAX_AUDIO_BYTES:
            raise CommunicationsTransportError(
                "ElevenLabs audio payload was invalid.",
                code="elevenlabs_tts_invalid",
            )
        return audio

    def check_vonage(self, api_key: str, api_secret: str) -> ProviderStatus:
        try:
            with httpx.Client(
                transport=self._transport,
                timeout=PROVIDER_TIMEOUT_SECONDS,
                follow_redirects=False,
            ) as client:
                response = client.get(
                    VONAGE_BALANCE_URL,
                    params={"api_key": api_key, "api_secret": api_secret},
                )
        except httpx.HTTPError:
            return ProviderStatus.error
        if response.status_code == 200:
            return ProviderStatus.configured
        return ProviderStatus.error
