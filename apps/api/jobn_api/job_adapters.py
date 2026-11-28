import hashlib
import html
import json
import re
from abc import ABC, abstractmethod
from html.parser import HTMLParser
from typing import Any
from urllib.parse import urlsplit, urlunsplit

import httpx

from .job_models import NormalizedJob


class AdapterError(RuntimeError):
    pass


class RateLimitedError(AdapterError):
    pass


class _TextExtractor(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts: list[str] = []
        self.suppressed = 0

    def handle_starttag(self, tag: str, _attrs) -> None:
        if tag in {"script", "style", "iframe", "object"}:
            self.suppressed += 1
        elif tag in {"p", "br", "li", "div", "h1", "h2", "h3"}:
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in {"script", "style", "iframe", "object"} and self.suppressed:
            self.suppressed -= 1

    def handle_data(self, data: str) -> None:
        if not self.suppressed:
            self.parts.append(data)


def sanitize_html(value: str | None) -> str | None:
    if not value:
        return None
    parser = _TextExtractor()
    parser.feed(value)
    text = html.unescape(" ".join(parser.parts))
    return re.sub(r"[ \t]+", " ", re.sub(r"\n\s*", "\n", text)).strip() or None


def canonical_url(value: str | None) -> str | None:
    if not value:
        return None
    parsed = urlsplit(value)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return None
    path = parsed.path.rstrip("/") or "/"
    return urlunsplit((parsed.scheme.lower(), parsed.netloc.lower(), path, parsed.query, ""))


def payload_hash(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, default=str).encode()).hexdigest()


def workplace(location: str | None, explicit: str | None = None) -> str:
    text = f"{explicit or ''} {location or ''}".casefold()
    if "hybrid" in text:
        return "hybrid"
    if "remote" in text:
        return "remote"
    return "onsite" if location else "unknown"


class JobAdapter(ABC):
    source_type: str

    def __init__(self, identifier: str, label: str, client: httpx.AsyncClient):
        self.identifier, self.label, self.client = identifier, label, client

    @abstractmethod
    async def discover(self) -> list[NormalizedJob]: ...

    async def _get(self, url: str) -> Any:
        try:
            response = await self.client.get(url)
        except (httpx.TimeoutException, httpx.NetworkError) as exc:
            raise AdapterError(f"{self.source_type} unavailable") from exc
        if response.status_code == 429:
            raise RateLimitedError(f"{self.source_type} rate limited the request")
        try:
            response.raise_for_status()
            return response.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise AdapterError(f"{self.source_type} returned an invalid response") from exc


class GreenhouseAdapter(JobAdapter):
    source_type = "greenhouse"

    async def discover(self) -> list[NormalizedJob]:
        data = await self._get(
            f"https://boards-api.greenhouse.io/v1/boards/{self.identifier}/jobs?content=true"
        )
        jobs = data.get("jobs") if isinstance(data, dict) else None
        if not isinstance(jobs, list):
            raise AdapterError("greenhouse response is missing jobs")
        return [self._normalize(item) for item in jobs if isinstance(item, dict)][:500]

    def _normalize(self, item: dict) -> NormalizedJob:
        location = (item.get("location") or {}).get("name")
        departments = item.get("departments") or []
        return NormalizedJob(
            external_id=str(item["id"]),
            title=item["title"],
            company=self.label,
            description=sanitize_html(item.get("content")),
            location=location,
            workplace_type=workplace(location),
            department=departments[0].get("name") if departments else None,
            public_job_url=canonical_url(item.get("absolute_url")),
            application_url=canonical_url(item.get("absolute_url")),
            source_updated_at=item.get("updated_at"),
            provenance_state="direct_ats_verified",
            payload_hash=payload_hash(item),
        )


class LeverAdapter(JobAdapter):
    source_type = "lever"

    async def discover(self) -> list[NormalizedJob]:
        data = await self._get(f"https://api.lever.co/v0/postings/{self.identifier}?mode=json")
        if not isinstance(data, list):
            raise AdapterError("lever response is not a list")
        return [self._normalize(item) for item in data if isinstance(item, dict)][:500]

    def _normalize(self, item: dict) -> NormalizedJob:
        categories = item.get("categories") or {}
        location = categories.get("location")
        return NormalizedJob(
            external_id=str(item["id"]),
            title=item["text"],
            company=self.label,
            description=sanitize_html(item.get("descriptionPlain") or item.get("description")),
            location=location,
            workplace_type=workplace(location, item.get("workplaceType")),
            employment_type=categories.get("commitment"),
            department=categories.get("team"),
            public_job_url=canonical_url(item.get("hostedUrl")),
            application_url=canonical_url(item.get("applyUrl")),
            published_at=item.get("createdAt"),
            provenance_state="direct_ats_verified",
            payload_hash=payload_hash(item),
        )


class AshbyAdapter(JobAdapter):
    source_type = "ashby"

    async def discover(self) -> list[NormalizedJob]:
        data = await self._get(
            f"https://api.ashbyhq.com/posting-api/job-board/{self.identifier}?includeCompensation=true"
        )
        jobs = data.get("jobs") if isinstance(data, dict) else None
        if not isinstance(jobs, list):
            raise AdapterError("ashby response is missing jobs")
        return [self._normalize(item) for item in jobs if isinstance(item, dict)][:500]

    def _normalize(self, item: dict) -> NormalizedJob:
        location = item.get("location")
        compensation = item.get("compensation") or {}
        return NormalizedJob(
            external_id=str(item.get("id") or item.get("jobUrl")),
            title=item["title"],
            company=self.label,
            description=sanitize_html(item.get("descriptionHtml") or item.get("descriptionPlain")),
            location=location,
            workplace_type=workplace(location, item.get("workplaceType")),
            employment_type=item.get("employmentType"),
            department=item.get("department"),
            compensation_text=compensation.get("compensationTierSummary"),
            public_job_url=canonical_url(item.get("jobUrl")),
            application_url=canonical_url(item.get("applyUrl")),
            published_at=item.get("publishedAt"),
            provenance_state="direct_ats_verified",
            payload_hash=payload_hash(item),
        )


def build_adapter(source_type: str, identifier: str, label: str, client: httpx.AsyncClient):
    adapters = {"greenhouse": GreenhouseAdapter, "lever": LeverAdapter, "ashby": AshbyAdapter}
    if source_type not in adapters:
        raise AdapterError(f"{source_type} requires a dedicated discovery operation or credential")
    return adapters[source_type](identifier, label, client)
