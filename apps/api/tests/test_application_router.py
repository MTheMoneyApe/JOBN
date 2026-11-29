import hashlib
import json
import secrets
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi import Depends, FastAPI, Header, HTTPException, status
from fastapi.testclient import TestClient

from jobn_api.application_models import (
    AnswerGenerationMode,
    AnswerStatus,
    ApplicationState,
    QuestionSensitivity,
    SubmissionMode,
)
from jobn_api.application_router import create_application_router
from jobn_api.application_service import ApplicationService
from jobn_api.document_evidence import (
    collect_candidate_evidence,
    collect_job_requirements,
)
from jobn_api.document_models import (
    CreateDocumentDraftRequest,
    DocumentType,
    GenerationMode,
)
from jobn_api.document_repository import DocumentRepository
from jobn_api.local_application_client import (
    DEFAULT_APPLICATION_MODEL,
    LocalApplicationClient,
)
from jobn_api.storage import EncryptedStorage

TEST_SESSION_TOKEN = "test-isolated-m06-session-token"


def _make_mock_qwen(
    *,
    response_payload: dict[str, Any] | str | None = None,
    model_installed: bool = True,
    raise_on_tags: Exception | None = None,
    recorded_hosts: list[str] | None = None,
) -> LocalApplicationClient:
    def handler(request: httpx.Request) -> httpx.Response:
        if recorded_hosts is not None:
            recorded_hosts.append(str(request.url.host))
        if request.url.path == "/api/tags":
            if raise_on_tags is not None:
                raise raise_on_tags
            models = [{"name": DEFAULT_APPLICATION_MODEL}] if model_installed else []
            return httpx.Response(200, json={"models": models})
        if request.url.path == "/api/generate":
            if isinstance(response_payload, str):
                return httpx.Response(200, json={"response": response_payload})
            return httpx.Response(
                200,
                json={"response": json.dumps(response_payload or {"proposals": []})},
            )
        return httpx.Response(404)

    return LocalApplicationClient(
        "http://127.0.0.1:11434",
        model=DEFAULT_APPLICATION_MODEL,
        transport=httpx.MockTransport(handler),
    )


