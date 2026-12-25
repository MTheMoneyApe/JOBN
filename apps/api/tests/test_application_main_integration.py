import hashlib
import json

import httpx
from fastapi.testclient import TestClient

from jobn_api import (
    embedding_client,
    local_ai_runtime,
    local_application_client,
    local_document_client,
    main,
)
from jobn_api.application_repository import ApplicationRepository
from jobn_api.document_evidence import (
    collect_candidate_evidence,
    collect_job_requirements,
)
from jobn_api.document_repository import DocumentRepository
from jobn_api.job_repository import JobRepository
from jobn_api.local_application_client import (
    DEFAULT_APPLICATION_MODEL,
    LocalApplicationClient,
    validate_loopback_ollama_url,
)
from jobn_api.matching_repository import MatchingRepository
from jobn_api.repository import Repository
from jobn_api.storage import EncryptedStorage

EXPECTED_M06_OPENAPI_PATHS: dict[str, set[str]] = {
    "/api/v1/profiles/{profile_id}/jobs/{job_id}/applications": {"post"},
    "/api/v1/profiles/{profile_id}/applications": {"get"},
    "/api/v1/applications/{application_id}": {"get"},
    "/api/v1/applications/{application_id}/questions": {"post"},
    "/api/v1/applications/{application_id}/questions/import": {"post"},
    "/api/v1/applications/{application_id}/questions/{question_id}": {"patch"},
    "/api/v1/applications/{application_id}/suggest-answers": {"post"},
    "/api/v1/applications/{application_id}/questions/{question_id}/answer": {"patch"},
    "/api/v1/applications/{application_id}/questions/{question_id}/confirm": {"post"},
    "/api/v1/applications/{application_id}/check-staleness": {"post"},
    "/api/v1/applications/{application_id}/readiness": {"get"},
    "/api/v1/applications/{application_id}/prepare-review": {"post"},
    "/api/v1/applications/{application_id}/approve": {"post"},
    "/api/v1/applications/{application_id}/mark-opened": {"post"},
    "/api/v1/applications/{application_id}/mark-submitted": {"post"},
    "/api/v1/applications/{application_id}/withdraw": {"post"},
}


def _wire_isolated_main_storage(tmp_path, monkeypatch, *, unavailable_hosts: list[str] | None = None):
    encrypted_storage = EncryptedStorage(tmp_path)
    monkeypatch.setattr(main, "storage", encrypted_storage)
    monkeypatch.setattr(main, "repository", Repository(encrypted_storage))
    monkeypatch.setattr(main, "job_repository", JobRepository(encrypted_storage))
    monkeypatch.setattr(main.matching_service, "repository", MatchingRepository(encrypted_storage))
    monkeypatch.setattr(main.matching_service, "embedder", None)
    monkeypatch.setattr(main.document_service, "storage", encrypted_storage)
    monkeypatch.setattr(main.document_service, "repository", DocumentRepository(encrypted_storage))
    monkeypatch.setattr(main.application_service, "storage", encrypted_storage)
    monkeypatch.setattr(
        main.application_service, "repository", ApplicationRepository(encrypted_storage)
    )

    def unavailable_handler(request: httpx.Request) -> httpx.Response:
        if unavailable_hosts is not None:
            unavailable_hosts.append(str(request.url.host))
        raise httpx.ConnectError("local ollama offline")

    monkeypatch.setattr(
        main.application_service,
        "local_client",
        LocalApplicationClient(
            main.settings.ollama_url,
            model=DEFAULT_APPLICATION_MODEL,
            transport=httpx.MockTransport(unavailable_handler),
        ),
    )
    return encrypted_storage


