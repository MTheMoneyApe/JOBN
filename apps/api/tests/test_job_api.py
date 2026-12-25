from fastapi.testclient import TestClient

from jobn_api import main
from jobn_api.config import Settings
from jobn_api.job_discovery import DiscoveryService
from jobn_api.job_repository import JobRepository
from jobn_api.repository import Repository
from jobn_api.storage import EncryptedStorage


def configure(tmp_path, monkeypatch):
    storage = EncryptedStorage(tmp_path)
    jobs = JobRepository(storage)
    monkeypatch.setattr(main, "storage", storage)
    monkeypatch.setattr(main, "repository", Repository(storage))
    monkeypatch.setattr(main, "job_repository", jobs)
    monkeypatch.setattr(main, "discovery", DiscoveryService(jobs, Settings(data_dir=tmp_path)))


def test_job_routes_are_authenticated_encrypted_and_in_openapi(tmp_path, monkeypatch):
    configure(tmp_path, monkeypatch)
    with TestClient(main.app) as client:
        token = client.get("/api/session").json()["token"]
        headers = {"X-JOBN-Session": token}
        assert client.get("/api/v1/jobs").status_code == 401
        created = client.post(
            "/api/v1/job-sources",
            headers=headers,
            json={
                "source_type": "greenhouse",
                "label": "Acme",
                "source_identifier": "acme",
            },
        )
        assert created.status_code == 201
        source_id = created.json()["id"]
        assert client.get("/api/v1/job-sources", headers=headers).json()[0]["id"] == source_id
        assert client.patch(
            f"/api/v1/job-sources/{source_id}", headers=headers, json={"enabled": False}
        ).json()["enabled"] is False
        assert client.patch(
            f"/api/v1/job-sources/{source_id}", headers=headers, json={"enabled": True}
        ).json()["enabled"] is True
        assert client.get("/api/v1/jobs?status=open", headers=headers).json() == []
        assert client.get("/api/v1/job-sync-runs", headers=headers).json() == []
        denied = client.post(
            "/api/v1/jobs/discover/firecrawl",
            headers=headers,
            json={"query": "Rust engineer"},
        )
        assert denied.status_code == 400
        assert "external-search" in denied.json()["detail"]
        deleted = client.delete(f"/api/v1/job-sources/{source_id}", headers=headers)
        assert deleted.status_code == 204
        assert client.get("/api/v1/job-sources", headers=headers).json() == []

        assert client.post("/api/v1/storage/lock", headers=headers).status_code == 200
        assert client.get("/api/v1/jobs", headers=headers).status_code == 423

    paths = main.app.openapi()["paths"]
    for path in (
        "/api/v1/job-sources",
        "/api/v1/job-sources/{source_id}/sync",
        "/api/v1/jobs/discover",
        "/api/v1/jobs/discover/firecrawl",
        "/api/v1/jobs",
        "/api/v1/jobs/{job_id}",
        "/api/v1/job-sync-runs",
        "/api/v1/job-providers",
    ):
        assert path in paths