def _compute_profile_hash(conn, profile_id: str) -> str:
    prof_row = conn.execute(
        "SELECT data_json FROM profiles WHERE profile_uuid=?", (profile_id,)
    ).fetchone()
    facts = conn.execute(
        "SELECT fact_type, value_json, source_excerpt FROM resume_facts "
        "WHERE profile_id=? AND review_state='confirmed' ORDER BY id",
        (profile_id,),
    ).fetchall()
    data = json.loads(prof_row["data_json"])
    confirmed_facts = [
        {
            "fact_type": item["fact_type"],
            "value": json.loads(item["value_json"]),
            "source_excerpt": item["source_excerpt"],
        }
        for item in facts
    ]
    canonical = json.dumps(
        {**data, "confirmed_facts": confirmed_facts},
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _create_doc(
    doc_repo: DocumentRepository,
    *,
    profile_id: str,
    job_id: str,
    match_id: str | None,
    document_type: DocumentType,
    profile_hash: str,
    job_hash: str,
    plain_text: str,
    approve: bool = True,
) -> str:
    draft = doc_repo.create_document_draft(
        CreateDocumentDraftRequest(
            profile_id=profile_id,
            job_id=job_id,
            match_id=match_id,
            document_type=document_type,
            generation_mode=GenerationMode.deterministic,
            source_profile_hash=profile_hash,
            source_job_hash=job_hash,
            title=f"Tailored {document_type.value}",
            content_json={"sections": [{"title": "Summary", "body": plain_text}]},
            plain_text=plain_text,
            claims=[],
            diffs=[],
        )
    )
    if approve:
        doc_repo.approve_document(draft.id)
    return draft.id


def _seed_storage(storage: EncryptedStorage) -> dict[str, str]:
    conn = storage.unlock()
    ts = "2026-11-28T00:00:00+00:00"

    profile_a = "prof-m06-router-a"
    profile_b = "prof-m06-router-b"

    profile_a_data = {
        "name": "Alice Engineer",
        "email": "alice@example.local",
        "phone": "+1-555-0100",
        "location": "San Francisco, CA",
        "headline": "Systems Software Engineer",
        "summary": "Systems engineer focused on reliable distributed storage.",
        "technical_skills": ["Rust", "Python", "PostgreSQL"],
        "nontechnical_skills": ["Technical Writing"],
        "work_experience": [
            {
                "employer": "TechCorp",
                "title": "Systems Engineer",
                "start_date": "2021-01-01",
                "end_date": "2024-01-01",
                "description": "Built distributed key-value storage engine in Rust.",
            }
        ],
        "education": [
            {
                "institution": "State University",
                "credential": "B.S.",
                "field_of_study": "Computer Science",
            }
        ],
        "certifications": [],
        "languages": [{"name": "English", "proficiency": "native"}],
        "projects": [
            {
                "name": "FastKV",
                "description": "Open source Raft-based distributed store in Rust.",
            }
        ],
    }
    profile_b_data = {
        "name": "Bob Analyst",
        "email": "bob@example.local",
        "headline": "Data Analyst",
        "technical_skills": ["SQL"],
    }

    conn.execute(
        "INSERT INTO profiles(id,payload,profile_uuid,data_json,created_at,updated_at) VALUES(?,?,?,?,?,?)",
        (1, b"enc-a", profile_a, json.dumps(profile_a_data), ts, ts),
    )
    conn.execute(
        "INSERT INTO profiles(id,payload,profile_uuid,data_json,created_at,updated_at) VALUES(?,?,?,?,?,?)",
        (2, b"enc-b", profile_b, json.dumps(profile_b_data), ts, ts),
    )
    conn.execute(
        "INSERT INTO preferences(profile_id,data_json,created_at,updated_at) VALUES(?,?,?,?)",
        (
            profile_a,
            json.dumps({"workplace_modes": ["remote"], "minimum_salary": 150000, "currency": "USD"}),
            ts,
            ts,
        ),
    )
    conn.execute(
        "INSERT INTO master_resumes(id,profile_id,file_name,media_type,sha256,original,"
        "extracted_text,extractable,is_active,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,1,?,?)",
        ("res-a", profile_a, "alice.pdf", "application/pdf", "sha-a", b"%PDF", "Rust 5y", 1, ts, ts),
    )

    fact_rust = "fact-router-rust"
    fact_pending = "fact-router-pending"
    conn.execute(
        "INSERT INTO resume_facts(id,profile_id,fact_type,value_json,source_resume_id,"
        "source_excerpt,extraction_method,review_state,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
        (fact_rust, profile_a, "skill", json.dumps({"name": "Rust", "years": 5}), "res-a", "5 years Rust", "manual", "confirmed", ts, ts),
    )
    conn.execute(
        "INSERT INTO resume_facts(id,profile_id,fact_type,value_json,source_resume_id,"
        "source_excerpt,extraction_method,review_state,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
        (fact_pending, profile_a, "skill", json.dumps({"name": "Kubernetes"}), "res-a", "Pending K8s", "manual", "pending", ts, ts),
    )

    job_1 = "job-m06-router-1"
    job_2 = "job-m06-router-2"
    job_closed = "job-m06-router-closed"
    job_1_hash = hashlib.sha256(b"job-m06-r1").hexdigest()
    job_2_hash = hashlib.sha256(b"job-m06-r2").hexdigest()
    job_closed_hash = hashlib.sha256(b"job-m06-rclosed").hexdigest()
    for jid, title, jhash, st, url in (
        (job_1, "Staff Systems Engineer", job_1_hash, "open", "https://careers.cloudscale.example/apply/1"),
        (job_2, "Backend Python Engineer", job_2_hash, "open", "https://careers.cloudscale.example/apply/2"),
        (job_closed, "Closed Role", job_closed_hash, "closed", None),
    ):
        conn.execute(
            "INSERT INTO jobs(id,title,company,description,application_url,status,content_hash,"
            "provenance_state,first_seen,last_seen,last_verified,created_at,updated_at) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (jid, title, "CloudScale", f"Role {title}", url, st, jhash, "direct_ats_verified", ts, ts, ts, ts, ts),
        )

    em_id = "embed-m06-router"
    conn.execute(
        "INSERT INTO embedding_models(id,provider,model_name,model_digest,dimensions,kind,"
        "created_at,last_verified_at) VALUES(?,?,?,?,?,?,?,?)",
        (em_id, "ollama", "nomic-embed-text", "dig", 768, "text", ts, ts),
    )

    hash_a = _compute_profile_hash(conn, profile_a)
    hash_b = _compute_profile_hash(conn, profile_b)

    match_a1 = "match-m06-a1"
    match_a2 = "match-m06-a2"
    match_b1 = "match-m06-b1"
    for mid, pid, jid, ph, jh in (
        (match_a1, profile_a, job_1, hash_a, job_1_hash),
        (match_a2, profile_a, job_2, hash_a, job_2_hash),
        (match_b1, profile_b, job_1, hash_b, job_1_hash),
    ):
        conn.execute(
            "INSERT INTO job_matches(id,profile_id,job_id,score,evidence_coverage,eligibility_state,"
            "hard_constraints_json,matched_skills_json,skill_gaps_json,unknowns_json,explanation_json,"
            "profile_content_hash,job_content_hash,embedding_model_identity,algorithm_version,computed_at) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (mid, pid, jid, 88.0, 90.0, "eligible", "{}", '["Rust"]', "[]", "[]", "{}", ph, jh, em_id, "m04-v1", ts),
        )
    conn.commit()

    doc_repo = DocumentRepository(storage)
    m05_a = collect_candidate_evidence(storage, profile_a)
    m05_b = collect_candidate_evidence(storage, profile_b)
    m05_j1_hash = collect_job_requirements(storage, job_1, m05_a).source_job_hash
    m05_j2_hash = collect_job_requirements(storage, job_2, m05_a).source_job_hash

    resume_a1 = _create_doc(
        doc_repo,
        profile_id=profile_a,
        job_id=job_1,
        match_id=match_a1,
        document_type=DocumentType.resume,
        profile_hash=m05_a.source_profile_hash,
        job_hash=m05_j1_hash,
        plain_text="Alice Approved Resume for Job 1",
        approve=True,
    )
    cover_a1 = _create_doc(
        doc_repo,
        profile_id=profile_a,
        job_id=job_1,
        match_id=match_a1,
        document_type=DocumentType.cover_letter,
        profile_hash=m05_a.source_profile_hash,
        job_hash=m05_j1_hash,
        plain_text="Alice Approved Cover Letter for Job 1",
        approve=True,
    )
    resume_a1_unapproved = _create_doc(
        doc_repo,
        profile_id=profile_a,
        job_id=job_1,
        match_id=match_a1,
        document_type=DocumentType.resume,
        profile_hash=m05_a.source_profile_hash,
        job_hash=m05_j1_hash,
        plain_text="Draft Resume",
        approve=False,
    )
    resume_a1_stale = _create_doc(
        doc_repo,
        profile_id=profile_a,
        job_id=job_1,
        match_id=match_a1,
        document_type=DocumentType.resume,
        profile_hash="outdated-profile-hash",
        job_hash=m05_j1_hash,
        plain_text="Stale Resume",
        approve=True,
    )
    resume_a2 = _create_doc(
        doc_repo,
        profile_id=profile_a,
        job_id=job_2,
        match_id=match_a2,
        document_type=DocumentType.resume,
        profile_hash=m05_a.source_profile_hash,
        job_hash=m05_j2_hash,
        plain_text="Alice Approved Resume for Job 2",
        approve=True,
    )
    resume_b1 = _create_doc(
        doc_repo,
        profile_id=profile_b,
        job_id=job_1,
        match_id=match_b1,
        document_type=DocumentType.resume,
        profile_hash=m05_b.source_profile_hash,
        job_hash=m05_j1_hash,
        plain_text="Bob Approved Resume for Job 1",
        approve=True,
    )

    return {
        "profile_a": profile_a,
        "profile_b": profile_b,
        "job_1": job_1,
        "job_2": job_2,
        "job_closed": job_closed,
        "match_a1": match_a1,
        "match_a2": match_a2,
        "match_b1": match_b1,
        "fact_rust": fact_rust,
        "fact_pending": fact_pending,
        "resume_a1": resume_a1,
        "cover_a1": cover_a1,
        "resume_a1_unapproved": resume_a1_unapproved,
        "resume_a1_stale": resume_a1_stale,
        "resume_a2": resume_a2,
        "resume_b1": resume_b1,
    }


def _build_isolated_app(
    storage: EncryptedStorage,
    *,
    local_client: LocalApplicationClient | None = None,
) -> tuple[FastAPI, ApplicationService]:
    app = FastAPI(title="JOBN Isolated Application Router Test App")
    service = ApplicationService(storage, local_client=local_client)

    def require_session(x_jobn_session: str = Header(default="")) -> None:
        if not secrets.compare_digest(x_jobn_session, TEST_SESSION_TOKEN):
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "invalid local session")

    def require_storage(_: None = Depends(require_session)) -> None:
        if not storage.unlocked:
            raise HTTPException(status.HTTP_423_LOCKED, "encrypted storage is locked")

    app.include_router(create_application_router(service, require_storage))
    return app, service


