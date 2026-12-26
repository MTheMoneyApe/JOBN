import asyncio

import httpx

from .config import Settings
from .feed_safety import FeedSafetyError, validate_public_feed_url
from .job_adapters import AdapterError, FirecrawlAdapter, SuperteamAdapter, build_adapter
from .job_catalog import STARTER_PACK_ID, STARTER_PACK_SOURCES, VALID_CATEGORIES
from .job_models import (
    CuratedJobSourceResponse,
    JobCategory,
    JobSourceCreate,
    SourceType,
    StarterPackSourceResult,
    StarterPackSyncResponse,
)
from .job_repository import JobRepository


class DiscoveryService:
    def __init__(self, repository: JobRepository, settings: Settings):
        self.repository, self.settings = repository, settings

    def list_curated_sources(self) -> list[CuratedJobSourceResponse]:
        existing_by_key = {
            (source.source_type, source.source_identifier): source
            for source in self.repository.list_sources()
        }
        items: list[CuratedJobSourceResponse] = []
        for entry in STARTER_PACK_SOURCES:
            existing = existing_by_key.get((entry.source_type, entry.source_identifier))
            items.append(
                CuratedJobSourceResponse(
                    pack_id=entry.pack_id,
                    source_type=entry.source_type,
                    source_identifier=entry.source_identifier,
                    label=entry.label,
                    category=entry.category,
                    description_es=entry.description_es,
                    description_en=entry.description_en,
                    activated=existing is not None,
                    source_id=existing.id if existing else None,
                    enabled=existing.enabled if existing else False,
                    last_sync_at=existing.last_sync_at if existing else None,
                    last_success_at=existing.last_success_at if existing else None,
                    last_error=existing.last_error if existing else None,
                )
            )
        return items

    async def activate_starter_pack(
        self,
        categories: list[JobCategory] | None = None,
        *,
        sync: bool = True,
        per_source_timeout_seconds: float = 15.0,
    ) -> StarterPackSyncResponse:
        selected_categories: list[JobCategory] = (
            list(dict.fromkeys(categories)) if categories else list(VALID_CATEGORIES)
        )
        selected_entries = [
            entry for entry in STARTER_PACK_SOURCES if entry.category in selected_categories
        ]

        ensured: list[tuple[object, object, bool]] = []
        created_count = 0
        existing_count = 0
        for entry in selected_entries:
            source, created = self.repository.ensure_source(
                JobSourceCreate(
                    source_type=entry.source_type,
                    label=entry.label,
                    source_identifier=entry.source_identifier,
                    enabled=True,
                    configuration={
                        "category": entry.category,
                        "curated_pack": entry.pack_id,
                    },
                )
            )
            if created:
                created_count += 1
            else:
                existing_count += 1
            ensured.append((entry, source, created))

        results: list[StarterPackSourceResult] = []
        if not sync:
            for entry, source, created in ensured:
                results.append(
                    StarterPackSourceResult(
                        source_id=source.id,
                        label=entry.label,
                        source_type=entry.source_type,
                        category=entry.category,
                        created=created,
                        status="skipped",
                    )
                )
        else:
            semaphore = asyncio.Semaphore(4)

            async def sync_entry(entry, source, created: bool) -> StarterPackSourceResult:
                async with semaphore:
                    try:
                        outcome = await asyncio.wait_for(
                            self.sync_source(source.id),
                            timeout=per_source_timeout_seconds,
                        )
                    except TimeoutError:
                        message = f"{entry.source_type} timed out after {per_source_timeout_seconds:g}s"
                        self.repository.record_source_failure(source.id, message)
                        return StarterPackSourceResult(
                            source_id=source.id,
                            label=entry.label,
                            source_type=entry.source_type,
                            category=entry.category,
                            created=created,
                            status="failed",
                            error=message,
                        )
                    except Exception as exc:  # noqa: BLE001 - isolate each curated source failure
                        message = str(exc) or type(exc).__name__
                        self.repository.record_source_failure(source.id, message)
                        return StarterPackSourceResult(
                            source_id=source.id,
                            label=entry.label,
                            source_type=entry.source_type,
                            category=entry.category,
                            created=created,
                            status="failed",
                            error=message,
                        )

                    if outcome.get("status") == "success":
                        return StarterPackSourceResult(
                            source_id=source.id,
                            label=entry.label,
                            source_type=entry.source_type,
                            category=entry.category,
                            created=created,
                            status="success",
                            fetched=int(outcome.get("fetched", 0)),
                            inserted=int(outcome.get("inserted", 0)),
                            updated=int(outcome.get("updated", 0)),
                            deduplicated=int(outcome.get("deduplicated", 0)),
                        )
                    return StarterPackSourceResult(
                        source_id=source.id,
                        label=entry.label,
                        source_type=entry.source_type,
                        category=entry.category,
                        created=created,
                        status="failed",
                        error=outcome.get("error") or "Source sync failed",
                    )

            results = list(
                await asyncio.gather(
                    *(sync_entry(entry, source, created) for entry, source, created in ensured)
                )
            )

        return StarterPackSyncResponse(
            pack_id=STARTER_PACK_ID,
            categories=selected_categories,
            total_sources=len(results),
            created_sources=created_count,
            existing_sources=existing_count,
            succeeded_sources=sum(1 for r in results if r.status == "success"),
            failed_sources=sum(1 for r in results if r.status == "failed"),
            total_fetched=sum(r.fetched for r in results),
            total_inserted=sum(r.inserted for r in results),
            total_updated=sum(r.updated for r in results),
            total_deduplicated=sum(r.deduplicated for r in results),
            results=results,
        )

    async def sync_source(self, source_id: str) -> dict:
        source = self.repository.get_source(source_id)
        run_id = self.repository.start_run(source_id)
        try:
            async with self._client() as client:
                if source.source_type == SourceType.superteam:
                    if not self.settings.superteam_api_key:
                        raise AdapterError("Superteam Agent API credential is not configured")
                    adapter = SuperteamAdapter(
                        source.source_identifier,
                        source.label,
                        client,
                        self.settings.superteam_api_key,
                        self.settings.superteam_url,
                    )
                elif source.source_type in {SourceType.rss, SourceType.atom}:
                    try:
                        validate_public_feed_url(source.source_identifier)
                    except FeedSafetyError as exc:
                        raise AdapterError(str(exc)) from exc
                    adapter = build_adapter(
                        source.source_type, source.source_identifier, source.label, client
                    )
                else:
                    adapter = build_adapter(
                        source.source_type, source.source_identifier, source.label, client
                    )
                jobs = await adapter.discover()
            counts = self.repository.ingest(source_id, jobs)
            self.repository.finish_run(run_id, fetched=len(jobs), **counts)
            return {"source_id": source_id, "status": "success", "fetched": len(jobs), **counts}
        except Exception as exc:  # noqa: BLE001 - isolate each external source failure
            message = str(exc) or type(exc).__name__
            self.repository.record_source_failure(source_id, message)
            self.repository.finish_run(run_id, status="failed", errors=1, error_message=message)
            return {"source_id": source_id, "status": "failed", "error": message}

    async def sync_enabled(self) -> list[dict]:
        semaphore = asyncio.Semaphore(3)

        async def limited(source_id):
            async with semaphore:
                return await self.sync_source(source_id)

        sources = [
            item
            for item in self.repository.list_sources()
            if item.enabled and item.source_type != SourceType.firecrawl
        ]
        return await asyncio.gather(*(limited(item.id) for item in sources))

    async def firecrawl(self, query, location, remote, limit) -> dict:
        source = next(
            (
                item
                for item in self.repository.list_sources()
                if item.source_type == SourceType.firecrawl
                and item.source_identifier == "external-search"
            ),
            None,
        )
        if source is None:
            source = self.repository.create_source(
                JobSourceCreate(
                    source_type=SourceType.firecrawl,
                    label="Firecrawl external search",
                    source_identifier="external-search",
                )
            )
        run_id = self.repository.start_run(source.id)
        try:
            async with self._client() as client:
                jobs = await FirecrawlAdapter(
                    client, self.settings.firecrawl_api_key, self.settings.firecrawl_url
                ).discover_query(query, location, remote, limit)
            counts = self.repository.ingest(source.id, jobs)
            self.repository.finish_run(run_id, fetched=len(jobs), **counts)
            return {"source_id": source.id, "status": "success", "fetched": len(jobs), **counts}
        except Exception as exc:
            message = str(exc) or type(exc).__name__
            self.repository.record_source_failure(source.id, message)
            self.repository.finish_run(run_id, status="failed", errors=1, error_message=message)
            raise AdapterError(message) from exc

    def _client(self):
        return httpx.AsyncClient(
            timeout=httpx.Timeout(15),
            follow_redirects=True,
            headers={"User-Agent": "JOBN/0.1 (+local-first career agent)"},
        )
