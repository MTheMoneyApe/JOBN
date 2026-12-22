import httpx
import pytest

from jobn_api.config import Settings
from jobn_api.job_discovery import DiscoveryService
from jobn_api.job_models import JobSourceCreate, SourceType
from jobn_api.job_repository import JobRepository
from jobn_api.storage import EncryptedStorage


@pytest.fixture
def service(tmp_path):
    storage = EncryptedStorage(tmp_path)
    storage.unlock()
    repository = JobRepository(storage)
    yield DiscoveryService(repository, Settings(data_dir=tmp_path)), repository
    storage.lock()


@pytest.mark.asyncio
async def test_partial_source_failure_is_isolated(service, monkeypatch):
    discovery, repository = service
    first = repository.create_source(
        JobSourceCreate(source_type=SourceType.greenhouse, label="First", source_identifier="first")
    )
    second = repository.create_source(
        JobSourceCreate(source_type=SourceType.lever, label="Second", source_identifier="second")
    )

    async def sync(source_id):
        if source_id == first.id:
            return {"source_id": source_id, "status": "failed", "error": "unavailable"}
        return {"source_id": source_id, "status": "success", "fetched": 1}

    monkeypatch.setattr(discovery, "sync_source", sync)
    results = await discovery.sync_enabled()
    assert {result["status"] for result in results} == {"failed", "success"}
    assert {result["source_id"] for result in results} == {first.id, second.id}


@pytest.mark.asyncio
async def test_bulk_sync_skips_firecrawl_external_search_source(service, monkeypatch):
    discovery, repository = service
    direct = repository.create_source(
        JobSourceCreate(source_type=SourceType.lever, label="Direct", source_identifier="direct")
    )
    firecrawl = repository.create_source(
        JobSourceCreate(
            source_type=SourceType.firecrawl,
            label="External search",
            source_identifier="external-search",
        )
    )
    called: list[str] = []

    async def sync(source_id):
        called.append(source_id)
        return {"source_id": source_id, "status": "success", "fetched": 1}

    monkeypatch.setattr(discovery, "sync_source", sync)
    results = await discovery.sync_enabled()

    assert called == [direct.id]
    assert [result["source_id"] for result in results] == [direct.id]
    assert firecrawl.id not in called


@pytest.mark.asyncio
async def test_source_failure_records_health_and_sync_run(service, monkeypatch):
    discovery, repository = service
    source = repository.create_source(
        JobSourceCreate(source_type=SourceType.greenhouse, label="Broken", source_identifier="broken")
    )
    monkeypatch.setattr(
        discovery,
        "_client",
        lambda: httpx.AsyncClient(
            transport=httpx.MockTransport(lambda _request: httpx.Response(503))
        ),
    )
    result = await discovery.sync_source(source.id)
    assert result["status"] == "failed"
    assert repository.get_source(source.id).last_error
    assert repository.list_runs()[0].status == "failed"
