from datetime import UTC, datetime, timedelta

import pytest

from jobn_api.config import Settings
from jobn_api.job_discovery import DiscoveryService
from jobn_api.job_models import JobSourceCreate, JobSourceUpdate, SourceType
from jobn_api.job_repository import JobRepository
from jobn_api.job_scheduler import JobSyncScheduler
from jobn_api.storage import EncryptedStorage


@pytest.fixture
def env(tmp_path):
    storage = EncryptedStorage(tmp_path)
    storage.unlock()
    repository = JobRepository(storage)
    discovery = DiscoveryService(repository, Settings(data_dir=tmp_path))
    scheduler = JobSyncScheduler(storage, repository, discovery, tick_seconds=60)
    yield storage, repository, discovery, scheduler
    storage.lock()


@pytest.mark.asyncio
async def test_scheduled_sync_is_off_by_default(env, monkeypatch):
    _storage, repository, discovery, scheduler = env
    source = repository.create_source(
        JobSourceCreate(source_type=SourceType.lever, label="Acme", source_identifier="acme")
    )
    assert source.sync_interval_minutes == 0
    called: list[str] = []

    async def sync(source_id):
        called.append(source_id)
        return {"source_id": source_id, "status": "success"}

    monkeypatch.setattr(discovery, "sync_source", sync)
    result = await scheduler.tick_once()
    assert result["status"] == "ok"
    assert called == []
    assert repository.get_source(source.id).last_scheduled_sync_at is None


@pytest.mark.asyncio
async def test_opt_in_schedule_runs_and_can_be_toggled_off(env, monkeypatch):
    _storage, repository, discovery, scheduler = env
    source = repository.create_source(
        JobSourceCreate(source_type=SourceType.greenhouse, label="Acme", source_identifier="acme")
    )
    repository.update_source(source.id, JobSourceUpdate(sync_interval_minutes=15))
    called: list[str] = []

    async def sync(source_id):
        called.append(source_id)
        return {"source_id": source_id, "status": "success", "fetched": 2}

    monkeypatch.setattr(discovery, "sync_source", sync)
    first = await scheduler.tick_once()
    assert called == [source.id]
    assert first["synced"][0]["status"] == "success"
    stored = repository.get_source(source.id)
    assert stored.last_scheduled_status == "success"
    assert stored.last_scheduled_sync_at is not None

    called.clear()
    second = await scheduler.tick_once()
    assert called == []
    assert second["synced"] == []

    repository.update_source(source.id, JobSourceUpdate(sync_interval_minutes=0))
    with repository.storage.transaction() as connection:
        connection.execute(
            "UPDATE job_sources SET last_scheduled_sync_at=? WHERE id=?",
            ((datetime.now(UTC) - timedelta(hours=2)).isoformat(), source.id),
        )
    third = await scheduler.tick_once()
    assert called == []
    assert third["synced"] == []


@pytest.mark.asyncio
async def test_scheduler_skips_cleanly_when_storage_is_locked(env, monkeypatch):
    storage, repository, discovery, scheduler = env
    source = repository.create_source(
        JobSourceCreate(
            source_type=SourceType.ashby,
            label="Acme",
            source_identifier="acme",
            sync_interval_minutes=15,
        )
    )
    called: list[str] = []

    async def sync(source_id):
        called.append(source_id)
        return {"source_id": source_id, "status": "success"}

    monkeypatch.setattr(discovery, "sync_source", sync)
    storage.lock()
    result = await scheduler.tick_once()
    assert result == {"status": "skipped", "reason": "storage_locked", "synced": []}
    assert called == []
    storage.unlock()
    assert repository.get_source(source.id).last_scheduled_status is None
