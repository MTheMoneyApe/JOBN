import ast
import asyncio
import base64
import hashlib
import json
import logging
import re
import secrets
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi import Depends, FastAPI, Header, HTTPException, status
from fastapi.testclient import TestClient

from jobn_api.application_models import (
    AnswerEvidenceKind,
    AnswerEvidenceRef,
    AnswerGenerationMode,
    AnswerStatus,
    CreateApplicationQuestionRequest,
    QuestionSensitivity,
    QuestionType,
    UpsertApplicationAnswerRequest,
)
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
from jobn_api.elevenlabs_client import ElevenLabsClient
from jobn_api.matching_models import (
    ConstraintResult,
    ConstraintState,
    EligibilityState,
    EvidenceState,
    MatchResult,
    ScoreComponent,
)
from jobn_api.matching_repository import MatchingRepository
from jobn_api.storage import EncryptedStorage
from jobn_api.voice_briefing_service import (
    EXTERNAL_SYNTHESIS_DISCLOSURE,
    VOICE_BRIEFING_HUMAN_BOUNDARY_NOTICE,
    VoiceBriefingService,
    compute_briefing_digest,
)
from jobn_api.voice_router import MAX_VOICE_REQUEST_BYTES, create_voice_router

SERVICE_SOURCE_PATH = Path(__file__).resolve().parents[1] / "jobn_api" / "voice_briefing_service.py"
ROUTER_SOURCE_PATH = Path(__file__).resolve().parents[1] / "jobn_api" / "voice_router.py"

TEST_SESSION_TOKEN = "test-isolated-m07a-voice-session-token"
TEST_API_KEY = "sk_test_voice_router_secret_key_555444333"
TEST_VOICE_ID = "JBFqnCBsd6RMkjVDRZzb"
FAKE_MP3_BYTES = b"ID3\x03\x00\x00\x00\x00\x00\x0cFAKE_VOICE_ROUTER_MP3"
CANARY_SENSITIVE_ANSWER = "CANARY_SENSITIVE_EEO_CITIZENSHIP_SECRET_999"
CANARY_SENSITIVE_PROMPT = "CANARY_PROMPT_DISABILITY_SPONSORSHIP_888"
CANARY_PROVIDER_BODY = f"RAW_UPSTREAM_LEAK_777 key={TEST_API_KEY}"


def _auth_headers() -> dict[str, str]:
    return {"X-JOBN-Session": TEST_SESSION_TOKEN}


def _snapshot_database(storage: EncryptedStorage) -> dict[str, list[dict[str, Any]]]:
    tables = (
        "profiles",
        "preferences",
        "master_resumes",
        "resume_facts",
        "jobs",
        "job_matches",
        "document_drafts",
        "applications",
        "application_questions",
        "application_answers",
        "application_events",
    )
    snap: dict[str, list[dict[str, Any]]] = {}
    with storage.transaction() as conn:
        for table in tables:
            rows = conn.execute(f"SELECT * FROM {table} ORDER BY rowid ASC").fetchall()
            snap[table] = [dict(r) for r in rows]
    return snap


def _build_isolated_app(
    storage: EncryptedStorage,
    service: VoiceBriefingService,
) -> FastAPI:
    app = FastAPI(title="Isolated Voice Router Test App")

    def require_session(x_jobn_session: str = Header(default="")) -> None:
        if not secrets.compare_digest(x_jobn_session, TEST_SESSION_TOKEN):
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "invalid local session")

    def require_storage(_: None = Depends(require_session)) -> None:
        if not storage.unlocked:
            raise HTTPException(status.HTTP_423_LOCKED, "encrypted storage is locked")

    app.include_router(create_voice_router(service, require_storage))
    return app