def _insert_job(
    storage: EncryptedStorage,
    *,
    job_id: str,
    title: str = "Systems Engineer",
    company: str = "CloudScale",
    description: str | None = "Build Rust and Python services.",
    location: str | None = "Remote",
    workplace_type: str | None = "remote",
    employment_type: str | None = "full_time",
    department: str | None = "Infrastructure",
    application_url: str | None = "https://careers.cloudscale.example/apply/42",
    status: str = "open",
    content_hash: str | None = None,
) -> str:
    ts = "2026-11-28T00:00:00+00:00"
    resolved_hash = content_hash or hashlib.sha256(f"{job_id}:{title}:{description}".encode()).hexdigest()
    with storage.transaction() as tx:
        tx.execute(
            "INSERT INTO jobs(id,title,company,description,location,workplace_type,"
            "employment_type,department,application_url,status,content_hash,"
            "provenance_state,first_seen,last_seen,last_verified,created_at,updated_at) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                job_id,
                title,
                company,
                description,
                location,
                workplace_type,
                employment_type,
                department,
                application_url,
                status,
                resolved_hash,
                "direct_ats_verified",
                ts,
                ts,
                ts,
                ts,
                ts,
            ),
        )
    return resolved_hash


def test_main_app_wires_shared_storage_ollama_url_lock_and_real_openapi():
    # 1. Shared global storage and configured loopback Ollama URL
    assert main.application_service.storage is main.storage
    assert main.application_service.repository.storage is main.storage
    assert main.application_service.local_client is not None
    assert main.application_service.local_client.base_url == validate_loopback_ollama_url(
        main.settings.ollama_url
    )
    assert main.application_service.local_client.model == DEFAULT_APPLICATION_MODEL

    # 2. Shared LOCAL_MODEL_LOCK across M04, M05, and M06
    assert local_application_client.LOCAL_MODEL_LOCK is local_ai_runtime.LOCAL_MODEL_LOCK
    assert local_document_client.LOCAL_MODEL_LOCK is local_ai_runtime.LOCAL_MODEL_LOCK
    assert embedding_client.LOCAL_MODEL_LOCK is local_ai_runtime.LOCAL_MODEL_LOCK

    # 3. Real main.app OpenAPI contains all 16 M06 routes + existing M01-M05 routes
    schema = main.app.openapi()
    paths = schema["paths"]

    for path, expected_methods in EXPECTED_M06_OPENAPI_PATHS.items():
        assert path in paths, f"Missing M06 path in main.app OpenAPI: {path}"
        actual_methods = set(paths[path].keys())
        assert expected_methods <= actual_methods, (
            f"Method mismatch on {path}: expected {expected_methods}, got {actual_methods}"
        )

    # Existing M01-M05 routes preserved without collision
    for existing_path in (
        "/health",
        "/api/session",
        "/api/status",
        "/api/v1/storage/status",
        "/api/v1/profiles",
        "/api/v1/jobs",
        "/api/v1/matching/status",
        "/api/v1/profiles/{profile_id}/jobs/{job_id}/documents/generate",
        "/api/v1/documents/{document_id}/approve",
        "/api/v1/documents/{document_id}/export/{export_format}",
    ):
        assert existing_path in paths, f"Existing route missing from main.app OpenAPI: {existing_path}"

    # 4. Forbidden submission/automation routes MUST NOT exist.
    # Application packets themselves cannot be deleted. M16 allows confirmed note deletion only.
    for path, methods in paths.items():
        if path == "/api/v1/applications/{application_id}":
            assert "delete" not in methods, f"DELETE must not exist on {path}"
        if "/applications" in path and "delete" in methods:
            assert path == "/api/v1/applications/{application_id}/notes/{note_id}", (
                f"Unexpected DELETE route on {path}"
            )
        assert not path.endswith("/submit")
        assert "auto-apply" not in path
        assert "autofill" not in path
        assert "captcha" not in path
        assert "login" not in path
        assert "send-email" not in path
        assert "follow-up-email" not in path


