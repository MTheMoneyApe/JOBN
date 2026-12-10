import asyncio
import hashlib
import html
import json
import re
from abc import ABC, abstractmethod
from datetime import UTC, datetime
from html.parser import HTMLParser
from typing import Any
from urllib.parse import quote, urlsplit, urlunsplit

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


def timestamp(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return datetime.fromtimestamp(value / 1000, UTC).isoformat()
    return str(value)


class JobAdapter(ABC):
    source_type: str

    def __init__(self, identifier: str, label: str, client: httpx.AsyncClient):
        self.identifier, self.label, self.client = identifier, label, client

    @abstractmethod
    async def discover(self) -> list[NormalizedJob]: ...

    async def _request(self, method: str, url: str, **kwargs) -> Any:
        for attempt in range(3):
            try:
                response = await self.client.request(method, url, **kwargs)
            except (httpx.TimeoutException, httpx.NetworkError) as exc:
                if attempt == 2:
                    raise AdapterError(f"{self.source_type} unavailable") from exc
                await asyncio.sleep(0.25 * 2**attempt)
                continue
            if response.status_code == 429:
                if attempt == 2:
                    raise RateLimitedError(f"{self.source_type} rate limited the request")
                await asyncio.sleep(0.25 * 2**attempt)
                continue
            try:
                response.raise_for_status()
                return response.json()
            except (httpx.HTTPError, ValueError) as exc:
                raise AdapterError(f"{self.source_type} returned an invalid response") from exc
        raise AdapterError(f"{self.source_type} unavailable")

    async def _get(self, url: str) -> Any:
        return await self._request("GET", url)


class GreenhouseAdapter(JobAdapter):
    source_type = "greenhouse"

    async def discover(self) -> list[NormalizedJob]:
        data = await self._get(
            f"https://boards-api.greenhouse.io/v1/boards/{quote(self.identifier, safe='')}/jobs?content=true"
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


def _lever_description(item: dict) -> str | None:
    parts: list[str] = []

    main = sanitize_html(item.get("descriptionPlain") or item.get("description"))
    if main:
        parts.append(main)

    for section in item.get("lists") or []:
        if not isinstance(section, dict):
            continue
        heading = str(section.get("text") or "").strip()
        body = sanitize_html(section.get("content"))
        if not body:
            continue
        lines = [line.strip() for line in body.splitlines() if line.strip()]
        if not lines:
            continue
        bullets = "\n".join(f"- {line}" for line in lines)
        parts.append(f"{heading}:\n{bullets}" if heading else bullets)

    additional = sanitize_html(item.get("additionalPlain") or item.get("additional"))
    if additional:
        parts.append(additional)

    return "\n\n".join(parts) or None


class LeverAdapter(JobAdapter):
    source_type = "lever"

    async def discover(self) -> list[NormalizedJob]:
        domain = "api.eu.lever.co" if self.identifier.startswith("eu:") else "api.lever.co"
        identifier = self.identifier.removeprefix("eu:")
        data = await self._get(
            f"https://{domain}/v0/postings/{quote(identifier, safe='')}?mode=json"
        )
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
            description=_lever_description(item),
            location=location,
            workplace_type=workplace(location, item.get("workplaceType")),
            employment_type=categories.get("commitment"),
            department=categories.get("team"),
            public_job_url=canonical_url(item.get("hostedUrl")),
            application_url=canonical_url(item.get("applyUrl")),
            published_at=timestamp(item.get("createdAt")),
            provenance_state="direct_ats_verified",
            payload_hash=payload_hash(item),
        )


class AshbyAdapter(JobAdapter):
    source_type = "ashby"

    async def discover(self) -> list[NormalizedJob]:
        data = await self._get(
            f"https://api.ashbyhq.com/posting-api/job-board/{quote(self.identifier, safe='')}?includeCompensation=true"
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


class SuperteamAdapter(JobAdapter):
    source_type = "superteam"

    def __init__(self, identifier, label, client, api_key: str, base_url: str):
        super().__init__(identifier, label, client)
        self.api_key, self.base_url = api_key, base_url.rstrip("/")

    async def discover(self) -> list[NormalizedJob]:
        data = await self._request(
            "GET",
            f"{self.base_url}/api/agents/listings/live",
            headers={"Authorization": f"Bearer {self.api_key}"},
        )
        records = data.get("data", data) if isinstance(data, (dict, list)) else None
        if not isinstance(records, list):
            raise AdapterError("superteam response is missing listings")
        return [self._normalize(item) for item in records if isinstance(item, dict)][:500]

    def _normalize(self, item: dict) -> NormalizedJob:
        url = item.get("url") or item.get("listingUrl") or item.get("link")
        return NormalizedJob(
            external_id=str(item.get("id") or url),
            title=item.get("title") or item.get("name"),
            company=item.get("company") or item.get("organization") or self.label,
            description=sanitize_html(item.get("description")),
            location=item.get("location"),
            workplace_type=workplace(item.get("location"), item.get("workplaceType")),
            compensation_text=item.get("compensation") or item.get("reward"),
            public_job_url=canonical_url(url),
            application_url=canonical_url(item.get("applyUrl") or url),
            deadline=item.get("deadline"),
            provenance_state="superteam_agent_verified",
            payload_hash=payload_hash(item),
        )


class FirecrawlAdapter(JobAdapter):
    source_type = "firecrawl"

    def __init__(self, client, api_key: str | None, base_url: str):
        super().__init__("external-search", "External web search", client)
        self.api_key, self.base_url = api_key, base_url.rstrip("/")

    async def discover(self) -> list[NormalizedJob]:
        raise AdapterError("firecrawl requires an explicit external search query")

    async def discover_query(
        self, query: str, location: str | None, remote: bool | None, limit: int
    ) -> list[NormalizedJob]:
        terms = [query, "jobs"]
        if location:
            terms.append(location)
        if remote is True:
            terms.append("remote")
        elif remote is False:
            terms.append("onsite")
        payload = {"query": " ".join(terms), "limit": limit, "sources": [{"type": "web"}]}
        headers = {"Authorization": f"Bearer {self.api_key}"} if self.api_key else {}
        data = await self._request("POST", f"{self.base_url}/search", json=payload, headers=headers)
        results = data.get("data", {}).get("web") if isinstance(data, dict) else None
        if results is None and isinstance(data, dict):
            results = data.get("web") or data.get("data")
        if not isinstance(results, list):
            raise AdapterError("firecrawl response is missing web results")
        return [self._normalize(item) for item in results if isinstance(item, dict)][:limit]

    def _normalize(self, item: dict) -> NormalizedJob:
        url = canonical_url(item.get("url"))
        return NormalizedJob(
            external_id=payload_hash({"url": url}),
            title=item.get("title") or "Untitled public job result",
            company=item.get("siteName") or urlsplit(url or "").netloc or "Unknown",
            description=sanitize_html(item.get("description") or item.get("markdown")),
            public_job_url=url,
            application_url=url,
            provenance_state="firecrawl_web_discovered",
            payload_hash=payload_hash(item),
        )
def build_adapter(source_type: str, identifier: str, label: str, client: httpx.AsyncClient):
    adapters = {"greenhouse": GreenhouseAdapter, "lever": LeverAdapter, "ashby": AshbyAdapter}
    if source_type not in adapters:
        raise AdapterError(f"{source_type} requires a dedicated discovery operation or credential")
    return adapters[source_type](identifier, label, client)
