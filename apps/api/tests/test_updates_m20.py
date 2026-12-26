import json

import pytest
from fastapi.testclient import TestClient

from jobn_api.config import Settings
from jobn_api.main import create_app
from jobn_api.preupgrade_backup import (
    PreupgradeBackupError,
    create_preupgrade_backup,
    current_schema_revision,
    head_schema_revision,
    restore_preupgrade_snapshot,
    verify_preupgrade_snapshot,
)
from jobn_api.storage import EncryptedStorage
from jobn_api.updater_manifest import (
    UpdaterManifestError,
    build_latest_json,
    sha256_file,
    validate_latest_json,
    write_sha256sums,
)

PROFILE_SQL = (
    "INSERT INTO profiles(payload,profile_uuid,data_json,created_at,updated_at) "
    "VALUES(?,?,?,?,?)"
)


def _insert_marker(store: EncryptedStorage, marker: str) -> None:
    store.connection.execute(
        PROFILE_SQL,
        (b"ciphertext", marker, '{"name":"M20"}', "now", "now"),
    )
    store.connection.commit()


def _marker_present(store: EncryptedStorage, marker: str) -> bool:
    row = store.connection.execute(
        "SELECT profile_uuid FROM profiles WHERE profile_uuid=?",
        (marker,),
    ).fetchone()
    return row is not None


def test_preupgrade_backup_creates_timestamped_sha256_snapshot(tmp_path):
    store = EncryptedStorage(tmp_path)
    store.unlock()
    _insert_marker(store, "backup-marker")
    snapshot = create_preupgrade_backup(store, reason="manual")
    store.lock()

    assert snapshot["id"]
    assert snapshot["created_at"]
    assert snapshot["schema_revision"] == "0012"
    assert snapshot["integrity"] == "ok"
    digest = snapshot["database_sha256"]
    assert len(digest) == 64
    snapshot_db = tmp_path / "preupgrade-backups" / snapshot["id"] / "career.db"
    assert snapshot_db.is_file()
    assert sha256_file(snapshot_db) == digest
    verified = verify_preupgrade_snapshot(store, snapshot["id"])
    assert verified["database_sha256"] == digest


def test_preupgrade_backup_detects_checksum_tampering(tmp_path):
    store = EncryptedStorage(tmp_path)
    store.unlock()
    snapshot = create_preupgrade_backup(store, reason="manual")
    store.lock()
    snapshot_db = tmp_path / "preupgrade-backups" / snapshot["id"] / "career.db"
    snapshot_db.write_bytes(snapshot_db.read_bytes() + b"tamper")
    with pytest.raises(PreupgradeBackupError, match="SHA-256"):
        verify_preupgrade_snapshot(store, snapshot["id"])


def test_failed_migration_rolls_back_without_data_loss(tmp_path, monkeypatch):
    store = EncryptedStorage(tmp_path)
    store.unlock()
    _insert_marker(store, "survive-rollback")
    store.lock()

    def force_backup(active_store):
        return create_preupgrade_backup(active_store, reason="pre_migrate")

    def boom(_self):
        raise RuntimeError("simulated migration failure")

    monkeypatch.setattr(
        "jobn_api.preupgrade_backup.create_preupgrade_backup_if_needed",
        force_backup,
    )
    monkeypatch.setattr(EncryptedStorage, "_migrate", boom)
    with pytest.raises(RuntimeError, match="simulated migration failure"):
        store.unlock()

    assert store.unlocked is False
    snapshots = list((tmp_path / "preupgrade-backups").glob("*/manifest.json"))
    assert snapshots
    manifest = json.loads(snapshots[0].read_text(encoding="utf-8"))
    restored = tmp_path / "career.db"
    assert sha256_file(restored) == manifest["database_sha256"]

    monkeypatch.undo()
    store.unlock()
    assert current_schema_revision(store) == head_schema_revision()
    assert _marker_present(store, "survive-rollback")
    store.lock()


def test_restore_preupgrade_snapshot_recovers_marker(tmp_path):
    store = EncryptedStorage(tmp_path)
    store.unlock()
    _insert_marker(store, "restore-marker")
    snapshot = create_preupgrade_backup(store, reason="manual")
    store.connection.execute("DELETE FROM profiles WHERE profile_uuid='restore-marker'")
    store.connection.commit()
    assert _marker_present(store, "restore-marker") is False
    restore_preupgrade_snapshot(store, snapshot["id"])
    store.unlock()
    assert _marker_present(store, "restore-marker")
    store.lock()