@pytest.fixture
def router_env(tmp_path: Path):
    storage = EncryptedStorage(tmp_path)
    seeded = _seed_storage(storage)
    recorded_hosts: list[str] = []
    app, service = _build_isolated_app(
        storage,
        local_client=_make_mock_qwen(model_installed=False, recorded_hosts=recorded_hosts),
    )
    client = TestClient(app)
    headers = {"X-JOBN-Session": TEST_SESSION_TOKEN}
    yield {
        "storage": storage,
        "app": app,
        "service": service,
        "client": client,
        "headers": headers,
        "recorded_hosts": recorded_hosts,
        **seeded,
    }
    storage.lock()


def test_all_16_routes_require_session_auth_and_unlocked_storage(router_env):
    client: TestClient = router_env["client"]
    storage: EncryptedStorage = router_env["storage"]
    headers = router_env["headers"]

    pa = router_env["profile_a"]
    j1 = router_env["job_1"]
    routes = [
        ("POST", f"/api/v1/profiles/{pa}/jobs/{j1}/applications", {"resume_document_id": router_env["resume_a1"]}),
        ("GET", f"/api/v1/profiles/{pa}/applications", None),
        ("GET", "/api/v1/applications/app-1", None),
        ("POST", "/api/v1/applications/app-1/questions", {"prompt": "Q?"}),
        ("POST", "/api/v1/applications/app-1/questions/import", {"raw_text": "Q?"}),
        ("PATCH", "/api/v1/applications/app-1/questions/q-1", {"prompt": "Q2?"}),
        ("POST", "/api/v1/applications/app-1/suggest-answers", {"use_ai": False}),
        ("PATCH", "/api/v1/applications/app-1/questions/q-1/answer", {"status": "needs_input"}),
        ("POST", "/api/v1/applications/app-1/questions/q-1/confirm", {"explicit_confirmation": True}),
        ("POST", "/api/v1/applications/app-1/check-staleness", None),
        ("GET", "/api/v1/applications/app-1/readiness", None),
        ("POST", "/api/v1/applications/app-1/prepare-review", None),
        ("POST", "/api/v1/applications/app-1/approve", {"explicit_confirmation": True}),
        ("POST", "/api/v1/applications/app-1/mark-opened", {"explicit_confirmation": True}),
        ("POST", "/api/v1/applications/app-1/mark-submitted", {"explicit_confirmation": True}),
        ("POST", "/api/v1/applications/app-1/withdraw", {}),
    ]

    # 1. Missing & invalid session -> 401 on EVERY route
    for method, path, body in routes:
        r_missing = client.request(method, path, json=body)
        assert r_missing.status_code == 401, f"{method} {path} must reject missing session"
        r_bad = client.request(method, path, json=body, headers={"X-JOBN-Session": "wrong-token"})
        assert r_bad.status_code == 401, f"{method} {path} must reject invalid session"

    # 2. Locked storage -> 423 on EVERY route
    storage.lock()
    try:
        for method, path, body in routes:
            r_locked = client.request(method, path, json=body, headers=headers)
            assert r_locked.status_code == 423, f"{method} {path} must return 423 when locked"
    finally:
        storage.unlock()