def _seed_voice_env(tmp_path: Path) -> dict[str, Any]:
    storage = EncryptedStorage(tmp_path / "vault")
    storage.unlock()

    profile_a = "prof-voice-a"
    profile_b = "prof-voice-b"
    job_1 = "job-voice-1"
    job_2 = "job-voice-2"
    now = "2026-11-29T00:00:00+00:00"

    profile_a_data = {
        "name": "Elena Vance",
        "email": "elena.vance@private.example.com",
        "phone": "+1-555-234-9876",
        "location": "742 Evergreen Terrace",
        "headline": "Principal Systems Engineer",
        "summary": "Distributed systems engineer in Rust and Python.",
        "technical_skills": ["Rust", "Python", "PostgreSQL"],
        "nontechnical_skills": ["Technical Writing"],
    }
    profile_b_data = {
        "name": "Marcus Chen",
        "email": "marcus.chen@private.example.com",
        "phone": "+1-555-777-1212",
        "headline": "Data Engineer",
        "technical_skills": ["SQL", "Python"],
    }

    job_1_hash = hashlib.sha256(b"job-voice-1-v1").hexdigest()
    job_2_hash = hashlib.sha256(b"job-voice-2-v1").hexdigest()

    with storage.transaction() as conn:
        conn.execute(
            "INSERT INTO profiles(id,payload,profile_uuid,data_json,created_at,updated_at) "
            "VALUES(?,?,?,?,?,?)",
            (1, b"enc-a", profile_a, json.dumps(profile_a_data), now, now),
        )
        conn.execute(
            "INSERT INTO profiles(id,payload,profile_uuid,data_json,created_at,updated_at) "
            "VALUES(?,?,?,?,?,?)",
            (2, b"enc-b", profile_b, json.dumps(profile_b_data), now, now),
        )
        conn.execute(
            "INSERT INTO master_resumes("
            "id,profile_id,file_name,media_type,sha256,original,extracted_text,"
            "extractable,is_active,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,1,?,?)",
            (
                "res-voice-a",
                profile_a,
                "elena.pdf",
                "application/pdf",
                "sha-voice-a",
                b"%PDF",
                "6 years Rust",
                1,
                now,
                now,
            ),
        )
        conn.execute(
            "INSERT INTO resume_facts("
            "id,profile_id,fact_type,value_json,source_resume_id,source_excerpt,"
            "extraction_method,review_state,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
            (
                "fact-rust-1",
                profile_a,
                "skill",
                json.dumps({"name": "Rust", "years": 6}),
                "res-voice-a",
                "6 years building Rust distributed systems",
                "manual",
                "confirmed",
                now,
                now,
            ),
        )
        conn.execute(
            "INSERT INTO jobs("
            "id,title,company,description,location,country,workplace_type,employment_type,"
            "department,public_job_url,application_url,status,content_hash,provenance_state,"
            "first_seen,last_seen,last_verified,created_at,updated_at) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                job_1,
                "Staff Systems Engineer",
                "Northstar Labs",
                "Looking for Rust, Python, and Kubernetes experience.",
                "Remote",
                "US",
                "remote",
                "full_time",
                "Platform",
                "https://boards.greenhouse.io/northstar/jobs/1",
                "https://boards.greenhouse.io/northstar/jobs/1#apply",
                "open",
                job_1_hash,
                "direct_ats_verified",
                now,
                now,
                now,
                now,
                now,
            ),
        )
        conn.execute(
            "INSERT INTO jobs("
            "id,title,company,description,location,country,workplace_type,employment_type,"
            "department,public_job_url,application_url,status,content_hash,provenance_state,"
            "first_seen,last_seen,last_verified,created_at,updated_at) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                job_2,
                "Senior Data Engineer",
                "Polaris Analytics",
                "SQL and Python pipelines.",
                "Madrid",
                "ES",
                "hybrid",
                "full_time",
                "Data",
                "https://jobs.lever.co/polaris/2",
                "https://jobs.lever.co/polaris/2/apply",
                "open",
                job_2_hash,
                "direct_ats_verified",
                now,
                now,
                now,
                now,
                now,
            ),
        )

    match_repo = MatchingRepository(storage)
    match_repo.save_match(
        MatchResult(
            profile_id=profile_a,
            job_id=job_1,
            score=84.0,
            evidence_coverage=88.0,
            semantic=ScoreComponent(state=EvidenceState.available, score=85.0),
            skills=ScoreComponent(state=EvidenceState.available, score=82.0),
            experience=ScoreComponent(state=EvidenceState.available, score=86.0),
            preferences=ScoreComponent(state=EvidenceState.available, score=80.0),
            hard_constraints={
                "location": ConstraintResult(state=ConstraintState.passed),
                "workplace_mode": ConstraintResult(state=ConstraintState.unknown),
            },
            eligibility_state=EligibilityState.eligible,
            matched_skills=["Rust", "Python"],
            skill_gaps=["Kubernetes"],
            unknowns=["Security clearance"],
            provenance_state="verified_public",
            explanation={"summary": "Strong verified match in Rust and Python."},
            profile_content_hash="p-hash-a",
            job_content_hash=job_1_hash,
        )
    )
    match_repo.save_match(
        MatchResult(
            profile_id=profile_b,
            job_id=job_2,
            score=72.0,
            evidence_coverage=75.0,
            semantic=ScoreComponent(state=EvidenceState.available, score=70.0),
            skills=ScoreComponent(state=EvidenceState.available, score=75.0),
            experience=ScoreComponent(state=EvidenceState.unknown, score=None),
            preferences=ScoreComponent(state=EvidenceState.available, score=70.0),
            hard_constraints={
                "location": ConstraintResult(state=ConstraintState.failed),
            },
            eligibility_state=EligibilityState.blocked,
            matched_skills=["Python", "SQL"],
            skill_gaps=["Spark"],
            unknowns=[],
            provenance_state="verified_public",
            explanation={"summary": "Location conflict."},
            profile_content_hash="p-hash-b",
            job_content_hash=job_2_hash,
        )
    )

    doc_repo = DocumentRepository(storage)
    cand_a = collect_candidate_evidence(storage, profile_a)
    req_1 = collect_job_requirements(storage, job_1, cand_a)
    resume_a = doc_repo.create_document_draft(
        CreateDocumentDraftRequest(
            profile_id=profile_a,
            job_id=job_1,
            match_id=None,
            document_type=DocumentType.resume,
            generation_mode=GenerationMode.deterministic,
            source_profile_hash=cand_a.source_profile_hash,
            source_job_hash=req_1.source_job_hash,
            title="Tailored Systems Resume",
            content_json={"sections": [{"title": "Summary", "body": "Rust & Python systems."}]},
            plain_text="Rust & Python systems.",
            claims=[],
            diffs=[],
        )
    )
    doc_repo.approve_document(resume_a.id)

    cand_b = collect_candidate_evidence(storage, profile_b)
    req_2 = collect_job_requirements(storage, job_2, cand_b)
    resume_b = doc_repo.create_document_draft(
        CreateDocumentDraftRequest(
            profile_id=profile_b,
            job_id=job_2,
            match_id=None,
            document_type=DocumentType.resume,
            generation_mode=GenerationMode.deterministic,
            source_profile_hash=cand_b.source_profile_hash,
            source_job_hash=req_2.source_job_hash,
            title="Tailored Data Resume",
            content_json={"sections": [{"title": "Summary", "body": "SQL & Python data."}]},
            plain_text="SQL & Python data.",
            claims=[],
            diffs=[],
        )
    )
    doc_repo.approve_document(resume_b.id)

    app_svc = ApplicationService(storage)
    packet_a = app_svc.create_application_packet(
        profile_id=profile_a,
        job_id=job_1,
        resume_document_id=resume_a.id,
        questions=[
            CreateApplicationQuestionRequest(
                prompt="Describe your Rust experience.",
                question_type=QuestionType.long_text,
                required=True,
                sensitivity=QuestionSensitivity.standard,
            ),
            CreateApplicationQuestionRequest(
                prompt=f"Do you require visa sponsorship? {CANARY_SENSITIVE_PROMPT}",
                question_type=QuestionType.yes_no,
                required=True,
                sensitivity=QuestionSensitivity.manual_only,
            ),
        ],
    )
    q_std = next(q for q in packet_a.questions if q.sensitivity == QuestionSensitivity.standard)
    q_sens = next(q for q in packet_a.questions if q.sensitivity == QuestionSensitivity.manual_only)

    app_svc.update_answer(
        packet_a.id,
        q_std.id,
        UpsertApplicationAnswerRequest(
            status=AnswerStatus.user_confirmed,
            generation_mode=AnswerGenerationMode.manual,
            answer_text="Six years of verified Rust distributed systems work.",
            evidence=[
                AnswerEvidenceRef(
                    kind=AnswerEvidenceKind.confirmed_fact,
                    source_id="fact-rust-1",
                    field_path="skills",
                )
            ],
            explicit_human_confirmation=True,
        ),
    )

    packet_b = app_svc.create_application_packet(
        profile_id=profile_b,
        job_id=job_2,
        resume_document_id=resume_b.id,
    )

    return {
        "storage": storage,
        "profile_a": profile_a,
        "profile_b": profile_b,
        "job_1": job_1,
        "job_2": job_2,
        "application_a": packet_a.id,
        "application_b": packet_b.id,
        "q_std_a": q_std.id,
        "q_sens_a": q_sens.id,
        "app_service": app_svc,
        "match_repo": match_repo,
    }


