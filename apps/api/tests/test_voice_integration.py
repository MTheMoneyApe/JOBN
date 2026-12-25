import asyncio
import base64
import hashlib
import logging
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

from jobn_api import main
from jobn_api.application_repository import ApplicationRepository
from jobn_api.config import Settings
from jobn_api.document_repository import DocumentRepository
from jobn_api.elevenlabs_client import (
    DEFAULT_ELEVENLABS_BASE_URL,
    DEFAULT_ELEVENLABS_MODEL_ID,
    ElevenLabsClient,
)
from jobn_api.job_repository import JobRepository
from jobn_api.local_application_client import (
    DEFAULT_APPLICATION_MODEL,
    LocalApplicationClient,
)
from jobn_api.matching_repository import MatchingRepository
from jobn_api.repository import Repository
from jobn_api.storage import EncryptedStorage

TEST_API_KEY = "sk_test_main_integration_secret_888777666"
TEST_VOICE_ID = "JBFqnCBsd6RMkjVDRZzb"
FAKE_MP3_BYTES = b"ID3\x03\x00\x00\x00\x00\x00\x0fMAIN_APP_VOICE_MP3_BYTES"
CANARY_SENSITIVE_ANSWER = "CANARY_MAIN_EEO_CITIZENSHIP_SECRET_444"
CANARY_SENSITIVE_PROMPT = "CANARY_MAIN_DISABILITY_PROMPT_333"
CANARY_UPSTREAM_LEAK = f"CANARY_UPSTREAM_BODY_999 key={TEST_API_KEY}"

EXPECTED_VOICE_PATHS: dict[str, set[str]] = {
    "/api/v1/profiles/{profile_id}/matches/{job_id}/voice-briefing": {"post"},
    "/api/v1/profiles/{profile_id}/applications/{application_id}/voice-briefing": {"post"},
    "/api/v1/profiles/{profile_id}/voice-briefings/synthesize": {"post"},
}


def _wire_isolated_main_app(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    elevenlabs_client: ElevenLabsClient | None = None,
) -> EncryptedStorage:
    encrypted_storage = EncryptedStorage(tmp_path / "vault")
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
    monkeypatch.setattr(
        main.application_service,
        "local_client",
        LocalApplicationClient(
            main.settings.ollama_url,
            model=DEFAULT_APPLICATION_MODEL,
            transport=httpx.MockTransport(
                lambda _req: (_ for _ in ()).throw(httpx.ConnectError("ollama offline"))
            ),
        ),
    )
    monkeypatch.setattr(main.voice_briefing_service, "_storage", encrypted_storage)
    monkeypatch.setattr(main.voice_briefing_service, "_elevenlabs_client", elevenlabs_client)
    main.voice_briefing_service._in_flight_digests.clear()
    return encrypted_storage