def test_create_list_get_filters_and_integrity_rejection(router_env):
    client: TestClient = router_env["client"]
    h = router_env["headers"]
    pa = router_env["profile_a"]
    j1 = router_env["job_1"]
    j2 = router_env["job_2"]

    # Caller cannot set arbitrary state='approved', state='submitted', or submission_mode='automated'
    for bad_body in (
        {"resume_document_id": router_env["resume_a1"], "state": "approved"},
        {"resume_document_id": router_env["resume_a1"], "state": "submitted"},
        {"resume_document_id": router_env["resume_a1"], "submission_mode": "automated"},
        {"resume_document_id": router_env["resume_a1"], "initial_state": "approved"},
    ):
        r = client.post(f"/api/v1/profiles/{pa}/jobs/{j1}/applications", json=bad_body, headers=h)
        assert r.status_code == 422

    # Cross-profile/job match, unapproved/stale/wrong-type/cross-entity docs, closed job -> 409
    for bad_req in (
        {"resume_document_id": router_env["resume_a1"], "match_id": router_env["match_b1"]},
        {"resume_document_id": router_env["resume_a1"], "match_id": router_env["match_a2"]},
        {"resume_document_id": router_env["resume_a1_unapproved"]},
        {"resume_document_id": router_env["resume_a1_stale"]},
        {"resume_document_id": router_env["cover_a1"]},
        {"resume_document_id": router_env["resume_b1"]},
        {"resume_document_id": router_env["resume_a2"]},
    ):
        r = client.post(f"/api/v1/profiles/{pa}/jobs/{j1}/applications", json=bad_req, headers=h)
        assert r.status_code == 409
        assert r.headers.get("cache-control") == "no-store"
        assert "error" in r.json()["detail"]

    # Closed job -> 409
    r_closed = client.post(
        f"/api/v1/profiles/{pa}/jobs/{router_env['job_closed']}/applications",
        json={"resume_document_id": router_env["resume_a1"]},
        headers=h,
    )
    assert r_closed.status_code == 409

    # Unsafe application_url -> 422
    r_url = client.post(
        f"/api/v1/profiles/{pa}/jobs/{j1}/applications",
        json={"resume_document_id": router_env["resume_a1"], "application_url": "javascript:alert(1)"},
        headers=h,
    )
    assert r_url.status_code == 422

    # Valid creation -> 201 Created, manual_only, Cache-Control: no-store
    r1 = client.post(
        f"/api/v1/profiles/{pa}/jobs/{j1}/applications",
        json={
            "resume_document_id": router_env["resume_a1"],
            "cover_letter_document_id": router_env["cover_a1"],
            "match_id": router_env["match_a1"],
        },
        headers=h,
    )
    assert r1.status_code == 201
    assert r1.headers.get("cache-control") == "no-store"
    app1 = r1.json()
    assert app1["submission_mode"] == SubmissionMode.manual_only.value
    assert app1["state"] == ApplicationState.draft.value
    assert app1["is_locally_approved"] is False
    assert app1["is_manually_submitted"] is False

    # Second packet on job_2 starting in needs_input via required question
    r2 = client.post(
        f"/api/v1/profiles/{pa}/jobs/{j2}/applications",
        json={
            "resume_document_id": router_env["resume_a2"],
            "match_id": router_env["match_a2"],
            "questions": [{"prompt": "Email address", "required": True}],
        },
        headers=h,
    )
    assert r2.status_code == 201
    app2 = r2.json()
    assert app2["state"] == ApplicationState.needs_input.value

    # List by profile, filter by job, filter by state
    r_list = client.get(f"/api/v1/profiles/{pa}/applications", headers=h)
    assert r_list.status_code == 200
    assert r_list.headers.get("cache-control") == "no-store"
    assert [a["id"] for a in r_list.json()] == [app2["id"], app1["id"]]

    r_job = client.get(f"/api/v1/profiles/{pa}/applications", params={"job_id": j1}, headers=h)
    assert [a["id"] for a in r_job.json()] == [app1["id"]]

    r_state = client.get(
        f"/api/v1/profiles/{pa}/applications",
        params={"state": ApplicationState.needs_input.value},
        headers=h,
    )
    assert [a["id"] for a in r_state.json()] == [app2["id"]]

    # Get single application
    r_get = client.get(f"/api/v1/applications/{app1['id']}", headers=h)
    assert r_get.status_code == 200
    assert r_get.headers.get("cache-control") == "no-store"
    assert r_get.json()["id"] == app1["id"]

    # Sanitized 404 (must not echo raw secret ID or SQL)
    secret_missing = "nonexistent-secret-id-998877"
    r_404 = client.get(f"/api/v1/applications/{secret_missing}", headers=h)
    assert r_404.status_code == 404
    assert r_404.headers.get("cache-control") == "no-store"
    assert secret_missing not in r_404.text
    assert r_404.json()["detail"]["error"]["code"] == "not_found"


