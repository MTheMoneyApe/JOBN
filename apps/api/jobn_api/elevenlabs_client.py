"""
Optional asynchronous ElevenLabs Text-to-Speech (TTS) client for MISSION-07A (Checkpoint B).

Core privacy, security, and local-first guarantees:
- Strictly optional: basic JOBN usage never requires ElevenLabs credentials or network access.
- Zero network calls on import or client instantiation; explicit constructor injection only.
- Explicit user authorization gate (`explicit_user_authorization=True`) required before any
  outbound synthesis request.
- Accepts ONLY validated, privacy-minimized `VoiceBriefing` objects from `voice_briefing.py`
  (`<= 2000` chars, non-empty, `contains_sensitive_data=False`, defense-in-depth PII sweep)
  and, through `synthesize_interview_question`, one bounded mock interview question.
- Trusted HTTPS destination ONLY (`https://api.elevenlabs.io`); blocks HTTP, arbitrary hosts,
  embedded credentials, path/query injection, redirects (`follow_redirects=False`), and
  automatic retries (single attempt only).
- Explicit connect/read/write/pool timeouts, validated `audio/mpeg` Content-Type, strict
  streaming audio byte cap (in-memory only, zero temporary audio files on disk).
- Typed sanitized exceptions that never expose API keys, briefing transcripts, or raw
  upstream provider error bodies.
"""

import math
import re
from urllib.parse import urlsplit

import httpx
from pydantic import BaseModel, ConfigDict, Field

from .voice_briefing import (
    _CONTROL_CHAR_RE,
    MAX_TRANSCRIPT_CHARS,
    BriefingKind,
    BriefingLanguage,
    VoiceBriefing,
    VoiceBriefingMetadata,
    _strip_pii_patterns,
)

MAX_INTERVIEW_QUESTION_CHARS = 600

DEFAULT_ELEVENLABS_BASE_URL = "https://api.elevenlabs.io"
TRUSTED_ELEVENLABS_HOSTS = frozenset({"api.elevenlabs.io"})

DEFAULT_ELEVENLABS_MODEL_ID = "eleven_multilingual_v2"
ALLOWED_MULTILINGUAL_MODELS = frozenset(
    {
        "eleven_multilingual_v2",
        "eleven_flash_v2_5",
        "eleven_turbo_v2_5",
        "eleven_v3",
        "eleven_v4",
        "eleven_v4_turbo",
    }
)
# Per official ElevenLabs POST /v1/text-to-speech/:voice_id docs, `language_code` is NOT
# supported for `eleven_multilingual_v2` (which auto-detects EN/ES/ZH cleanly), while
# newer multilingual models accept ISO 639-1 `language_code`.
LANGUAGE_CODE_SUPPORTED_MODELS = frozenset(
    {
        "eleven_flash_v2_5",
        "eleven_turbo_v2_5",
        "eleven_v3",
        "eleven_v4",
        "eleven_v4_turbo",
    }
)

DEFAULT_OUTPUT_FORMAT = "mp3_44100_128"
ALLOWED_OUTPUT_FORMATS = frozenset(
    {
        "mp3_44100_128",
        "mp3_44100_64",
        "mp3_22050_32",
    }
)
ALLOWED_AUDIO_CONTENT_TYPES = frozenset({"audio/mpeg", "audio/mp3"})

DEFAULT_CONNECT_TIMEOUT_SECONDS = 5.0
DEFAULT_READ_TIMEOUT_SECONDS = 25.0
DEFAULT_WRITE_TIMEOUT_SECONDS = 10.0
DEFAULT_POOL_TIMEOUT_SECONDS = 5.0
MAX_TIMEOUT_SECONDS = 120.0

DEFAULT_MAX_AUDIO_BYTES = 5 * 1024 * 1024  # 5 MiB cap for <= 2000-char MP3 briefing
HARD_MAX_AUDIO_BYTES = 10 * 1024 * 1024

_VOICE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{8,64}$")
_SAFE_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9._-]{1,128}$")
_API_KEY_DISALLOWED_RE = re.compile(r"[\s\x00-\x1f\x7f-\x9f]")