def test_m05_document_hash_bridge_parity_with_protected_m05(tmp_path):
    """
    Verify exact parity between ApplicationRepository's M05 compatibility hash helpers
    and protected M05 `collect_candidate_evidence` / `collect_job_requirements` on the
    exact same SQLCipher fixture, while confirming M06's own application-packet hash
    stays independent and continues tracking M06-specific fields (portfolio/links).
    """
    storage = EncryptedStorage(tmp_path)
    storage.unlock()
    app_repo = ApplicationRepository(storage)
    ts = "2026-11-28T00:00:00+00:00"
    profile_id = "prof-parity-1"

    rich_profile = {
        "name": "  Elena Parity  ",
        "email": " elena@parity.example ",
        "phone": "   ",
        "location": " Madrid, Spain ",
        "headline": "Staff Systems Engineer",
        "summary": "Builds encrypted local-first services.",
        "portfolio": "https://elena-parity.dev",
        "professional_links": ["https://github.com/elena-parity"],
        "technical_skills": ["Rust", "  Python ", "PostgreSQL"],
        "nontechnical_skills": ["Technical Writing", "Mentorship"],
        "work_experience": [
            {
                "employer": "CoreDB",
                "title": "Staff Engineer",
                "start_date": "2021-01",
                "end_date": "2026-01",
                "description": "Built Rust storage engine.",
            }
        ],
        "education": [
            {"institution": "UPM", "credential": "BSc", "field_of_study": "CS"}
        ],
        "certifications": [{"name": "CKAD", "issuer": "CNCF"}],
        "languages": [{"name": "Spanish", "proficiency": "native"}],
        "projects": [{"name": "FastKV", "description": "Raft KV store"}],
        "freelance_experience": "Independent distributed systems consulting",
        "web3_experience": "Built Solana Anchor indexers",
    }

    with storage.transaction() as tx:
        tx.execute(
            "INSERT INTO profiles(id,payload,profile_uuid,data_json,created_at,updated_at) "
            "VALUES(?,?,?,?,?,?)",
            (1, b"enc-parity", profile_id, json.dumps(rich_profile), ts, ts),
        )
        tx.execute(
            "INSERT INTO master_resumes(id,profile_id,file_name,media_type,sha256,original,"
            "extracted_text,extractable,is_active,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,1,?,?)",
            ("res-p1", profile_id, "cv.pdf", "application/pdf", "sha-p1", b"%PDF", "Text", 1, ts, ts),
        )
        for fid, ftype, val, excerpt, rstate in (
            ("f-conf-b", "skill", {"name": "Rust", "years": 6}, "Excerpt B", "confirmed"),
            ("f-conf-a", "certification", {"name": "CKAD"}, "Excerpt A", "confirmed"),
            ("f-pend", "skill", {"name": "Kubernetes"}, "Pending K8s", "pending"),
            ("f-rej", "skill", {"name": "COBOL"}, "Rejected COBOL", "rejected"),
        ):
            tx.execute(
                "INSERT INTO resume_facts(id,profile_id,fact_type,value_json,source_resume_id,"
                "source_excerpt,extraction_method,review_state,created_at,updated_at) "
                "VALUES(?,?,?,?,?,?,?,?,?,?)",
                (fid, profile_id, ftype, json.dumps(val), "res-p1", excerpt, "deterministic", rstate, ts, ts),
            )

    job_full = "job-parity-full"
    job_sparse = "job-parity-sparse"
    _insert_job(
        storage,
        job_id=job_full,
        title="Staff Rust Engineer",
        company="CloudScale",
        description="Build Rust services.",
        location="Remote",
        workplace_type="remote",
        employment_type="full_time",
        department="Core Infra",
    )
    _insert_job(
        storage,
        job_id=job_sparse,
        title="Backend Engineer",
        company="SparseCo",
        description=None,
        location=None,
        workplace_type=None,
        employment_type=None,
        department=None,
    )

    m05_cand = collect_candidate_evidence(storage, profile_id)
    m05_job_full = collect_job_requirements(storage, job_full, m05_cand)
    m05_job_sparse = collect_job_requirements(storage, job_sparse, m05_cand)

    with storage.transaction() as tx:
        bridge_profile_hash = app_repo._compute_m05_document_profile_hash(tx, profile_id)
        bridge_job_full_hash = app_repo._compute_m05_document_job_hash(tx, job_full)
        bridge_job_sparse_hash = app_repo._compute_m05_document_job_hash(tx, job_sparse)
        m06_profile_hash_before = app_repo._compute_current_profile_hash(tx, profile_id)

    # Exact parity against protected M05 functions
    assert bridge_profile_hash == m05_cand.source_profile_hash
    assert bridge_job_full_hash == m05_job_full.source_job_hash
    assert bridge_job_sparse_hash == m05_job_sparse.source_job_hash

    # M06 packet profile hash remains distinct from M05 document profile hash
    assert m06_profile_hash_before != bridge_profile_hash

    # Updating ONLY M06-only fields (portfolio / professional_links) changes M06 hash, NOT M05 hash
    rich_profile["portfolio"] = "https://elena-updated.dev"
    rich_profile["professional_links"] = ["https://github.com/elena-updated"]
    with storage.transaction() as tx:
        tx.execute(
            "UPDATE profiles SET data_json=?, updated_at=? WHERE profile_uuid=?",
            (json.dumps(rich_profile), ts, profile_id),
        )
        m06_profile_hash_after = app_repo._compute_current_profile_hash(tx, profile_id)
        bridge_profile_hash_after = app_repo._compute_m05_document_profile_hash(tx, profile_id)

    assert m06_profile_hash_after != m06_profile_hash_before
    assert bridge_profile_hash_after == bridge_profile_hash == collect_candidate_evidence(
        storage, profile_id
    ).source_profile_hash
    storage.lock()


