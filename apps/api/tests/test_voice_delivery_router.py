import asyncio
import hashlib
import json
from pathlib import Path
from typing import Any

import httpx
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import FastAPI, Header, HTTPException
from fastapi.testclient import TestClient

from jobn_api.application_models import (
    AnswerGenerationMode,
    AnswerStatus,
    CreateApplicationQuestionRequest,
    QuestionSensitivity,
    QuestionType,
    UpsertApplicationAnswerRequest,
)
from jobn_api.application_service import ApplicationService
from jobn_api.document_evidence import collect_candidate_evidence, collect_job_requirements
from jobn_api.document_models import CreateDocumentDraftRequest, DocumentType, GenerationMode
from jobn_api.document_repository import DocumentRepository
from jobn_api.matching_models import (
    ConstraintResult,
    ConstraintState,
    EligibilityState,
    EvidenceState,
    MatchResult,
    ScoreComponent,
)
from jobn_api.matching_repository import MatchingRepository
from jobn_api.models import ProfileCreate
from jobn_api.repository import Repository
from jobn_api.storage import EncryptedStorage
from jobn_api.voice_briefing_service import VoiceBriefingService
from jobn_api.voice_delivery_router import create_voice_delivery_router
from jobn_api.voice_delivery_service import VoiceDeliveryService
from jobn_api.vonage_client import VonageVoiceClient

SESSION_TOKEN = "test-m07b-session-token"
TEST_APP_ID = "11111111-2222-3333-4444-555555555555"
TEST_VIRTUAL_NUMBER = "+447700900000"
TEST_USER_PHONE = "+34600123456"
TEST_CALL_UUID = "63f61863-4a51-4f6b-86e1-46edebcf9356"
CANARY_PROFILE_PHONE = "+15559990000"
CANARY_SENSITIVE_PROMPT = "CANARY_VISA_SPONSORSHIP_PROMPT_M07B"
CANARY_SENSITIVE_ANSWER = "CANARY_SECRET_EEO_ANSWER_M07B"


@pytest.fixture(scope="module")
def ephemeral_private_pem() -> str:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    return key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    ).decode("ascii")


def _snapshot_tables(storage: EncryptedStorage) -> dict[str, list[dict[str, Any]]]:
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
            snap[table] = [dict(row) for row in rows]
    return snap


