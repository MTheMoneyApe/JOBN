import asyncio
import json

import httpx
from fastapi.testclient import TestClient

from jobn_api import main
from jobn_api.embedding_client import LocalEmbeddingClient
from jobn_api.job_models import JobSourceCreate, NormalizedJob, SourceType
from jobn_api.job_repository import JobRepository
from jobn_api.local_ai_runtime import LOCAL_MODEL_LOCK
from jobn_api.matching_recommendations import build_recommendations
from jobn_api.matching_repository import MatchingRepository
from jobn_api.matching_service import MatchingService
from jobn_api.models import ProfileCreate
from jobn_api.repository import Repository
from jobn_api.storage import EncryptedStorage


def _job(index: int, **changes) -> NormalizedJob:
    values = {
        "external_id": f"job-{index}",
        "title": f"Python Engineer {index}",
        "company": "Acme",
        "description": "Required skills: Python, Rust",
        "location": "Remote" if index % 2 == 0 else "Paris",
        "country": "France",
        "workplace_type": "remote" if index % 2 == 0 else "onsite",
        "public_job_url": f"https://jobs.example/{index}",
        "application_url": f"https://jobs.example/{index}",
        "provenance_state": "direct_ats_verified",
        "payload_hash": f"hash-{index}",
    }
    values.update(changes)
    return NormalizedJob(**values)


def configure(tmp_path, monkeypatch, *, embedder=None):
    storage = EncryptedStorage(tmp_path)
    jobs = JobRepository(storage)
    matching = MatchingRepository(storage)
    monkeypatch.setattr(main, "storage", storage)
    monkeypatch.setattr(main, "repository", Repository(storage))
    monkeypatch.setattr(main, "job_repository", jobs)
    monkeypatch.setattr(main.matching_service, "repository", matching)
    monkeypatch.setattr(main.matching_service, "embedder", embedder)
    monkeypatch.setattr(main.matching_service, "requirement_analyzer", None)
    return storage, jobs, matching


def seed(client, jobs, *, job_count=3):
    headers = {"X-JOBN-Session": client.get("/api/session").json()["token"]}
    profile = client.post(
        "/api/v1/profiles",
        headers=headers,
        json={
            "name": "Ada Example",
            "email": "ada@example.com",
            "technical_skills": ["Python"],
            "headline": "Python engineer",
        },
    ).json()
    client.put(
        f"/api/v1/profiles/{profile['id']}/preferences",
        headers=headers,
        json={"desired_roles": ["Engineer"], "workplace_modes": ["remote"]},
    )
    source = jobs.create_source(
        JobSourceCreate(
            source_type=SourceType.greenhouse, label="Acme", source_identifier="acme"
        )
    )
    jobs.ingest(source.id, [_job(index) for index in range(job_count)])
    return headers, profile["id"]


def test_m14_routes_require_session_and_locked_storage(tmp_path, monkeypatch):
    _storage, jobs, _matching = configure(tmp_path, monkeypatch)
    with TestClient(main.app) as client:
        headers, profile_id = seed(client, jobs, job_count=1)
        assert client.get(f"/api/v1/profiles/{profile_id}/matches").status_code == 401
        assert client.get(f"/api/v1/profiles/{profile_id}/matches/overview").status_code == 401
        assert client.post(f"/api/v1/profiles/{profile_id}/matches/recalculate").status_code == 401
        assert client.post("/api/v1/storage/lock", headers=headers).status_code == 200
        assert client.get(f"/api/v1/profiles/{profile_id}/matches", headers=headers).status_code == 423
        assert (
            client.get(f"/api/v1/profiles/{profile_id}/matches/overview", headers=headers).status_code
            == 423
        )
        assert (
            client.post(
                f"/api/v1/profiles/{profile_id}/matches/recalculate", headers=headers
            ).status_code
            == 423
        )


