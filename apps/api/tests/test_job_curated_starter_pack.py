import json

import httpx
from fastapi.testclient import TestClient

from jobn_api import main
from jobn_api.config import Settings
from jobn_api.job_catalog import STARTER_PACK_SOURCES, classify_job_category
from jobn_api.job_discovery import DiscoveryService
from jobn_api.job_models import NormalizedJob, SourceType
from jobn_api.job_repository import JobRepository
from jobn_api.models import ProfileCreate
from jobn_api.repository import Repository
from jobn_api.storage import EncryptedStorage


def _configure(tmp_path, monkeypatch):
    storage = EncryptedStorage(tmp_path)
    repo = Repository(storage)
    jobs = JobRepository(storage)
    settings = Settings(data_dir=tmp_path)
    service = DiscoveryService(jobs, settings)
    monkeypatch.setattr(main, "storage", storage)
    monkeypatch.setattr(main, "repository", repo)
    monkeypatch.setattr(main, "job_repository", jobs)
    monkeypatch.setattr(main, "discovery", service)
    monkeypatch.setattr(main, "settings", settings)
    return storage, repo, jobs, service


def _mock_ats_transport(captured_requests: list[dict], *, fail_tokens: set[str] | None = None):
    fail_tokens = fail_tokens or set()

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        captured_requests.append(
            {
                "method": request.method,
                "url": url,
                "headers": dict(request.headers),
                "body": request.content.decode("utf-8", errors="ignore"),
            }
        )
        for token in fail_tokens:
            if token in url:
                if token == "timeout-marker":
                    raise httpx.ReadTimeout("simulated timeout")
                return httpx.Response(500, json={"error": "upstream unavailable"})

        if "boards-api.greenhouse.io/v1/boards/" in url:
            board = url.split("/boards/")[1].split("/")[0]
            return httpx.Response(
                200,
                json={
                    "jobs": [
                        {
                            "id": f"gh-{board}-1",
                            "title": f"Senior Engineer at {board.title()}",
                            "content": "<p>Build reliable distributed systems.</p>",
                            "location": {"name": "Remote - Europe"},
                            "departments": [{"name": "Engineering"}],
                            "absolute_url": f"https://boards.greenhouse.io/{board}/jobs/1",
                            "updated_at": "2026-12-20T10:00:00Z",
                        }
                    ]
                },
            )
        if "api.ashbyhq.com/posting-api/job-board/" in url:
            board = url.split("/job-board/")[1].split("?")[0]
            return httpx.Response(
                200,
                json={
                    "jobs": [
                        {
                            "id": f"ashby-{board}-1",
                            "title": f"Product Designer ({board.title()})",
                            "descriptionPlain": "Design accessible developer tools.",
                            "location": "Remote",
                            "workplaceType": "Remote",
                            "employmentType": "FullTime",
                            "department": "Design",
                            "jobUrl": f"https://jobs.ashbyhq.com/{board}/1",
                            "applyUrl": f"https://jobs.ashbyhq.com/{board}/1/application",
                            "publishedAt": "2026-12-20T10:00:00Z",
                        }
                    ]
                },
            )
        if "api.lever.co/v0/postings/" in url:
            board = url.split("/postings/")[1].split("?")[0]
            return httpx.Response(
                200,
                json=[
                    {
                        "id": f"lever-{board}-1",
                        "text": f"Protocol Engineer - {board.title()}",
                        "descriptionPlain": "Work on core services.",
                        "categories": {
                            "location": "Madrid, Spain",
                            "commitment": "Full-time",
                            "team": "Platform",
                        },
                        "workplaceType": "hybrid",
                        "hostedUrl": f"https://jobs.lever.co/{board}/1",
                        "applyUrl": f"https://jobs.lever.co/{board}/1/apply",
                        "createdAt": 1766224800000,
                    }
                ],
            )
        return httpx.Response(404, json={"error": "not found"})

    return httpx.MockTransport(handler)


