"""HITL browser job-capture validation and untrusted-text sanitization (MISSION-12)."""

from __future__ import annotations

import hashlib
import re
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, field_validator

from .job_adapters import canonical_url, sanitize_html, workplace
from .job_models import JobResponse, NormalizedJob

_CONTROL_CHAR_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_MAX_DESCRIPTION_CHARS = 50_000

PROVENANCE_BROWSER_CAPTURE = "browser_user_captured"


class JobCaptureError(ValueError):
    """Raised when a browser-captured job fails validation."""


class JobCaptureRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    title: str = Field(min_length=1, max_length=300)
    company: str = Field(min_length=1, max_length=200)
    location: str | None = Field(default=None, max_length=200)
    url: str = Field(min_length=8, max_length=2000)
    description: str | None = Field(default=None, max_length=_MAX_DESCRIPTION_CHARS)
    application_url: str | None = Field(default=None, max_length=2000)

    @field_validator("title", "company", "location", "description", mode="before")
    @classmethod
    def _reject_non_strings(cls, value: object) -> object:
        if value is None:
            return None
        if not isinstance(value, str):
            raise TypeError("Captured job fields must be plain text")
        return value


class JobCaptureResponse(BaseModel):
    job: JobResponse
    created: bool
    deduplicated: bool
    provenance_state: str = PROVENANCE_BROWSER_CAPTURE


def sanitize_untrusted_text(value: str | None, *, max_length: int) -> str | None:
    """Treat webpage text as untrusted data: strip tags, controls, and excess space."""
    if value is None:
        return None
    if not isinstance(value, str):
        raise JobCaptureError("Captured text must be a string")
    cleaned = sanitize_html(value) or ""
    cleaned = _CONTROL_CHAR_RE.sub("", cleaned)
    cleaned = cleaned.replace("\x00", "")
    cleaned = re.sub(r"[ \t]+", " ", cleaned)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned).strip()
    if not cleaned:
        return None
    return cleaned[:max_length]


def validate_capture_url(value: str, *, field_name: str = "url") -> str:
    cleaned = value.strip()
    if not cleaned:
        raise JobCaptureError(f"{field_name} is required")
    if _CONTROL_CHAR_RE.search(cleaned) or any(ch in cleaned for ch in "\r\n\t"):
        raise JobCaptureError(f"{field_name} must not contain control characters")
    parsed = urlsplit(cleaned)
    if parsed.scheme not in {"http", "https"}:
        raise JobCaptureError(f"{field_name} must use http or https")
    if not parsed.hostname:
        raise JobCaptureError(f"{field_name} must include a valid host")
    if parsed.username or parsed.password:
        raise JobCaptureError(f"{field_name} must not contain embedded credentials")
    canonical = canonical_url(cleaned)
    if canonical is None:
        raise JobCaptureError(f"{field_name} is not a valid public http or https URL")
    return canonical


def build_captured_job(request: JobCaptureRequest) -> NormalizedJob:
    title = sanitize_untrusted_text(request.title, max_length=300)
    company = sanitize_untrusted_text(request.company, max_length=200)
    if not title:
        raise JobCaptureError("title is required after sanitization")
    if not company:
        raise JobCaptureError("company is required after sanitization")
    location = sanitize_untrusted_text(request.location, max_length=200)
    description = sanitize_untrusted_text(request.description, max_length=_MAX_DESCRIPTION_CHARS)
    public_url = validate_capture_url(request.url, field_name="url")
    application_url = (
        validate_capture_url(request.application_url, field_name="application_url")
        if request.application_url
        else public_url
    )
    payload = {
        "title": title,
        "company": company,
        "location": location,
        "url": public_url,
        "description": description,
        "application_url": application_url,
    }
    digest = hashlib.sha256(
        repr(sorted(payload.items())).encode("utf-8")
    ).hexdigest()
    return NormalizedJob(
        external_id=digest[:32],
        title=title,
        company=company,
        description=description,
        location=location,
        workplace_type=workplace(location),
        public_job_url=public_url,
        application_url=application_url,
        provenance_state=PROVENANCE_BROWSER_CAPTURE,
        payload_hash=digest,
    )