def _seed_isolated_fixture(tmp_path: Path) -> dict[str, Any]:
    storage = EncryptedStorage(tmp_path / "vault")
    storage.unlock()
    repo = Repository(storage)
    match_repo = MatchingRepository(storage)
    doc_repo = DocumentRepository(storage)
    app_svc = ApplicationService(storage)

    profile = repo.create_profile(
        ProfileCreate(
            name="Elena Vance",
            email="elena.vance@example.com",
            phone=CANARY_PROFILE_PHONE,
            location="Madrid",
            headline="Backend Engineer",
            technical_skills=["Python", "FastAPI", "PostgreSQL"],
        )
    )
    other_profile = repo.create_profile(
        ProfileCreate(
            name="Other Candidate",
            email="other@example.com",
            phone="+15551112222",
            location="Remote",
            headline="Engineer",
            technical_skills=["Go"],
        )
    )

    job_id = "job-m07b-router-1"
    ts = "2026-11-29T00:00:00+00:00"
    content_hash = hashlib.sha256(f"{job_id}:Senior Python Engineer".encode()).hexdigest()
    with storage.transaction() as conn:
        conn.execute(
            "INSERT INTO jobs("
            "id,title,company,description,location,country,workplace_type,employment_type,"
            "department,public_job_url,application_url,status,content_hash,provenance_state,"
            "first_seen,last_seen,last_verified,created_at,updated_at) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                job_id,
                "Senior Python Engineer",
                "Acme Cloud",
                "Build Python and FastAPI APIs with PostgreSQL.",
                "Remote",
                "US",
                "remote",
                "full_time",
                "Engineering",
                "https://boards.greenhouse.io/acme/jobs/1",
                "https://boards.greenhouse.io/acme/jobs/1#apply",
                "open",
                content_hash,
                "direct_ats_verified",
                ts,
                ts,
                ts,
                ts,
                ts,
            ),
        )

    match_repo.save_match(
        MatchResult(
            profile_id=profile.id,
            job_id=job_id,
            score=84.0,
            evidence_coverage=86.0,
            semantic=ScoreComponent(state=EvidenceState.available, score=84.0),
            skills=ScoreComponent(state=EvidenceState.available, score=85.0),
            experience=ScoreComponent(state=EvidenceState.available, score=83.0),
            preferences=ScoreComponent(state=EvidenceState.available, score=82.0),
            hard_constraints={"location": ConstraintResult(state=ConstraintState.passed)},
            eligibility_state=EligibilityState.eligible,
            matched_skills=["Python", "FastAPI"],
            skill_gaps=["Kubernetes"],
            unknowns=[],
            provenance_state="verified_public",
            explanation={"summary": "Verified match in Python and FastAPI."},
            profile_content_hash="p-hash-m07b",
            job_content_hash=content_hash,
        )
    )

    cand = collect_candidate_evidence(storage, profile.id)
    req = collect_job_requirements(storage, job_id, cand)
    resume = doc_repo.create_document_draft(
        CreateDocumentDraftRequest(
            profile_id=profile.id,
            job_id=job_id,
            match_id=None,
            document_type=DocumentType.resume,
            generation_mode=GenerationMode.deterministic,
            source_profile_hash=cand.source_profile_hash,
            source_job_hash=req.source_job_hash,
            title="Tailored Python Resume",
            content_json={"sections": [{"title": "Summary", "body": "Python & FastAPI systems."}]},
            plain_text="Python & FastAPI systems.",
            claims=[],
            diffs=[],
        )
    )
    doc_repo.approve_document(resume.id)

    app_packet = app_svc.create_application_packet(
        profile_id=profile.id,
        job_id=job_id,
        resume_document_id=resume.id,
        questions=[
            CreateApplicationQuestionRequest(
                prompt=CANARY_SENSITIVE_PROMPT,
                question_type=QuestionType.yes_no,
                required=True,
                sensitivity=QuestionSensitivity.manual_only,
            )
        ],
    )
    q_id = app_packet.questions[0].id
    app_svc.update_answer(
        app_packet.id,
        q_id,
        UpsertApplicationAnswerRequest(
            status=AnswerStatus.user_confirmed,
            generation_mode=AnswerGenerationMode.manual,
            answer_text=CANARY_SENSITIVE_ANSWER,
            evidence=[],
            explicit_human_confirmation=True,
        ),
    )

    return {
        "storage": storage,
        "repo": repo,
        "profile_id": profile.id,
        "other_profile_id": other_profile.id,
        "job_id": job_id,
        "application_id": app_packet.id,
    }


def _build_isolated_app(
    storage: EncryptedStorage,
    *,
    vonage_client: VonageVoiceClient | None = None,
    max_concurrent_calls: int = 2,
) -> tuple[FastAPI, VoiceDeliveryService]:
    app = FastAPI()

    def require_storage(x_jobn_session: str | None = Header(default=None)) -> None:
        if x_jobn_session != SESSION_TOKEN:
            raise HTTPException(status_code=401, detail="Invalid session token")
        if not storage.unlocked:
            raise HTTPException(status_code=423, detail="encrypted storage is locked")

    briefing_service = VoiceBriefingService(storage, elevenlabs_client=None)
    delivery_service = VoiceDeliveryService(
        briefing_service,
        vonage_client=vonage_client,
        max_concurrent_calls=max_concurrent_calls,
    )
    app.include_router(create_voice_delivery_router(delivery_service, require_storage))
    return app, delivery_service


def test_isolated_router_auth_401_locked_423_ownership_403_not_found_404_and_413(tmp_path):
    fx = _seed_isolated_fixture(tmp_path)
    app, _ = _build_isolated_app(fx["storage"])
    client = TestClient(app)
    headers = {"X-JOBN-Session": SESSION_TOKEN}

    # 401 unauthorized
    r401 = client.post(
        f"/api/v1/profiles/{fx['profile_id']}/voice-deliveries/preview",
        json={"kind": "match", "job_id": fx["job_id"], "language": "es"},
    )
    assert r401.status_code == 401
    assert r401.headers.get("cache-control") == "no-store"

    # 423 locked storage
    fx["storage"].lock()
    r423 = client.post(
        f"/api/v1/profiles/{fx['profile_id']}/voice-deliveries/preview",
        headers=headers,
        json={"kind": "match", "job_id": fx["job_id"], "language": "es"},
    )
    assert r423.status_code == 423
    assert r423.headers.get("cache-control") == "no-store"
    fx["storage"].unlock()

    # 403 ownership mismatch (application belongs to profile_id, not other_profile_id)
    r403 = client.post(
        f"/api/v1/profiles/{fx['other_profile_id']}/voice-deliveries/preview",
        headers=headers,
        json={"kind": "application", "application_id": fx["application_id"], "language": "es"},
    )
    assert r403.status_code == 403
    assert r403.headers.get("cache-control") == "no-store"

    # 404 not found
    r404 = client.post(
        f"/api/v1/profiles/{fx['profile_id']}/voice-deliveries/preview",
        headers=headers,
        json={"kind": "match", "job_id": "missing-job-id", "language": "es"},
    )
    assert r404.status_code == 404
    assert r404.headers.get("cache-control") == "no-store"

    # 413 oversized payload
    r413 = client.post(
        f"/api/v1/profiles/{fx['profile_id']}/voice-deliveries/preview",
        headers={**headers, "Content-Type": "application/json"},
        content=b'{"kind":"match","job_id":"' + (b"x" * 5000) + b'"}',
    )
    assert r413.status_code == 413
    assert r413.headers.get("cache-control") == "no-store"
    assert r413.json()["error"]["code"] == "request_too_large"


