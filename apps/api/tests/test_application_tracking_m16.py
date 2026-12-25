import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi import Depends, FastAPI, Header, HTTPException, status
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.pool import StaticPool
from sqlcipher3 import dbapi2 as sqlcipher
from test_application_router import TEST_SESSION_TOKEN, _seed_storage

from jobn_api.application_router import create_application_router
from jobn_api.application_service import ApplicationService
from jobn_api.application_tracking_router import create_application_tracking_router
from jobn_api.application_tracking_service import ApplicationTrackingService
from jobn_api.storage import EncryptedStorage

ROOT = Path(__file__).resolve().parents[3]


def _build_tracking_app(storage: EncryptedStorage) -> FastAPI:
    app = FastAPI(title="JOBN Isolated Application Tracking Test App")
    application_service = ApplicationService(storage)
    tracking_service = ApplicationTrackingService(storage)

    def require_session(x_jobn_session: str = Header(default="")) -> None:
        if x_jobn_session != TEST_SESSION_TOKEN:
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "invalid local session")

    def require_storage(_: None = Depends(require_session)) -> None:
        if not storage.unlocked:
            raise HTTPException(status.HTTP_423_LOCKED, "encrypted storage is locked")

    app.include_router(create_application_router(application_service, require_storage))
    app.include_router(create_application_tracking_router(tracking_service, require_storage))
    return app


def _env(tmp_path: Path):
    storage = EncryptedStorage(tmp_path)
    ids = _seed_storage(storage)
    app = _build_tracking_app(storage)
    headers = {"X-JOBN-Session": TEST_SESSION_TOKEN}
    return storage, ids, app, headers


def _create_packet(client: TestClient, headers: dict[str, str], ids: dict[str, str]) -> dict:
    created = client.post(
        f"/api/v1/profiles/{ids['profile_a']}/jobs/{ids['job_1']}/applications",
        json={"resume_document_id": ids["resume_a1"], "match_id": ids["match_a1"]},
        headers=headers,
    )
    assert created.status_code == 201
    return created.json()


def _mark_submitted(client: TestClient, headers: dict[str, str], application_id: str) -> dict:
    assert (
        client.post(
            f"/api/v1/applications/{application_id}/prepare-review", headers=headers
        ).status_code
        == 200
    )
    assert (
        client.post(
            f"/api/v1/applications/{application_id}/approve",
            json={"explicit_confirmation": True},
            headers=headers,
        ).status_code
        == 200
    )
    assert (
        client.post(
            f"/api/v1/applications/{application_id}/mark-opened",
            json={"explicit_confirmation": True},
            headers=headers,
        ).status_code
        == 200
    )
    submitted = client.post(
        f"/api/v1/applications/{application_id}/mark-submitted",
        json={"explicit_confirmation": True},
        headers=headers,
    )
    assert submitted.status_code == 200
    return submitted.json()