def test_questions_cross_application_isolation_and_answer_confirm_flow(router_env):
    client: TestClient = router_env["client"]
    h = router_env["headers"]
    pa = router_env["profile_a"]

    app1 = client.post(
        f"/api/v1/profiles/{pa}/jobs/{router_env['job_1']}/applications",
        json={"resume_document_id": router_env["resume_a1"]},
        headers=h,
    ).json()
    app2 = client.post(
        f"/api/v1/profiles/{pa}/jobs/{router_env['job_2']}/applications",
        json={"resume_document_id": router_env["resume_a2"]},
        headers=h,
    ).json()

    # Add manual question (attempted sensitivity downgrade ignored by authoritative validation)
    rq = client.post(
        f"/api/v1/applications/{app1['id']}/questions",
        json={
            "prompt": "Are you legally authorized to work in the United States?",
            "sensitivity": "standard",
            "required": True,
        },
        headers=h,
    )
    assert rq.status_code == 201
    assert rq.headers.get("cache-control") == "no-store"
    q_auth = rq.json()
    assert q_auth["sensitivity"] == QuestionSensitivity.manual_only.value

    # Import pasted questions
    rimp = client.post(
        f"/api/v1/applications/{app1['id']}/questions/import",
        json={
            "raw_text": "1. Email address\n2. Describe your Rust experience.\n3. What is your gender? (optional)",
            "required_default": True,
        },
        headers=h,
    )
    assert rimp.status_code == 201
    imported = rimp.json()
    assert len(imported) == 3
    _q_email, q_rust, q_gender = imported
    assert q_gender["required"] is False
    assert q_gender["sensitivity"] == QuestionSensitivity.manual_only.value

    # Update question on app1 succeeds
    rupd = client.patch(
        f"/api/v1/applications/{app1['id']}/questions/{q_rust['id']}",
        json={"prompt": "Describe your Rust distributed storage experience."},
        headers=h,
    )
    assert rupd.status_code == 200
    assert "distributed storage" in rupd.json()["prompt"]

    # Cross-application question mutation, answer edit, and confirm ALL rejected with 409
    assert (
        client.patch(
            f"/api/v1/applications/{app2['id']}/questions/{q_rust['id']}",
            json={"prompt": "Hijacked"},
            headers=h,
        ).status_code
        == 409
    )
    assert (
        client.patch(
            f"/api/v1/applications/{app2['id']}/questions/{q_rust['id']}/answer",
            json={
                "status": "user_confirmed",
                "generation_mode": "manual",
                "answer_text": "Hijacked",
                "explicit_human_confirmation": True,
            },
            headers=h,
        ).status_code
        == 409
    )
    assert (
        client.post(
            f"/api/v1/applications/{app2['id']}/questions/{q_rust['id']}/confirm",
            json={"answer_text": "Hijacked", "explicit_confirmation": True},
            headers=h,
        ).status_code
        == 409
    )

    # Deterministic suggest answers
    rsug = client.post(
        f"/api/v1/applications/{app1['id']}/suggest-answers",
        json={"use_ai": False},
        headers=h,
    )
    assert rsug.status_code == 200
    assert rsug.headers.get("cache-control") == "no-store"
    sug_data = rsug.json()
    assert sug_data["generation_mode"] == AnswerGenerationMode.deterministic.value
    assert sug_data["assisted_status"] == "deterministic_only"
    assert sug_data["manual_only_count"] == 2  # q_auth + q_gender

    # Edit answer via PATCH: cannot fraudulently set user_confirmed without explicit_human_confirmation=True
    r_fraud = client.patch(
        f"/api/v1/applications/{app1['id']}/questions/{q_auth['id']}/answer",
        json={
            "status": "user_confirmed",
            "generation_mode": "manual",
            "answer_text": "Yes",
            "explicit_human_confirmation": False,
        },
        headers=h,
    )
    assert r_fraud.status_code == 422

    # Valid edit via PATCH
    r_edit = client.patch(
        f"/api/v1/applications/{app1['id']}/questions/{q_rust['id']}/answer",
        json={
            "status": "needs_input",
            "generation_mode": "manual",
            "answer_text": "Draft manual note",
        },
        headers=h,
    )
    assert r_edit.status_code == 200
    assert r_edit.json()["answer_text"] == "Draft manual note"

    # Confirm without explicit_confirmation=True rejected with 422
    r_no_conf = client.post(
        f"/api/v1/applications/{app1['id']}/questions/{q_auth['id']}/confirm",
        json={"answer_text": "Authorized", "explicit_confirmation": False},
        headers=h,
    )
    assert r_no_conf.status_code == 422
    assert r_no_conf.json()["detail"]["error"]["code"] == "explicit_confirmation_required"

    # prefer_not_to_answer rejected on required manual_only question (422)
    r_pna_req = client.post(
        f"/api/v1/applications/{app1['id']}/questions/{q_auth['id']}/confirm",
        json={"prefer_not_to_answer": True, "explicit_confirmation": True},
        headers=h,
    )
    assert r_pna_req.status_code == 422

    # prefer_not_to_answer allowed ONLY on optional demographic question with explicit_confirmation=True
    r_pna_opt = client.post(
        f"/api/v1/applications/{app1['id']}/questions/{q_gender['id']}/confirm",
        json={"prefer_not_to_answer": True, "explicit_confirmation": True},
        headers=h,
    )
    assert r_pna_opt.status_code == 200
    assert r_pna_opt.json()["answer_text"] == "prefer_not_to_answer"
    assert r_pna_opt.json()["status"] == AnswerStatus.user_confirmed.value

    # Explicit confirmation of q_auth and q_rust succeeds
    r_conf_auth = client.post(
        f"/api/v1/applications/{app1['id']}/questions/{q_auth['id']}/confirm",
        json={"answer_text": "Yes, authorized to work in the US.", "explicit_confirmation": True},
        headers=h,
    )
    assert r_conf_auth.status_code == 200
    assert r_conf_auth.json()["status"] == AnswerStatus.user_confirmed.value

    r_conf_rust = client.post(
        f"/api/v1/applications/{app1['id']}/questions/{q_rust['id']}/confirm",
        json={"answer_text": "5 years Rust distributed storage.", "explicit_confirmation": True},
        headers=h,
    )
    assert r_conf_rust.status_code == 200


