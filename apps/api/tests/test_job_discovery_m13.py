from fastapi.testclient import TestClient

from jobn_api import main
from jobn_api.config import Settings
from jobn_api.job_discovery import DiscoveryService
from jobn_api.job_models import JobSourceCreate, NormalizedJob, SourceType
from jobn_api.job_repository import JobRepository
from jobn_api.repository import Repository
from jobn_api.storage import EncryptedStorage


def configure(tmp_path, monkeypatch, *, superteam_key=None):
    storage = EncryptedStorage(tmp_path)
    jobs = JobRepository(storage)
    settings = Settings(data_dir=tmp_path, superteam_api_key=superteam_key)
    monkeypatch.setattr(main, "storage", storage)
    monkeypatch.setattr(main, "repository", Repository(storage))
    monkeypatch.setattr(main, "job_repository", jobs)
    monkeypatch.setattr(main, "discovery", DiscoveryService(jobs, settings))
    monkeypatch.setattr(main, "settings", settings)
    return storage, jobs


def _job(index: int, **changes) -> NormalizedJob:
    values = {
        "external_id": f"job-{index}",
        "title": f"Engineer {index}",
        "company": "Acme",
        "description": "Build encrypted local software",
        "location": "Remote" if index % 2 == 0 else "Paris",
        "workplace_type": "remote" if index % 2 == 0 else "onsite",
        "public_job_url": f"https://jobs.example/{index}",
        "application_url": f"https://jobs.example/{index}",
        "provenance_state": "direct_ats_verified",
        "payload_hash": f"hash-{index}",
    }
    values.update(changes)
    return NormalizedJob(**values)


def test_m13_routes_require_session_and_pagination_keeps_legacy_list(tmp_path, monkeypatch):
    _storage, jobs = configure(tmp_path, monkeypatch)
    with TestClient(main.app) as client:
        token = client.get("/api/session").json()["token"]
        headers = {"X-JOBN-Session": token}
        assert client.get("/api/v1/job-providers").status_code == 401
        assert client.get("/api/v1/jobs?limit=10").status_code == 401
        providers = client.get("/api/v1/job-providers", headers=headers).json()
        assert providers["superteam_configured"] is False
        assert providers["scheduled_sync_default_minutes"] == 0
        assert "api_key" not in str(providers).casefold()
        source = jobs.create_source(
            JobSourceCreate(
                source_type=SourceType.greenhouse, label="Acme", source_identifier="acme"
            )
        )
        jobs.ingest(source.id, [_job(index) for index in range(5)])
        legacy = client.get("/api/v1/jobs", headers=headers).json()
        assert isinstance(legacy, list)
        assert len(legacy) == 5
        page = client.get("/api/v1/jobs?limit=2&offset=0", headers=headers).json()
        assert page["total"] == 5
        assert page["limit"] == 2
        assert page["offset"] == 0
        assert page["has_more"] is True
        assert len(page["items"]) == 2
        second = client.get("/api/v1/jobs?limit=2&offset=4", headers=headers).json()
        assert second["has_more"] is False
        filtered = client.get(
            "/api/v1/jobs?limit=10&source=greenhouse&text=Engineer&workplace_type=remote",
            headers=headers,
        ).json()
        assert filtered["total"] == 3
        assert all(item["workplace_type"] == "remote" for item in filtered["items"])


def test_rss_source_rejects_private_urls_and_schedule_requires_confirm(tmp_path, monkeypatch):
    configure(tmp_path, monkeypatch)
    monkeypatch.setattr(
        "jobn_api.feed_safety.resolve_host",
        lambda hostname: ["1.1.1.1"] if hostname == "feeds.example.com" else ["127.0.0.1"],
    )
    with TestClient(main.app) as client:
        token = client.get("/api/session").json()["token"]
        headers = {"X-JOBN-Session": token}
        denied = client.post(
            "/api/v1/job-sources",
            headers=headers,
            json={
                "source_type": "rss",
                "label": "Internal",
                "source_identifier": "http://127.0.0.1/feed.xml",
            },
        )
        assert denied.status_code == 422
        created = client.post(
            "/api/v1/job-sources",
            headers=headers,
            json={
                "source_type": "rss",
                "label": "Public feed",
                "source_identifier": "https://feeds.example.com/jobs.xml",
            },
        )
        assert created.status_code == 201
        assert created.json()["sync_interval_minutes"] == 0
        source_id = created.json()["id"]
        blocked = client.patch(
            f"/api/v1/job-sources/{source_id}",
            headers=headers,
            json={"sync_interval_minutes": 60},
        )
        assert blocked.status_code == 400
        enabled = client.patch(
            f"/api/v1/job-sources/{source_id}",
            headers={**headers, "X-JOBN-Confirm": "enable-scheduled-sync"},
            json={"sync_interval_minutes": 60},
        )
        assert enabled.status_code == 200
        assert enabled.json()["sync_interval_minutes"] == 60
        disabled = client.patch(
            f"/api/v1/job-sources/{source_id}",
            headers=headers,
            json={"sync_interval_minutes": 0},
        )
        assert disabled.json()["sync_interval_minutes"] == 0


def test_superteam_unconfigured_status_never_exposes_secret(tmp_path, monkeypatch):
    configure(tmp_path, monkeypatch, superteam_key="super-secret-key")
    with TestClient(main.app) as client:
        token = client.get("/api/session").json()["token"]
        headers = {"X-JOBN-Session": token}
        payload = client.get("/api/v1/job-providers", headers=headers).json()
        assert payload["superteam_configured"] is True
        serialized = str(payload)
        assert "super-secret-key" not in serialized
        created = client.post(
            "/api/v1/job-sources",
            headers=headers,
            json={
                "source_type": "superteam",
                "label": "Superteam Earn",
                "source_identifier": "live",
            },
        )
        assert created.status_code == 201
        listed = client.get("/api/v1/job-sources", headers=headers).json()
        assert listed[0]["source_type"] == "superteam"
        assert "super-secret-key" not in str(listed)


def test_superteam_sync_reports_missing_credential_without_faking_jobs(tmp_path, monkeypatch):
    storage, jobs = configure(tmp_path, monkeypatch, superteam_key=None)
    storage.unlock()
    source = jobs.create_source(
        JobSourceCreate(
            source_type=SourceType.superteam, label="Superteam", source_identifier="live"
        )
    )
    with TestClient(main.app) as client:
        token = client.get("/api/session").json()["token"]
        headers = {"X-JOBN-Session": token}
        result = client.post(f"/api/v1/job-sources/{source.id}/sync", headers=headers).json()
        assert result["status"] == "failed"
        assert "credential" in result["error"].casefold()
        assert client.get("/api/v1/jobs", headers=headers).json() == []