def _make_mock_elevenlabs(
    handler_fn,
    *,
    configured: bool = True,
) -> tuple[ElevenLabsClient, list[httpx.Request]]:
    recorded: list[httpx.Request] = []

    def _wrapped(request: httpx.Request) -> httpx.Response:
        recorded.append(request)
        return handler_fn(request)

    client = ElevenLabsClient(
        api_key=TEST_API_KEY if configured else None,
        voice_id=TEST_VOICE_ID if configured else None,
        transport=httpx.MockTransport(_wrapped),
    )
    return client, recorded


# ---------------------------------------------------------------------------
# 1. Local Deterministic Match & Application Endpoints (EN / ES / ZH)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("language", ["en", "es", "zh"])
def test_match_and_application_briefing_endpoints_multilingual_zero_network_and_readonly(
    tmp_path: Path,
    language: str,
):
    env = _seed_voice_env(tmp_path)
    storage: EncryptedStorage = env["storage"]

    # Confirm the sensitive question with a canary value that MUST NEVER appear in any response
    env["app_service"].confirm_answer(
        env["application_a"],
        env["q_sens_a"],
        answer_text=CANARY_SENSITIVE_ANSWER,
        explicit_human_confirmation=True,
    )
    # Prepare and locally approve application A so human-boundary wording is verified
    env["app_service"].prepare_for_review(env["application_a"])
    env["app_service"].approve_application(env["application_a"], explicit_confirmation=True)

    el_client, el_requests = _make_mock_elevenlabs(
        lambda _req: pytest.fail("Transcript endpoints must NEVER call ElevenLabs")
    )
    service = VoiceBriefingService(storage, elevenlabs_client=el_client)
    app = _build_isolated_app(storage, service)
    client = TestClient(app)

    before_snap = _snapshot_database(storage)
    before_changes = storage.connection.total_changes

    # Match briefing
    match_resp = client.post(
        f"/api/v1/profiles/{env['profile_a']}/matches/{env['job_1']}/voice-briefing",
        headers=_auth_headers(),
        json={"language": language},
    )
    assert match_resp.status_code == 200
    assert match_resp.headers["cache-control"] == "no-store"
    m_body = match_resp.json()
    assert m_body["kind"] == "match"
    assert m_body["language"] == language
    assert m_body["profile_id"] == env["profile_a"]
    assert m_body["job_id"] == env["job_1"]
    assert m_body["application_id"] is None
    assert m_body["contains_sensitive_data"] is False
    assert m_body["external_tts_available"] is True
    assert m_body["external_synthesis_disclosure"] == EXTERNAL_SYNTHESIS_DISCLOSURE
    assert m_body["human_boundary_notice"] == VOICE_BRIEFING_HUMAN_BOUNDARY_NOTICE
    assert m_body["character_count"] == len(m_body["transcript"])
    assert m_body["transcript_digest"] == compute_briefing_digest(
        kind="match",
        profile_id=env["profile_a"],
        job_id=env["job_1"],
        application_id=None,
        language=language,  # type: ignore[arg-type]
        transcript=m_body["transcript"],
    )
    assert "84" in m_body["transcript"]
    assert "Northstar Labs" in m_body["transcript"]

    # Deterministic repeatability
    match_resp_2 = client.post(
        f"/api/v1/profiles/{env['profile_a']}/matches/{env['job_1']}/voice-briefing",
        headers=_auth_headers(),
        json={"language": language},
    )
    assert match_resp_2.status_code == 200
    assert match_resp_2.json() == m_body

    # Application briefing
    app_resp = client.post(
        f"/api/v1/profiles/{env['profile_a']}/applications/{env['application_a']}/voice-briefing",
        headers=_auth_headers(),
        json={"language": language},
    )
    assert app_resp.status_code == 200
    assert app_resp.headers["cache-control"] == "no-store"
    a_body = app_resp.json()
    assert a_body["kind"] == "application"
    assert a_body["language"] == language
    assert a_body["profile_id"] == env["profile_a"]
    assert a_body["job_id"] == env["job_1"]
    assert a_body["application_id"] == env["application_a"]
    assert a_body["contains_sensitive_data"] is False
    assert a_body["metadata"]["sensitive_content_included"] is False
    assert a_body["transcript_digest"] == compute_briefing_digest(
        kind="application",
        profile_id=env["profile_a"],
        job_id=env["job_1"],
        application_id=env["application_a"],
        language=language,  # type: ignore[arg-type]
        transcript=a_body["transcript"],
    )

    # Human-boundary wording for locally approved application
    if language == "en":
        assert "Nothing has been submitted." in a_body["transcript"]
    elif language == "es":
        assert "No se ha enviado nada." in a_body["transcript"]
    else:
        assert "尚未提交任何申请" in a_body["transcript"]

    # Strict privacy: zero PII, zero sensitive question prompt, zero raw sensitive answers
    combined = json.dumps(m_body) + json.dumps(a_body)
    for forbidden in (
        "Elena Vance",
        "elena.vance@private.example.com",
        "+1-555-234-9876",
        "742 Evergreen Terrace",
        CANARY_SENSITIVE_ANSWER,
        CANARY_SENSITIVE_PROMPT,
        TEST_API_KEY,
    ):
        assert forbidden not in combined

    # Zero provider calls and zero database mutations
    assert el_requests == []
    assert storage.connection.total_changes == before_changes
    assert _snapshot_database(storage) == before_snap