def test_profile_and_preference_changes_mark_matches_stale(tmp_path, monkeypatch):
    _storage, jobs, _matching = configure(tmp_path, monkeypatch)
    with TestClient(main.app) as client:
        headers, profile_id = seed(client, jobs, job_count=1)
        refreshed = client.post(
            f"/api/v1/profiles/{profile_id}/matches/refresh", headers=headers
        )
        assert refreshed.status_code == 200
        listed = client.get(
            f"/api/v1/profiles/{profile_id}/matches?minimum_score=0&minimum_evidence_coverage=0",
            headers=headers,
        ).json()
        assert isinstance(listed, list)
        assert listed[0]["stale"] is False
        assert listed[0]["explanation_json"]
        explanation = json.loads(listed[0]["explanation_json"])
        assert explanation["disclaimer"] == (
            "Compatibility score, not a hiring probability or guarantee."
        )

        client.patch(
            f"/api/v1/profiles/{profile_id}",
            headers=headers,
            json={"technical_skills": ["Python", "SQL"]},
        )
        stale = client.get(
            f"/api/v1/profiles/{profile_id}/matches?minimum_score=0&minimum_evidence_coverage=0",
            headers=headers,
        ).json()
        assert stale[0]["stale"] is True
        assert "profile_or_evidence_changed" in stale[0]["stale_reasons"]

        client.post(f"/api/v1/profiles/{profile_id}/matches/recalculate", headers=headers)
        client.put(
            f"/api/v1/profiles/{profile_id}/preferences",
            headers=headers,
            json={"desired_roles": ["Engineer"], "workplace_modes": ["onsite"]},
        )
        pref_stale = client.get(
            f"/api/v1/profiles/{profile_id}/matches?stale_only=true&minimum_score=0"
            "&minimum_evidence_coverage=0",
            headers=headers,
        ).json()
        assert pref_stale
        assert pref_stale[0]["stale"] is True
        assert "preferences_changed" in pref_stale[0]["stale_reasons"]


def test_confirmed_fact_change_marks_matches_stale(tmp_path, monkeypatch):
    _storage, jobs, _matching = configure(tmp_path, monkeypatch)
    with TestClient(main.app) as client:
        headers, profile_id = seed(client, jobs, job_count=1)
        client.post(f"/api/v1/profiles/{profile_id}/matches/refresh", headers=headers)
        created = client.post(
            f"/api/v1/profiles/{profile_id}/facts",
            headers=headers,
            json={"fact_type": "skill", "value": {"name": "Rust"}, "source_excerpt": "Rust"},
        )
        assert created.status_code == 201
        fact_id = created.json()["id"]
        listed = client.get(
            f"/api/v1/profiles/{profile_id}/matches?minimum_score=0&minimum_evidence_coverage=0",
            headers=headers,
        ).json()
        assert listed[0]["stale"] is False
        confirmed = client.post(f"/api/v1/facts/{fact_id}/confirm", headers=headers)
        assert confirmed.status_code == 200
        stale = client.get(
            f"/api/v1/profiles/{profile_id}/matches?minimum_score=0&minimum_evidence_coverage=0",
            headers=headers,
        ).json()
        assert stale[0]["stale"] is True
        assert "profile_or_evidence_changed" in stale[0]["stale_reasons"]


def test_batch_recalculate_stale_and_new_jobs_without_ollama(tmp_path, monkeypatch):
    _storage, jobs, matching = configure(tmp_path, monkeypatch)
    with TestClient(main.app) as client:
        headers, profile_id = seed(client, jobs, job_count=1)
        client.post(f"/api/v1/profiles/{profile_id}/matches/refresh", headers=headers)
        source = jobs.list_sources()[0]
        jobs.ingest(source.id, [_job(0), _job(9, title="New Python Role")])
        overview = client.get(
            f"/api/v1/profiles/{profile_id}/matches/overview", headers=headers
        ).json()
        assert overview["new_count"] == 1
        client.patch(
            f"/api/v1/profiles/{profile_id}",
            headers=headers,
            json={"headline": "Updated python engineer"},
        )
        overview = client.get(
            f"/api/v1/profiles/{profile_id}/matches/overview", headers=headers
        ).json()
        assert overview["stale_count"] == 1
        assert overview["new_count"] == 1
        recalculated = client.post(
            f"/api/v1/profiles/{profile_id}/matches/recalculate", headers=headers
        )
        assert recalculated.status_code == 200
        results = recalculated.json()
        assert len(results) == 2
        assert all(item["semantic"]["state"] == "unknown" for item in results)
        assert all(item["score_is_probability"] is False for item in results)
        overview = client.get(
            f"/api/v1/profiles/{profile_id}/matches/overview", headers=headers
        ).json()
        assert overview["stale_count"] == 0
        assert overview["new_count"] == 0
        assert matching.overview_counts(profile_id)["current_count"] == 2