def test_manual_submit_starts_pipeline_and_stage_history(tmp_path: Path):
    storage, ids, app, headers = _env(tmp_path)
    with TestClient(app) as client:
        packet = _create_packet(client, headers, ids)
        blocked = client.post(
            f"/api/v1/applications/{packet['id']}/pipeline-stage",
            json={"pipeline_stage": "screening"},
            headers=headers,
        )
        assert blocked.status_code == 409
        assert blocked.json()["detail"]["error"]["code"] == "pipeline_requires_submitted"

        submitted = _mark_submitted(client, headers, packet["id"])
        assert submitted["state"] == "submitted"
        assert submitted["submission_mode"] == "manual_only"
        assert submitted["pipeline_stage"] == "applied"

        tracking = client.get(
            f"/api/v1/applications/{packet['id']}/tracking", headers=headers
        )
        assert tracking.status_code == 200
        assert tracking.headers["cache-control"] == "no-store"
        body = tracking.json()
        assert body["tracking_available"] is True
        assert body["pipeline_stage"] == "applied"
        assert body["stage_events"][0]["stage_name"] == "applied"
        assert "never sends follow-up emails" in body["human_boundary_notice"]

        moved = client.post(
            f"/api/v1/applications/{packet['id']}/pipeline-stage",
            json={
                "pipeline_stage": "interviewing",
                "round_type": "technical",
                "scheduled_at": "2026-12-30T15:00:00+00:00",
                "outcome": "pending",
            },
            headers=headers,
        )
        assert moved.status_code == 200
        assert moved.json()["pipeline_stage"] == "interviewing"
        assert len(moved.json()["stage_events"]) == 2

        logged = client.post(
            f"/api/v1/applications/{packet['id']}/stage-events",
            json={
                "stage_name": "interviewing",
                "round_type": "onsite",
                "scheduled_at": "2027-01-06T10:00:00Z",
                "outcome": "pending",
            },
            headers=headers,
        )
        assert logged.status_code == 201
        event_id = logged.json()["id"]
        updated = client.patch(
            f"/api/v1/applications/{packet['id']}/stage-events/{event_id}",
            json={"outcome": "passed", "completed_at": "2027-01-06T12:00:00+00:00"},
            headers=headers,
        )
        assert updated.status_code == 200
        assert updated.json()["outcome"] == "passed"

        history = client.get(
            f"/api/v1/applications/{packet['id']}/stage-events", headers=headers
        )
        assert history.status_code == 200
        assert [item["stage_name"] for item in history.json()] == [
            "applied",
            "interviewing",
            "interviewing",
        ]
        still_manual = client.get(f"/api/v1/applications/{packet['id']}", headers=headers)
        assert still_manual.json()["submission_mode"] == "manual_only"
        assert still_manual.json()["state"] == "submitted"
    storage.lock()


def test_follow_up_create_complete_and_overdue_filters(tmp_path: Path):
    storage, ids, app, headers = _env(tmp_path)
    with TestClient(app) as client:
        packet = _create_packet(client, headers, ids)
        now = datetime.now(UTC)
        overdue = client.post(
            f"/api/v1/applications/{packet['id']}/follow-ups",
            json={
                "due_at": (now - timedelta(days=2)).isoformat(),
                "summary": "Ask recruiter for interview slots",
            },
            headers=headers,
        )
        upcoming = client.post(
            f"/api/v1/applications/{packet['id']}/follow-ups",
            json={
                "due_at": (now + timedelta(days=2)).isoformat(),
                "summary": "Send thank-you note locally",
            },
            headers=headers,
        )
        later = client.post(
            f"/api/v1/applications/{packet['id']}/follow-ups",
            json={
                "due_at": (now + timedelta(days=20)).isoformat(),
                "summary": "Check offer timeline",
            },
            headers=headers,
        )
        assert overdue.status_code == 201
        assert upcoming.status_code == 201
        assert later.status_code == 201
        assert overdue.json()["is_overdue"] is True
        assert upcoming.json()["is_upcoming"] is True
        assert later.json()["is_upcoming"] is False

        overdue_list = client.get(
            f"/api/v1/applications/{packet['id']}/follow-ups?due=overdue",
            headers=headers,
        )
        upcoming_list = client.get(
            f"/api/v1/applications/{packet['id']}/follow-ups?due=upcoming",
            headers=headers,
        )
        assert [item["id"] for item in overdue_list.json()] == [overdue.json()["id"]]
        assert [item["id"] for item in upcoming_list.json()] == [upcoming.json()["id"]]

        completed = client.patch(
            f"/api/v1/applications/{packet['id']}/follow-ups/{overdue.json()['id']}",
            json={"status": "completed"},
            headers=headers,
        )
        assert completed.status_code == 200
        assert completed.json()["status"] == "completed"
        assert completed.json()["is_overdue"] is False

        dismissed = client.patch(
            f"/api/v1/applications/{packet['id']}/follow-ups/{later.json()['id']}",
            json={"status": "dismissed"},
            headers=headers,
        )
        assert dismissed.status_code == 200
        assert dismissed.json()["status"] == "dismissed"

        overview = client.get(
            f"/api/v1/profiles/{ids['profile_a']}/applications/tracking-overview",
            headers=headers,
        )
        assert overview.status_code == 200
        payload = overview.json()
        assert payload["follow_up_overdue_count"] == 0
        assert payload["follow_up_upcoming_count"] == 1
        filtered = client.get(
            f"/api/v1/profiles/{ids['profile_a']}/applications/tracking-overview?follow_up=upcoming",
            headers=headers,
        )
        assert [item["application_id"] for item in filtered.json()["applications"]] == [
            packet["id"]
        ]
        assert "never sends follow-up emails" in payload["human_boundary_notice"]
    storage.lock()