def test_assisted_success_unavailable_and_malformed_fallback_over_http(tmp_path: Path):
    storage = EncryptedStorage(tmp_path)
    seeded = _seed_storage(storage)
    h = {"X-JOBN-Session": TEST_SESSION_TOKEN}

    # 1. Qwen unavailable -> deterministic fallback (NOT 503, NOT assisted)
    app_unavail, _ = _build_isolated_app(
        storage,
        local_client=_make_mock_qwen(raise_on_tags=httpx.ConnectError("refused")),
    )
    c_unavail = TestClient(app_unavail)
    pkt = c_unavail.post(
        f"/api/v1/profiles/{seeded['profile_a']}/jobs/{seeded['job_1']}/applications",
        json={"resume_document_id": seeded["resume_a1"]},
        headers=h,
    ).json()
    q_mot = c_unavail.post(
        f"/api/v1/applications/{pkt['id']}/questions",
        json={"prompt": "Why are you interested in this role?"},
        headers=h,
    ).json()
    q_auth = c_unavail.post(
        f"/api/v1/applications/{pkt['id']}/questions",
        json={"prompt": "Will you require visa sponsorship?"},
        headers=h,
    ).json()

    r_unavail = c_unavail.post(
        f"/api/v1/applications/{pkt['id']}/suggest-answers",
        json={"use_ai": True},
        headers=h,
    )
    assert r_unavail.status_code == 200
    assert r_unavail.json()["assisted_status"] == "deterministic_fallback"
    assert r_unavail.json()["generation_mode"] == AnswerGenerationMode.deterministic.value
    assert "model_unavailable" in r_unavail.json()["fallback_reasons"]

    # 2. Malformed Qwen JSON -> deterministic fallback
    app_bad, _ = _build_isolated_app(
        storage,
        local_client=_make_mock_qwen(response_payload="{RAW_QWEN_LEAK_CANARY invalid"),
    )
    c_bad = TestClient(app_bad)
    r_bad = c_bad.post(
        f"/api/v1/applications/{pkt['id']}/suggest-answers",
        json={"use_ai": True},
        headers=h,
    )
    assert r_bad.status_code == 200
    assert r_bad.json()["assisted_status"] == "deterministic_fallback"
    assert r_bad.json()["generation_mode"] == AnswerGenerationMode.deterministic.value
    assert "RAW_QWEN_LEAK_CANARY" not in r_bad.text

    # 3. Valid MockTransport Qwen assisted wording -> assisted_success; manual_only NEVER assisted
    valid_payload = {
        "proposals": [
            {
                "question_id": q_mot["id"],
                "answer_text": "I'm interested in the Staff Systems Engineer role at CloudScale given my experience building distributed storage in Rust.",
                "evidence_ids": ["ev_02", "ev_03"],
                "intent": "motivation",
                "reason": "Grounded motivation prose",
            }
        ]
    }
    app_ok, _ = _build_isolated_app(
        storage,
        local_client=_make_mock_qwen(response_payload=valid_payload),
    )
    c_ok = TestClient(app_ok)
    r_ok = c_ok.post(
        f"/api/v1/applications/{pkt['id']}/suggest-answers",
        json={"use_ai": True},
        headers=h,
    )
    assert r_ok.status_code == 200
    ok_data = r_ok.json()
    assert ok_data["assisted_status"] == "assisted_success"
    assert ok_data["generation_mode"] == AnswerGenerationMode.assisted.value
    assert ok_data["assisted_count"] == 1
    by_id = {q["id"]: q for q in ok_data["application"]["questions"]}
    assert by_id[q_mot["id"]]["answer"]["generation_mode"] == AnswerGenerationMode.assisted.value
    assert by_id[q_mot["id"]]["answer"]["status"] == AnswerStatus.suggested.value
    assert by_id[q_auth["id"]]["answer"]["status"] == AnswerStatus.manual_only.value
    assert by_id[q_auth["id"]]["answer"]["answer_text"] is None

    from jobn_api import local_ai_runtime

    if not local_ai_runtime.LOCAL_MODEL_LOCK.locked():
        local_ai_runtime.LOCAL_MODEL_LOCK._loop = None
    storage.lock()