def test_preview_call_success_digest_binding_zero_db_writes_and_zero_sensitive_leaks(
    tmp_path,
    ephemeral_private_pem,
):
    fx = _seed_isolated_fixture(tmp_path)
    captured: list[httpx.Request] = []

    def vonage_handler(req: httpx.Request) -> httpx.Response:
        captured.append(req)
        return httpx.Response(
            201,
            json={
                "uuid": TEST_CALL_UUID,
                "status": "started",
                "direction": "outbound",
            },
        )

    vclient = VonageVoiceClient(
        application_id=TEST_APP_ID,
        private_key=ephemeral_private_pem,
        virtual_number=TEST_VIRTUAL_NUMBER,
        transport=httpx.MockTransport(vonage_handler),
    )
    app, _ = _build_isolated_app(fx["storage"], vonage_client=vclient)
    client = TestClient(app)
    headers = {"X-JOBN-Session": SESSION_TOKEN}

    snap_before = _snapshot_tables(fx["storage"])

    # Step 1: 100% local preview (zero provider calls)
    prev = client.post(
        f"/api/v1/profiles/{fx['profile_id']}/voice-deliveries/preview",
        headers=headers,
        json={"kind": "application", "application_id": fx["application_id"], "language": "es"},
    )
    assert prev.status_code == 200
    assert prev.headers.get("cache-control") == "no-store"
    assert len(captured) == 0
    prev_data = prev.json()
    assert prev_data["vonage_language"] == "es-ES"
    assert prev_data["exceeds_max_length"] is False
    assert prev_data["length_status"] == "within_limit"
    assert prev_data["phone_delivery_available"] is True
    assert prev_data["can_place_call"] is True
    assert prev_data["contains_sensitive_data"] is False
    for forbidden in (
        "Elena Vance",
        "elena.vance@example.com",
        CANARY_PROFILE_PHONE,
        CANARY_SENSITIVE_PROMPT,
        CANARY_SENSITIVE_ANSWER,
    ):
        assert forbidden not in prev.text

    # Step 2: Consent gate (explicit_user_authorization=False -> 403)
    no_consent = client.post(
        f"/api/v1/profiles/{fx['profile_id']}/voice-deliveries/call",
        headers=headers,
        json={
            "kind": "application",
            "application_id": fx["application_id"],
            "language": "es",
            "phone_number": TEST_USER_PHONE,
            "reviewed_transcript_digest": prev_data["transcript_digest"],
            "explicit_user_authorization": False,
        },
    )
    assert no_consent.status_code == 403
    assert no_consent.headers.get("cache-control") == "no-store"
    assert len(captured) == 0

    # Step 3: Invalid phone numbers (422 invalid_phone_number, never echoed)
    for bad_phone in ("34600123456", "+34600123456\n", "https://evil.test", "+34600123456,+34600123457"):
        r_bad = client.post(
            f"/api/v1/profiles/{fx['profile_id']}/voice-deliveries/call",
            headers=headers,
            json={
                "kind": "application",
                "application_id": fx["application_id"],
                "language": "es",
                "phone_number": bad_phone,
                "reviewed_transcript_digest": prev_data["transcript_digest"],
                "explicit_user_authorization": True,
            },
        )
        assert r_bad.status_code == 422
        assert r_bad.headers.get("cache-control") == "no-store"
        assert r_bad.json()["detail"]["error"]["code"] == "invalid_phone_number"
        assert bad_phone not in r_bad.text

    # Step 4: Extra/forbidden fields (raw transcript, custom NCCO, custom URL, employer phone) -> 422 sanitized
    for extra_field in (
        {"transcript": "Custom arbitrary text"},
        {"ncco": [{"action": "record"}]},
        {"api_url": "https://evil.example"},
        {"employer_phone": "+14155550199"},
    ):
        r_extra = client.post(
            f"/api/v1/profiles/{fx['profile_id']}/voice-deliveries/call",
            headers=headers,
            json={
                "kind": "application",
                "application_id": fx["application_id"],
                "language": "es",
                "phone_number": TEST_USER_PHONE,
                "reviewed_transcript_digest": prev_data["transcript_digest"],
                "explicit_user_authorization": True,
                **extra_field,
            },
        )
        assert r_extra.status_code == 422
        assert r_extra.headers.get("cache-control") == "no-store"
        assert TEST_USER_PHONE not in r_extra.text
        assert "evil.example" not in r_extra.text

    # Step 5: Stale digest -> 409 stale_briefing_digest (zero Vonage calls)
    r_stale = client.post(
        f"/api/v1/profiles/{fx['profile_id']}/voice-deliveries/call",
        headers=headers,
        json={
            "kind": "application",
            "application_id": fx["application_id"],
            "language": "es",
            "phone_number": TEST_USER_PHONE,
            "reviewed_transcript_digest": "0" * 64,
            "explicit_user_authorization": True,
        },
    )
    assert r_stale.status_code == 409
    assert r_stale.headers.get("cache-control") == "no-store"
    assert r_stale.json()["detail"]["error"]["code"] == "stale_briefing_digest"
    assert len(captured) == 0

    # Step 6: Valid explicitly authorized call -> 200 call_accepted
    call_resp = client.post(
        f"/api/v1/profiles/{fx['profile_id']}/voice-deliveries/call",
        headers=headers,
        json={
            "kind": "application",
            "application_id": fx["application_id"],
            "language": "es",
            "phone_number": TEST_USER_PHONE,
            "reviewed_transcript_digest": prev_data["transcript_digest"],
            "explicit_user_authorization": True,
        },
    )
    assert call_resp.status_code == 200
    assert call_resp.headers.get("cache-control") == "no-store"
    call_data = call_resp.json()
    assert call_data["status"] == "call_accepted"
    assert call_data["call_accepted"] is True
    assert call_data["call_uuid"] == TEST_CALL_UUID
    assert call_data["provider_status"] == "started"
    assert TEST_USER_PHONE not in call_resp.text
    assert CANARY_PROFILE_PHONE not in call_resp.text

    assert len(captured) == 1
    sent_body = json.loads(captured[0].content.decode("utf-8"))
    assert sent_body["to"] == [{"type": "phone", "number": "34600123456"}]
    assert sent_body["from"] == {"type": "phone", "number": "447700900000"}
    assert sent_body["ncco"] == [
        {"action": "talk", "text": prev_data["transcript"], "language": "es-ES"}
    ]
    assert CANARY_PROFILE_PHONE.lstrip("+") not in captured[0].content.decode("utf-8")
    assert CANARY_SENSITIVE_PROMPT not in captured[0].content.decode("utf-8")
    assert CANARY_SENSITIVE_ANSWER not in captured[0].content.decode("utf-8")

    # Zero DB writes across every SQLCipher table
    snap_after = _snapshot_tables(fx["storage"])
    assert snap_before == snap_after