def test_curated_catalog_and_starter_pack_are_idempotent_and_require_auth(tmp_path, monkeypatch):
    _storage, _repo, _jobs, service = _configure(tmp_path, monkeypatch)
    captured: list[dict] = []
    transport = _mock_ats_transport(captured)
    monkeypatch.setattr(
        service,
        "_client",
        lambda: httpx.AsyncClient(transport=transport, timeout=httpx.Timeout(5)),
    )

    with TestClient(main.app) as client:
        assert client.get("/api/v1/job-sources/curated").status_code == 401
        assert client.post("/api/v1/job-sources/starter-pack").status_code == 401

        token = client.get("/api/session").json()["token"]
        headers = {"X-JOBN-Session": token}

        curated_before = client.get("/api/v1/job-sources/curated", headers=headers).json()
        assert len(curated_before) == len(STARTER_PACK_SOURCES)
        assert {item["category"] for item in curated_before} == {
            "traditional",
            "web3",
        }
        categories_by_label = {item["label"]: item["category"] for item in curated_before}
        assert categories_by_label["GitLab"] == "traditional"
        assert categories_by_label["Remote"] == "traditional"
        assert categories_by_label["Deel"] == "traditional"
        assert all(item["activated"] is False for item in curated_before)

        first = client.post(
            "/api/v1/job-sources/starter-pack",
            headers=headers,
            json={"sync": True},
        )
        assert first.status_code == 200
        payload_1 = first.json()
        assert payload_1["total_sources"] == len(STARTER_PACK_SOURCES)
        assert payload_1["created_sources"] == len(STARTER_PACK_SOURCES)
        assert payload_1["existing_sources"] == 0
        assert payload_1["succeeded_sources"] == len(STARTER_PACK_SOURCES)
        assert payload_1["failed_sources"] == 0
        assert payload_1["total_inserted"] == len(STARTER_PACK_SOURCES)

        # Running a second time must be idempotent: zero new sources and zero duplicate jobs.
        second = client.post(
            "/api/v1/job-sources/starter-pack",
            headers=headers,
            json={"sync": True},
        )
        assert second.status_code == 200
        payload_2 = second.json()
        assert payload_2["created_sources"] == 0
        assert payload_2["existing_sources"] == len(STARTER_PACK_SOURCES)
        assert payload_2["total_inserted"] == 0
        assert payload_2["total_updated"] == len(STARTER_PACK_SOURCES)

        sources = client.get("/api/v1/job-sources", headers=headers).json()
        assert len(sources) == len(STARTER_PACK_SOURCES)

        curated_after = client.get("/api/v1/job-sources/curated", headers=headers).json()
        assert all(item["activated"] is True and item["enabled"] is True for item in curated_after)


