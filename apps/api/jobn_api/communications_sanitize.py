"""Untrusted email/comms sanitization and secret masking for MISSION-18."""

from __future__ import annotations

import html
import ipaddress
import re
from urllib.parse import urlsplit

from .communications_models import (
    MAX_ADDRESS_LIST_LENGTH,
    MAX_BODY_LENGTH,
    MAX_DISPLAY_NAME,
    MAX_EMAIL_ADDRESS,
    MAX_HOST_LENGTH,
    MAX_SECRET_LENGTH,
    MAX_SUBJECT_LENGTH,
    MAX_USERNAME_LENGTH,
    MAX_VOICE_PROMPT_LENGTH,
    MAX_VOICE_TRANSCRIPT_LENGTH,
)

_CONTROL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_ROLE_PREFIX_RE = re.compile(r"(?i)\b(system|developer|assistant|user)\s*:")
_SCRIPT_BLOCK_RE = re.compile(
    r"<(script|style|iframe|object|noscript|svg|math|template)\b[^>]*>[\s\S]*?</\1\s*>",
    re.IGNORECASE,
)
_TAG_RE = re.compile(r"</?[a-zA-Z!?][^>]*>")
_EMAIL_RE = re.compile(r"\A[^@\s]+@[^@\s]+\.[^@\s]+\Z")
_HOST_RE = re.compile(r"\A[A-Za-z0-9](?:[A-Za-z0-9.-]{0,251}[A-Za-z0-9])?\Z")
_BLOCKED_HOSTS = {
    "localhost",
    "localhost.localdomain",
    "metadata",
    "metadata.google.internal",
    "metadata.goog",
    "instance-data",
}
OAUTH_PROVIDER_TOKEN_URLS = {
    "google": "https://oauth2.googleapis.com/token",
    "microsoft": "https://login.microsoftonline.com/common/oauth2/v2.0/token",
}
OAUTH_PROVIDER_AUTHORIZE_URLS = {
    "google": "https://accounts.google.com/o/oauth2/v2/auth",
    "microsoft": "https://login.microsoftonline.com/common/oauth2/v2.0/authorize",
}


class CommunicationsValidationError(ValueError):
    pass


class CommunicationsConflictError(CommunicationsValidationError):
    pass


class CommunicationsTransportError(RuntimeError):
    def __init__(self, message: str, *, code: str = "transport_error") -> None:
        super().__init__(message)
        self.code = code


def mask_secret(value: str | None) -> str | None:
    if value is None:
        return None
    stripped = value.strip()
    if not stripped:
        return None
    if len(stripped) <= 4:
        return "****"
    return f"****{stripped[-4:]}"


def secret_value(value: object | None) -> str | None:
    if value is None:
        return None
    getter = getattr(value, "get_secret_value", None)
    raw = getter() if callable(getter) else str(value)
    cleaned = raw.strip()
    return cleaned or None


def _bound(value: str, *, max_length: int, field: str, required: bool = True) -> str:
    cleaned = _CONTROL_RE.sub("", value or "").strip()
    if required and not cleaned:
        raise CommunicationsValidationError(f"{field} is required.")
    if len(cleaned) > max_length:
        raise CommunicationsValidationError(f"{field} exceeds maximum length.")
    return cleaned


def sanitize_display_name(value: str) -> str:
    return _bound(value, max_length=MAX_DISPLAY_NAME, field="display_name")


def sanitize_email_address(value: str) -> str:
    cleaned = _bound(value, max_length=MAX_EMAIL_ADDRESS, field="email_address").lower()
    if not _EMAIL_RE.match(cleaned):
        raise CommunicationsValidationError("email_address is invalid.")
    return cleaned


def sanitize_username(value: str | None) -> str | None:
    if value is None:
        return None
    cleaned = _bound(value, max_length=MAX_USERNAME_LENGTH, field="username", required=False)
    return cleaned or None


def sanitize_secret(value: str | None, *, field: str) -> str | None:
    if value is None:
        return None
    if len(value) > MAX_SECRET_LENGTH:
        raise CommunicationsValidationError(f"{field} exceeds maximum length.")
    cleaned = value.strip()
    return cleaned or None