def test_over_1500_char_briefing_returns_422_phone_briefing_too_long_without_truncation(
    tmp_path,
    ephemeral_private_pem,
    monkeypatch,
):
    fx = _seed_isolated_fixture(tmp_path)
    calls = 0

    def fail_transport(_req: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        raise AssertionError("No call should be sent for > 1500 char briefing")

    vclient = VonageVoiceClient(
        application_id=TEST_APP_ID,
        private_key=ephemeral_private_pem,
        virtual_number=TEST_VIRTUAL_NUMBER,
        transport=httpx.MockTransport(fail_transport),
    )
    app, delivery_service = _build_isolated_app(fx["storage"], vonage_client=vclient)

    # Monkeypatch briefing text to 1600 chars (<= 2000 M07A cap, > 1500 Vonage cap)
    original_gen = delivery_service._briefing_service.generate_match_briefing

    def long_gen(profile_id: str, job_id: str, *, language: str = "en"):
        base = original_gen(profile_id, job_id, language=language)  # type: ignore[arg-type]
        long_text = ("Verified match summary sentence. " * 50)[:1600]
        return base.model_copy(
            update={
                "transcript": long_text,
                "character_count": len(long_text),
                "transcript_digest": hashlib.sha256(long_text.encode("utf-8")).hexdigest(),
            }
        )

    monkeypatch.setattr(delivery_service._briefing_service, "generate_match_briefing", long_gen)

    client = TestClient(app)
    headers = {"X-JOBN-Session": SESSION_TOKEN}

    prev = client.post(
        f"/api/v1/profiles/{fx['profile_id']}/voice-deliveries/preview",
        headers=headers,
        json={"kind": "match", "job_id": fx["job_id"], "language": "en"},
    )
    assert prev.status_code == 200
    prev_data = prev.json()
    assert prev_data["character_count"] == 1600
    assert prev_data["exceeds_max_length"] is True
    assert prev_data["length_status"] == "too_long"
    assert prev_data["can_place_call"] is False

    r_call = client.post(
        f"/api/v1/profiles/{fx['profile_id']}/voice-deliveries/call",
        headers=headers,
        json={
            "kind": "match",
            "job_id": fx["job_id"],
            "language": "en",
            "phone_number": TEST_USER_PHONE,
            "reviewed_transcript_digest": prev_data["transcript_digest"],
            "explicit_user_authorization": True,
        },
    )
    assert r_call.status_code == 422
    assert r_call.headers.get("cache-control") == "no-store"
    assert r_call.json()["detail"]["error"]["code"] == "phone_briefing_too_long"
    assert calls == 0


def test_provider_unconfigured_and_provider_error_fallbacks(tmp_path, ephemeral_private_pem):
    fx = _seed_isolated_fixture(tmp_path)
    headers = {"X-JOBN-Session": SESSION_TOKEN}

    # Unconfigured Vonage client -> truthful delivery_unavailable fallback
    app_unconf, _ = _build_isolated_app(fx["storage"], vonage_client=None)
    client_unconf = TestClient(app_unconf)
    prev = client_unconf.post(
        f"/api/v1/profiles/{fx['profile_id']}/voice-deliveries/preview",
        headers=headers,
        json={"kind": "match", "job_id": fx["job_id"], "language": "en"},
    ).json()
    assert prev["phone_delivery_available"] is False
    assert prev["can_place_call"] is False

    res_unconf = client_unconf.post(
        f"/api/v1/profiles/{fx['profile_id']}/voice-deliveries/call",
        headers=headers,
        json={
            "kind": "match",
            "job_id": fx["job_id"],
            "language": "en",
            "phone_number": TEST_USER_PHONE,
            "reviewed_transcript_digest": prev["transcript_digest"],
            "explicit_user_authorization": True,
        },
    )
    assert res_unconf.status_code == 200
    data_u = res_unconf.json()
    assert data_u["status"] == "delivery_unavailable"
    assert data_u["call_accepted"] is False
    assert data_u["fallback_reason"] == "provider_unconfigured"

    # Configured client hitting 401, 429, 503, timeout -> sanitized fallback
    for mode, expected_status, expected_reason in (
        (401, "delivery_unavailable", "provider_auth_failed"),
        (429, "delivery_failed", "provider_rate_limited"),
        (503, "delivery_failed", "provider_unavailable"),
        ("timeout", "delivery_failed", "provider_timeout"),
    ):
        def handler(req: httpx.Request, m=mode) -> httpx.Response:
            if m == "timeout":
                raise httpx.ReadTimeout("timeout", request=req)
            return httpx.Response(m, text="RAW_VONAGE_SECRET_BODY_DO_NOT_LEAK")

        vclient = VonageVoiceClient(
            application_id=TEST_APP_ID,
            private_key=ephemeral_private_pem,
            virtual_number=TEST_VIRTUAL_NUMBER,
            transport=httpx.MockTransport(handler),
        )
        app_err, _ = _build_isolated_app(fx["storage"], vonage_client=vclient)
        c = TestClient(app_err)
        resp = c.post(
            f"/api/v1/profiles/{fx['profile_id']}/voice-deliveries/call",
            headers=headers,
            json={
                "kind": "match",
                "job_id": fx["job_id"],
                "language": "en",
                "phone_number": TEST_USER_PHONE,
                "reviewed_transcript_digest": prev["transcript_digest"],
                "explicit_user_authorization": True,
            },
        )
        assert resp.status_code == 200
        assert resp.headers.get("cache-control") == "no-store"
        body = resp.json()
        assert body["status"] == expected_status
        assert body["call_accepted"] is False
        assert body["fallback_reason"] == expected_reason
        assert "RAW_VONAGE_SECRET_BODY_DO_NOT_LEAK" not in resp.text
        assert TEST_USER_PHONE not in resp.text


@pytest.mark.asyncio
async def test_duplicate_409_and_concurrency_429_guards_and_no_raw_phone_in_memory(
    tmp_path,
    ephemeral_private_pem,
):
    fx = _seed_isolated_fixture(tmp_path)
    gate = asyncio.Event()
    started = asyncio.Event()

    async def slow_handler(_req: httpx.Request) -> httpx.Response:
        started.set()
        await gate.wait()
        return httpx.Response(201, json={"uuid": TEST_CALL_UUID, "status": "started"})

    vclient = VonageVoiceClient(
        application_id=TEST_APP_ID,
        private_key=ephemeral_private_pem,
        virtual_number=TEST_VIRTUAL_NUMBER,
        transport=httpx.MockTransport(slow_handler),
    )
    app, delivery_service = _build_isolated_app(
        fx["storage"],
        vonage_client=vclient,
        max_concurrent_calls=1,
    )

    transport = httpx.ASGITransport(app=app)
    headers = {"X-JOBN-Session": SESSION_TOKEN}
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as ac:
        prev_match = (
            await ac.post(
                f"/api/v1/profiles/{fx['profile_id']}/voice-deliveries/preview",
                headers=headers,
                json={"kind": "match", "job_id": fx["job_id"], "language": "es"},
            )
        ).json()
        prev_app = (
            await ac.post(
                f"/api/v1/profiles/{fx['profile_id']}/voice-deliveries/preview",
                headers=headers,
                json={"kind": "application", "application_id": fx["application_id"], "language": "es"},
            )
        ).json()

        first_task = asyncio.create_task(
            ac.post(
                f"/api/v1/profiles/{fx['profile_id']}/voice-deliveries/call",
                headers=headers,
                json={
                    "kind": "match",
                    "job_id": fx["job_id"],
                    "language": "es",
                    "phone_number": TEST_USER_PHONE,
                    "reviewed_transcript_digest": prev_match["transcript_digest"],
                    "explicit_user_authorization": True,
                },
            )
        )
        await started.wait()

        # Verify raw phone number is NOT stored in memory sets
        for item in delivery_service._in_flight_call_hashes:
            assert TEST_USER_PHONE not in item
            assert "34600123456" not in item

        # Duplicate call -> 409
        dup = await ac.post(
            f"/api/v1/profiles/{fx['profile_id']}/voice-deliveries/call",
            headers=headers,
            json={
                "kind": "match",
                "job_id": fx["job_id"],
                "language": "es",
                "phone_number": TEST_USER_PHONE,
                "reviewed_transcript_digest": prev_match["transcript_digest"],
                "explicit_user_authorization": True,
            },
        )
        assert dup.status_code == 409
        assert dup.json()["detail"]["error"]["code"] == "duplicate_call_in_progress"

        # Different call hitting max_concurrent_calls=1 -> 429
        over = await ac.post(
            f"/api/v1/profiles/{fx['profile_id']}/voice-deliveries/call",
            headers=headers,
            json={
                "kind": "application",
                "application_id": fx["application_id"],
                "language": "es",
                "phone_number": "+14155552671",
                "reviewed_transcript_digest": prev_app["transcript_digest"],
                "explicit_user_authorization": True,
            },
        )
        assert over.status_code == 429
        assert over.json()["detail"]["error"]["code"] == "call_concurrency_limit_reached"

        gate.set()
        first_resp = await first_task
        assert first_resp.status_code == 200
        assert first_resp.json()["call_accepted"] is True
        assert len(delivery_service._in_flight_call_hashes) == 0


def test_isolated_openapi_contract(tmp_path):
    fx = _seed_isolated_fixture(tmp_path)
    app, _ = _build_isolated_app(fx["storage"])
    paths = sorted(app.openapi()["paths"].keys())
    assert paths == [
        "/api/v1/profiles/{profile_id}/voice-deliveries/call",
        "/api/v1/profiles/{profile_id}/voice-deliveries/preview",
    ]