def test_application_routes_integrated_into_main_app_security_storage_and_lifecycle(
    tmp_path, monkeypatch
):
    recorded_hosts: list[str] = []
    encrypted_storage = _wire_isolated_main_storage(
        tmp_path, monkeypatch, unavailable_hosts=recorded_hosts
    )

    with TestClient(main.app) as client:
        # Startup succeeds even while Ollama is unavailable
        assert client.get("/health").json() == {"status": "ok"}

        # Missing & invalid X-JOBN-Session -> 401
        assert client.get("/api/v1/profiles/any/applications").status_code == 401
        assert (
            client.get(
                "/api/v1/applications/any",
                headers={"X-JOBN-Session": "invalid-token"},
            ).status_code
            == 401
        )

        session = client.get("/api/session").json()["token"]
        headers = {"X-JOBN-Session": session}

        # Existing M01-M05 routes keep working
        assert client.get("/api/v1/profiles", headers=headers).status_code == 200
        assert client.get("/api/v1/jobs", headers=headers).status_code == 200
        assert client.get("/api/v1/matching/status", headers=headers).status_code == 200

        # Real storage lock -> 423 on M06 routes, then unlock restores access
        assert client.post("/api/v1/storage/lock", headers=headers).status_code == 200
        assert client.get("/api/v1/profiles/any/applications", headers=headers).status_code == 423
        assert client.post("/api/v1/storage/unlock", headers=headers).status_code == 200

        # Sanitized 404 with Cache-Control: no-store and no PII/ID leakage
        secret_id = "missing-secret-application-id-999"
        r_404 = client.get(f"/api/v1/applications/{secret_id}", headers=headers)
        assert r_404.status_code == 404
        assert r_404.headers.get("cache-control") == "no-store"
        assert secret_id not in r_404.text
        assert r_404.json()["detail"]["error"]["code"] == "not_found"

        # Forbidden routes absent in main.app
        assert client.delete("/api/v1/applications/any", headers=headers).status_code == 405
        for forbidden in (
            "/api/v1/applications/any/submit",
            "/api/v1/applications/any/auto-apply",
            "/api/v1/applications/any/autofill",
            "/api/v1/applications/any/captcha",
            "/api/v1/applications/any/login",
        ):
            assert client.post(forbidden, json={}, headers=headers).status_code == 404

        # 1. Create real M02 profile + confirmed fact
        prof_res = client.post(
            "/api/v1/profiles",
            json={
                "name": "Alice Integrated",
                "email": "alice@example.com",
                "headline": "Systems Engineer",
                "summary": "Distributed systems in Rust and Python.",
                "portfolio": "https://alice.dev",
                "professional_links": ["https://github.com/alice-sys"],
                "technical_skills": ["Rust", "Python"],
            },
            headers=headers,
        )
        assert prof_res.status_code == 201
        profile_id = prof_res.json()["id"]

        fact_res = client.post(
            f"/api/v1/profiles/{profile_id}/facts",
            json={
                "fact_type": "skill",
                "value": {"name": "Rust", "years": 5},
                "source_excerpt": "5 years production Rust",
            },
            headers=headers,
        )
        assert fact_res.status_code == 201
        fact_id = fact_res.json()["id"]
        assert client.post(f"/api/v1/facts/{fact_id}/confirm", headers=headers).status_code == 200

        # 2. Seed real open M03 job
        job_id = "job-m06-main-int-1"
        _insert_job(encrypted_storage, job_id=job_id)

        # 3-4. Generate & approve BOTH real M05 resume and real M05 cover letter
        res_gen = client.post(
            f"/api/v1/profiles/{profile_id}/jobs/{job_id}/documents/generate",
            json={"document_type": "resume", "use_ai": False},
            headers=headers,
        )
        assert res_gen.status_code == 201
        resume_id = res_gen.json()["document"]["id"]
        assert client.post(f"/api/v1/documents/{resume_id}/approve", headers=headers).status_code == 200

        cl_gen = client.post(
            f"/api/v1/profiles/{profile_id}/jobs/{job_id}/documents/generate",
            json={"document_type": "cover_letter", "use_ai": False},
            headers=headers,
        )
        assert cl_gen.status_code == 201
        cover_letter_id = cl_gen.json()["document"]["id"]
        assert (
            client.post(f"/api/v1/documents/{cover_letter_id}/approve", headers=headers).status_code
            == 200
        )

        # 5-6. Create M06 packet using REAL approved M05 resume + cover letter -> 201 Created
        app_res = client.post(
            f"/api/v1/profiles/{profile_id}/jobs/{job_id}/applications",
            json={
                "resume_document_id": resume_id,
                "cover_letter_document_id": cover_letter_id,
            },
            headers=headers,
        )
        assert app_res.status_code == 201
        assert app_res.headers.get("cache-control") == "no-store"
        app_body = app_res.json()
        app_id = app_body["id"]
        assert app_body["profile_id"] == profile_id
        assert app_body["job_id"] == job_id
        assert app_body["resume_document_id"] == resume_id
        assert app_body["cover_letter_document_id"] == cover_letter_id
        assert app_body["submission_mode"] == "manual_only"
        assert app_body["state"] == "draft"

        # Immediately check staleness -> MUST be fresh (no false positive from M05/M06 hash bridge)
        stale_now = client.post(
            f"/api/v1/applications/{app_id}/check-staleness",
            headers=headers,
        )
        assert stale_now.status_code == 200
        assert stale_now.headers.get("cache-control") == "no-store"
        stale_json = stale_now.json()
        assert stale_json["is_stale"] is False
        assert stale_json["profile_stale"] is False
        assert stale_json["job_stale"] is False
        assert stale_json["resume_stale"] is False
        assert stale_json["cover_letter_stale"] is False
        assert stale_json["provenance_stale"] is False

        # Add motivation question and run suggest-answers with use_ai=True while Ollama is offline
        # -> clean deterministic fallback (200, NOT 503, NOT assisted)
        q_res = client.post(
            f"/api/v1/applications/{app_id}/questions",
            json={"prompt": "Why are you interested in this role?", "required": True},
            headers=headers,
        )
        assert q_res.status_code == 201

        sug_res = client.post(
            f"/api/v1/applications/{app_id}/suggest-answers",
            json={"use_ai": True},
            headers=headers,
        )
        assert sug_res.status_code == 200
        assert sug_res.headers.get("cache-control") == "no-store"
        assert sug_res.json()["assisted_status"] == "deterministic_fallback"
        assert sug_res.json()["generation_mode"] == "deterministic"

        # Prepare review -> Approve (local only) -> Mark opened (!= submitted) -> Mark submitted
        assert client.post(f"/api/v1/applications/{app_id}/prepare-review", headers=headers).status_code == 200

        appr_res = client.post(
            f"/api/v1/applications/{app_id}/approve",
            json={"explicit_confirmation": True},
            headers=headers,
        )
        assert appr_res.status_code == 200
        assert appr_res.json()["state"] == "approved"
        assert appr_res.json()["is_locally_approved"] is True
        assert appr_res.json()["is_manually_submitted"] is False
        assert appr_res.json()["submitted_at"] is None

        open_res = client.post(
            f"/api/v1/applications/{app_id}/mark-opened",
            json={"explicit_confirmation": True},
            headers=headers,
        )
        assert open_res.status_code == 200
        assert open_res.json()["state"] == "opened_external"
        assert open_res.json()["opened_external_at"] is not None
        assert open_res.json()["submitted_at"] is None
        assert open_res.json()["is_manually_submitted"] is False

        sub_res = client.post(
            f"/api/v1/applications/{app_id}/mark-submitted",
            json={"explicit_confirmation": True},
            headers=headers,
        )
        assert sub_res.status_code == 200
        assert sub_res.json()["state"] == "submitted"
        assert sub_res.json()["submitted_at"] is not None
        assert sub_res.json()["is_manually_submitted"] is True

        # Zero outbound employer HTTP requests occurred (only loopback Ollama tags check)
        assert all(host == "127.0.0.1" for host in recorded_hosts)


