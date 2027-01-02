"""
Optional asynchronous Vonage Voice API client for MISSION-07B (Checkpoint B).

Core privacy, security, and local-first guarantees:
- Strictly optional and default-disabled: basic JOBN usage never requires Vonage
  credentials or outbound telephony.
- Zero network calls on import or client instantiation; explicit constructor injection only.
- Fixed HTTPS destination ONLY (`https://api.nexmo.com/v1/calls`): no configurable URL
  override, no redirects (`follow_redirects=False`), and zero automatic retries.
- Uses maintained `PyJWT` + `cryptography` RS256 JWT signing with short-lived tokens
  (`application_id`, `iat`, `exp`, `jti`); never implements manual cryptography.
- Explicit user authorization gate (`explicit_user_authorization=True`) required before
  generating a JWT or placing any HTTP request.
- Sends ONLY strict E.164 destination number (digits-only wire format), configured Vonage
  source virtual number, and an inline NCCO containing strictly a single `talk` action
  (`<= 1500` chars, deterministic `en-US`/`es-ES`/`zh-CN` language, zero silent truncation).
- Never uses `record`, `input`, `connect`, `stream`, `conversation`, IVR, STT, SMS, or WhatsApp.
- Typed sanitized exceptions and safe `__repr__` that never expose private keys, JWTs,
  application IDs, phone numbers, transcripts, or raw upstream response bodies.
"""

import json
import math
import re
import time
import uuid
from typing import Literal
from urllib.parse import urlsplit

import httpx
import jwt
from cryptography.exceptions import UnsupportedAlgorithm
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from pydantic import BaseModel, ConfigDict, Field

from .voice_briefing import BriefingKind, BriefingLanguage, VoiceBriefing
from .voice_delivery import (
    MAX_PHONE_BRIEFING_CHARS,
    VoiceDeliveryValidationError,
    VonageTalkAction,
    VonageTalkLanguage,
    build_vonage_talk_ncco,
    e164_to_vonage_wire_number,
    normalize_vonage_virtual_number,
)

MAX_INTERVIEW_CALL_CHARS = 600

VONAGE_VOICE_API_URL = "https://api.nexmo.com/v1/calls"
TRUSTED_VONAGE_HOSTS = frozenset({"api.nexmo.com"})

DEFAULT_CONNECT_TIMEOUT_SECONDS = 5.0
DEFAULT_READ_TIMEOUT_SECONDS = 15.0
DEFAULT_WRITE_TIMEOUT_SECONDS = 10.0
DEFAULT_POOL_TIMEOUT_SECONDS = 5.0
MAX_TIMEOUT_SECONDS = 60.0

DEFAULT_JWT_TTL_SECONDS = 120
MIN_JWT_TTL_SECONDS = 30
MAX_JWT_TTL_SECONDS = 900

MAX_VONAGE_RESPONSE_BYTES = 64 * 1024

_UUID_RE = re.compile(
    r"\A[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\Z",
    re.ASCII,
)
_SAFE_TOKEN_RE = re.compile(r"\A[A-Za-z0-9._:-]{1,128}\Z", re.ASCII)
_SAFE_STATUS_RE = re.compile(r"\A[a-z][a-z0-9_-]{0,31}\Z", re.ASCII)


class VonageClientError(RuntimeError):
    """Base sanitized exception for Vonage client failures (never exposes secrets/PII)."""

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


class VonageConfigurationError(VonageClientError):
    """Raised when Vonage credentials, private key, virtual number, or limits are invalid."""


class VonageAuthorizationError(VonageClientError):
    """Raised when a call is attempted without explicit user authorization."""


class VonageValidationError(VonageClientError):
    """Raised when the briefing transcript, language, or destination phone number is invalid."""


class VonageAuthError(VonageClientError):
    """Raised on HTTP 401 or 403 authentication/authorization failures from Vonage."""


class VonageRateLimitError(VonageClientError):
    """Raised on HTTP 429 rate-limit responses from Vonage."""


class VonageProviderError(VonageClientError):
    """Raised on HTTP 3xx (blocked redirect), 4xx, or 5xx responses from Vonage."""


class VonageNetworkError(VonageClientError):
    """Raised on network connection errors or request timeouts."""


class VonageResponseError(VonageClientError):
    """Raised on invalid, oversized, or incomplete JSON responses from Vonage."""


class VonageCallResult(BaseModel):
    """
    Truthful, privacy-safe Vonage outbound call creation result.

    Confirms ONLY that Vonage accepted/created the outbound call request — never that
    the user answered or the call completed. Never contains phone numbers or transcript text.
    """

    model_config = ConfigDict(extra="forbid")

    call_uuid: str = Field(min_length=8, max_length=128)
    provider_status: str = Field(min_length=1, max_length=32)
    direction: Literal["outbound"] = "outbound"
    conversation_uuid: str | None = Field(default=None, max_length=128)
    kind: BriefingKind
    language: BriefingLanguage
    vonage_language: VonageTalkLanguage
    character_count: int = Field(gt=0, le=MAX_PHONE_BRIEFING_CHARS)