def test_stale_application_briefing_reports_staleness_without_mutating_database(tmp_path: Path):
    env = _seed_voice_env(tmp_path)
    storage: EncryptedStorage = env["storage"]

    # Mutate underlying job hash so application A becomes stale in DB (state still 'needs_input')
    with storage.transaction() as conn:
        conn.execute(
            "UPDATE jobs SET content_hash=? WHERE id=?",
            (hashlib.sha256(b"job-voice-1-mutated").hexdigest(), env["job_1"]),
        )

    before_snap = _snapshot_database(storage)
    before_changes = storage.connection.total_changes

    service = VoiceBriefingService(storage)
    client = TestClient(_build_isolated_app(storage, service))

    resp = client.post(
        f"/api/v1/profiles/{env['profile_a']}/applications/{env['application_a']}/voice-briefing",
        headers=_auth_headers(),
        json={"language": "en"},
    )
    assert resp.status_code == 200
    assert resp.headers["cache-control"] == "no-store"
    body = resp.json()
    assert "Source information changed" in body["transcript"]
    assert "One sensitive question still requires your input." in body["transcript"]
    assert CANARY_SENSITIVE_PROMPT not in body["transcript"]

    # Strictly read-only: application state was NOT rewritten to 'stale' and no event was inserted
    assert storage.connection.total_changes == before_changes
    assert _snapshot_database(storage) == before_snap


# ---------------------------------------------------------------------------
# 2. Authentication, Locked Storage, Missing & Unauthorized Resources
# ---------------------------------------------------------------------------


def test_auth_locked_storage_missing_and_cross_profile_ownership(tmp_path: Path):
    env = _seed_voice_env(tmp_path)
    storage: EncryptedStorage = env["storage"]
    el_client, el_requests = _make_mock_elevenlabs(
        lambda _req: pytest.fail("Rejected requests must never call ElevenLabs")
    )
    service = VoiceBriefingService(storage, elevenlabs_client=el_client)
    client = TestClient(_build_isolated_app(storage, service))

    valid_digest = "a" * 64
    endpoints = [
        (
            f"/api/v1/profiles/{env['profile_a']}/matches/{env['job_1']}/voice-briefing",
            {"language": "en"},
        ),
        (
            f"/api/v1/profiles/{env['profile_a']}/applications/{env['application_a']}/voice-briefing",
            {"language": "en"},
        ),
        (
            f"/api/v1/profiles/{env['profile_a']}/voice-briefings/synthesize",
            {
                "kind": "match",
                "job_id": env["job_1"],
                "language": "en",
                "reviewed_transcript_digest": valid_digest,
                "explicit_user_authorization": True,
            },
        ),
    ]

    # 401 unauthorized (missing and wrong session header)
    for path, payload in endpoints:
        r_missing = client.post(path, json=payload)
        assert r_missing.status_code == 401
        assert r_missing.headers["cache-control"] == "no-store"

        r_wrong = client.post(path, headers={"X-JOBN-Session": "wrong-token"}, json=payload)
        assert r_wrong.status_code == 401
        assert r_wrong.headers["cache-control"] == "no-store"

    # 423 locked storage
    storage.lock()
    try:
        for path, payload in endpoints:
            r_locked = client.post(path, headers=_auth_headers(), json=payload)
            assert r_locked.status_code == 423
            assert r_locked.headers["cache-control"] == "no-store"
    finally:
        storage.unlock()

    # 404 missing resources
    for path in (
        f"/api/v1/profiles/nonexistent-profile/matches/{env['job_1']}/voice-briefing",
        f"/api/v1/profiles/{env['profile_a']}/matches/nonexistent-job/voice-briefing",
        f"/api/v1/profiles/{env['profile_a']}/matches/{env['job_2']}/voice-briefing",
        f"/api/v1/profiles/nonexistent-profile/applications/{env['application_a']}/voice-briefing",
        f"/api/v1/profiles/{env['profile_a']}/applications/nonexistent-app/voice-briefing",
    ):
        r_404 = client.post(path, headers=_auth_headers(), json={"language": "en"})
        assert r_404.status_code == 404
        assert r_404.headers["cache-control"] == "no-store"
        assert r_404.json()["detail"]["error"]["code"] == "not_found"

    # 403 cross-profile application ownership violation (both briefing and synthesize)
    r_own_brief = client.post(
        f"/api/v1/profiles/{env['profile_a']}/applications/{env['application_b']}/voice-briefing",
        headers=_auth_headers(),
        json={"language": "en"},
    )
    assert r_own_brief.status_code == 403
    assert r_own_brief.headers["cache-control"] == "no-store"
    assert r_own_brief.json()["detail"]["error"]["code"] == "resource_ownership_mismatch"

    r_own_synth = client.post(
        f"/api/v1/profiles/{env['profile_a']}/voice-briefings/synthesize",
        headers=_auth_headers(),
        json={
            "kind": "application",
            "application_id": env["application_b"],
            "language": "en",
            "reviewed_transcript_digest": valid_digest,
            "explicit_user_authorization": True,
        },
    )
    assert r_own_synth.status_code == 403
    assert r_own_synth.headers["cache-control"] == "no-store"
    assert r_own_synth.json()["detail"]["error"]["code"] == "resource_ownership_mismatch"

    assert el_requests == []


# ---------------------------------------------------------------------------
# 3. Strict DTO Validation, Injection Rejection & Oversized Requests
# ---------------------------------------------------------------------------