def test_full_lifecycle_readiness_staleness_approval_opened_submitted_withdraw_and_no_employer_http(
    router_env,
):
    client: TestClient = router_env["client"]
    storage: EncryptedStorage = router_env["storage"]
    h = router_env["headers"]
    pa = router_env["profile_a"]

    def _snapshot_master():
        with storage.transaction() as conn:
            return {
                tbl: [dict(r) for r in conn.execute(f"SELECT * FROM {tbl} ORDER BY rowid").fetchall()]
                for tbl in ("profiles", "preferences", "master_resumes", "resume_facts", "jobs", "job_matches", "document_drafts")
            }

    before_master = _snapshot_master()

    pkt = client.post(
        f"/api/v1/profiles/{pa}/jobs/{router_env['job_1']}/applications",
        json={"resume_document_id": router_env["resume_a1"], "match_id": router_env["match_a1"]},
        headers=h,
    ).json()
    q_sal = client.post(
        f"/api/v1/applications/{pkt['id']}/questions",
        json={"prompt": "What are your salary expectations?", "required": True},
        headers=h,
    ).json()

    # GET readiness does NOT mutate state or events
    before_events = len(client.get(f"/api/v1/applications/{pkt['id']}", headers=h).json()["events"])
    r_ready0 = client.get(f"/api/v1/applications/{pkt['id']}/readiness", headers=h)
    assert r_ready0.status_code == 200
    assert r_ready0.headers.get("cache-control") == "no-store"
    assert r_ready0.json()["is_ready"] is False
    assert q_sal["id"] in r_ready0.json()["unconfirmed_sensitive_question_ids"]
    after_get = client.get(f"/api/v1/applications/{pkt['id']}", headers=h).json()
    assert after_get["state"] == ApplicationState.draft.value
    assert len(after_get["events"]) == before_events

    # Suggest deterministically -> salary still unconfirmed -> prepare-review rejected (409)
    client.post(f"/api/v1/applications/{pkt['id']}/suggest-answers", json={"use_ai": False}, headers=h)
    assert client.post(f"/api/v1/applications/{pkt['id']}/prepare-review", headers=h).status_code == 409

    # Human confirms salary -> prepare-review succeeds
    client.post(
        f"/api/v1/applications/{pkt['id']}/questions/{q_sal['id']}/confirm",
        json={"explicit_confirmation": True},
        headers=h,
    )
    r_prep = client.post(f"/api/v1/applications/{pkt['id']}/prepare-review", headers=h)
    assert r_prep.status_code == 200
    assert r_prep.json()["state"] == ApplicationState.ready_for_review.value

    # Approve without explicit_confirmation -> 422; with explicit_confirmation -> approved (local only)
    assert (
        client.post(
            f"/api/v1/applications/{pkt['id']}/approve",
            json={"explicit_confirmation": False},
            headers=h,
        ).status_code
        == 422
    )
    r_app = client.post(
        f"/api/v1/applications/{pkt['id']}/approve",
        json={"explicit_confirmation": True},
        headers=h,
    )
    assert r_app.status_code == 200
    assert r_app.json()["state"] == ApplicationState.approved.value
    assert r_app.json()["is_locally_approved"] is True
    assert r_app.json()["is_manually_submitted"] is False
    assert r_app.json()["submitted_at"] is None
    assert "does not submit" in r_app.json()["human_boundary_notice"].lower()

    # mark-opened requires explicit_confirmation; opened_external != submitted
    assert (
        client.post(
            f"/api/v1/applications/{pkt['id']}/mark-opened",
            json={"explicit_confirmation": False},
            headers=h,
        ).status_code
        == 422
    )
    r_open = client.post(
        f"/api/v1/applications/{pkt['id']}/mark-opened",
        json={"explicit_confirmation": True},
        headers=h,
    )
    assert r_open.status_code == 200
    assert r_open.json()["state"] == ApplicationState.opened_external.value
    assert r_open.json()["opened_external_at"] is not None
    assert r_open.json()["submitted_at"] is None
    assert r_open.json()["is_manually_submitted"] is False

    # mark-submitted requires explicit_confirmation; local manual record only (never claims employer receipt)
    assert (
        client.post(
            f"/api/v1/applications/{pkt['id']}/mark-submitted",
            json={"explicit_confirmation": False},
            headers=h,
        ).status_code
        == 422
    )
    r_sub = client.post(
        f"/api/v1/applications/{pkt['id']}/mark-submitted",
        json={"explicit_confirmation": True},
        headers=h,
    )
    assert r_sub.status_code == 200
    sub_data = r_sub.json()
    assert sub_data["state"] == ApplicationState.submitted.value
    assert sub_data["submitted_at"] is not None
    assert sub_data["is_manually_submitted"] is True
    assert "local user record" in sub_data["human_boundary_notice"].lower()
    assert "employer received" not in sub_data["human_boundary_notice"].lower()

    # Second packet: withdraw + staleness rejection check
    pkt_w = client.post(
        f"/api/v1/profiles/{pa}/jobs/{router_env['job_2']}/applications",
        json={"resume_document_id": router_env["resume_a2"]},
        headers=h,
    ).json()
    r_w = client.post(
        f"/api/v1/applications/{pkt_w['id']}/withdraw",
        json={"reason": "Withdrew manually"},
        headers=h,
    )
    assert r_w.status_code == 200
    assert r_w.json()["state"] == ApplicationState.withdrawn.value
    assert r_w.json()["withdrawn_at"] is not None

    # Third packet: staleness invalidates approval and blocks re-approval
    pkt_st = client.post(
        f"/api/v1/profiles/{pa}/jobs/{router_env['job_1']}/applications",
        json={"resume_document_id": router_env["resume_a1"]},
        headers=h,
    ).json()
    client.post(f"/api/v1/applications/{pkt_st['id']}/prepare-review", headers=h)
    client.post(
        f"/api/v1/applications/{pkt_st['id']}/approve",
        json={"explicit_confirmation": True},
        headers=h,
    )

    # Mutate job hash -> check-staleness invalidates approved -> stale; approve returns 409
    with storage.transaction() as conn:
        conn.execute(
            "UPDATE jobs SET content_hash=? WHERE id=?",
            (hashlib.sha256(b"changed-job-hash").hexdigest(), router_env["job_1"]),
        )
    r_st = client.post(f"/api/v1/applications/{pkt_st['id']}/check-staleness", headers=h)
    assert r_st.status_code == 200
    assert r_st.json()["is_stale"] is True
    assert client.get(f"/api/v1/applications/{pkt_st['id']}", headers=h).json()["state"] == ApplicationState.stale.value
    r_st_approve = client.post(
        f"/api/v1/applications/{pkt_st['id']}/approve",
        json={"explicit_confirmation": True},
        headers=h,
    )
    assert r_st_approve.status_code == 409
    assert r_st_approve.json()["detail"]["error"]["code"] == "application_stale"

    # Zero employer HTTP requests were ever made (only loopback if any)
    assert all(host == "127.0.0.1" for host in router_env["recorded_hosts"])

    # Restore job hash only to compare master tables (everything else untouched by router!)
    with storage.transaction() as conn:
        conn.execute(
            "UPDATE jobs SET content_hash=? WHERE id=?",
            (before_master["jobs"][0]["content_hash"], router_env["job_1"]),
        )
    assert _snapshot_master() == before_master