def _validate_timeout(value: float, *, name: str) -> float:
    if (
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or not math.isfinite(value)
        or value <= 0
        or value > MAX_TIMEOUT_SECONDS
    ):
        raise VonageConfigurationError(
            f"Invalid Vonage {name} timeout.",
            code="invalid_timeout",
        )
    return float(value)


def _validate_jwt_ttl(value: int) -> int:
    if (
        isinstance(value, bool)
        or not isinstance(value, int)
        or value < MIN_JWT_TTL_SECONDS
        or value > MAX_JWT_TTL_SECONDS
    ):
        raise VonageConfigurationError(
            "Invalid Vonage JWT TTL configuration.",
            code="invalid_jwt_ttl",
        )
    return value


def _normalize_optional_application_id(application_id: str | None) -> str | None:
    if application_id is None:
        return None
    if not isinstance(application_id, str):
        raise VonageConfigurationError(
            "Vonage application ID must be a string.",
            code="invalid_application_id",
        )
    stripped = application_id.strip()
    if not stripped:
        return None
    if not _UUID_RE.fullmatch(stripped):
        raise VonageConfigurationError(
            "Vonage application ID must be a valid UUID.",
            code="invalid_application_id",
        )
    return stripped


def _normalize_optional_private_key(private_key: str | None) -> rsa.RSAPrivateKey | None:
    if private_key is None:
        return None
    if not isinstance(private_key, str):
        raise VonageConfigurationError(
            "Vonage private key must be a PEM string.",
            code="invalid_private_key",
        )
    stripped = private_key.strip()
    if not stripped:
        return None
    # Support single-line environment variables that encode PEM newlines as literal "\n".
    normalized = stripped.replace("\\n", "\n") if "\\n" in stripped and "\n" not in stripped else stripped
    if "BEGIN" not in normalized or "PRIVATE KEY" not in normalized:
        raise VonageConfigurationError(
            "Vonage private key must be a valid PEM-encoded RSA private key.",
            code="invalid_private_key",
        )
    try:
        loaded = serialization.load_pem_private_key(
            normalized.encode("utf-8"),
            password=None,
        )
    except (ValueError, TypeError, UnsupportedAlgorithm):
        raise VonageConfigurationError(
            "Vonage private key could not be parsed as an unencrypted PEM RSA key.",
            code="invalid_private_key",
        ) from None
    if not isinstance(loaded, rsa.RSAPrivateKey):
        raise VonageConfigurationError(
            "Vonage private key must be an RSA private key for RS256 JWT signing.",
            code="invalid_private_key",
        )
    return loaded


def _normalize_optional_virtual_number(virtual_number: str | None) -> str | None:
    if virtual_number is None:
        return None
    if not isinstance(virtual_number, str):
        raise VonageConfigurationError(
            "Vonage virtual number must be a string.",
            code="invalid_virtual_number",
        )
    stripped = virtual_number.strip()
    if not stripped:
        return None
    try:
        return normalize_vonage_virtual_number(stripped)
    except VoiceDeliveryValidationError as exc:
        raise VonageConfigurationError(str(exc), code=exc.code) from None


def _verify_fixed_vonage_endpoint() -> str:
    parsed = urlsplit(VONAGE_VOICE_API_URL)
    if (
        parsed.scheme != "https"
        or (parsed.hostname or "").lower() not in TRUSTED_VONAGE_HOSTS
        or parsed.path != "/v1/calls"
        or parsed.query
        or parsed.fragment
    ):
        raise VonageConfigurationError(
            "Vonage endpoint failed trusted destination verification.",
            code="unsafe_destination",
        )
    return VONAGE_VOICE_API_URL


