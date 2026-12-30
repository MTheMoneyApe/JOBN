import hashlib
from pathlib import Path
from typing import Any

import httpx
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

from jobn_api import main
from jobn_api.application_repository import ApplicationRepository
from jobn_api.config import Settings
from jobn_api.document_repository import DocumentRepository
from jobn_api.job_repository import JobRepository
from jobn_api.local_application_client import (
    DEFAULT_APPLICATION_MODEL,
    LocalApplicationClient,
)
from jobn_api.matching_repository import MatchingRepository
from jobn_api.repository import Repository
from jobn_api.storage import EncryptedStorage
from jobn_api.vonage_client import VONAGE_VOICE_API_URL, VonageVoiceClient

TEST_APP_ID = "11111111-2222-3333-4444-555555555555"
TEST_VIRTUAL_NUMBER = "+447700900000"
TEST_USER_PHONE = "+34600123456"
TEST_CALL_UUID = "63f61863-4a51-4f6b-86e1-46edebcf9356"
CANARY_PROFILE_PHONE = "+15557778888"
CANARY_SENSITIVE_PROMPT = "CANARY_MAIN_M07B_VISA_PROMPT"
CANARY_SENSITIVE_ANSWER = "CANARY_MAIN_M07B_EEO_ANSWER"

EXPECTED_DELIVERY_PATHS: dict[str, set[str]] = {
    "/api/v1/profiles/{profile_id}/voice-deliveries/preview": {"post"},
    "/api/v1/profiles/{profile_id}/voice-deliveries/call": {"post"},
}


@pytest.fixture(scope="module")
def ephemeral_private_pem() -> str:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    return key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    ).decode("ascii")