def _reject_blocked_host(hostname: str) -> None:
    host = hostname.strip(".").casefold()
    if not host:
        raise CommunicationsValidationError("host is required.")
    if host in _BLOCKED_HOSTS or host.endswith((".localhost", ".local", ".internal", ".lan")):
        raise CommunicationsValidationError("host is not an allowed mail destination.")
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        if not _HOST_RE.match(host) or ".." in host:
            raise CommunicationsValidationError("host is invalid.") from None
        return
    if (
        address.is_private
        or address.is_loopback
        or address.is_link_local
        or address.is_multicast
        or address.is_reserved
        or address.is_unspecified
    ):
        raise CommunicationsValidationError("host is not an allowed mail destination.")


def validate_mail_host(value: str, *, field: str) -> str:
    cleaned = _bound(value, max_length=MAX_HOST_LENGTH, field=field)
    if any(ch in cleaned for ch in ("/", "\\", "@", ":", " ")):
        raise CommunicationsValidationError(f"{field} must be a hostname.")
    _reject_blocked_host(cleaned)
    return cleaned.casefold()


def validate_tls_required(enabled: bool, *, field: str) -> bool:
    if enabled is not True:
        raise CommunicationsValidationError(f"{field} requires TLS.")
    return True


def validate_oauth_https_url(value: str | None, *, field: str) -> str | None:
    if value is None or not str(value).strip():
        return None
    candidate = str(value).strip()
    parsed = urlsplit(candidate)
    if parsed.scheme != "https":
        raise CommunicationsValidationError(f"{field} must use HTTPS.")
    if parsed.username is not None or parsed.password is not None:
        raise CommunicationsValidationError(f"{field} must not include credentials.")
    hostname = parsed.hostname
    if not hostname:
        raise CommunicationsValidationError(f"{field} must include a host.")
    _reject_blocked_host(hostname)
    return candidate


def html_to_plain_text(value: str, *, max_length: int) -> str:
    text = html.unescape(value or "")
    text = _SCRIPT_BLOCK_RE.sub(" ", text)
    text = _TAG_RE.sub(" ", text)
    text = html.unescape(text)
    text = _CONTROL_RE.sub("", text)
    text = re.sub(r"[ \t\f\v]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()[:max_length]


def sanitize_untrusted_email_text(value: str, *, max_length: int) -> str:
    plain = html_to_plain_text(value, max_length=max_length)
    return _ROLE_PREFIX_RE.sub("[role-prefix]", plain)


def sanitize_subject(value: str) -> str:
    return sanitize_untrusted_email_text(value, max_length=MAX_SUBJECT_LENGTH) or "(sin asunto)"


def sanitize_body(value: str) -> str:
    return sanitize_untrusted_email_text(value, max_length=MAX_BODY_LENGTH)


def sanitize_address_list(value: str) -> str:
    cleaned = _bound(value, max_length=MAX_ADDRESS_LIST_LENGTH, field="to_addresses")
    parts = [part.strip() for part in cleaned.replace(";", ",").split(",") if part.strip()]
    if not parts:
        raise CommunicationsValidationError("to_addresses is required.")
    normalized: list[str] = []
    for part in parts:
        address = part
        if "<" in part and ">" in part:
            address = part[part.rfind("<") + 1 : part.rfind(">")].strip()
        normalized.append(sanitize_email_address(address))
    return ", ".join(normalized)


def sanitize_draft_subject(value: str) -> str:
    return _bound(sanitize_untrusted_email_text(value, max_length=MAX_SUBJECT_LENGTH), max_length=MAX_SUBJECT_LENGTH, field="subject")


def sanitize_draft_body(value: str) -> str:
    return _bound(sanitize_body(value), max_length=MAX_BODY_LENGTH, field="body_text")


def sanitize_voice_prompt(value: str) -> str:
    return _bound(
        sanitize_untrusted_email_text(value, max_length=MAX_VOICE_PROMPT_LENGTH),
        max_length=MAX_VOICE_PROMPT_LENGTH,
        field="prompt_text",
    )


def sanitize_voice_transcript(value: str) -> str:
    return sanitize_untrusted_email_text(value, max_length=MAX_VOICE_TRANSCRIPT_LENGTH)


def public_error_message(exc: Exception) -> str:
    if isinstance(exc, CommunicationsValidationError):
        return "Communications request failed validation."
    if isinstance(exc, CommunicationsTransportError):
        return "The mail or communications provider could not complete the request."
    return "Unable to process communications request."