class VonageVoiceClient:
    """
    Optional, default-disabled asynchronous client for Vonage Voice API (`POST /v1/calls`).

    Never accepts a configurable URL override, never follows redirects, never retries
    automatically, and signs short-lived RS256 JWTs only when placing an explicitly
    authorized outbound briefing call.
    """

    def __init__(
        self,
        *,
        application_id: str | None = None,
        private_key: str | None = None,
        virtual_number: str | None = None,
        jwt_ttl_seconds: int = DEFAULT_JWT_TTL_SECONDS,
        connect_timeout: float = DEFAULT_CONNECT_TIMEOUT_SECONDS,
        read_timeout: float = DEFAULT_READ_TIMEOUT_SECONDS,
        write_timeout: float = DEFAULT_WRITE_TIMEOUT_SECONDS,
        pool_timeout: float = DEFAULT_POOL_TIMEOUT_SECONDS,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._endpoint_url = _verify_fixed_vonage_endpoint()
        self._application_id = _normalize_optional_application_id(application_id)
        self._private_key_obj = _normalize_optional_private_key(private_key)
        self._virtual_number_wire = _normalize_optional_virtual_number(virtual_number)
        self._jwt_ttl_seconds = _validate_jwt_ttl(jwt_ttl_seconds)
        self._timeout = httpx.Timeout(
            connect=_validate_timeout(connect_timeout, name="connect"),
            read=_validate_timeout(read_timeout, name="read"),
            write=_validate_timeout(write_timeout, name="write"),
            pool=_validate_timeout(pool_timeout, name="pool"),
        )
        self._transport = transport

    @property
    def is_configured(self) -> bool:
        return bool(
            self._application_id
            and self._private_key_obj is not None
            and self._virtual_number_wire
        )

    @property
    def endpoint_url(self) -> str:
        return self._endpoint_url

    def __repr__(self) -> str:
        return (
            f"VonageVoiceClient("
            f"configured={self.is_configured!r}, "
            f"endpoint={self._endpoint_url!r}, "
            f"jwt_ttl_seconds={self._jwt_ttl_seconds!r})"
        )

    def _build_bearer_jwt(self) -> str:
        if not self._application_id or self._private_key_obj is None:
            raise VonageConfigurationError(
                "Vonage credentials are not configured.",
                code="missing_credentials",
            )
        now = int(time.time())
        claims = {
            "application_id": self._application_id,
            "iat": now,
            "exp": now + self._jwt_ttl_seconds,
            "jti": str(uuid.uuid4()),
        }
        try:
            token = jwt.encode(
                claims,
                self._private_key_obj,
                algorithm="RS256",
                headers={"typ": "JWT"},
            )
        except (jwt.PyJWTError, ValueError, TypeError):
            raise VonageConfigurationError(
                "Failed to sign Vonage RS256 authentication token.",
                code="jwt_signing_failed",
            ) from None
        return token if isinstance(token, str) else token.decode("ascii")

    async def place_briefing_call(
        self,
        briefing: VoiceBriefing,
        *,
        to_number: str,
        explicit_user_authorization: bool = False,
    ) -> VonageCallResult:
        """
        Place an outbound notification call via Vonage Voice API with an inline `talk` NCCO.

        Enforces:
        - `explicit_user_authorization is True`
        - strict E.164 destination phone validation
        - validated non-sensitive M07A `VoiceBriefing` with `<= 1500` characters (no truncation)
        - deterministic `en`/`es`/`zh` -> `en-US`/`es-ES`/`zh-CN` mapping
        - fixed HTTPS endpoint `https://api.nexmo.com/v1/calls`, `follow_redirects=False`,
          single attempt (zero retries), bounded timeouts, and sanitized error handling.
        """
        if explicit_user_authorization is not True:
            raise VonageAuthorizationError(
                "Explicit user authorization is required before placing a Vonage call.",
                code="explicit_authorization_required",
            )

        if not isinstance(briefing, VoiceBriefing) or briefing.contains_sensitive_data is not False:
            raise VonageValidationError(
                "A validated privacy-minimized VoiceBriefing is required for phone delivery.",
                code="invalid_transcript",
            )

        try:
            to_wire = e164_to_vonage_wire_number(to_number)
            ncco = build_vonage_talk_ncco(briefing.transcript, briefing.language)
        except VoiceDeliveryValidationError as exc:
            raise VonageValidationError(str(exc), code=exc.code) from None

        call_uuid, provider_status, conversation_uuid = await self._create_call(to_wire, ncco)
        return VonageCallResult(
            call_uuid=call_uuid,
            provider_status=provider_status,
            direction="outbound",
            conversation_uuid=conversation_uuid,
            kind=briefing.kind,
            language=briefing.language,
            vonage_language=ncco[0].language,
            character_count=len(ncco[0].text),
        )

    async def place_interview_question_call(
        self,
        question: str,
        *,
        language: str,
        to_number: str,
        explicit_user_authorization: bool = False,
    ) -> str:
        """Place one outbound `talk` call that reads a mock interview question."""
        if explicit_user_authorization is not True:
            raise VonageAuthorizationError(
                "Explicit user authorization is required before placing a Vonage call.",
                code="explicit_authorization_required",
            )
        if (
            not isinstance(question, str)
            or len(question) > MAX_INTERVIEW_CALL_CHARS
            or language not in ("en", "es")
        ):
            raise VonageValidationError(
                "Interview question is not valid for a phone call.",
                code="invalid_transcript",
            )
        try:
            to_wire = e164_to_vonage_wire_number(to_number)
            ncco = build_vonage_talk_ncco(question, language)  # type: ignore[arg-type]
        except VoiceDeliveryValidationError as exc:
            raise VonageValidationError(str(exc), code=exc.code) from None
        call_uuid, _, _ = await self._create_call(to_wire, ncco)
        return call_uuid

    async def _create_call(
        self, to_wire: str, ncco: list[VonageTalkAction]
    ) -> tuple[str, str, str | None]:
        if not self.is_configured or not self._virtual_number_wire:
            raise VonageConfigurationError(
                "Vonage voice delivery is not configured.",
                code="missing_credentials",
            )

        bearer_token = self._build_bearer_jwt()
        payload = {
            "to": [{"type": "phone", "number": to_wire}],
            "from": {"type": "phone", "number": self._virtual_number_wire},
            "ncco": [action.model_dump() for action in ncco],
        }
        headers = {
            "Authorization": f"Bearer {bearer_token}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        }

        try:
            async with httpx.AsyncClient(
                timeout=self._timeout,
                follow_redirects=False,
                transport=self._transport,
            ) as client:
                response = await client.post(
                    self._endpoint_url,
                    json=payload,
                    headers=headers,
                )
        except httpx.TimeoutException:
            raise VonageNetworkError(
                "Vonage request timed out before confirming call creation.",
                code="provider_timeout",
                retryable=True,
            ) from None
        except httpx.RequestError:
            raise VonageNetworkError(
                "Could not connect to Vonage Voice API.",
                code="provider_connection_error",
                retryable=True,
            ) from None

        status = response.status_code
        if 300 <= status < 400:
            raise VonageProviderError(
                "Vonage returned a redirect, which is blocked by JOBN security policy.",
                code="redirect_blocked",
                status_code=status,
                retryable=False,
            )
        if status == 401:
            raise VonageAuthError(
                "Vonage rejected the configured authentication credentials.",
                code="provider_auth_failed",
                status_code=401,
                retryable=False,
            )
        if status == 403:
            raise VonageAuthError(
                "Vonage denied permission for this voice call request.",
                code="provider_forbidden",
                status_code=403,
                retryable=False,
            )
        if status == 404:
            raise VonageProviderError(
                "Vonage Voice API resource was not found.",
                code="provider_resource_not_found",
                status_code=404,
                retryable=False,
            )
        if status in (400, 422):
            raise VonageProviderError(
                "Vonage rejected the call request parameters.",
                code="provider_validation_error",
                status_code=status,
                retryable=False,
            )
        if status == 429:
            raise VonageRateLimitError(
                "Vonage temporarily rate-limited voice call requests.",
                code="provider_rate_limited",
                status_code=429,
                retryable=True,
            )
        if 500 <= status < 600:
            raise VonageProviderError(
                "Vonage Voice API is temporarily unavailable.",
                code="provider_unavailable",
                status_code=status,
                retryable=True,
            )
        if status not in (200, 201):
            raise VonageProviderError(
                "Vonage Voice API returned an unexpected error status.",
                code="provider_unexpected_status",
                status_code=status,
                retryable=False,
            )

        raw_bytes = response.content
        if not raw_bytes or len(raw_bytes) > MAX_VONAGE_RESPONSE_BYTES:
            raise VonageResponseError(
                "Vonage returned an empty or oversized response body.",
                code="invalid_provider_response",
                status_code=status,
            )

        try:
            parsed_body = json.loads(raw_bytes.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError, ValueError):
            raise VonageResponseError(
                "Vonage returned invalid JSON in the call creation response.",
                code="invalid_provider_response",
                status_code=status,
            ) from None

        if not isinstance(parsed_body, dict):
            raise VonageResponseError(
                "Vonage returned an unexpected non-object response payload.",
                code="invalid_provider_response",
                status_code=status,
            )

        raw_uuid = parsed_body.get("uuid")
        if (
            not isinstance(raw_uuid, str)
            or len(raw_uuid) < 8
            or not _SAFE_TOKEN_RE.fullmatch(raw_uuid)
        ):
            raise VonageResponseError(
                "Vonage response did not include a valid call identifier.",
                code="invalid_provider_response",
                status_code=status,
            )

        raw_status = parsed_body.get("status")
        if isinstance(raw_status, str) and _SAFE_STATUS_RE.fullmatch(raw_status.lower()):
            provider_status = raw_status.lower()
        else:
            provider_status = "started"

        raw_conv = parsed_body.get("conversation_uuid")
        conversation_uuid = (
            raw_conv
            if isinstance(raw_conv, str) and _SAFE_TOKEN_RE.fullmatch(raw_conv)
            else None
        )

        return raw_uuid, provider_status, conversation_uuid