def test_encrypted_notes_crud_requires_confirm_on_delete(tmp_path: Path):
    storage, ids, app, headers = _env(tmp_path)
    with TestClient(app) as client:
        packet = _create_packet(client, headers, ids)
        created = client.post(
            f"/api/v1/applications/{packet['id']}/notes",
            json={"body": "Hiring manager mentioned a take-home next week."},
            headers=headers,
        )
        assert created.status_code == 201
        note_id = created.json()["id"]
        listed = client.get(
            f"/api/v1/applications/{packet['id']}/notes", headers=headers
        )
        assert listed.status_code == 200
        assert listed.json()[0]["body"] == "Hiring manager mentioned a take-home next week."

        edited = client.patch(
            f"/api/v1/applications/{packet['id']}/notes/{note_id}",
            json={"body": "Take-home received; deadline Friday."},
            headers=headers,
        )
        assert edited.status_code == 200
        assert edited.json()["body"] == "Take-home received; deadline Friday."

        missing_confirm = client.delete(
            f"/api/v1/applications/{packet['id']}/notes/{note_id}",
            headers=headers,
        )
        assert missing_confirm.status_code == 400
        still_there = client.get(
            f"/api/v1/applications/{packet['id']}/notes", headers=headers
        )
        assert len(still_there.json()) == 1

        deleted = client.delete(
            f"/api/v1/applications/{packet['id']}/notes/{note_id}",
            headers={**headers, "X-JOBN-Confirm": "delete-application-note"},
        )
        assert deleted.status_code == 204
        empty = client.get(f"/api/v1/applications/{packet['id']}/notes", headers=headers)
        assert empty.json() == []

        packet_delete = client.delete(
            f"/api/v1/applications/{packet['id']}", headers=headers
        )
        assert packet_delete.status_code == 405
    storage.lock()

    raw = sqlite3.connect(storage.db_path)
    with pytest.raises(sqlite3.DatabaseError):
        raw.execute("SELECT body FROM application_notes").fetchall()
    raw.close()


def test_tracking_routes_require_session_and_unlocked_storage(tmp_path: Path):
    storage, ids, app, headers = _env(tmp_path)
    with TestClient(app) as client:
        packet = _create_packet(client, headers, ids)
        routes = [
            ("GET", f"/api/v1/profiles/{ids['profile_a']}/applications/tracking-overview", None),
            ("GET", f"/api/v1/applications/{packet['id']}/tracking", None),
            (
                "POST",
                f"/api/v1/applications/{packet['id']}/pipeline-stage",
                {"pipeline_stage": "screening"},
            ),
            ("GET", f"/api/v1/applications/{packet['id']}/stage-events", None),
            (
                "POST",
                f"/api/v1/applications/{packet['id']}/stage-events",
                {"stage_name": "screening"},
            ),
            ("GET", f"/api/v1/applications/{packet['id']}/follow-ups", None),
            (
                "POST",
                f"/api/v1/applications/{packet['id']}/follow-ups",
                {"due_at": "2026-12-30T00:00:00+00:00", "summary": "Follow up"},
            ),
            ("GET", f"/api/v1/applications/{packet['id']}/notes", None),
            (
                "POST",
                f"/api/v1/applications/{packet['id']}/notes",
                {"body": "Private note"},
            ),
            (
                "DELETE",
                f"/api/v1/applications/{packet['id']}/notes/note-1",
                None,
            ),
        ]
        for method, path, body in routes:
            missing = client.request(method, path, json=body)
            assert missing.status_code == 401, f"{method} {path} must reject missing session"
        storage.lock()
        try:
            for method, path, body in routes:
                locked = client.request(method, path, json=body, headers=headers)
                assert locked.status_code == 423, f"{method} {path} must return 423 when locked"
        finally:
            storage.unlock()
    storage.lock()