def test_rejects_extra_fields_transcript_injection_forged_scores_and_oversized_bodies(
    tmp_path: Path,
):
    env = _seed_voice_env(tmp_path)
    storage: EncryptedStorage = env["storage"]
    el_client, el_requests = _make_mock_elevenlabs(
        lambda _req: pytest.fail("Invalid DTOs must never call ElevenLabs")
    )
    service = VoiceBriefingService(storage, elevenlabs_client=el_client)
    client = TestClient(_build_isolated_app(storage, service))

    match_url = f"/api/v1/profiles/{env['profile_a']}/matches/{env['job_1']}/voice-briefing"
    app_url = (
        f"/api/v1/profiles/{env['profile_a']}/applications/{env['application_a']}/voice-briefing"
    )
    synth_url = f"/api/v1/profiles/{env['profile_a']}/voice-briefings/synthesize"

    valid_digest = client.post(match_url, headers=_auth_headers(), json={}).json()[
        "transcript_digest"
    ]

    # Arbitrary transcript injection & client-forged scores/privacy metadata on ALL 3 endpoints
    injected_marker = "INJECTED_ARBITRARY_TRANSCRIPT_PROMPT_12345"
    bad_requests = [
        (match_url, {"language": "en", "transcript": injected_marker}),
        (match_url, {"language": "en", "compatibility_score": 100.0, "verified_skills": ["Fake"]}),
        (match_url, {"language": "en", "contains_sensitive_data": False}),
        (match_url, {"language": "fr"}),
        (app_url, {"language": "en", "state": "submitted", "is_ready": True}),
        (app_url, {"language": "en", "transcript": injected_marker}),
        (
            synth_url,
            {
                "kind": "match",
                "job_id": env["job_1"],
                "language": "en",
                "reviewed_transcript_digest": valid_digest,
                "explicit_user_authorization": True,
                "transcript": injected_marker,
            },
        ),
        (
            synth_url,
            {
                "kind": "match",
                "job_id": env["job_1"],
                "language": "en",
                "reviewed_transcript_digest": valid_digest,
                "explicit_user_authorization": True,
                "text": injected_marker,
            },
        ),
        (
            synth_url,
            {
                "kind": "match",
                "job_id": env["job_1"],
                "language": "en",
                "reviewed_transcript_digest": valid_digest,
                "explicit_user_authorization": True,
                "score": 99.9,
                "contains_sensitive_data": False,
            },
        ),
        # Non-boolean authorization coercion rejected by StrictBool
        (
            synth_url,
            {
                "kind": "match",
                "job_id": env["job_1"],
                "language": "en",
                "reviewed_transcript_digest": valid_digest,
                "explicit_user_authorization": "true",
            },
        ),
        # Invalid digest format (not 64 lowercase hex)
        (
            synth_url,
            {
                "kind": "match",
                "job_id": env["job_1"],
                "language": "en",
                "reviewed_transcript_digest": "not-a-valid-sha256",
                "explicit_user_authorization": True,
            },
        ),
        # Ambiguous or mismatched target IDs
        (
            synth_url,
            {
                "kind": "match",
                "job_id": env["job_1"],
                "application_id": env["application_a"],
                "language": "en",
                "reviewed_transcript_digest": valid_digest,
                "explicit_user_authorization": True,
            },
        ),
        (
            synth_url,
            {
                "kind": "application",
                "job_id": env["job_1"],
                "language": "en",
                "reviewed_transcript_digest": valid_digest,
                "explicit_user_authorization": True,
            },
        ),
    ]

    for url, payload in bad_requests:
        resp = client.post(url, headers=_auth_headers(), json=payload)
        assert resp.status_code == 422
        assert resp.headers["cache-control"] == "no-store"
        assert resp.json()["error"]["code"] == "validation_error"
        # Sanitized 422 never echoes rejected untrusted input back
        assert injected_marker not in resp.text

    # Malformed JSON body
    r_malformed = client.post(
        synth_url,
        headers={**_auth_headers(), "Content-Type": "application/json"},
        content=b"{malformed_json",
    )
    assert r_malformed.status_code == 422
    assert r_malformed.headers["cache-control"] == "no-store"

    # Oversized body (> MAX_VOICE_REQUEST_BYTES)
    oversized = b'{"language":"en","pad":"' + (b"x" * (MAX_VOICE_REQUEST_BYTES + 128)) + b'"}'
    r_big = client.post(
        synth_url,
        headers={**_auth_headers(), "Content-Type": "application/json"},
        content=oversized,
    )
    assert r_big.status_code == 413
    assert r_big.headers["cache-control"] == "no-store"
    assert r_big.json()["error"]["code"] == "request_too_large"

    assert el_requests == []


# ---------------------------------------------------------------------------
# 4. Consent Binding, Stale Digest Rejection & Evidence Change After Review
# ---------------------------------------------------------------------------


def test_consent_missing_invalid_digest_and_evidence_mutation_after_review(tmp_path: Path):
    env = _seed_voice_env(tmp_path)
    storage: EncryptedStorage = env["storage"]
    el_client, el_requests = _make_mock_elevenlabs(
        lambda _req: httpx.Response(
            200,
            headers={"content-type": "audio/mpeg", "request-id": "req_ok_1"},
            content=FAKE_MP3_BYTES,
        )
    )
    service = VoiceBriefingService(storage, elevenlabs_client=el_client)
    client = TestClient(_build_isolated_app(storage, service))

    match_url = f"/api/v1/profiles/{env['profile_a']}/matches/{env['job_1']}/voice-briefing"
    app_url = (
        f"/api/v1/profiles/{env['profile_a']}/applications/{env['application_a']}/voice-briefing"
    )
    synth_url = f"/api/v1/profiles/{env['profile_a']}/voice-briefings/synthesize"

    match_en = client.post(match_url, headers=_auth_headers(), json={"language": "en"}).json()
    digest_match_en = match_en["transcript_digest"]

    # Missing explicit_user_authorization (False & omitted) -> 403, 0 provider calls
    for consent_payload in (
        {
            "kind": "match",
            "job_id": env["job_1"],
            "language": "en",
            "reviewed_transcript_digest": digest_match_en,
            "explicit_user_authorization": False,
        },
        {
            "kind": "match",
            "job_id": env["job_1"],
            "language": "en",
            "reviewed_transcript_digest": digest_match_en,
        },
    ):
        r_no_consent = client.post(synth_url, headers=_auth_headers(), json=consent_payload)
        assert r_no_consent.status_code == 403
        assert r_no_consent.headers["cache-control"] == "no-store"
        assert r_no_consent.json()["detail"]["error"]["code"] == "explicit_authorization_required"

    # Wrong digest -> 409, 0 provider calls
    r_wrong_digest = client.post(
        synth_url,
        headers=_auth_headers(),
        json={
            "kind": "match",
            "job_id": env["job_1"],
            "language": "en",
            "reviewed_transcript_digest": "0" * 64,
            "explicit_user_authorization": True,
        },
    )
    assert r_wrong_digest.status_code == 409
    assert r_wrong_digest.headers["cache-control"] == "no-store"
    assert r_wrong_digest.json()["detail"]["error"]["code"] == "stale_briefing_digest"

    # Cross-language replay (EN digest used to request ES synthesis) -> 409, 0 provider calls
    r_wrong_lang = client.post(
        synth_url,
        headers=_auth_headers(),
        json={
            "kind": "match",
            "job_id": env["job_1"],
            "language": "es",
            "reviewed_transcript_digest": digest_match_en,
            "explicit_user_authorization": True,
        },
    )
    assert r_wrong_lang.status_code == 409
    assert r_wrong_lang.json()["detail"]["error"]["code"] == "stale_briefing_digest"

    # Cross-kind replay (match digest used for application synthesis) -> 409, 0 provider calls
    r_wrong_kind = client.post(
        synth_url,
        headers=_auth_headers(),
        json={
            "kind": "application",
            "application_id": env["application_a"],
            "language": "en",
            "reviewed_transcript_digest": digest_match_en,
            "explicit_user_authorization": True,
        },
    )
    assert r_wrong_kind.status_code == 409
    assert r_wrong_kind.json()["detail"]["error"]["code"] == "stale_briefing_digest"

    assert el_requests == []

    # Mutate authoritative M04 match evidence AFTER user reviewed digest_match_en
    with storage.transaction() as conn:
        conn.execute(
            "UPDATE job_matches SET score=? WHERE profile_id=? AND job_id=?",
            (92.0, env["profile_a"], env["job_1"]),
        )

    r_stale_match = client.post(
        synth_url,
        headers=_auth_headers(),
        json={
            "kind": "match",
            "job_id": env["job_1"],
            "language": "en",
            "reviewed_transcript_digest": digest_match_en,
            "explicit_user_authorization": True,
        },
    )
    assert r_stale_match.status_code == 409
    assert r_stale_match.headers["cache-control"] == "no-store"
    assert r_stale_match.json()["detail"]["error"]["code"] == "stale_briefing_digest"
    assert el_requests == []

    # Re-generate updated briefing -> new digest succeeds cleanly
    match_en_v2 = client.post(match_url, headers=_auth_headers(), json={"language": "en"}).json()
    assert match_en_v2["transcript_digest"] != digest_match_en
    assert "92" in match_en_v2["transcript"]

    r_ok_match = client.post(
        synth_url,
        headers=_auth_headers(),
        json={
            "kind": "match",
            "job_id": env["job_1"],
            "language": "en",
            "reviewed_transcript_digest": match_en_v2["transcript_digest"],
            "explicit_user_authorization": True,
        },
    )
    assert r_ok_match.status_code == 200
    assert r_ok_match.headers["cache-control"] == "no-store"
    assert r_ok_match.json()["status"] == "audio_generated"
    assert r_ok_match.json()["audio_generated"] is True
    assert len(el_requests) == 1

    # Application evidence change after review also invalidates reviewed digest
    app_en_v1 = client.post(app_url, headers=_auth_headers(), json={"language": "en"}).json()
    env["app_service"].confirm_answer(
        env["application_a"],
        env["q_sens_a"],
        answer_text=CANARY_SENSITIVE_ANSWER,
        explicit_human_confirmation=True,
    )

    r_stale_app = client.post(
        synth_url,
        headers=_auth_headers(),
        json={
            "kind": "application",
            "application_id": env["application_a"],
            "language": "en",
            "reviewed_transcript_digest": app_en_v1["transcript_digest"],
            "explicit_user_authorization": True,
        },
    )
    assert r_stale_app.status_code == 409
    assert r_stale_app.json()["detail"]["error"]["code"] == "stale_briefing_digest"
    assert len(el_requests) == 1  # No new provider call