def _insert_open_job(storage: EncryptedStorage, *, job_id: str = "job-m07-int-1") -> str:
    ts = "2026-11-29T00:00:00+00:00"
    content_hash = hashlib.sha256(f"{job_id}:Staff Systems Engineer".encode()).hexdigest()
    with storage.transaction() as conn:
        conn.execute(
            "INSERT INTO jobs("
            "id,title,company,description,location,country,workplace_type,employment_type,"
            "department,public_job_url,application_url,status,content_hash,provenance_state,"
            "first_seen,last_seen,last_verified,created_at,updated_at) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                job_id,
                "Staff Systems Engineer",
                "Northstar Labs",
                "Build distributed services in Rust and Python. Kubernetes is a plus.",
                "Remote",
                "US",
                "remote",
                "full_time",
                "Platform",
                "https://boards.greenhouse.io/northstar/jobs/77",
                "https://boards.greenhouse.io/northstar/jobs/77#apply",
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
    return job_id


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


def _prepare_real_m02_to_m06_fixture(
    client: TestClient,
    storage: EncryptedStorage,
    headers: dict[str, str],
) -> dict[str, str]:
    """Create profile, confirmed fact, open job, M04 match, M05 resume, and M06 packet via real API."""
    prof_resp = client.post(
        "/api/v1/profiles",
        headers=headers,
        json={
            "name": "Elena Vance",
            "email": "elena.vance@private.example.com",
            "phone": "+1-555-321-6543",
            "location": "742 Evergreen Terrace",
            "headline": "Principal Systems Engineer",
            "summary": "Distributed systems engineer building Rust and Python infrastructure.",
            "technical_skills": ["Rust", "Python", "PostgreSQL"],
            "nontechnical_skills": ["Technical Writing"],
        },
    )
    assert prof_resp.status_code == 201
    profile_id = prof_resp.json()["id"]

    fact_resp = client.post(
        f"/api/v1/profiles/{profile_id}/facts",
        headers=headers,
        json={
            "fact_type": "skill",
            "value": {"name": "Rust", "years": 6},
            "source_excerpt": "6 years building Rust distributed systems",
        },
    )
    assert fact_resp.status_code == 201
    fact_id = fact_resp.json()["id"]

    confirm_fact = client.post(f"/api/v1/facts/{fact_id}/confirm", headers=headers)
    assert confirm_fact.status_code == 200

    job_id = _insert_open_job(storage)

    match_refresh = client.post(
        f"/api/v1/profiles/{profile_id}/matches/refresh",
        headers=headers,
    )
    assert match_refresh.status_code == 200

    doc_resp = client.post(
        f"/api/v1/profiles/{profile_id}/jobs/{job_id}/documents/generate",
        headers=headers,
        json={"document_type": "resume", "use_ai": False},
    )
    assert doc_resp.status_code == 201
    resume_id = doc_resp.json()["document"]["id"]

    approve_doc = client.post(f"/api/v1/documents/{resume_id}/approve", headers=headers)
    assert approve_doc.status_code == 200

    app_resp = client.post(
        f"/api/v1/profiles/{profile_id}/jobs/{job_id}/applications",
        headers=headers,
        json={
            "resume_document_id": resume_id,
            "questions": [
                {
                    "prompt": f"Do you require sponsorship? {CANARY_SENSITIVE_PROMPT}",
                    "question_type": "yes_no",
                    "required": True,
                    "sensitivity": "manual_only",
                }
            ],
        },
    )
    assert app_resp.status_code == 201
    app_data = app_resp.json()
    application_id = app_data["id"]
    sensitive_q_id = app_data["questions"][0]["id"]

    confirm_q = client.post(
        f"/api/v1/applications/{application_id}/questions/{sensitive_q_id}/confirm",
        headers=headers,
        json={
            "answer_text": CANARY_SENSITIVE_ANSWER,
            "explicit_confirmation": True,
        },
    )
    assert confirm_q.status_code == 200

    prep = client.post(f"/api/v1/applications/{application_id}/prepare-review", headers=headers)
    assert prep.status_code == 200

    approve_app = client.post(
        f"/api/v1/applications/{application_id}/approve",
        headers=headers,
        json={"explicit_confirmation": True},
    )
    assert approve_app.status_code == 200

    return {
        "profile_id": profile_id,
        "job_id": job_id,
        "resume_id": resume_id,
        "application_id": application_id,
    }


# ---------------------------------------------------------------------------
# 1. Environment Configuration, Opt-In Defaults, Safe Degradation & Secret Masking
# ---------------------------------------------------------------------------


def test_elevenlabs_settings_defaults_opt_in_degradation_and_secret_masking(
    monkeypatch: pytest.MonkeyPatch,
):
    for var in (
        "JOBN_ELEVENLABS_ENABLED",
        "ELEVENLABS_API_KEY",
        "JOBN_ELEVENLABS_API_KEY",
        "JOBN_ELEVENLABS_VOICE_ID",
        "JOBN_ELEVENLABS_MODEL_ID",
    ):
        monkeypatch.delenv(var, raising=False)

    # Default: disabled, no credentials, verified multilingual model, no URL override
    default_settings = Settings(_env_file=None)
    assert default_settings.elevenlabs_enabled is False
    assert default_settings.elevenlabs_api_key is None
    assert default_settings.elevenlabs_voice_id is None
    assert default_settings.elevenlabs_model_id == DEFAULT_ELEVENLABS_MODEL_ID
    assert not hasattr(default_settings, "elevenlabs_base_url")
    assert not hasattr(default_settings, "elevenlabs_url")
    assert main.build_optional_elevenlabs_client(default_settings) is None

    # Credentials present, but JOBN_ELEVENLABS_ENABLED not opted in -> still disabled
    monkeypatch.setenv("ELEVENLABS_API_KEY", TEST_API_KEY)
    monkeypatch.setenv("JOBN_ELEVENLABS_VOICE_ID", TEST_VOICE_ID)
    disabled_with_keys = Settings(_env_file=None)
    assert disabled_with_keys.elevenlabs_enabled is False
    assert main.build_optional_elevenlabs_client(disabled_with_keys) is None

    # SecretStr masks API key across repr, str, model_dump, and model_dump_json
    dumped_json = disabled_with_keys.model_dump_json()
    combined_cfg = (
        f"{disabled_with_keys!r} {disabled_with_keys!s} "
        f"{disabled_with_keys.model_dump()} {dumped_json}"
    )
    assert TEST_API_KEY not in combined_cfg

    # Invalid JOBN_ELEVENLABS_ENABLED degrades safely to False without crashing startup
    monkeypatch.setenv("JOBN_ELEVENLABS_ENABLED", "definitely-not-a-bool")
    bad_flag_settings = Settings(_env_file=None)
    assert bad_flag_settings.elevenlabs_enabled is False
    assert main.build_optional_elevenlabs_client(bad_flag_settings) is None

    # Enabled with missing credentials -> degrades cleanly to None
    monkeypatch.setenv("JOBN_ELEVENLABS_ENABLED", "true")
    monkeypatch.delenv("ELEVENLABS_API_KEY", raising=False)
    missing_key = Settings(_env_file=None)
    assert missing_key.elevenlabs_enabled is True
    assert main.build_optional_elevenlabs_client(missing_key) is None

    monkeypatch.setenv("ELEVENLABS_API_KEY", TEST_API_KEY)
    monkeypatch.delenv("JOBN_ELEVENLABS_VOICE_ID", raising=False)
    missing_voice = Settings(_env_file=None)
    assert main.build_optional_elevenlabs_client(missing_voice) is None

    # Enabled with invalid voice_id, English-only model, or header-injected API key -> None
    invalid_cases = [
        {"JOBN_ELEVENLABS_VOICE_ID": "../traversal", "JOBN_ELEVENLABS_MODEL_ID": "eleven_multilingual_v2"},
        {"JOBN_ELEVENLABS_VOICE_ID": TEST_VOICE_ID, "JOBN_ELEVENLABS_MODEL_ID": "eleven_flash_v2"},
        {"JOBN_ELEVENLABS_VOICE_ID": TEST_VOICE_ID, "JOBN_ELEVENLABS_MODEL_ID": "unknown_model"},
        {"ELEVENLABS_API_KEY": "sk_bad\r\nX-Injected: 1", "JOBN_ELEVENLABS_VOICE_ID": TEST_VOICE_ID},
    ]
    for overrides in invalid_cases:
        monkeypatch.setenv("JOBN_ELEVENLABS_ENABLED", "true")
        monkeypatch.setenv("ELEVENLABS_API_KEY", TEST_API_KEY)
        monkeypatch.setenv("JOBN_ELEVENLABS_VOICE_ID", TEST_VOICE_ID)
        monkeypatch.setenv("JOBN_ELEVENLABS_MODEL_ID", DEFAULT_ELEVENLABS_MODEL_ID)
        for k, v in overrides.items():
            monkeypatch.setenv(k, v)
        bad_cfg = Settings(_env_file=None)
        assert main.build_optional_elevenlabs_client(bad_cfg) is None

    # Valid opted-in configuration -> builds client with ZERO startup network requests
    monkeypatch.setenv("JOBN_ELEVENLABS_ENABLED", "true")
    monkeypatch.setenv("ELEVENLABS_API_KEY", TEST_API_KEY)
    monkeypatch.setenv("JOBN_ELEVENLABS_VOICE_ID", TEST_VOICE_ID)
    monkeypatch.setenv("JOBN_ELEVENLABS_MODEL_ID", "eleven_flash_v2_5")
    valid_cfg = Settings(_env_file=None)
    startup_calls: list[httpx.Request] = []
    built = main.build_optional_elevenlabs_client(
        valid_cfg,
        transport=httpx.MockTransport(
            lambda req: (startup_calls.append(req), httpx.Response(500))[1]
        ),
    )
    assert built is not None
    assert built.is_configured is True
    assert built.base_url == DEFAULT_ELEVENLABS_BASE_URL
    assert built.model_id == "eleven_flash_v2_5"
    assert startup_calls == []
    assert TEST_API_KEY not in repr(built)


# ---------------------------------------------------------------------------
# 2. Real main.app Route Uniqueness, OpenAPI, Security & Middleware Preservation
# ---------------------------------------------------------------------------


def _iter_all_api_routes(routes: list[Any]) -> list[APIRoute]:
    collected: list[APIRoute] = []
    for route in routes:
        if isinstance(route, APIRoute):
            collected.append(route)
        elif hasattr(route, "original_router"):
            collected.extend(_iter_all_api_routes(route.original_router.routes))
        elif hasattr(route, "routes"):
            collected.extend(_iter_all_api_routes(route.routes))
    return collected


def test_main_app_registers_voice_routes_once_and_preserves_security_invariants():
    # Single shared voice service bound to main.storage
    assert main.voice_briefing_service._storage is main.storage

    # Each of the 3 voice endpoints is registered EXACTLY ONCE across main.app routing tree
    all_routes = _iter_all_api_routes(main.app.routes)
    for expected_path, expected_methods in EXPECTED_VOICE_PATHS.items():
        matching_routes = [route for route in all_routes if route.path == expected_path]
        assert len(matching_routes) == 1, f"Expected exactly 1 route for {expected_path}"
        assert expected_methods == {m.lower() for m in matching_routes[0].methods}

    # OpenAPI includes all 3 voice endpoints plus all 54 existing M01-M06 endpoints (57 total)
    schema = main.app.openapi()
    paths = schema["paths"]
    assert len(paths) == 108
    for expected_path, expected_methods in EXPECTED_VOICE_PATHS.items():
        assert expected_path in paths
        assert expected_methods == set(paths[expected_path].keys())

    # Preserved M01-M06 paths
    for existing_path in (
        "/health",
        "/api/session",
        "/api/status",
        "/api/v1/storage/status",
        "/api/v1/profile-drafts/from-resume",
        "/api/v1/profiles",
        "/api/v1/jobs",
        "/api/v1/matching/status",
        "/api/v1/profiles/{profile_id}/matches/{job_id}",
        "/api/v1/profiles/{profile_id}/jobs/{job_id}/documents/generate",
        "/api/v1/profiles/{profile_id}/jobs/{job_id}/applications",
        "/api/v1/applications/{application_id}/approve",
    ):
        assert existing_path in paths

    # Preserved security middleware: explicit loopback origins only, never wildcard CORS.
    cors_mw = next(m for m in main.app.user_middleware if m.cls is CORSMiddleware)
    assert cors_mw.kwargs["allow_origins"] == main.CORS_WEB_ORIGINS
    assert set(cors_mw.kwargs["allow_origins"]) <= {
        "http://127.0.0.1:3000",
        "http://localhost:3000",
    }
    assert "*" not in cors_mw.kwargs["allow_origins"]
    assert cors_mw.kwargs["allow_credentials"] is False

    host_mw = next(m for m in main.app.user_middleware if m.cls is TrustedHostMiddleware)
    assert host_mw.kwargs["allowed_hosts"] == ["127.0.0.1", "localhost", "testserver"]
    assert main.settings.api_host == "127.0.0.1"


# ---------------------------------------------------------------------------
# 3. Full Real main.app Flow Without ElevenLabs (Disabled / Unconfigured)
# ---------------------------------------------------------------------------


def test_real_main_app_startup_m01_to_m06_and_local_voice_briefings_without_elevenlabs(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
):
    storage = _wire_isolated_main_app(tmp_path, monkeypatch, elevenlabs_client=None)

    with TestClient(main.app) as client:
        assert client.get("/health").json() == {"status": "ok"}
        session_token = client.get("/api/session").json()["token"]
        headers = {"X-JOBN-Session": session_token}

        # /api/status works and never exposes ElevenLabs secrets
        status_resp = client.get("/api/status", headers=headers)
        assert status_resp.status_code == 200
        assert "elevenlabs_api_key" not in status_resp.text.lower()
        assert TEST_API_KEY not in status_resp.text

        ids = _prepare_real_m02_to_m06_fixture(client, storage, headers)
        match_url = f"/api/v1/profiles/{ids['profile_id']}/matches/{ids['job_id']}/voice-briefing"
        app_url = (
            f"/api/v1/profiles/{ids['profile_id']}/applications/{ids['application_id']}/voice-briefing"
        )
        synth_url = f"/api/v1/profiles/{ids['profile_id']}/voice-briefings/synthesize"

        # Authentication (401) enforced via real main.app require_session
        for url, payload in (
            (match_url, {"language": "en"}),
            (app_url, {"language": "en"}),
            (
                synth_url,
                {
                    "kind": "match",
                    "job_id": ids["job_id"],
                    "language": "en",
                    "reviewed_transcript_digest": "a" * 64,
                    "explicit_user_authorization": True,
                },
            ),
        ):
            r_unauth = client.post(url, json=payload)
            assert r_unauth.status_code == 401
            assert r_unauth.headers["cache-control"] == "no-store"

        # Locked storage (423) enforced via real /api/v1/storage/lock
        assert client.post("/api/v1/storage/lock", headers=headers).status_code == 200
        try:
            r_locked = client.post(match_url, headers=headers, json={"language": "en"})
            assert r_locked.status_code == 423
            assert r_locked.headers["cache-control"] == "no-store"
        finally:
            assert client.post("/api/v1/storage/unlock", headers=headers).status_code == 200

        before_snap = _snapshot_tables(storage)
        before_changes = storage.connection.total_changes

        # EN, ES, ZH local deterministic match & application transcripts succeed
        last_match_body: dict[str, Any] = {}
        for lang in ("en", "es", "zh"):
            m_resp = client.post(match_url, headers=headers, json={"language": lang})
            assert m_resp.status_code == 200
            assert m_resp.headers["cache-control"] == "no-store"
            last_match_body = m_resp.json()
            assert last_match_body["external_tts_available"] is False
            assert last_match_body["contains_sensitive_data"] is False
            assert "Northstar Labs" in last_match_body["transcript"]

            a_resp = client.post(app_url, headers=headers, json={"language": lang})
            assert a_resp.status_code == 200
            assert a_resp.headers["cache-control"] == "no-store"
            a_body = a_resp.json()
            assert a_body["external_tts_available"] is False
            assert a_body["contains_sensitive_data"] is False
            assert CANARY_SENSITIVE_ANSWER not in a_resp.text
            assert CANARY_SENSITIVE_PROMPT not in a_resp.text
            assert "Elena Vance" not in a_resp.text
            assert "elena.vance@private.example.com" not in a_resp.text
            if lang == "en":
                assert "Nothing has been submitted." in a_body["transcript"]
            elif lang == "es":
                assert "No se ha enviado nada." in a_body["transcript"]
            else:
                assert "尚未提交任何申请" in a_body["transcript"]

        # Synthesis returns explicit graceful fallback when provider disabled/unconfigured
        fb_resp = client.post(
            synth_url,
            headers=headers,
            json={
                "kind": "match",
                "job_id": ids["job_id"],
                "language": "zh",
                "reviewed_transcript_digest": last_match_body["transcript_digest"],
                "explicit_user_authorization": True,
            },
        )
        assert fb_resp.status_code == 200
        assert fb_resp.headers["cache-control"] == "no-store"
        fb = fb_resp.json()
        assert fb["status"] == "transcript_fallback"
        assert fb["audio_generated"] is False
        assert fb["fallback_reason"] == "provider_unconfigured"
        assert fb["audio"] is None
        assert fb["briefing"]["transcript"] == last_match_body["transcript"]

        # Zero DB mutations across all voice calls
        assert storage.connection.total_changes == before_changes
        assert _snapshot_tables(storage) == before_snap


# ---------------------------------------------------------------------------
# 4. Real main.app Mocked Synthesis, Consent, Stale Digest & Graceful Failures
# ---------------------------------------------------------------------------


def test_real_main_app_mocked_synthesis_consent_stale_digest_and_failure_fallback(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
):
    monkeypatch.chdir(tmp_path)
    recorded_requests: list[httpx.Request] = []
    mode: dict[str, Any] = {"kind": "ok"}

    def _mock_handler(request: httpx.Request) -> httpx.Response:
        recorded_requests.append(request)
        if mode["kind"] == "ok":
            return httpx.Response(
                200,
                headers={"content-type": "audio/mpeg", "request-id": "req_main_int_1"},
                content=FAKE_MP3_BYTES,
            )
        if mode["kind"] == "timeout":
            raise httpx.ReadTimeout("simulated timeout", request=request)
        if mode["kind"] == "rate_limit":
            return httpx.Response(429, text=CANARY_UPSTREAM_LEAK)
        if mode["kind"] == "auth_error":
            return httpx.Response(401, text=CANARY_UPSTREAM_LEAK)
        if mode["kind"] == "oversized":
            return httpx.Response(
                200,
                headers={"content-type": "audio/mpeg", "content-length": "99999999"},
                content=b"x",
            )
        return httpx.Response(503, text=CANARY_UPSTREAM_LEAK)

    valid_settings = Settings(
        _env_file=None,
        elevenlabs_enabled=True,
        elevenlabs_api_key=TEST_API_KEY,
        elevenlabs_voice_id=TEST_VOICE_ID,
        elevenlabs_model_id=DEFAULT_ELEVENLABS_MODEL_ID,
    )
    mock_client = main.build_optional_elevenlabs_client(
        valid_settings,
        transport=httpx.MockTransport(_mock_handler),
    )
    assert mock_client is not None
    assert recorded_requests == []  # Zero startup requests

    storage = _wire_isolated_main_app(tmp_path, monkeypatch, elevenlabs_client=mock_client)

    with TestClient(main.app) as client:
        session_token = client.get("/api/session").json()["token"]
        headers = {"X-JOBN-Session": session_token}
        ids = _prepare_real_m02_to_m06_fixture(client, storage, headers)

        app_url = (
            f"/api/v1/profiles/{ids['profile_id']}/applications/{ids['application_id']}/voice-briefing"
        )
        synth_url = f"/api/v1/profiles/{ids['profile_id']}/voice-briefings/synthesize"

        # 1. Generate deterministic transcript (still 0 provider calls)
        brief_v1 = client.post(app_url, headers=headers, json={"language": "en"}).json()
        assert brief_v1["external_tts_available"] is True
        assert recorded_requests == []

        # 2. Missing explicit consent -> 403, 0 provider calls
        r_no_consent = client.post(
            synth_url,
            headers=headers,
            json={
                "kind": "application",
                "application_id": ids["application_id"],
                "language": "en",
                "reviewed_transcript_digest": brief_v1["transcript_digest"],
                "explicit_user_authorization": False,
            },
        )
        assert r_no_consent.status_code == 403
        assert r_no_consent.headers["cache-control"] == "no-store"
        assert r_no_consent.json()["detail"]["error"]["code"] == "explicit_authorization_required"
        assert recorded_requests == []

        # 3. Successful mocked synthesis (zero DB writes, zero audio files on disk)
        before_snap = _snapshot_tables(storage)
        before_changes = storage.connection.total_changes

        r_ok = client.post(
            synth_url,
            headers=headers,
            json={
                "kind": "application",
                "application_id": ids["application_id"],
                "language": "en",
                "reviewed_transcript_digest": brief_v1["transcript_digest"],
                "explicit_user_authorization": True,
            },
        )
        assert r_ok.status_code == 200
        assert r_ok.headers["cache-control"] == "no-store"
        ok_body = r_ok.json()
        assert ok_body["status"] == "audio_generated"
        assert ok_body["audio_generated"] is True
        assert base64.b64decode(ok_body["audio"]["audio_base64"]) == FAKE_MP3_BYTES
        assert ok_body["audio"]["content_type"] == "audio/mpeg"
        assert ok_body["audio"]["byte_length"] == len(FAKE_MP3_BYTES)
        assert ok_body["audio"]["request_id"] == "req_main_int_1"
        assert len(recorded_requests) == 1
        assert recorded_requests[0].url.host == "api.elevenlabs.io"
        assert recorded_requests[0].url.path == f"/v1/text-to-speech/{TEST_VOICE_ID}"
        assert CANARY_SENSITIVE_ANSWER not in recorded_requests[0].content.decode("utf-8")
        assert storage.connection.total_changes == before_changes
        assert _snapshot_tables(storage) == before_snap
        # No audio files written outside vault directory
        assert [p.name for p in tmp_path.iterdir()] == ["vault"]

        # 4. Mutate application via real M06 endpoint -> old digest rejected (409), 0 new calls
        mark_open = client.post(
            f"/api/v1/applications/{ids['application_id']}/mark-opened",
            headers=headers,
            json={"explicit_confirmation": True},
        )
        assert mark_open.status_code == 200

        r_stale = client.post(
            synth_url,
            headers=headers,
            json={
                "kind": "application",
                "application_id": ids["application_id"],
                "language": "en",
                "reviewed_transcript_digest": brief_v1["transcript_digest"],
                "explicit_user_authorization": True,
            },
        )
        assert r_stale.status_code == 409
        assert r_stale.headers["cache-control"] == "no-store"
        assert r_stale.json()["detail"]["error"]["code"] == "stale_briefing_digest"
        assert len(recorded_requests) == 1

        # Regenerate updated briefing (reflects opened_external boundary wording)
        brief_v2 = client.post(app_url, headers=headers, json={"language": "en"}).json()
        assert brief_v2["transcript_digest"] != brief_v1["transcript_digest"]
        assert "JOBN has not confirmed a submission." in brief_v2["transcript"]

        # 5. Provider failure modes degrade gracefully (1 call each, zero retries, zero leaks)
        for failure_mode, expected_reason in (
            ("timeout", "provider_timeout"),
            ("rate_limit", "provider_rate_limited"),
            ("auth_error", "provider_auth_failed"),
            ("oversized", "invalid_provider_response"),
        ):
            mode["kind"] = failure_mode
            calls_before = len(recorded_requests)
            with caplog.at_level(logging.DEBUG):
                r_fb = client.post(
                    synth_url,
                    headers=headers,
                    json={
                        "kind": "application",
                        "application_id": ids["application_id"],
                        "language": "en",
                        "reviewed_transcript_digest": brief_v2["transcript_digest"],
                        "explicit_user_authorization": True,
                    },
                )
            assert r_fb.status_code == 200
            assert r_fb.headers["cache-control"] == "no-store"
            fb_body = r_fb.json()
            assert fb_body["status"] == "transcript_fallback"
            assert fb_body["audio_generated"] is False
            assert fb_body["fallback_reason"] == expected_reason
            assert fb_body["audio"] is None
            assert fb_body["briefing"]["transcript"] == brief_v2["transcript"]
            assert len(recorded_requests) == calls_before + 1  # Zero automatic retries
            combined = r_fb.text + caplog.text
            assert TEST_API_KEY not in combined
            assert "CANARY_UPSTREAM_BODY_999" not in combined


# ---------------------------------------------------------------------------
# 5. Shared Service Duplicate Suppression & Concurrency Limits Through main.app
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_real_main_app_shared_service_duplicate_suppression_and_concurrency(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
):
    first_started = asyncio.Event()
    second_started = asyncio.Event()
    release = asyncio.Event()
    provider_calls = 0

    async def _gated_handler(request: httpx.Request) -> httpx.Response:
        nonlocal provider_calls
        provider_calls += 1
        if provider_calls == 1:
            first_started.set()
        elif provider_calls == 2:
            second_started.set()
        await release.wait()
        return httpx.Response(
            200,
            headers={"content-type": "audio/mpeg"},
            content=FAKE_MP3_BYTES,
        )

    valid_settings = Settings(
        _env_file=None,
        elevenlabs_enabled=True,
        elevenlabs_api_key=TEST_API_KEY,
        elevenlabs_voice_id=TEST_VOICE_ID,
    )
    mock_client = main.build_optional_elevenlabs_client(
        valid_settings,
        transport=httpx.MockTransport(_gated_handler),
    )
    storage = _wire_isolated_main_app(tmp_path, monkeypatch, elevenlabs_client=mock_client)
    storage.unlock()
    try:
        headers = {"X-JOBN-Session": main.token}
        with TestClient(main.app) as sync_client:
            ids = _prepare_real_m02_to_m06_fixture(sync_client, storage, headers)
        # TestClient lifespan locks storage on exit; unlock for ASGI AsyncClient phase
        storage.unlock()

        match_url = f"/api/v1/profiles/{ids['profile_id']}/matches/{ids['job_id']}/voice-briefing"
        synth_url = f"/api/v1/profiles/{ids['profile_id']}/voice-briefings/synthesize"

        transport = httpx.ASGITransport(app=main.app)
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as ac:
            digests: dict[str, str] = {}
            for lang in ("en", "es", "zh"):
                resp = await ac.post(match_url, headers=headers, json={"language": lang})
                assert resp.status_code == 200
                digests[lang] = resp.json()["transcript_digest"]

            def _payload(lang: str) -> dict[str, Any]:
                return {
                    "kind": "match",
                    "job_id": ids["job_id"],
                    "language": lang,
                    "reviewed_transcript_digest": digests[lang],
                    "explicit_user_authorization": True,
                }

            # Start request 1 (EN)
            t1 = asyncio.create_task(ac.post(synth_url, headers=headers, json=_payload("en")))
            await first_started.wait()

            # Duplicate simultaneous EN request through real main.app -> 409
            r_dup = await ac.post(synth_url, headers=headers, json=_payload("en"))
            assert r_dup.status_code == 409
            assert r_dup.headers["cache-control"] == "no-store"
            assert r_dup.json()["detail"]["error"]["code"] == "duplicate_synthesis_in_progress"
            assert provider_calls == 1

            # Start request 2 (ES) -> fills max_concurrent_syntheses=2 on shared service
            t2 = asyncio.create_task(ac.post(synth_url, headers=headers, json=_payload("es")))
            await second_started.wait()

            # Request 3 (ZH) exceeds concurrency cap -> 429
            r_cap = await ac.post(synth_url, headers=headers, json=_payload("zh"))
            assert r_cap.status_code == 429
            assert r_cap.headers["cache-control"] == "no-store"
            assert r_cap.json()["detail"]["error"]["code"] == "synthesis_concurrency_limit_reached"
            assert provider_calls == 2

            release.set()
            r1, r2 = await asyncio.gather(t1, t2)
            assert r1.status_code == 200
            assert r2.status_code == 200
            assert r1.json()["status"] == "audio_generated"
            assert r2.json()["status"] == "audio_generated"
            assert main.voice_briefing_service._in_flight_digests == set()
    finally:
        storage.lock()