class ElevenLabsClientError(RuntimeError):
    """Base sanitized exception for ElevenLabs client failures (never exposes secrets/transcript)."""

    def __init__(
        self,
        message: str,
        *,
        code: str,
        status_code: int | None = None,
        retryable: bool = False,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.status_code = status_code
        self.retryable = retryable

    def __repr__(self) -> str:
        return (
            f"{self.__class__.__name__}("
            f"code={self.code!r}, status_code={self.status_code!r}, retryable={self.retryable!r})"
        )


class ElevenLabsConfigurationError(ElevenLabsClientError):
    """Raised when ElevenLabs credentials, destination, voice ID, model, or limits are invalid."""


class ElevenLabsAuthorizationError(ElevenLabsClientError):
    """Raised when synthesis is attempted without explicit user authorization."""


class ElevenLabsValidationError(ElevenLabsClientError):
    """Raised when a VoiceBriefing fails privacy, structure, or length validation."""


class ElevenLabsAuthError(ElevenLabsClientError):
    """Raised on HTTP 401 or 403 from ElevenLabs."""


class ElevenLabsNotFoundError(ElevenLabsClientError):
    """Raised on HTTP 404 from ElevenLabs (e.g., unknown voice ID)."""


class ElevenLabsRequestRejectedError(ElevenLabsClientError):
    """Raised on HTTP 400 or 422 from ElevenLabs."""


class ElevenLabsRateLimitError(ElevenLabsClientError):
    """Raised on HTTP 429 from ElevenLabs."""


class ElevenLabsUpstreamError(ElevenLabsClientError):
    """Raised on HTTP 3xx (blocked redirect), 5xx, or unexpected non-200 status."""


class ElevenLabsNetworkError(ElevenLabsClientError):
    """Raised on network connection errors or request timeouts."""


class ElevenLabsResponseError(ElevenLabsClientError):
    """Raised on invalid audio Content-Type, empty response body, or oversized audio stream."""


class ElevenLabsAudioResult(BaseModel):
    """In-memory synthesized audio result with safe metadata (never persisted to disk)."""

    model_config = ConfigDict(extra="forbid")

    audio_bytes: bytes = Field(repr=False)
    content_type: str
    byte_length: int = Field(gt=0)
    model_id: str
    output_format: str
    language: BriefingLanguage
    kind: BriefingKind
    character_count: int = Field(gt=0, le=MAX_TRANSCRIPT_CHARS)
    request_id: str | None = None


def validate_elevenlabs_base_url(base_url: str) -> str:
    """
    Strictly validate the ElevenLabs API base URL.
    Allows HTTPS to trusted ElevenLabs hosts ONLY (`https://api.elevenlabs.io`);
    rejects HTTP, arbitrary domains, IP addresses, embedded credentials, custom ports,
    paths, query strings, fragments, and control/whitespace characters.
    """
    if not isinstance(base_url, str) or not base_url:
        raise ElevenLabsConfigurationError(
            "ElevenLabs base URL must be a non-empty HTTPS URL.",
            code="unsafe_destination",
        )
    if any(ch.isspace() for ch in base_url) or _CONTROL_CHAR_RE.search(base_url):
        raise ElevenLabsConfigurationError(
            "ElevenLabs base URL contains disallowed whitespace or control characters.",
            code="unsafe_destination",
        )
    parsed = urlsplit(base_url)
    if parsed.scheme.lower() != "https":
        raise ElevenLabsConfigurationError(
            "ElevenLabs base URL must use HTTPS.",
            code="unsafe_destination",
        )
    if parsed.username is not None or parsed.password is not None or "@" in parsed.netloc:
        raise ElevenLabsConfigurationError(
            "ElevenLabs base URL must not contain embedded credentials.",
            code="unsafe_destination",
        )
    hostname = (parsed.hostname or "").lower()
    if hostname not in TRUSTED_ELEVENLABS_HOSTS:
        raise ElevenLabsConfigurationError(
            "ElevenLabs base URL host is not in the trusted allowlist.",
            code="unsafe_destination",
        )
    try:
        port = parsed.port
    except ValueError:
        raise ElevenLabsConfigurationError(
            "ElevenLabs base URL port is invalid.",
            code="unsafe_destination",
        ) from None
    if port not in (None, 443):
        raise ElevenLabsConfigurationError(
            "ElevenLabs base URL must use the default HTTPS port.",
            code="unsafe_destination",
        )
    if parsed.path not in ("", "/") or parsed.query or parsed.fragment:
        raise ElevenLabsConfigurationError(
            "ElevenLabs base URL must not contain a custom path, query, or fragment.",
            code="unsafe_destination",
        )
    return f"https://{hostname}"


def validate_voice_id(voice_id: str) -> str:
    """Validate an ElevenLabs voice ID against a strict safe identifier regex."""
    if not isinstance(voice_id, str) or not _VOICE_ID_RE.fullmatch(voice_id):
        raise ElevenLabsConfigurationError(
            "ElevenLabs voice ID has an invalid format.",
            code="invalid_voice_id",
        )
    return voice_id


def _normalize_optional_api_key(api_key: str | None) -> str | None:
    if api_key is None:
        return None
    if not isinstance(api_key, str):
        raise ElevenLabsConfigurationError(
            "ElevenLabs API key must be a string.",
            code="invalid_api_key",
        )
    stripped = api_key.strip()
    if not stripped:
        return None
    if _API_KEY_DISALLOWED_RE.search(stripped) or not stripped.isascii():
        raise ElevenLabsConfigurationError(
            "ElevenLabs API key contains disallowed characters.",
            code="invalid_api_key",
        )
    return stripped


def _normalize_optional_voice_id(voice_id: str | None) -> str | None:
    if voice_id is None:
        return None
    if not isinstance(voice_id, str):
        raise ElevenLabsConfigurationError(
            "ElevenLabs voice ID must be a string.",
            code="invalid_voice_id",
        )
    stripped = voice_id.strip()
    if not stripped:
        return None
    return validate_voice_id(stripped)


def _validate_timeout(value: float, label: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ElevenLabsConfigurationError(
            f"ElevenLabs {label} timeout must be a positive number.",
            code="invalid_configuration",
        )
    numeric = float(value)
    if not math.isfinite(numeric) or numeric <= 0.0 or numeric > MAX_TIMEOUT_SECONDS:
        raise ElevenLabsConfigurationError(
            f"ElevenLabs {label} timeout is out of allowed bounds.",
            code="invalid_configuration",
        )
    return numeric


def validate_voice_briefing_for_tts(briefing: VoiceBriefing) -> VoiceBriefing:
    """
    Validate that a `VoiceBriefing` is strictly minimized, bounded, non-empty, and free
    of sensitive flags or obvious PII patterns before any outbound TTS request.
    """
    if not isinstance(briefing, VoiceBriefing):
        raise ElevenLabsValidationError(
            "Input must be a validated VoiceBriefing instance.",
            code="invalid_briefing",
        )
    if briefing.kind not in ("match", "application"):
        raise ElevenLabsValidationError(
            "Unsupported voice briefing kind.",
            code="invalid_briefing",
        )
    if briefing.language not in ("en", "es", "zh"):
        raise ElevenLabsValidationError(
            "Unsupported voice briefing language.",
            code="invalid_briefing",
        )
    if not isinstance(briefing.metadata, VoiceBriefingMetadata):
        raise ElevenLabsValidationError(
            "Voice briefing metadata is missing or invalid.",
            code="invalid_briefing",
        )
    if briefing.contains_sensitive_data or briefing.metadata.sensitive_content_included:
        raise ElevenLabsValidationError(
            "Briefing flagged as containing sensitive data cannot be sent to ElevenLabs.",
            code="sensitive_data_blocked",
        )
    transcript = briefing.transcript
    if not isinstance(transcript, str) or not transcript.strip():
        raise ElevenLabsValidationError(
            "Voice briefing transcript must not be empty.",
            code="empty_transcript",
        )
    if len(transcript) > MAX_TRANSCRIPT_CHARS:
        raise ElevenLabsValidationError(
            "Voice briefing transcript exceeds the maximum allowed length.",
            code="transcript_too_long",
        )
    if briefing.character_count != len(transcript):
        raise ElevenLabsValidationError(
            "Voice briefing character count does not match transcript length.",
            code="invalid_briefing",
        )
    if _CONTROL_CHAR_RE.search(transcript):
        raise ElevenLabsValidationError(
            "Voice briefing transcript contains disallowed control characters.",
            code="invalid_transcript",
        )
    _, pii_detected = _strip_pii_patterns(transcript)
    if pii_detected:
        raise ElevenLabsValidationError(
            "Voice briefing transcript failed defense-in-depth privacy validation.",
            code="sensitive_data_blocked",
        )
    return briefing


def build_tts_payload(briefing: VoiceBriefing, *, model_id: str) -> dict[str, str]:
    """Build the minimal ElevenLabs POST /v1/text-to-speech/:voice_id JSON payload."""
    payload: dict[str, str] = {
        "text": briefing.transcript,
        "model_id": model_id,
    }
    if model_id in LANGUAGE_CODE_SUPPORTED_MODELS:
        payload["language_code"] = briefing.language
    return payload


def _extract_safe_request_id(headers: httpx.Headers) -> str | None:
    raw = headers.get("request-id") or headers.get("x-request-id")
    if raw and _SAFE_REQUEST_ID_RE.fullmatch(raw.strip()):
        return raw.strip()
    return None


def _raise_for_provider_status(status_code: int) -> None:
    if 300 <= status_code < 400:
        raise ElevenLabsUpstreamError(
            "ElevenLabs redirect responses are blocked.",
            code="redirect_blocked",
            status_code=status_code,
        )
    if status_code == 401:
        raise ElevenLabsAuthError(
            "ElevenLabs authentication failed.",
            code="provider_auth_failed",
            status_code=401,
        )
    if status_code == 403:
        raise ElevenLabsAuthError(
            "ElevenLabs access was denied.",
            code="provider_forbidden",
            status_code=403,
        )
    if status_code == 404:
        raise ElevenLabsNotFoundError(
            "Configured ElevenLabs voice or endpoint was not found.",
            code="voice_or_resource_not_found",
            status_code=404,
        )
    if status_code in (400, 422):
        raise ElevenLabsRequestRejectedError(
            "ElevenLabs rejected the synthesis request.",
            code="provider_validation_error",
            status_code=status_code,
        )
    if status_code == 429:
        raise ElevenLabsRateLimitError(
            "ElevenLabs rate limit or quota was exceeded.",
            code="provider_rate_limited",
            status_code=429,
            retryable=True,
        )
    if 500 <= status_code < 600:
        raise ElevenLabsUpstreamError(
            "ElevenLabs service is temporarily unavailable.",
            code="provider_unavailable",
            status_code=status_code,
            retryable=True,
        )
    raise ElevenLabsUpstreamError(
        "ElevenLabs returned an unexpected error status.",
        code="provider_unexpected_status",
        status_code=status_code,
    )


class ElevenLabsClient:
    """
    Optional, privacy-minimized asynchronous ElevenLabs Text-to-Speech client.

    Instantiation never performs network I/O and safely allows unconfigured operation
    (`api_key=None` / `voice_id=None`, `is_configured == False`) so basic JOBN workflows
    continue without any external credentials.
    """

    def __init__(
        self,
        *,
        api_key: str | None = None,
        voice_id: str | None = None,
        model_id: str = DEFAULT_ELEVENLABS_MODEL_ID,
        base_url: str = DEFAULT_ELEVENLABS_BASE_URL,
        output_format: str = DEFAULT_OUTPUT_FORMAT,
        connect_timeout: float = DEFAULT_CONNECT_TIMEOUT_SECONDS,
        read_timeout: float = DEFAULT_READ_TIMEOUT_SECONDS,
        write_timeout: float = DEFAULT_WRITE_TIMEOUT_SECONDS,
        pool_timeout: float = DEFAULT_POOL_TIMEOUT_SECONDS,
        max_audio_bytes: int = DEFAULT_MAX_AUDIO_BYTES,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._base_url = validate_elevenlabs_base_url(base_url)
        self._api_key = _normalize_optional_api_key(api_key)
        self._voice_id = _normalize_optional_voice_id(voice_id)

        if not isinstance(model_id, str) or model_id not in ALLOWED_MULTILINGUAL_MODELS:
            raise ElevenLabsConfigurationError(
                "Configured ElevenLabs model is not in the supported multilingual allowlist.",
                code="invalid_model_id",
            )
        self._model_id = model_id

        if not isinstance(output_format, str) or output_format not in ALLOWED_OUTPUT_FORMATS:
            raise ElevenLabsConfigurationError(
                "Configured ElevenLabs output format is not supported.",
                code="invalid_output_format",
            )
        self._output_format = output_format

        self._connect_timeout = _validate_timeout(connect_timeout, "connect")
        self._read_timeout = _validate_timeout(read_timeout, "read")
        self._write_timeout = _validate_timeout(write_timeout, "write")
        self._pool_timeout = _validate_timeout(pool_timeout, "pool")

        if (
            isinstance(max_audio_bytes, bool)
            or not isinstance(max_audio_bytes, int)
            or max_audio_bytes < 1
            or max_audio_bytes > HARD_MAX_AUDIO_BYTES
        ):
            raise ElevenLabsConfigurationError(
                "ElevenLabs maximum audio size limit is out of allowed bounds.",
                code="invalid_configuration",
            )
        self._max_audio_bytes = max_audio_bytes
        self._transport = transport

    @property
    def base_url(self) -> str:
        return self._base_url

    @property
    def model_id(self) -> str:
        return self._model_id

    @property
    def output_format(self) -> str:
        return self._output_format

    @property
    def max_audio_bytes(self) -> int:
        return self._max_audio_bytes

    @property
    def is_configured(self) -> bool:
        """Return True iff API key and default voice ID are configured (zero network calls)."""
        return self._api_key is not None and self._voice_id is not None

    def __repr__(self) -> str:
        return (
            "ElevenLabsClient("
            f"base_url={self._base_url!r}, "
            f"model_id={self._model_id!r}, "
            f"output_format={self._output_format!r}, "
            f"configured={self.is_configured!r})"
        )

    async def synthesize_briefing(
        self,
        briefing: VoiceBriefing,
        *,
        explicit_user_authorization: bool = False,
        voice_id: str | None = None,
    ) -> ElevenLabsAudioResult:
        """
        Synthesize a validated, privacy-minimized `VoiceBriefing` into in-memory MP3 audio.

        Requires `explicit_user_authorization=True`. Performs at most one HTTP POST request
        to `https://api.elevenlabs.io/v1/text-to-speech/{voice_id}` with zero automatic
        retries, redirects disabled, and a strict maximum response size bound.
        """
        if explicit_user_authorization is not True:
            raise ElevenLabsAuthorizationError(
                "Explicit user authorization is required before calling ElevenLabs.",
                code="explicit_authorization_required",
            )

        validated_briefing = validate_voice_briefing_for_tts(briefing)

        if self._api_key is None:
            raise ElevenLabsConfigurationError(
                "ElevenLabs API credentials are not configured.",
                code="missing_credentials",
            )

        if voice_id is not None:
            candidate_voice_id = voice_id.strip() if isinstance(voice_id, str) else ""
            resolved_voice_id = validate_voice_id(candidate_voice_id)
        elif self._voice_id is not None:
            resolved_voice_id = self._voice_id
        else:
            raise ElevenLabsConfigurationError(
                "ElevenLabs voice ID is not configured.",
                code="missing_credentials",
            )

        audio_bytes, media_type, request_id = await self._request_audio(
            resolved_voice_id, build_tts_payload(validated_briefing, model_id=self._model_id)
        )
        return ElevenLabsAudioResult(
            audio_bytes=audio_bytes,
            content_type=media_type,
            byte_length=len(audio_bytes),
            model_id=self._model_id,
            output_format=self._output_format,
            language=validated_briefing.language,
            kind=validated_briefing.kind,
            character_count=validated_briefing.character_count,
            request_id=request_id,
        )

    async def synthesize_interview_question(
        self,
        question: str,
        *,
        language: str,
        explicit_user_authorization: bool = False,
    ) -> bytes:
        """Synthesize one sanitized mock interview question into in-memory MP3 bytes."""
        if explicit_user_authorization is not True:
            raise ElevenLabsAuthorizationError(
                "Explicit user authorization is required before calling ElevenLabs.",
                code="explicit_authorization_required",
            )
        if (
            not isinstance(question, str)
            or not question.strip()
            or len(question) > MAX_INTERVIEW_QUESTION_CHARS
            or language not in ("en", "es")
            or _CONTROL_CHAR_RE.search(question)
        ):
            raise ElevenLabsValidationError(
                "Interview question is not valid for speech synthesis.",
                code="invalid_transcript",
            )
        if _strip_pii_patterns(question)[1]:
            raise ElevenLabsValidationError(
                "Interview question failed defense-in-depth privacy validation.",
                code="sensitive_data_blocked",
            )
        if self._api_key is None or self._voice_id is None:
            raise ElevenLabsConfigurationError(
                "ElevenLabs API credentials are not configured.",
                code="missing_credentials",
            )
        payload = {"text": question, "model_id": self._model_id}
        if self._model_id in LANGUAGE_CODE_SUPPORTED_MODELS:
            payload["language_code"] = language
        audio_bytes, _, _ = await self._request_audio(self._voice_id, payload)
        return audio_bytes

    async def _request_audio(
        self, resolved_voice_id: str, payload: dict[str, str]
    ) -> tuple[bytes, str, str | None]:
        # Defense-in-depth re-check of trusted HTTPS destination
        safe_base_url = validate_elevenlabs_base_url(self._base_url)
        url = f"{safe_base_url}/v1/text-to-speech/{resolved_voice_id}"
        headers = {
            "xi-api-key": self._api_key,
            "Content-Type": "application/json",
            "Accept": "audio/mpeg",
        }
        params = {"output_format": self._output_format}
        timeout = httpx.Timeout(
            connect=self._connect_timeout,
            read=self._read_timeout,
            write=self._write_timeout,
            pool=self._pool_timeout,
        )
        effective_transport = (
            self._transport
            if self._transport is not None
            else httpx.AsyncHTTPTransport(retries=0)
        )

        try:
            async with (
                httpx.AsyncClient(
                    timeout=timeout,
                    follow_redirects=False,
                    transport=effective_transport,
                    trust_env=False,
                ) as http_client,
                http_client.stream(
                    "POST",
                    url,
                    params=params,
                    headers=headers,
                    json=payload,
                ) as response,
            ):
                if response.status_code != 200:
                    _raise_for_provider_status(response.status_code)

                raw_content_type = response.headers.get("content-type", "")
                media_type = raw_content_type.split(";", 1)[0].strip().lower()
                if media_type not in ALLOWED_AUDIO_CONTENT_TYPES:
                    raise ElevenLabsResponseError(
                        "ElevenLabs returned an unexpected audio content type.",
                        code="invalid_content_type",
                        status_code=response.status_code,
                    )

                declared_length_raw = response.headers.get("content-length")
                if declared_length_raw is not None:
                    stripped_len = declared_length_raw.strip()
                    if stripped_len.isdigit() and int(stripped_len) > self._max_audio_bytes:
                        raise ElevenLabsResponseError(
                            "ElevenLabs audio response exceeded the maximum allowed size.",
                            code="audio_response_too_large",
                            status_code=response.status_code,
                        )

                buffer = bytearray()
                async for chunk in response.aiter_bytes():
                    if not chunk:
                        continue
                    if len(buffer) + len(chunk) > self._max_audio_bytes:
                        raise ElevenLabsResponseError(
                            "ElevenLabs audio response exceeded the maximum allowed size.",
                            code="audio_response_too_large",
                            status_code=response.status_code,
                        )
                    buffer.extend(chunk)

                if not buffer:
                    raise ElevenLabsResponseError(
                        "ElevenLabs returned an empty audio response.",
                        code="empty_audio_response",
                        status_code=response.status_code,
                    )

                request_id = _extract_safe_request_id(response.headers)
        except ElevenLabsClientError:
            raise
        except httpx.TimeoutException:
            raise ElevenLabsNetworkError(
                "ElevenLabs request timed out.",
                code="provider_timeout",
                retryable=True,
            ) from None
        except httpx.HTTPError:
            raise ElevenLabsNetworkError(
                "Could not reach ElevenLabs.",
                code="provider_connection_error",
                retryable=True,
            ) from None

        return bytes(buffer), media_type, request_id