def test_filters_sorting_and_pagination_keep_legacy_list(tmp_path, monkeypatch):
    _storage, jobs, _matching = configure(tmp_path, monkeypatch)
    with TestClient(main.app) as client:
        headers, profile_id = seed(client, jobs, job_count=5)
        client.post(f"/api/v1/profiles/{profile_id}/matches/refresh", headers=headers)
        legacy = client.get(
            f"/api/v1/profiles/{profile_id}/matches?minimum_score=0&minimum_evidence_coverage=0",
            headers=headers,
        ).json()
        assert isinstance(legacy, list)
        assert len(legacy) == 5
        page = client.get(
            f"/api/v1/profiles/{profile_id}/matches?limit=2&offset=0&minimum_score=0"
            "&minimum_evidence_coverage=0",
            headers=headers,
        ).json()
        assert page["total"] == 5
        assert page["limit"] == 2
        assert page["offset"] == 0
        assert page["has_more"] is True
        assert len(page["items"]) == 2
        remote = client.get(
            f"/api/v1/profiles/{profile_id}/matches?remote=true&source=greenhouse"
            "&q=Python&location=Remote&sort=coverage_desc&limit=10&minimum_score=0"
            "&minimum_evidence_coverage=0",
            headers=headers,
        ).json()
        assert remote["total"] >= 1
        assert all(item["workplace_type"] == "remote" for item in remote["items"])
        newest = client.get(
            f"/api/v1/profiles/{profile_id}/matches?sort=newest&limit=5&minimum_score=0"
            "&minimum_evidence_coverage=0",
            headers=headers,
        ).json()
        assert newest["items"]
        blocked = client.get(
            f"/api/v1/profiles/{profile_id}/matches?eligibility=blocked&minimum_score=0"
            "&minimum_evidence_coverage=0",
            headers=headers,
        ).json()
        assert all(item["eligibility_state"] == "blocked" for item in blocked)


def test_recommendations_never_invent_missing_skills(tmp_path, monkeypatch):
    _storage, jobs, _matching = configure(tmp_path, monkeypatch)
    with TestClient(main.app) as client:
        headers, profile_id = seed(client, jobs, job_count=1)
        client.post(f"/api/v1/profiles/{profile_id}/matches/refresh", headers=headers)
        listed = client.get(
            f"/api/v1/profiles/{profile_id}/matches?minimum_score=0&minimum_evidence_coverage=0",
            headers=headers,
        ).json()
        recommendations = listed[0]["recommendations"]
        gaps = json.loads(listed[0]["skill_gaps_json"])
        assert "Rust" in gaps
        joined = " ".join(recommendations["gaps"] + recommendations["next_steps"])
        assert "Rust" in joined
        assert "never invents missing skills" in recommendations["honesty"]
        assert recommendations["invented_skills"] == []
        assert recommendations["disclaimer"] == (
            "Compatibility score, not a hiring probability or guarantee."
        )
        fabricated = build_recommendations(
            {
                "matched_skills": ["Python"],
                "skill_gaps": ["Rust"],
                "hard_constraints": {},
                "eligibility_state": "eligible",
                "title": "Python Engineer",
                "company": "Acme",
            }
        )
        assert "Go" not in json.dumps(fabricated)
        overview = client.get(
            f"/api/v1/profiles/{profile_id}/matches/overview", headers=headers
        ).json()
        assert overview["disclaimer"] == (
            "Compatibility score, not a hiring probability or guarantee."
        )
        assert overview["top_opportunities"]["honesty"]