# ---------------------------------------------------------------------------
# 5. Successful Synthesis & Graceful Degradation (Unconfigured / Errors)
# ---------------------------------------------------------------------------


def test_successful_mocked_audio_synthesis_match_and_application(tmp_path: Path):
    env = _seed_voice_env(tmp_path)
    storage: EncryptedStorage = env["storage"]
    el_client, el_requests = _make_mock_elevenlabs(
        lambda _req: httpx.Response(
            200,
            headers={"content-type": "audio/mpeg", "request-id": "req_voice_42"},
            content=FAKE_MP3_BYTES,
        )
    )
    service = VoiceBriefingService(storage, elevenlabs_client=el_client)
    client = TestClient(_build_isolated_app(storage, service))

    before_snap = _snapshot_database(storage)
    before_changes = storage.connection.total_changes

    brief = client.post(
        f"/api/v1/profiles/{env['profile_a']}/applications/{env['application_a']}/voice-briefing",
        headers=_auth_headers(),
        json={"language": "es"},
    ).json()

    resp = client.post(
        f"/api/v1/profiles/{env['profile_a']}/voice-briefings/synthesize",
        headers=_auth_headers(),
        json={
            "kind": "application",
            "application_id": env["application_a"],
            "language": "es",
            "reviewed_transcript_digest": brief["transcript_digest"],
            "explicit_user_authorization": True,
        },
    )
    assert resp.status_code == 200
    assert resp.headers["cache-control"] == "no-store"
    body = resp.json()

    assert body["status"] == "audio_generated"
    assert body["audio_generated"] is True
    assert body["provider"] == "elevenlabs"
    assert body["fallback_reason"] is None
    assert body["fallback_message"] is None
    assert body["briefing"]["transcript"] == brief["transcript"]
    assert body["briefing"]["transcript_digest"] == brief["transcript_digest"]

    audio = body["audio"]
    assert audio["content_type"] == "audio/mpeg"
    assert audio["encoding"] == "base64"
    assert base64.b64decode(audio["audio_base64"]) == FAKE_MP3_BYTES
    assert audio["byte_length"] == len(FAKE_MP3_BYTES)
    assert audio["model_id"] == "eleven_multilingual_v2"
    assert audio["output_format"] == "mp3_44100_128"
    assert audio["request_id"] == "req_voice_42"

    assert len(el_requests) == 1
    sent_payload = json.loads(el_requests[0].content.decode("utf-8"))
    assert sent_payload["text"] == brief["transcript"]
    assert CANARY_SENSITIVE_ANSWER not in el_requests[0].content.decode("utf-8")
    assert CANARY_SENSITIVE_PROMPT not in el_requests[0].content.decode("utf-8")

    # Zero DB writes even on successful synthesis
    assert storage.connection.total_changes == before_changes
    assert _snapshot_database(storage) == before_snap


@pytest.mark.parametrize("inject_unconfigured_client", [False, True])
def test_unconfigured_provider_degrades_gracefully_with_zero_network_calls(
    tmp_path: Path,
    inject_unconfigured_client: bool,
):
    env = _seed_voice_env(tmp_path)
    storage: EncryptedStorage = env["storage"]

    el_requests: list[httpx.Request] = []
    if inject_unconfigured_client:
        el_client, el_requests = _make_mock_elevenlabs(
            lambda _req: pytest.fail("Unconfigured client must make zero network calls"),
            configured=False,
        )
    else:
        el_client = None

    service = VoiceBriefingService(storage, elevenlabs_client=el_client)
    assert service.external_tts_available is False
    client = TestClient(_build_isolated_app(storage, service))

    brief_resp = client.post(
        f"/api/v1/profiles/{env['profile_a']}/matches/{env['job_1']}/voice-briefing",
        headers=_auth_headers(),
        json={"language": "en"},
    )
    assert brief_resp.status_code == 200
    brief = brief_resp.json()
    assert brief["external_tts_available"] is False

    synth_resp = client.post(
        f"/api/v1/profiles/{env['profile_a']}/voice-briefings/synthesize",
        headers=_auth_headers(),
        json={
            "kind": "match",
            "job_id": env["job_1"],
            "language": "en",
            "reviewed_transcript_digest": brief["transcript_digest"],
            "explicit_user_authorization": True,
        },
    )
    assert synth_resp.status_code == 200
    assert synth_resp.headers["cache-control"] == "no-store"
    body = synth_resp.json()
    assert body["status"] == "transcript_fallback"
    assert body["audio_generated"] is False
    assert body["fallback_reason"] == "provider_unconfigured"
    assert body["audio"] is None
    assert body["briefing"]["transcript"] == brief["transcript"]
    assert el_requests == []