def test_forbidden_routes_absent_error_sanitization_atomicity_and_openapi(
    router_env, monkeypatch
):
    client: TestClient = router_env["client"]
    app: FastAPI = router_env["app"]
    service: ApplicationService = router_env["service"]
    h = router_env["headers"]
    pa = router_env["profile_a"]

    # No DELETE route, no /submit, /auto-apply, /autofill, /login, /captcha
    assert client.delete("/api/v1/applications/any-id", headers=h).status_code == 405
    for forbidden in (
        "/api/v1/applications/any-id/submit",
        "/api/v1/applications/any-id/auto-apply",
        "/api/v1/applications/any-id/autofill",
        "/api/v1/applications/any-id/login",
        "/api/v1/applications/any-id/captcha",
    ):
        assert client.post(forbidden, json={}, headers=h).status_code == 404

    # Error sanitization & failure atomicity: simulated internal DB/path/PII exception -> generic 500
    pkt = client.post(
        f"/api/v1/profiles/{pa}/jobs/{router_env['job_1']}/applications",
        json={"resume_document_id": router_env["resume_a1"]},
        headers=h,
    ).json()
    q = client.post(
        f"/api/v1/applications/{pkt['id']}/questions",
        json={"prompt": "Describe your Rust experience."},
        headers=h,
    ).json()
    client.post(
        f"/api/v1/applications/{pkt['id']}/questions/{q['id']}/confirm",
        json={"answer_text": "SECRET_CANARY_ANSWER", "explicit_confirmation": True},
        headers=h,
    )

    def _boom(*_args, **_kwargs):
        raise RuntimeError(
            "SQLITE error SELECT * FROM application_answers at /tmp/secret.db "
            "SECRET_CANARY_ANSWER RAW_QWEN_LEAK_CANARY"
        )

    monkeypatch.setattr(service, "update_question", _boom)
    r_500 = client.patch(
        f"/api/v1/applications/{pkt['id']}/questions/{q['id']}",
        json={"prompt": "Attempt update"},
        headers=h,
    )
    assert r_500.status_code == 500
    assert r_500.headers.get("cache-control") == "no-store"
    body_text = r_500.text
    for leaked in ("SELECT", "application_answers", "/tmp/secret.db", "SECRET_CANARY_ANSWER", "RAW_QWEN_LEAK_CANARY"):
        assert leaked not in body_text
    assert r_500.json()["detail"]["error"]["code"] == "internal_error"

    # Prior confirmed answer survived untouched
    after = client.get(f"/api/v1/applications/{pkt['id']}", headers=h).json()
    assert after["questions"][0]["answer"]["answer_text"] == "SECRET_CANARY_ANSWER"

    # Isolated OpenAPI contract verification
    schema = app.openapi()
    expected_paths = {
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
    actual_paths = {path: set(ops.keys()) for path, ops in schema["paths"].items()}
    assert actual_paths == expected_paths
    for path, methods in actual_paths.items():
        assert "delete" not in methods
        assert not path.endswith("/submit")
        assert "auto-apply" not in path
        assert "autofill" not in path
        assert "captcha" not in path
        assert "login" not in path