def test_semantic_recalculate_uses_lock_keep_alive_and_never_auto_pulls(tmp_path, monkeypatch):
    requests: list[str] = []
    active = 0
    maximum = 0

    async def handler(request: httpx.Request):
        nonlocal active, maximum
        requests.append(request.url.path)
        if request.url.path == "/api/tags":
            return httpx.Response(
                200,
                json={"models": [{"name": "nomic-embed-text:latest", "digest": "sha256:local"}]},
            )
        if request.url.path == "/api/pull":
            raise AssertionError("JOBN must never auto-pull embedding models")
        payload = json.loads(request.content)
        assert payload["model"] == "nomic-embed-text:latest"
        assert payload["keep_alive"] == "0"
        active += 1
        maximum = max(maximum, active)
        await asyncio.sleep(0.01)
        active -= 1
        return httpx.Response(200, json={"embeddings": [[0.2, 0.1, 0.3]]})

    embedder = LocalEmbeddingClient(
        "http://127.0.0.1:11434", transport=httpx.MockTransport(handler)
    )
    storage, jobs, matching = configure(tmp_path, monkeypatch, embedder=embedder)
    with TestClient(main.app) as client:
        headers, profile_id = seed(client, jobs, job_count=2)
        response = client.post(
            f"/api/v1/profiles/{profile_id}/matches/recalculate", headers=headers
        )
        assert response.status_code == 200
        assert all(item["semantic"]["state"] == "available" for item in response.json())
        listed = matching.list_matches(profile_id, minimum_score=0, minimum_coverage=0)
        assert listed
        assert storage.unlocked
    assert "/api/pull" not in requests
    assert maximum == 1
    assert LOCAL_MODEL_LOCK.locked() is False


def test_deterministic_fallback_when_embedder_fails(tmp_path, monkeypatch):
    async def handler(request: httpx.Request):
        if request.url.path == "/api/tags":
            return httpx.Response(200, json={"models": []})
        raise AssertionError("Embeddings must not run when the model is absent")

    embedder = LocalEmbeddingClient(
        "http://127.0.0.1:11434", transport=httpx.MockTransport(handler)
    )
    configure(tmp_path, monkeypatch, embedder=embedder)
    jobs = main.job_repository
    with TestClient(main.app) as client:
        headers, profile_id = seed(client, jobs, job_count=1)
        status = client.get("/api/v1/matching/status", headers=headers).json()
        assert status["mode"] == "deterministic"
        assert status["semantic_available"] is False
        refreshed = client.post(
            f"/api/v1/profiles/{profile_id}/matches/refresh", headers=headers
        )
        assert refreshed.status_code == 200
        result = refreshed.json()[0]
        assert result["semantic"]["state"] == "unknown"
        assert result["score_is_probability"] is False
        listed = client.get(
            f"/api/v1/profiles/{profile_id}/matches?minimum_score=0&minimum_evidence_coverage=0",
            headers=headers,
        ).json()
        assert listed[0]["recommendations"]["disclaimer"] == (
            "Compatibility score, not a hiring probability or guarantee."
        )


def test_matching_service_recalculate_scope_skips_current_matches(tmp_path):
    storage = EncryptedStorage(tmp_path)
    storage.unlock()
    matching = MatchingRepository(storage)
    jobs = JobRepository(storage)
    timestamp_profile = {
        "name": "Ada Example",
        "email": "ada@example.com",
        "technical_skills": ["Python"],
    }
    repo = Repository(storage)
    profile = repo.create_profile(ProfileCreate(**timestamp_profile))
    source = jobs.create_source(
        JobSourceCreate(
            source_type=SourceType.greenhouse, label="Acme", source_identifier="acme"
        )
    )
    jobs.ingest(source.id, [_job(1)])
    service = MatchingService(matching)
    first = asyncio.run(service.refresh(profile.id, 10, scope="all"))
    second = asyncio.run(service.refresh(profile.id, 10, scope="stale_or_new"))
    assert len(first) == 1
    assert second == []
    storage.lock()