@pytest.mark.parametrize(
    ("handler", "expected_reason"),
    [
        (
            lambda req: (_ for _ in ()).throw(httpx.ReadTimeout("timeout", request=req)),
            "provider_timeout",
        ),
        (
            lambda req: (_ for _ in ()).throw(httpx.ConnectError("refused", request=req)),
            "provider_connection_error",
        ),
        (
            lambda _req: httpx.Response(429, text=CANARY_PROVIDER_BODY),
            "provider_rate_limited",
        ),
        (
            lambda _req: httpx.Response(401, text=CANARY_PROVIDER_BODY),
            "provider_auth_failed",
        ),
        (
            lambda _req: httpx.Response(403, text=CANARY_PROVIDER_BODY),
            "provider_forbidden",
        ),
        (
            lambda _req: httpx.Response(503, text=CANARY_PROVIDER_BODY),
            "provider_unavailable",
        ),
        (
            lambda _req: httpx.Response(
                200,
                headers={"content-type": "application/json"},
                text=CANARY_PROVIDER_BODY,
            ),
            "invalid_provider_response",
        ),
        (
            lambda _req: httpx.Response(
                200,
                headers={"content-type": "audio/mpeg"},
                content=b"",
            ),
            "invalid_provider_response",
        ),
    ],
)
def test_provider_failure_modes_preserve_transcript_sanitize_errors_and_never_retry(
    tmp_path: Path,
    handler,
    expected_reason: str,
    caplog: pytest.LogCaptureFixture,
):
    env = _seed_voice_env(tmp_path)
    storage: EncryptedStorage = env["storage"]
    el_client, el_requests = _make_mock_elevenlabs(handler)
    service = VoiceBriefingService(storage, elevenlabs_client=el_client)
    client = TestClient(_build_isolated_app(storage, service))

    brief = client.post(
        f"/api/v1/profiles/{env['profile_a']}/matches/{env['job_1']}/voice-briefing",
        headers=_auth_headers(),
        json={"language": "zh"},
    ).json()

    with caplog.at_level(logging.DEBUG):
        resp = client.post(
            f"/api/v1/profiles/{env['profile_a']}/voice-briefings/synthesize",
            headers=_auth_headers(),
            json={
                "kind": "match",
                "job_id": env["job_1"],
                "language": "zh",
                "reviewed_transcript_digest": brief["transcript_digest"],
                "explicit_user_authorization": True,
            },
        )

    assert resp.status_code == 200
    assert resp.headers["cache-control"] == "no-store"
    body = resp.json()
    assert body["status"] == "transcript_fallback"
    assert body["audio_generated"] is False
    assert body["fallback_reason"] == expected_reason
    assert body["fallback_message"]
    assert body["audio"] is None
    assert body["briefing"]["transcript"] == brief["transcript"]

    # Zero automatic retries (strictly 1 provider call)
    assert len(el_requests) == 1

    # Zero secret or raw upstream error leakage
    combined = resp.text + caplog.text
    assert TEST_API_KEY not in combined
    assert "RAW_UPSTREAM_LEAK_777" not in combined


# ---------------------------------------------------------------------------
# 6. Process-Local Duplicate Suppression & Bounded Concurrency Controls
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_duplicate_concurrent_synthesis_rejected_with_single_provider_call(tmp_path: Path):
    env = _seed_voice_env(tmp_path)
    storage: EncryptedStorage = env["storage"]

    started = asyncio.Event()
    release = asyncio.Event()
    provider_calls = 0

    async def _gated_handler(request: httpx.Request) -> httpx.Response:
        nonlocal provider_calls
        provider_calls += 1
        started.set()
        await release.wait()
        return httpx.Response(
            200,
            headers={"content-type": "audio/mpeg"},
            content=FAKE_MP3_BYTES,
        )

    el_client = ElevenLabsClient(
        api_key=TEST_API_KEY,
        voice_id=TEST_VOICE_ID,
        transport=httpx.MockTransport(_gated_handler),
    )
    service = VoiceBriefingService(
        storage,
        elevenlabs_client=el_client,
        max_concurrent_syntheses=2,
    )
    app = _build_isolated_app(storage, service)

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as ac:
        brief = (
            await ac.post(
                f"/api/v1/profiles/{env['profile_a']}/matches/{env['job_1']}/voice-briefing",
                headers=_auth_headers(),
                json={"language": "en"},
            )
        ).json()

        payload = {
            "kind": "match",
            "job_id": env["job_1"],
            "language": "en",
            "reviewed_transcript_digest": brief["transcript_digest"],
            "explicit_user_authorization": True,
        }
        synth_url = f"/api/v1/profiles/{env['profile_a']}/voice-briefings/synthesize"

        task_1 = asyncio.create_task(ac.post(synth_url, headers=_auth_headers(), json=payload))
        await started.wait()

        # Duplicate simultaneous request for the exact same digest must be rejected with 409
        dup_resp = await ac.post(synth_url, headers=_auth_headers(), json=payload)
        assert dup_resp.status_code == 409
        assert dup_resp.headers["cache-control"] == "no-store"
        assert dup_resp.json()["detail"]["error"]["code"] == "duplicate_synthesis_in_progress"

        release.set()
        first_resp = await task_1
        assert first_resp.status_code == 200
        assert first_resp.json()["status"] == "audio_generated"
        assert provider_calls == 1

        # After completion, in-flight slot is cleaned up and a new explicit request succeeds
        follow_up = await ac.post(synth_url, headers=_auth_headers(), json=payload)
        assert follow_up.status_code == 200
        assert follow_up.json()["status"] == "audio_generated"
        assert provider_calls == 2