def test_update_readiness_and_preupgrade_backup_endpoints(tmp_path):
    app = create_app(Settings(data_dir=tmp_path))
    with TestClient(app) as client:
        assert client.get("/api/v1/system/update-readiness").status_code == 401
        token = client.get("/api/session").json()["token"]
        headers = {"X-JOBN-Session": token}

        ready = client.get("/api/v1/system/update-readiness", headers=headers)
        assert ready.status_code == 200
        assert ready.headers["cache-control"] == "no-store"
        body = ready.json()
        assert body["app_version"] == "0.1.0"
        assert body["schema"]["current_revision"] == "0012"
        assert body["schema"]["head_revision"] == "0012"
        assert body["schema"]["migration_required"] is False
        assert body["signing"]["authenticode_status"] == "unsigned"
        assert body["signing"]["label"] == "Unsigned local/CI build"
        assert body["signing"]["verified"] is False
        assert body["updater"]["auto_install"] is False
        assert body["updater"]["auto_restart"] is False
        assert body["updater"]["user_in_control"] is True
        assert body["silent_restart"] is False
        assert body["unverified_auto_install"] is False

        created = client.post("/api/v1/system/pre-upgrade-backup", headers=headers)
        assert created.status_code == 200
        snapshot = created.json()
        assert snapshot["integrity"] == "ok"
        assert snapshot["database_sha256_prefix"] == snapshot["database_sha256"][:12]
        assert len(snapshot["database_sha256"]) == 64

        refreshed = client.get("/api/v1/system/update-readiness", headers=headers).json()
        ids = {item["id"] for item in refreshed["recent_preupgrade_snapshots"]}
        assert snapshot["id"] in ids
        prefixes = {
            item["database_sha256_prefix"] for item in refreshed["recent_preupgrade_snapshots"]
        }
        assert snapshot["database_sha256_prefix"] in prefixes

        client.post("/api/v1/storage/lock", headers=headers)
        locked_ready = client.get("/api/v1/system/update-readiness", headers=headers)
        assert locked_ready.status_code == 200
        locked_body = locked_ready.json()
        assert locked_body["storage_locked"] is True
        assert locked_body["schema"]["current_revision"] is None
        locked_backup = client.post("/api/v1/system/pre-upgrade-backup", headers=headers)
        assert locked_backup.status_code == 423


def test_updater_manifest_schema_validation_and_sha256sums(tmp_path):
    valid = build_latest_json(
        version="0.1.0",
        notes="JOBN unsigned candidate",
        pub_date="2026-12-25T00:00:00Z",
        platforms={
            "windows-x86_64": {
                "url": "https://example.test/JOBN_0.1.0_x64-setup.exe",
                "signature": "dW50cnVzdGVkIGNvbW1lbnQ6IHNpZ25hdHVyZSBmcm9tIHRhdXJpIHNlY3JldCBrZXk=",
            }
        },
    )
    assert valid["version"] == "0.1.0"
    assert "windows-x86_64" in valid["platforms"]

    with pytest.raises(UpdaterManifestError):
        validate_latest_json({"version": "not-semver", "platforms": {}})
    with pytest.raises(UpdaterManifestError):
        validate_latest_json(
            {
                "version": "0.1.0",
                "platforms": {
                    "windows-x86_64": {
                        "url": "http://example.test/setup.exe",
                        "signature": "abc",
                    }
                },
            }
        )
    with pytest.raises(UpdaterManifestError):
        validate_latest_json(
            {
                "version": "0.1.0",
                "platforms": {
                    "windows-x86_64": {
                        "url": "https://example.test/setup.exe",
                        "signature": "https://example.test/setup.exe.sig",
                    }
                },
            }
        )

    artifact = tmp_path / "JOBN_0.1.0_x64-setup.exe"
    artifact.write_bytes(b"unsigned-installer")
    sums = tmp_path / "SHA256SUMS.txt"
    text = write_sha256sums([artifact], sums, root=tmp_path)
    digest = sha256_file(artifact)
    assert text == f"{digest}  JOBN_0.1.0_x64-setup.exe\n"
    assert sums.read_text(encoding="utf-8") == text


def test_main_app_registers_system_update_routes():
    from jobn_api import main

    paths = main.app.openapi()["paths"]
    assert "/api/v1/system/update-readiness" in paths
    assert "/api/v1/system/pre-upgrade-backup" in paths
    assert set(paths["/api/v1/system/update-readiness"]) == {"get"}
    assert set(paths["/api/v1/system/pre-upgrade-backup"]) == {"post"}
    assert len(paths) == 121