def test_notes_strip_control_characters_and_reject_blank(tmp_path: Path):
    storage, ids, app, headers = _env(tmp_path)
    with TestClient(app) as client:
        packet = _create_packet(client, headers, ids)
        created = client.post(
            f"/api/v1/applications/{packet['id']}/notes",
            json={"body": "  Keep\x00 this\x07 local  "},
            headers=headers,
        )
        assert created.status_code == 201
        assert created.json()["body"] == "Keep this local"
        blank = client.post(
            f"/api/v1/applications/{packet['id']}/notes",
            json={"body": "\x00\x07"},
            headers=headers,
        )
        assert blank.status_code == 422
    storage.lock()


def test_sqlcipher_0008_to_0009_migration_preserves_applications(tmp_path: Path):
    raw = sqlcipher.connect(str(tmp_path / "migration_09.db"))
    raw.row_factory = sqlcipher.Row
    raw.execute("PRAGMA key='migration-key-m16'")
    raw.execute("PRAGMA foreign_keys=ON")
    engine = create_engine(
        "sqlite://",
        module=sqlcipher,
        creator=lambda: raw,
        poolclass=StaticPool,
    )
    conn = engine.connect()
    config = Config(str(ROOT / "apps/api/alembic.ini"))
    config.attributes["connection"] = conn

    command.upgrade(config, "0008")
    assert raw.execute("SELECT version_num FROM alembic_version").fetchone()[0] == "0008"

    ts = "2026-12-01T00:00:00+00:00"
    raw.execute(
        "INSERT INTO profiles(id,payload,profile_uuid,data_json,created_at,updated_at) "
        "VALUES(?,?,?,?,?,?)",
        (11, b"m16-profile", "m16-prof", '{"name":"Legacy"}', ts, ts),
    )
    raw.execute(
        "INSERT INTO jobs(id,title,company,first_seen,last_seen,last_verified,status,content_hash,"
        "provenance_state,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
        ("m16-job", "Engineer", "Corp", ts, ts, ts, "open", "jhash-16", "direct_ats_verified", ts, ts),
    )
    raw.execute(
        "INSERT INTO applications("
        "id, profile_id, job_id, state, submission_mode, source_profile_hash, source_job_hash, "
        "created_at, updated_at, submitted_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
        (
            "m16-app",
            "m16-prof",
            "m16-job",
            "submitted",
            "manual_only",
            "ph",
            "jhash-16",
            ts,
            ts,
            ts,
        ),
    )
    raw.commit()

    command.upgrade(config, "0009")
    assert raw.execute("SELECT version_num FROM alembic_version").fetchone()[0] == "0009"
    assert raw.execute("SELECT 1 FROM schema_migrations WHERE version=9").fetchone()
    row = raw.execute(
        "SELECT state, submission_mode, pipeline_stage FROM applications WHERE id='m16-app'"
    ).fetchone()
    assert row["state"] == "submitted"
    assert row["submission_mode"] == "manual_only"
    assert row["pipeline_stage"] == "applied"
    for table in ("application_stage_events", "application_follow_ups", "application_notes"):
        assert raw.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)
        ).fetchone()
    conn.close()
    engine.dispose(close=False)
    raw.close()


def test_tracking_openapi_and_no_email_or_autosubmit_routes(tmp_path: Path):
    storage, _ids, app, _headers = _env(tmp_path)
    schema = app.openapi()
    paths = schema["paths"]
    expected = {
        "/api/v1/profiles/{profile_id}/applications/tracking-overview": {"get"},
        "/api/v1/applications/{application_id}/tracking": {"get"},
        "/api/v1/applications/{application_id}/pipeline-stage": {"post"},
        "/api/v1/applications/{application_id}/stage-events": {"get", "post"},
        "/api/v1/applications/{application_id}/stage-events/{event_id}": {"patch"},
        "/api/v1/applications/{application_id}/follow-ups": {"get", "post"},
        "/api/v1/applications/{application_id}/follow-ups/{follow_up_id}": {"patch"},
        "/api/v1/applications/{application_id}/notes": {"get", "post"},
        "/api/v1/applications/{application_id}/notes/{note_id}": {"patch", "delete"},
    }
    for path, methods in expected.items():
        assert path in paths
        assert methods <= set(paths[path].keys())
    for path in paths:
        assert "email" not in path
        assert not path.endswith("/submit")
        assert "auto-apply" not in path
    storage.lock()