@pytest.mark.asyncio
async def test_bounded_concurrency_rejects_excess_simultaneous_syntheses_with_429(tmp_path: Path):
    env = _seed_voice_env(tmp_path)
    storage: EncryptedStorage = env["storage"]

    both_started = asyncio.Event()
    release = asyncio.Event()
    provider_calls = 0

    async def _gated_handler(request: httpx.Request) -> httpx.Response:
        nonlocal provider_calls
        provider_calls += 1
        if provider_calls >= 2:
            both_started.set()
        await release.wait()
        return httpx.Response(
            200,
            headers={"content-type": "audio/mpeg"},
            content=FAKE_MP3_BYTES,
        )

    el_client = ElevenLabsClient(
        api_key=TEST_API_KEY,
        voice_id=TEST_VOICE_ID,
        transport=httpx.MockTransport(_gated_handler),
    )
    service = VoiceBriefingService(
        storage,
        elevenlabs_client=el_client,
        max_concurrent_syntheses=2,
    )
    app = _build_isolated_app(storage, service)

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as ac:
        match_url = f"/api/v1/profiles/{env['profile_a']}/matches/{env['job_1']}/voice-briefing"
        synth_url = f"/api/v1/profiles/{env['profile_a']}/voice-briefings/synthesize"

        digests = {}
        for lang in ("en", "es", "zh"):
            b = (await ac.post(match_url, headers=_auth_headers(), json={"language": lang})).json()
            digests[lang] = b["transcript_digest"]

        def _req(lang: str) -> dict[str, Any]:
            return {
                "kind": "match",
                "job_id": env["job_1"],
                "language": lang,
                "reviewed_transcript_digest": digests[lang],
                "explicit_user_authorization": True,
            }

        t1 = asyncio.create_task(ac.post(synth_url, headers=_auth_headers(), json=_req("en")))
        t2 = asyncio.create_task(ac.post(synth_url, headers=_auth_headers(), json=_req("es")))
        await both_started.wait()

        # Third distinct simultaneous synthesis exceeds max_concurrent_syntheses=2 -> 429
        r3 = await ac.post(synth_url, headers=_auth_headers(), json=_req("zh"))
        assert r3.status_code == 429
        assert r3.headers["cache-control"] == "no-store"
        assert r3.json()["detail"]["error"]["code"] == "synthesis_concurrency_limit_reached"
        assert provider_calls == 2

        release.set()
        r1, r2 = await asyncio.gather(t1, t2)
        assert r1.status_code == 200
        assert r2.status_code == 200

        # Slot released cleanly after completion
        r3_after = await ac.post(synth_url, headers=_auth_headers(), json=_req("zh"))
        assert r3_after.status_code == 200
        assert r3_after.json()["status"] == "audio_generated"
        assert provider_calls == 3


# ---------------------------------------------------------------------------
# 7. Isolated OpenAPI Contract & Static Architectural Guards
# ---------------------------------------------------------------------------


def test_isolated_openapi_contract_and_strict_request_schemas(tmp_path: Path):
    env = _seed_voice_env(tmp_path)
    storage: EncryptedStorage = env["storage"]
    service = VoiceBriefingService(storage)
    app = _build_isolated_app(storage, service)

    schema = app.openapi()
    expected_paths = {
        "/api/v1/profiles/{profile_id}/matches/{job_id}/voice-briefing",
        "/api/v1/profiles/{profile_id}/applications/{application_id}/voice-briefing",
        "/api/v1/profiles/{profile_id}/voice-briefings/synthesize",
    }
    assert set(schema["paths"].keys()) == expected_paths

    for path in expected_paths:
        assert list(schema["paths"][path].keys()) == ["post"]
        assert schema["paths"][path]["post"]["tags"] == ["voice-briefings"]

    components = schema["components"]["schemas"]
    for req_schema_name in (
        "MatchVoiceBriefingRequest",
        "ApplicationVoiceBriefingRequest",
        "SynthesizeVoiceBriefingRequest",
    ):
        req_schema = components[req_schema_name]
        assert req_schema.get("additionalProperties") is False
        assert "transcript" not in req_schema.get("properties", {})
        assert "score" not in req_schema.get("properties", {})
        assert "contains_sensitive_data" not in req_schema.get("properties", {})


def test_service_and_router_static_isolation_and_readonly_sql_guards():
    forbidden_roots = {
        "elevenlabs",
        "vonage",
        "ollama",
        "os",
        "pathlib",
        "tempfile",
        "shutil",
        "subprocess",
        "requests",
    }
    for source_path in (SERVICE_SOURCE_PATH, ROUTER_SOURCE_PATH):
        source = source_path.read_text(encoding="utf-8")
        tree = ast.parse(source)
        imported: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    imported.add(alias.name.split(".")[0])
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported.add(node.module.split(".")[0])
                assert "main" not in node.module.split(".")
                assert "config" not in node.module.split(".")

        assert imported.isdisjoint(forbidden_roots), (
            f"Forbidden imports in {source_path.name}: {imported & forbidden_roots}"
        )

    # Verify EVERY SQL statement passed to conn.execute(...) is strictly read-only SELECT,
    # never uses SELECT *, never selects q.prompt, and never selects raw answer_text column.
    svc_tree = ast.parse(SERVICE_SOURCE_PATH.read_text(encoding="utf-8"))
    sql_queries: list[str] = []
    for node in ast.walk(svc_tree):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "execute"
            and node.args
            and isinstance(node.args[0], ast.Constant)
            and isinstance(node.args[0].value, str)
        ):
            sql_queries.append(node.args[0].value)

    assert len(sql_queries) >= 6
    for sql in sql_queries:
        upper = sql.strip().upper()
        assert upper.startswith("SELECT "), f"Non-SELECT SQL in voice_briefing_service.py: {sql}"
        for dml in ("INSERT", "UPDATE", "DELETE", "REPLACE", "DROP", "ALTER", "CREATE"):
            assert re.search(rf"\b{dml}\b", upper) is None, (
                f"Forbidden SQL keyword '{dml}' in query: {sql}"
            )
        assert "SELECT *" not in upper
        assert "prompt" not in sql.lower()
        # Only boolean presence check inside CASE WHEN is permitted for answer_text
        if "answer_text" in sql.lower():
            assert "CASE WHEN a.answer_text IS NOT NULL" in sql
            assert "AS has_answer_text" in sql