def _wire_isolated_main_app(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    vonage_client: VonageVoiceClient | None = None,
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
    monkeypatch.setattr(main.voice_briefing_service, "_elevenlabs_client", None)
    main.voice_briefing_service._in_flight_digests.clear()
    monkeypatch.setattr(main.voice_delivery_service, "_vonage_client", vonage_client)
    main.voice_delivery_service._in_flight_call_hashes.clear()
    return encrypted_storage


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


def _seed_real_api_flow(
    client: TestClient,
    storage: EncryptedStorage,
    headers: dict[str, str],
) -> dict[str, str]:
    prof = client.post(
        "/api/v1/profiles",
        headers=headers,
        json={
            "name": "Elena Vance",
            "email": "elena.vance@example.com",
            "phone": CANARY_PROFILE_PHONE,
            "location": "Madrid",
            "headline": "Principal Backend Engineer",
            "technical_skills": ["Rust", "Python", "PostgreSQL"],
        },
    )
    assert prof.status_code == 201
    profile_id = prof.json()["id"]

    fact = client.post(
        f"/api/v1/profiles/{profile_id}/facts",
        headers=headers,
        json={
            "fact_type": "skill",
            "value": {"name": "Python", "years": 7},
            "source_excerpt": "7 years building Python services",
        },
    )
    assert fact.status_code == 201
    assert client.post(f"/api/v1/facts/{fact.json()['id']}/confirm", headers=headers).status_code == 200

    job_id = "job-m07b-main-int-1"
    ts = "2026-11-29T00:00:00+00:00"
    content_hash = hashlib.sha256(f"{job_id}:Principal Systems Engineer".encode()).hexdigest()
    with storage.transaction() as conn:
        conn.execute(
            "INSERT INTO jobs("
            "id,title,company,description,location,country,workplace_type,employment_type,"
            "department,public_job_url,application_url,status,content_hash,provenance_state,"
            "first_seen,last_seen,last_verified,created_at,updated_at) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                job_id,
                "Principal Systems Engineer",
                "Northstar Labs",
                "Build distributed services in Rust and Python.",
                "Remote",
                "US",
                "remote",
                "full_time",
                "Platform",
                "https://boards.greenhouse.io/northstar/jobs/88",
                "https://boards.greenhouse.io/northstar/jobs/88#apply",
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

    assert client.post(f"/api/v1/profiles/{profile_id}/matches/refresh", headers=headers).status_code == 200

    doc_resp = client.post(
        f"/api/v1/profiles/{profile_id}/jobs/{job_id}/documents/generate",
        headers=headers,
        json={"document_type": "resume", "use_ai": False},
    )
    assert doc_resp.status_code == 201
    resume_id = doc_resp.json()["document"]["id"]
    assert client.post(f"/api/v1/documents/{resume_id}/approve", headers=headers).status_code == 200

    app_resp = client.post(
        f"/api/v1/profiles/{profile_id}/jobs/{job_id}/applications",
        headers=headers,
        json={
            "resume_document_id": resume_id,
            "questions": [
                {
                    "prompt": CANARY_SENSITIVE_PROMPT,
                    "question_type": "yes_no",
                    "required": True,
                    "sensitivity": "manual_only",
                }
            ],
        },
    )
    assert app_resp.status_code == 201
    app_data = app_resp.json()
    app_id = app_data["id"]
    q_id = app_data["questions"][0]["id"]
    assert (
        client.post(
            f"/api/v1/applications/{app_id}/questions/{q_id}/confirm",
            headers=headers,
            json={"answer_text": CANARY_SENSITIVE_ANSWER, "explicit_confirmation": True},
        ).status_code
        == 200
    )

    return {"profile_id": profile_id, "job_id": job_id, "application_id": app_id}


def test_vonage_settings_defaults_opt_in_secret_masking_and_safe_degradation(
    monkeypatch: pytest.MonkeyPatch,
    ephemeral_private_pem: str,
):
    for var in (
        "JOBN_VONAGE_ENABLED",
        "VONAGE_APPLICATION_ID",
        "JOBN_VONAGE_APPLICATION_ID",
        "VONAGE_PRIVATE_KEY",
        "JOBN_VONAGE_PRIVATE_KEY",
        "VONAGE_VIRTUAL_NUMBER",
        "JOBN_VONAGE_VIRTUAL_NUMBER",
    ):
        monkeypatch.delenv(var, raising=False)

    default_settings = Settings(_env_file=None)
    assert default_settings.vonage_enabled is False
    assert default_settings.vonage_application_id is None
    assert default_settings.vonage_private_key is None
    assert default_settings.vonage_virtual_number is None
    assert not hasattr(default_settings, "vonage_url")
    assert not hasattr(default_settings, "vonage_base_url")
    assert main.build_optional_vonage_client(default_settings) is None

    # Credentials set without JOBN_VONAGE_ENABLED=true -> still disabled, SecretStr masked
    monkeypatch.setenv("VONAGE_APPLICATION_ID", TEST_APP_ID)
    monkeypatch.setenv("VONAGE_PRIVATE_KEY", ephemeral_private_pem)
    monkeypatch.setenv("VONAGE_VIRTUAL_NUMBER", TEST_VIRTUAL_NUMBER)
    disabled_cfg = Settings(_env_file=None)
    assert disabled_cfg.vonage_enabled is False
    assert main.build_optional_vonage_client(disabled_cfg) is None
    combined = f"{disabled_cfg!r} {disabled_cfg!s} {disabled_cfg.model_dump()} {disabled_cfg.model_dump_json()}"
    assert "PRIVATE KEY" not in combined
    assert ephemeral_private_pem[:40] not in combined

    # Invalid flag degrades cleanly to False
    monkeypatch.setenv("JOBN_VONAGE_ENABLED", "not-a-bool")
    assert Settings(_env_file=None).vonage_enabled is False

    # Opted in with invalid private key or invalid app_id degrades safely to None (never crashes startup)
    monkeypatch.setenv("JOBN_VONAGE_ENABLED", "true")
    monkeypatch.setenv("VONAGE_PRIVATE_KEY", "not-a-pem")
    assert main.build_optional_vonage_client(Settings(_env_file=None)) is None

    # Opted in with valid credentials builds configured client with zero network calls
    monkeypatch.setenv("VONAGE_PRIVATE_KEY", ephemeral_private_pem)
    built = main.build_optional_vonage_client(
        Settings(_env_file=None),
        transport=httpx.MockTransport(
            lambda _req: (_ for _ in ()).throw(AssertionError("No startup network call allowed"))
        ),
    )
    assert built is not None
    assert built.is_configured is True
    assert built.endpoint_url == VONAGE_VOICE_API_URL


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


def test_main_app_registers_voice_delivery_routes_once_and_preserves_openapi_and_security():
    schema = main.app.openapi()
    paths = schema["paths"]
    assert len(paths) == 128  # previous 121 + PR #30 Fact Vault & daily quests routes
    for path, expected_methods in EXPECTED_DELIVERY_PATHS.items():
        assert path in paths
        assert set(paths[path].keys()) == expected_methods

    all_routes = _iter_all_api_routes(main.app.routes)
    for expected_path, expected_methods in EXPECTED_DELIVERY_PATHS.items():
        matching_routes = [r for r in all_routes if r.path == expected_path]
        assert len(matching_routes) == 1, f"Expected exactly 1 route for {expected_path}"
        assert expected_methods == {m.lower() for m in matching_routes[0].methods}

    middleware_classes = {mw.cls for mw in main.app.user_middleware}
    assert CORSMiddleware in middleware_classes
    assert TrustedHostMiddleware in middleware_classes


def test_main_app_end_to_end_m02_to_m06_to_m07b_read_only_flow_disabled_and_mocked_vonage(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    ephemeral_private_pem: str,
):
    storage = _wire_isolated_main_app(tmp_path, monkeypatch, vonage_client=None)
    with TestClient(main.app) as client:
        token = client.get("/api/session").json()["token"]
        headers = {"X-JOBN-Session": token}

        # Auth & lock checks on real main.app
        assert (
            client.post(
                "/api/v1/profiles/p1/voice-deliveries/preview",
                json={"kind": "match", "job_id": "j1", "language": "es"},
            ).status_code
            == 401
        )
        storage.lock()
        assert (
            client.post(
                "/api/v1/profiles/p1/voice-deliveries/preview",
                headers=headers,
                json={"kind": "match", "job_id": "j1", "language": "es"},
            ).status_code
            == 423
        )
        storage.unlock()

        ids = _seed_real_api_flow(client, storage, headers)
        snap_before = _snapshot_tables(storage)

        # Disabled Vonage: preview works locally + call returns delivery_unavailable
        prev = client.post(
            f"/api/v1/profiles/{ids['profile_id']}/voice-deliveries/preview",
            headers=headers,
            json={"kind": "application", "application_id": ids["application_id"], "language": "es"},
        )
        assert prev.status_code == 200
        assert prev.headers.get("cache-control") == "no-store"
        prev_data = prev.json()
        assert prev_data["phone_delivery_available"] is False
        assert prev_data["vonage_language"] == "es-ES"
        for forbidden in (
            "Elena Vance",
            "elena.vance@example.com",
            CANARY_PROFILE_PHONE,
            CANARY_SENSITIVE_PROMPT,
            CANARY_SENSITIVE_ANSWER,
        ):
            assert forbidden not in prev.text

        unconf_call = client.post(
            f"/api/v1/profiles/{ids['profile_id']}/voice-deliveries/call",
            headers=headers,
            json={
                "kind": "application",
                "application_id": ids["application_id"],
                "language": "es",
                "phone_number": TEST_USER_PHONE,
                "reviewed_transcript_digest": prev_data["transcript_digest"],
                "explicit_user_authorization": True,
            },
        )
        assert unconf_call.status_code == 200
        assert unconf_call.json()["status"] == "delivery_unavailable"
        assert unconf_call.json()["fallback_reason"] == "provider_unconfigured"

        # Now wire mocked Vonage client and verify full call acceptance across EN/ES/ZH
        captured: list[httpx.Request] = []
        vclient = VonageVoiceClient(
            application_id=TEST_APP_ID,
            private_key=ephemeral_private_pem,
            virtual_number=TEST_VIRTUAL_NUMBER,
            transport=httpx.MockTransport(
                lambda req: (
                    captured.append(req),
                    httpx.Response(201, json={"uuid": TEST_CALL_UUID, "status": "started"}),
                )[1]
            ),
        )
        monkeypatch.setattr(main.voice_delivery_service, "_vonage_client", vclient)

        for lang, expected_bcp47 in (("en", "en-US"), ("es", "es-ES"), ("zh", "zh-CN")):
            captured.clear()
            p_resp = client.post(
                f"/api/v1/profiles/{ids['profile_id']}/voice-deliveries/preview",
                headers=headers,
                json={"kind": "match", "job_id": ids["job_id"], "language": lang},
            )
            assert p_resp.status_code == 200
            p_data = p_resp.json()
            assert p_data["phone_delivery_available"] is True
            assert p_data["vonage_language"] == expected_bcp47

            c_resp = client.post(
                f"/api/v1/profiles/{ids['profile_id']}/voice-deliveries/call",
                headers=headers,
                json={
                    "kind": "match",
                    "job_id": ids["job_id"],
                    "language": lang,
                    "phone_number": TEST_USER_PHONE,
                    "reviewed_transcript_digest": p_data["transcript_digest"],
                    "explicit_user_authorization": True,
                },
            )
            assert c_resp.status_code == 200
            assert c_resp.headers.get("cache-control") == "no-store"
            c_data = c_resp.json()
            assert c_data["status"] == "call_accepted"
            assert c_data["call_accepted"] is True
            assert c_data["call_uuid"] == TEST_CALL_UUID
            assert len(captured) == 1

        # Zero DB mutations across all tables
        assert _snapshot_tables(storage) == snap_before
