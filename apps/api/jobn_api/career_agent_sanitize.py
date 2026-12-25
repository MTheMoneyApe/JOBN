"""Untrusted-text sanitization for MISSION-17 career agent inputs."""

from __future__ import annotations

import re

from .application_evidence import is_prompt_injection_or_abuse
from .career_agent_models import (
    MAX_MEMORY_KEY_LENGTH,
    MAX_MEMORY_SOURCE_LENGTH,
    MAX_MEMORY_VALUE_LENGTH,
    MAX_MESSAGE_LENGTH,
    MAX_THREAD_TITLE_LENGTH,
)

_CONTROL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_ROLE_PREFIX_RE = re.compile(r"(?im)^\s*(system|developer|assistant|user)\s*:")
_UNTRUSTED_TAG_RE = re.compile(
    r"</?\s*(?:untrusted_user_message|untrusted_job_description|untrusted_company_text|"
    r"untrusted_application_note|untrusted_external_note|untrusted_career_memory)\s*>",
    re.IGNORECASE,
)

UNTRUSTED_USER_OPEN = "<untrusted_user_message>"
UNTRUSTED_USER_CLOSE = "</untrusted_user_message>"
UNTRUSTED_JOB_OPEN = "<untrusted_job_description>"
UNTRUSTED_JOB_CLOSE = "</untrusted_job_description>"
UNTRUSTED_COMPANY_OPEN = "<untrusted_company_text>"
UNTRUSTED_COMPANY_CLOSE = "</untrusted_company_text>"
UNTRUSTED_NOTE_OPEN = "<untrusted_application_note>"
UNTRUSTED_NOTE_CLOSE = "</untrusted_application_note>"
UNTRUSTED_MEMORY_OPEN = "<untrusted_career_memory>"
UNTRUSTED_MEMORY_CLOSE = "</untrusted_career_memory>"


class CareerAgentValidationError(ValueError):
    pass


def sanitize_career_text(value: str, *, max_length: int, field: str) -> str:
    cleaned = _CONTROL_RE.sub("", value).strip()
    if not cleaned:
        raise CareerAgentValidationError(f"{field} is required.")
    if len(cleaned) > max_length:
        raise CareerAgentValidationError(f"{field} exceeds maximum length.")
    return cleaned


def sanitize_thread_title(value: str) -> str:
    return sanitize_career_text(value, max_length=MAX_THREAD_TITLE_LENGTH, field="title")


def sanitize_message_content(value: str) -> str:
    return sanitize_career_text(value, max_length=MAX_MESSAGE_LENGTH, field="content")


def sanitize_memory_key(value: str) -> str:
    return sanitize_career_text(value, max_length=MAX_MEMORY_KEY_LENGTH, field="key")


def sanitize_memory_value(value: str) -> str:
    return sanitize_career_text(value, max_length=MAX_MEMORY_VALUE_LENGTH, field="value")


def sanitize_memory_source(value: str) -> str:
    return sanitize_career_text(value, max_length=MAX_MEMORY_SOURCE_LENGTH, field="source")


def neutralize_untrusted_text(value: str, *, max_length: int) -> str:
    """Bound untrusted text and neutralize delimiter/role injection artifacts."""
    bounded = _CONTROL_RE.sub("", value or "")[:max_length]
    neutralized = _UNTRUSTED_TAG_RE.sub("[untrusted-delimiter]", bounded)
    return _ROLE_PREFIX_RE.sub("[role-prefix]", neutralized)


def wrap_untrusted(value: str, *, open_tag: str, close_tag: str, max_length: int) -> str:
    return f"{open_tag}\n{neutralize_untrusted_text(value, max_length=max_length)}\n{close_tag}"


def user_message_looks_like_injection(value: str) -> bool:
    return is_prompt_injection_or_abuse(value) or bool(_ROLE_PREFIX_RE.search(value))
