import asyncio

import httpx

from .config import Settings
from .feed_safety import FeedSafetyError, validate_public_feed_url
from .job_adapters import AdapterError, FirecrawlAdapter, SuperteamAdapter, build_adapter
from .job_models import JobSourceCreate, SourceType
from .job_repository import JobRepository


class DiscoveryService:
    def __init__(self, repository: JobRepository, settings: Settings):
        self.repository, self.settings = repository, settings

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
