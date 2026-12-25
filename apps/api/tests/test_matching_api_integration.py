from fastapi.testclient import TestClient

from jobn_api import main
from jobn_api.job_repository import JobRepository
from jobn_api.matching_repository import MatchingRepository
from jobn_api.repository import Repository
from jobn_api.storage import EncryptedStorage


def test_matching_routes_use_existing_security_and_openapi(tmp_path, monkeypatch):
    encrypted_storage = EncryptedStorage(tmp_path)
    monkeypatch.setattr(main, "storage", encrypted_storage)
    monkeypatch.setattr(main, "repository", Repository(encrypted_storage))
    monkeypatch.setattr(main, "job_repository", JobRepository(encrypted_storage))
    monkeypatch.setattr(main.matching_service, "repository", MatchingRepository(encrypted_storage))
    monkeypatch.setattr(main.matching_service, "embedder", None)

    with TestClient(main.app) as client:
        assert client.get("/health").json() == {"status": "ok"}
        assert client.get("/api/v1/matching/status").status_code == 401

        session = client.get("/api/session").json()["token"]
        headers = {"X-JOBN-Session": session}
        assert client.get("/api/v1/matching/status", headers=headers).json() == {
            "mode": "deterministic",
            "semantic_available": False,
            "requirement_assist_enabled": False,
        }
        assert client.get("/api/v1/profiles", headers=headers).json() == []
        assert client.get("/api/v1/jobs", headers=headers).json() == []

        assert client.post("/api/v1/storage/lock", headers=headers).status_code == 200
        assert client.get("/api/v1/matching/status", headers=headers).status_code == 423
        assert (
            client.get("/api/v1/profiles/profile-1/matches", headers=headers).status_code
            == 423
        )

    paths = main.app.openapi()["paths"]
    assert "/api/v1/matching/status" in paths
    assert "/api/v1/profiles/{profile_id}/matches/refresh" in paths
    assert "/api/v1/profiles/{profile_id}/matches/recalculate" in paths
    assert "/api/v1/profiles/{profile_id}/matches/overview" in paths
    assert "/api/v1/profiles/{profile_id}/matches" in paths
    assert "/api/v1/profiles/{profile_id}/matches/{job_id}" in paths
    assert "/health" in paths
    assert "/api/v1/jobs" in paths