def test_real_m05_to_m06_staleness_and_cross_entity_regressions(tmp_path, monkeypatch):
    """
    Verify real M05 -> M06 staleness detection across:
    - Case A: material profile update (M05 docs + M06 packet both go stale; approved-but-stale M05 doc rejected)
    - Case B: material job update (both with and without jobs.content_hash change; zero false negatives)
    - Case C: M06-only field update (portfolio/professional_links invalidates M06 packet independently)
    - Cross-profile, cross-job, unapproved draft, and stale cover-letter attachment rejections.
    """
    encrypted_storage = _wire_isolated_main_storage(tmp_path, monkeypatch)

    with TestClient(main.app) as client:
        session = client.get("/api/session").json()["token"]
        headers = {"X-JOBN-Session": session}

        # Two distinct real profiles and two distinct open jobs
        prof_a = client.post(
            "/api/v1/profiles",
            json={
                "name": "Alice Staleness",
                "email": "alice.stale@example.com",
                "headline": "Systems Engineer",
                "summary": "Distributed systems in Rust.",
                "portfolio": "https://alice-v1.dev",
                "professional_links": ["https://github.com/alice-v1"],
                "technical_skills": ["Rust", "Python"],
            },
            headers=headers,
        ).json()["id"]
        prof_b = client.post(
            "/api/v1/profiles",
            json={
                "name": "Bob Other",
                "email": "bob.other@example.com",
                "headline": "Data Engineer",
                "technical_skills": ["SQL"],
            },
            headers=headers,
        ).json()["id"]

        job_1 = "job-m06-stale-1"
        job_2 = "job-m06-stale-2"
        _insert_job(encrypted_storage, job_id=job_1, title="Rust Engineer", description="Build Rust systems.")
        _insert_job(encrypted_storage, job_id=job_2, title="Python Engineer", description="Build Python APIs.")

        # Generate draft (unapproved) + approved resume/cover for (prof_a, job_1), plus other-job & other-profile resumes
        draft_resume_id = client.post(
            f"/api/v1/profiles/{prof_a}/jobs/{job_1}/documents/generate",
            json={"document_type": "resume", "use_ai": False},
            headers=headers,
        ).json()["document"]["id"]
        # Draft resume must be rejected before approval -> 409
        assert (
            client.post(
                f"/api/v1/profiles/{prof_a}/jobs/{job_1}/applications",
                json={"resume_document_id": draft_resume_id},
                headers=headers,
            ).status_code
            == 409
        )

        # Approve (prof_a, job_1) resume & cover letter
        assert client.post(f"/api/v1/documents/{draft_resume_id}/approve", headers=headers).status_code == 200
        resume_a1 = draft_resume_id

        cover_a1 = client.post(
            f"/api/v1/profiles/{prof_a}/jobs/{job_1}/documents/generate",
            json={"document_type": "cover_letter", "use_ai": False},
            headers=headers,
        ).json()["document"]["id"]
        assert client.post(f"/api/v1/documents/{cover_a1}/approve", headers=headers).status_code == 200

        # Other-job approved resume (prof_a, job_2) -> rejected for job_1 (409)
        resume_a2 = client.post(
            f"/api/v1/profiles/{prof_a}/jobs/{job_2}/documents/generate",
            json={"document_type": "resume", "use_ai": False},
            headers=headers,
        ).json()["document"]["id"]
        assert client.post(f"/api/v1/documents/{resume_a2}/approve", headers=headers).status_code == 200
        assert (
            client.post(
                f"/api/v1/profiles/{prof_a}/jobs/{job_1}/applications",
                json={"resume_document_id": resume_a2},
                headers=headers,
            ).status_code
            == 409
        )

        # Other-profile approved resume (prof_b, job_1) -> rejected for prof_a (409)
        resume_b1 = client.post(
            f"/api/v1/profiles/{prof_b}/jobs/{job_1}/documents/generate",
            json={"document_type": "resume", "use_ai": False},
            headers=headers,
        ).json()["document"]["id"]
        assert client.post(f"/api/v1/documents/{resume_b1}/approve", headers=headers).status_code == 200
        assert (
            client.post(
                f"/api/v1/profiles/{prof_a}/jobs/{job_1}/applications",
                json={"resume_document_id": resume_b1},
                headers=headers,
            ).status_code
            == 409
        )

        # Case C: M06-only field (portfolio/professional_links) change invalidates M06 packet independently
        app_c = client.post(
            f"/api/v1/profiles/{prof_a}/jobs/{job_1}/applications",
            json={"resume_document_id": resume_a1, "cover_letter_document_id": cover_a1},
            headers=headers,
        )
        assert app_c.status_code == 201
        app_c_id = app_c.json()["id"]
        assert (
            client.post(f"/api/v1/applications/{app_c_id}/check-staleness", headers=headers).json()["is_stale"]
            is False
        )
        assert (
            client.patch(
                f"/api/v1/profiles/{prof_a}",
                json={
                    "portfolio": "https://alice-v2.dev",
                    "professional_links": ["https://github.com/alice-v2"],
                },
                headers=headers,
            ).status_code
            == 200
        )
        stale_c = client.post(
            f"/api/v1/applications/{app_c_id}/check-staleness", headers=headers
        ).json()
        assert stale_c["is_stale"] is True
        assert stale_c["profile_stale"] is True
        assert "source_profile_changed" in stale_c["reasons"]
        # M05 resume/cover remain fresh because M05 does not include portfolio/professional_links
        assert stale_c["resume_stale"] is False
        assert stale_c["cover_letter_stale"] is False

        # Case A: Material profile change invalidates BOTH M06 packet and attached M05 resume + cover letter,
        # and prevents attaching still-'approved' but stale M05 resume/cover letter to a new application.
        app_a = client.post(
            f"/api/v1/profiles/{prof_a}/jobs/{job_1}/applications",
            json={"resume_document_id": resume_a1, "cover_letter_document_id": cover_a1},
            headers=headers,
        )
        assert app_a.status_code == 201
        app_a_id = app_a.json()["id"]
        assert (
            client.patch(
                f"/api/v1/profiles/{prof_a}",
                json={"summary": "Updated distributed systems and PostgreSQL architecture."},
                headers=headers,
            ).status_code
            == 200
        )
        stale_a = client.post(
            f"/api/v1/applications/{app_a_id}/check-staleness", headers=headers
        ).json()
        assert stale_a["is_stale"] is True
        assert stale_a["profile_stale"] is True
        assert stale_a["resume_stale"] is True
        assert stale_a["cover_letter_stale"] is True
        assert "source_profile_changed" in stale_a["reasons"]
        assert "resume_source_hashes_stale" in stale_a["reasons"]
        assert "cover_letter_source_hashes_stale" in stale_a["reasons"]

        # M06 must reject attaching stale-hash M05 resume even though document_drafts.state is still 'approved'
        assert (
            client.post(
                f"/api/v1/profiles/{prof_a}/jobs/{job_1}/applications",
                json={"resume_document_id": resume_a1},
                headers=headers,
            ).status_code
            == 409
        )

        # Regenerate & approve fresh resume ONLY, try pairing with stale cover_a1 -> rejected 409
        fresh_resume_a1 = client.post(
            f"/api/v1/profiles/{prof_a}/jobs/{job_1}/documents/generate",
            json={"document_type": "resume", "use_ai": False},
            headers=headers,
        ).json()["document"]["id"]
        assert client.post(f"/api/v1/documents/{fresh_resume_a1}/approve", headers=headers).status_code == 200
        assert (
            client.post(
                f"/api/v1/profiles/{prof_a}/jobs/{job_1}/applications",
                json={
                    "resume_document_id": fresh_resume_a1,
                    "cover_letter_document_id": cover_a1,
                },
                headers=headers,
            ).status_code
            == 409
        )

        # Case B: Material job change triggers staleness (both M05 document hash and M06 job content_hash)
        app_b = client.post(
            f"/api/v1/profiles/{prof_a}/jobs/{job_1}/applications",
            json={"resume_document_id": fresh_resume_a1},
            headers=headers,
        )
        assert app_b.status_code == 201
        app_b_id = app_b.json()["id"]
        assert (
            client.post(f"/api/v1/applications/{app_b_id}/check-staleness", headers=headers).json()["is_stale"]
            is False
        )

        # B.1: Mutate job description WITHOUT mutating content_hash -> M05 document staleness still catches it
        with encrypted_storage.transaction() as tx:
            tx.execute(
                "UPDATE jobs SET description=? WHERE id=?",
                ("Updated Rust + distributed storage requirements.", job_1),
            )
        stale_b1 = client.post(
            f"/api/v1/applications/{app_b_id}/check-staleness", headers=headers
        ).json()
        assert stale_b1["is_stale"] is True
        assert stale_b1["resume_stale"] is True
        assert "resume_source_hashes_stale" in stale_b1["reasons"]

        # B.2: Also mutate jobs.content_hash -> BOTH job_stale and resume_stale are detected
        new_job_hash = hashlib.sha256(b"job-m06-stale-1-v2").hexdigest()
        with encrypted_storage.transaction() as tx:
            tx.execute("UPDATE jobs SET content_hash=? WHERE id=?", (new_job_hash, job_1))
        stale_b2 = client.post(
            f"/api/v1/applications/{app_b_id}/check-staleness", headers=headers
        ).json()
        assert stale_b2["is_stale"] is True
        assert stale_b2["job_stale"] is True
        assert stale_b2["resume_stale"] is True
        assert "source_job_changed" in stale_b2["reasons"]
        assert "resume_source_hashes_stale" in stale_b2["reasons"]