def test_starter_pack_isolates_partial_failures_and_never_sends_profile_pii(tmp_path, monkeypatch):
    storage, repo, _jobs, service = _configure(tmp_path, monkeypatch)
    storage.unlock()
    # Create a profile with sensitive PII to verify none of it ever leaves the device during sync.
    repo.create_profile(
        ProfileCreate(
            name="Alicia Secreta",
            email="alicia.private@example.com",
            phone="+34600999888",
            location="Valencia, Spain",
            headline="Staff Rust Engineer",
            summary="Confidential career history for testing privacy isolation.",
            technical_skills=["Rust", "Solana", "TypeScript"],
        )
    )

    captured: list[dict] = []
    # Fail "coinbase" with HTTP 500; all other curated sources must still succeed.
    transport = _mock_ats_transport(captured, fail_tokens={"/boards/coinbase/"})
    monkeypatch.setattr(
        service,
        "_client",
        lambda: httpx.AsyncClient(transport=transport, timeout=httpx.Timeout(5)),
    )

    with TestClient(main.app) as client:
        token = client.get("/api/session").json()["token"]
        headers = {"X-JOBN-Session": token}
        resp = client.post(
            "/api/v1/job-sources/starter-pack",
            headers=headers,
            json={"sync": True},
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["failed_sources"] == 1
        assert data["succeeded_sources"] == len(STARTER_PACK_SOURCES) - 1
        failed = [item for item in data["results"] if item["status"] == "failed"]
        assert len(failed) == 1
        assert failed[0]["label"] == "Coinbase"
        assert failed[0]["error"]

        # Verify all other jobs were persisted cleanly.
        jobs_page = client.get("/api/v1/jobs?limit=50&offset=0", headers=headers).json()
        assert jobs_page["total"] == len(STARTER_PACK_SOURCES) - 1

        # Verify ZERO private profile PII appeared anywhere in outbound requests.
        serialized = json.dumps(captured).casefold()
        for secret in (
            "alicia",
            "alicia.private@example.com",
            "+34600999888",
            "confidential career history",
        ):
            assert secret not in serialized
        assert all(req["method"] == "GET" and req["body"] == "" for req in captured)


def test_jobs_endpoint_exposes_category_filtering_and_single_query_match_score(
    tmp_path, monkeypatch
):
    storage, repo, _jobs, service = _configure(tmp_path, monkeypatch)
    storage.unlock()
    captured: list[dict] = []
    transport = _mock_ats_transport(captured)
    monkeypatch.setattr(
        service,
        "_client",
        lambda: httpx.AsyncClient(transport=transport, timeout=httpx.Timeout(5)),
    )

    profile = repo.create_profile(
        ProfileCreate(
            name="Marco",
            email="marco@example.com",
            headline="Full Stack Engineer",
            technical_skills=["TypeScript", "Python"],
        )
    )

    with TestClient(main.app) as client:
        token = client.get("/api/session").json()["token"]
        headers = {"X-JOBN-Session": token}

        # Sync only web3 and traditional categories.
        resp = client.post(
            "/api/v1/job-sources/starter-pack",
            headers=headers,
            json={"categories": ["web3", "traditional"], "sync": True},
        )
        assert resp.status_code == 200
        assert resp.json()["failed_sources"] == 0

        # Filter by category=web3
        web3_page = client.get(
            "/api/v1/jobs?limit=20&offset=0&category=web3",
            headers=headers,
        ).json()
        assert web3_page["total"] == 3
        assert all(item["category"] == "web3" for item in web3_page["items"])

        # Natural text search matches location ("Madrid")
        madrid_page = client.get(
            "/api/v1/jobs?limit=20&offset=0&text=Madrid",
            headers=headers,
        ).json()
        assert madrid_page["total"] >= 1
        assert all("Madrid" in (item["location"] or "") for item in madrid_page["items"])

        # Insert two real job_matches rows and verify profile_id orders by match_score DESC NULLS LAST.
        target_job_id = web3_page["items"][0]["id"]
        higher_job_id = web3_page["items"][2]["id"]
        with storage.transaction() as conn:
            for mid, jid, score in (
                ("match-test-1", target_job_id, 87.5),
                ("match-test-2", higher_job_id, 94.0),
            ):
                conn.execute(
                    "INSERT INTO job_matches("
                    "id,profile_id,job_id,score,semantic_score,skills_score,experience_score,"
                    "preferences_score,evidence_coverage,eligibility_state,hard_constraints_json,"
                    "matched_skills_json,skill_gaps_json,unknowns_json,explanation_json,"
                    "profile_content_hash,job_content_hash,embedding_model_identity,"
                    "algorithm_version,computed_at"
                    ") VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (
                        mid,
                        profile.id,
                        jid,
                        score,
                        None,
                        90.0,
                        85.0,
                        88.0,
                        80.0,
                        "eligible",
                        "{}",
                        '["TypeScript"]',
                        "[]",
                        "[]",
                        "{}",
                        "p-hash",
                        "j-hash",
                        "deterministic",
                        "m04-v1",
                        "2026-12-26T12:00:00Z",
                    ),
                )

        enriched = client.get(
            f"/api/v1/jobs?limit=20&offset=0&category=web3&profile_id={profile.id}",
            headers=headers,
        ).json()
        ordered_scores = [item["match_score"] for item in enriched["items"]]
        assert ordered_scores == [94.0, 87.5, None]
        assert enriched["items"][0]["id"] == higher_job_id
        assert enriched["items"][1]["id"] == target_job_id
        by_id = {item["id"]: item for item in enriched["items"]}
        assert by_id[target_job_id]["match_score"] == 87.5
        assert by_id[target_job_id]["match_id"] == "match-test-1"
        assert by_id[target_job_id]["match_eligibility_state"] == "eligible"

        # Single job endpoint also supports profile_id enrichment.
        single = client.get(
            f"/api/v1/jobs/{target_job_id}?profile_id={profile.id}",
            headers=headers,
        ).json()
        assert single["match_score"] == 87.5
        assert single["category"] == "web3"


def test_classify_job_category_rules():
    assert (
        classify_job_category(
            title="Frontend Contractor",
            company="Acme",
            employment_type="Contract",
            source_config={"category": "traditional"},
        )
        == "freelance"
    )
    assert (
        classify_job_category(
            title="Rust Engineer",
            company="Superteam",
            source_type=SourceType.superteam,
        )
        == "web3"
    )
    assert (
        classify_job_category(
            title="Smart Contract Security Engineer",
            company="Protocol Labs",
        )
        == "web3"
    )
    assert (
        classify_job_category(
            title="Backend Software Engineer",
            company="Acme Corp",
        )
        == "traditional"
    )
    # Keep NormalizedJob import exercised for completeness
    assert NormalizedJob(
        external_id="1",
        title="Engineer",
        company="Acme",
        provenance_state="direct_ats_verified",
        payload_hash="h",
    ).title == "Engineer"
