"""Opt-in in-process scheduler for job source synchronization."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta

from .job_discovery import DiscoveryService
from .job_models import SourceType
from .job_repository import JobRepository
from .storage import EncryptedStorage

DEFAULT_TICK_SECONDS = 30


class JobSyncScheduler:
    def __init__(
        self,
        storage: EncryptedStorage,
        repository: JobRepository,
        discovery: DiscoveryService,
        *,
        tick_seconds: float = DEFAULT_TICK_SECONDS,
    ):
        self.storage = storage
        self.repository = repository
        self.discovery = discovery
        self.tick_seconds = tick_seconds
        self._stopped = asyncio.Event()
        self.last_tick_error: str | None = None

    def stop(self) -> None:
        self._stopped.set()

    async def run_forever(self) -> None:
        while not self._stopped.is_set():
            try:
                await self.tick_once()
                self.last_tick_error = None
            except Exception as exc:  # noqa: BLE001 - scheduler must never crash the API process
                self.last_tick_error = type(exc).__name__
            try:
                await asyncio.wait_for(self._stopped.wait(), timeout=self.tick_seconds)
            except TimeoutError:
                continue

    async def tick_once(self) -> dict:
        if not self.storage.unlocked:
            return {"status": "skipped", "reason": "storage_locked", "synced": []}
        due = []
        now = datetime.now(UTC)
        for source in self.repository.list_sources():
            if not source.enabled or source.source_type == SourceType.firecrawl:
                continue
            interval = int(source.sync_interval_minutes or 0)
            if interval <= 0:
                continue
            last = source.last_scheduled_sync_at
            if last is not None:
                last_at = last if last.tzinfo else last.replace(tzinfo=UTC)
                if now - last_at < timedelta(minutes=interval):
                    continue
            due.append(source)
        results = []
        for source in due:
            if not self.storage.unlocked:
                return {"status": "skipped", "reason": "storage_locked", "synced": results}
            result = await self.discovery.sync_source(source.id)
            status = result.get("status") or "failed"
            error = result.get("error")
            self.repository.record_scheduled_sync(
                source.id, status=status, error_message=error if status != "success" else None
            )
            results.append(result)
        return {"status": "ok", "reason": None, "synced": results}
