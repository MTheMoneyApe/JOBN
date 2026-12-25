import json
from pathlib import Path

from fastapi.testclient import TestClient

from jobn_api.backup import BACKUP_MAGIC, decrypt_backup, export_backup
from jobn_api.config import Settings
from jobn_api.main import create_app
from jobn_api.storage import (
    STORAGE_KEY_NAME,
    EncryptedStorage,
    InvalidPassphraseError,
    PassphraseRequiredError,
)

PASSPHRASE = "correct-horse-battery"
NEW_PASSPHRASE = "rotate-horse-battery"
BACKUP_PASSPHRASE = "backup-horse-battery"
WRONG_PASSPHRASE = "wrong-horse-battery"


def _workspace_bytes(data_dir: Path) -> bytes:
    chunks: list[bytes] = []
    for path in sorted(data_dir.rglob("*")):
        if path.is_file():
            chunks.append(path.read_bytes())
    return b"\n".join(chunks)


def _assert_passphrase_not_persisted(data_dir: Path, *passphrases: str) -> None:
    blob = _workspace_bytes(data_dir)
    for passphrase in passphrases:
        encoded = passphrase.encode("utf-8")
        assert encoded not in blob
        assert passphrase not in blob.decode("latin-1", errors="ignore")


def test_legacy_auto_key_unlock_lock_and_restart(tmp_path):
    store = EncryptedStorage(tmp_path)
    conn = store.unlock()
    conn.execute(
        "INSERT INTO profiles(payload,profile_uuid,data_json,created_at,updated_at) "
        "VALUES(?,?,?,?,?)",
        (b"ciphertext", "legacy-id", '{"name":"Legacy"}', "now", "now"),
    )
    conn.commit()
    assert store.mode == "auto_key"
    assert store.passphrase_configured is False
    store.lock()

    restarted = EncryptedStorage(tmp_path)
    reopened = restarted.unlock()
    row = reopened.execute(
        "SELECT profile_uuid FROM profiles WHERE profile_uuid='legacy-id'"
    ).fetchone()
    assert row[0] == "legacy-id"
    restarted.lock()


def test_passphrase_setup_unlock_and_wrong_passphrase_rejection(tmp_path):
    store = EncryptedStorage(tmp_path)
    store.unlock()
    store.connection.execute(
        "INSERT INTO profiles(payload,profile_uuid,data_json,created_at,updated_at) "
        "VALUES(?,?,?,?,?)",
        (b"ciphertext", "secure-id", '{"name":"Secure"}', "now", "now"),
    )
    store.connection.commit()
    status = store.setup_passphrase(PASSPHRASE)
    assert status["mode"] == "passphrase"
    assert status["passphrase_configured"] is True
    assert status["unlocked"] is True
    assert not (tmp_path / STORAGE_KEY_NAME).exists()
    _assert_passphrase_not_persisted(tmp_path, PASSPHRASE)
    store.lock()

    locked = EncryptedStorage(tmp_path)
    assert locked.can_autounlock is False
    try:
        locked.unlock()
        raise AssertionError("unlock without passphrase must fail")
    except PassphraseRequiredError:
        pass
    try:
        locked.unlock(WRONG_PASSPHRASE)
        raise AssertionError("wrong passphrase must fail")
    except InvalidPassphraseError:
        pass
    assert locked.unlocked is False

    conn = locked.unlock(PASSPHRASE)
    row = conn.execute(
        "SELECT profile_uuid FROM profiles WHERE profile_uuid='secure-id'"
    ).fetchone()
    assert row[0] == "secure-id"
    locked.lock()
    _assert_passphrase_not_persisted(tmp_path, PASSPHRASE, WRONG_PASSPHRASE)


def test_passphrase_rotation_is_verified_and_old_passphrase_fails(tmp_path):
    store = EncryptedStorage(tmp_path)
    store.unlock()
    store.setup_passphrase(PASSPHRASE)
    store.rotate_passphrase(PASSPHRASE, NEW_PASSPHRASE)
    store.lock()

    restarted = EncryptedStorage(tmp_path)
    try:
        restarted.unlock(PASSPHRASE)
        raise AssertionError("old passphrase must fail after rotation")
    except InvalidPassphraseError:
        pass
    conn = restarted.unlock(NEW_PASSPHRASE)
    assert conn.execute("SELECT count(*) FROM sqlite_master").fetchone()[0] >= 1
    restarted.lock()
    _assert_passphrase_not_persisted(tmp_path, PASSPHRASE, NEW_PASSPHRASE)


def test_failed_rotation_does_not_corrupt_workspace(tmp_path, monkeypatch):
    store = EncryptedStorage(tmp_path)
    store.unlock()
    store.setup_passphrase(PASSPHRASE)
    store.connection.execute(
        "INSERT INTO profiles(payload,profile_uuid,data_json,created_at,updated_at) "
        "VALUES(?,?,?,?,?)",
        (b"ciphertext", "rotate-id", '{"name":"Rotate"}', "now", "now"),
    )
    store.connection.commit()

    def boom(*_args, **_kwargs):
        raise RuntimeError("simulated rekey failure")

    monkeypatch.setattr("jobn_api.storage._pragma_rekey", boom)
    try:
        store.rotate_passphrase(PASSPHRASE, NEW_PASSPHRASE)
        raise AssertionError("rotation failure must surface")
    except RuntimeError:
        pass
    store.lock()
    recovered = EncryptedStorage(tmp_path)
    conn = recovered.unlock(PASSPHRASE)
    row = conn.execute(
        "SELECT profile_uuid FROM profiles WHERE profile_uuid='rotate-id'"
    ).fetchone()
    assert row[0] == "rotate-id"
    recovered.lock()


def test_backup_round_trip_and_tamper_rejection(tmp_path):
    store = EncryptedStorage(tmp_path)
    store.unlock()
    store.setup_passphrase(PASSPHRASE)
    store.connection.execute(
        "INSERT INTO profiles(payload,profile_uuid,data_json,created_at,updated_at) "
        "VALUES(?,?,?,?,?)",
        (b"ciphertext", "backup-id", '{"name":"Backup"}', "now", "now"),
    )
    store.connection.commit()
    blob = export_backup(store, BACKUP_PASSPHRASE)
    assert blob.startswith(BACKUP_MAGIC)
    assert BACKUP_PASSPHRASE.encode("utf-8") not in blob
    assert PASSPHRASE.encode("utf-8") not in blob
    header, payload = decrypt_backup(blob, BACKUP_PASSPHRASE)
    assert header["format"] == "jobnbackup"
    assert b"backup-id" not in payload  # SQLCipher payload stays encrypted

    tampered = bytearray(blob)
    tampered[-1] ^= 0xFF
    try:
        decrypt_backup(bytes(tampered), BACKUP_PASSPHRASE)
        raise AssertionError("tampered backup must fail")
    except InvalidPassphraseError:
        pass
    try:
        decrypt_backup(blob, WRONG_PASSPHRASE)
        raise AssertionError("wrong backup passphrase must fail")
    except InvalidPassphraseError:
        pass
    store.lock()


def _session_headers(client: TestClient) -> dict[str, str]:
    token = client.get("/api/session").json()["token"]
    return {"X-JOBN-Session": token}


def test_storage_security_api_auth_setup_lock_unlock_and_no_leaks(tmp_path, caplog):
    app = create_app(Settings(data_dir=tmp_path))
    with TestClient(app) as client:
        assert client.get("/api/v1/storage/status").status_code == 401
        headers = _session_headers(client)
        status = client.get("/api/v1/storage/status", headers=headers)
        assert status.status_code == 200
        body = status.json()
        assert body["encrypted"] is True
        assert body["unlocked"] is True
        assert body["mode"] == "auto_key"
        assert body["passphrase_configured"] is False
        assert body["recovery"] == "none"

        missing_confirm = client.post(
            "/api/v1/storage/passphrase/setup",
            headers=headers,
            json={"passphrase": PASSPHRASE, "confirm_passphrase": PASSPHRASE},
        )
        assert missing_confirm.status_code == 400

        setup = client.post(
            "/api/v1/storage/passphrase/setup",
            headers={**headers, "X-JOBN-Confirm": "setup-passphrase"},
            json={"passphrase": PASSPHRASE, "confirm_passphrase": PASSPHRASE},
        )
        assert setup.status_code == 200
        assert setup.json()["passphrase_configured"] is True
        assert PASSPHRASE not in setup.text

        locked = client.post("/api/v1/storage/lock", headers=headers)
        assert locked.status_code == 200
        assert locked.json()["unlocked"] is False
        assert client.get("/api/v1/profiles", headers=headers).status_code == 423

        status_locked = client.get("/api/v1/storage/status", headers=headers)
        assert status_locked.status_code == 200
        assert status_locked.json()["unlocked"] is False
        assert status_locked.json()["passphrase_configured"] is True

        missing = client.post("/api/v1/storage/unlock", headers=headers)
        assert missing.status_code == 401
        wrong = client.post(
            "/api/v1/storage/unlock",
            headers=headers,
            json={"passphrase": WRONG_PASSPHRASE},
        )
        assert wrong.status_code == 401
        unlocked = client.post(
            "/api/v1/storage/unlock",
            headers=headers,
            json={"passphrase": PASSPHRASE},
        )
        assert unlocked.status_code == 200
        assert unlocked.json()["unlocked"] is True
        assert PASSPHRASE not in unlocked.text
        assert client.get("/api/v1/profiles", headers=headers).status_code == 200

    _assert_passphrase_not_persisted(tmp_path, PASSPHRASE, WRONG_PASSPHRASE)
    assert PASSPHRASE not in caplog.text
    assert WRONG_PASSPHRASE not in caplog.text


def test_passphrase_mode_survives_api_restart_locked(tmp_path):
    app = create_app(Settings(data_dir=tmp_path))
    with TestClient(app) as client:
        headers = _session_headers(client)
        setup = client.post(
            "/api/v1/storage/passphrase/setup",
            headers={**headers, "X-JOBN-Confirm": "setup-passphrase"},
            json={"passphrase": PASSPHRASE, "confirm_passphrase": PASSPHRASE},
        )
        assert setup.status_code == 200
        created = client.post(
            "/api/v1/profiles",
            headers=headers,
            json={"name": "Restart User", "email": "restart@example.com"},
        )
        assert created.status_code == 201
        profile_id = created.json()["id"]

    restarted = create_app(Settings(data_dir=tmp_path))
    with TestClient(restarted) as client:
        headers = _session_headers(client)
        status = client.get("/api/v1/storage/status", headers=headers)
        assert status.status_code == 200
        assert status.json()["unlocked"] is False
        assert status.json()["mode"] == "passphrase"
        assert client.get("/api/v1/profiles", headers=headers).status_code == 423
        unlocked = client.post(
            "/api/v1/storage/unlock",
            headers=headers,
            json={"passphrase": PASSPHRASE},
        )
        assert unlocked.status_code == 200
        fetched = client.get(f"/api/v1/profiles/{profile_id}", headers=headers)
        assert fetched.status_code == 200
        assert fetched.json()["name"] == "Restart User"


def test_backup_api_round_trip_confirm_and_tamper(tmp_path):
    app = create_app(Settings(data_dir=tmp_path))
    with TestClient(app) as client:
        headers = _session_headers(client)
        setup = client.post(
            "/api/v1/storage/passphrase/setup",
            headers={**headers, "X-JOBN-Confirm": "setup-passphrase"},
            json={"passphrase": PASSPHRASE, "confirm_passphrase": PASSPHRASE},
        )
        assert setup.status_code == 200
        created = client.post(
            "/api/v1/profiles",
            headers=headers,
            json={"name": "Backup User", "email": "backup@example.com"},
        )
        profile_id = created.json()["id"]

        exported = client.post(
            "/api/v1/storage/backup/export",
            headers=headers,
            json={
                "passphrase": BACKUP_PASSPHRASE,
                "confirm_passphrase": BACKUP_PASSPHRASE,
            },
        )
        assert exported.status_code == 200
        assert exported.headers["content-type"].startswith("application/octet-stream")
        blob = exported.content
        assert blob.startswith(BACKUP_MAGIC)
        assert BACKUP_PASSPHRASE.encode("utf-8") not in blob
        assert PASSPHRASE.encode("utf-8") not in blob

        client.post(
            "/api/v1/profiles",
            headers=headers,
            json={"name": "Later User", "email": "later@example.com"},
        )

        no_confirm = client.post(
            "/api/v1/storage/backup/restore",
            headers=headers,
            files={"backup": ("workspace.jobnbackup", blob, "application/octet-stream")},
            data={
                "backup_passphrase": BACKUP_PASSPHRASE,
                "workspace_passphrase": PASSPHRASE,
            },
        )
        assert no_confirm.status_code == 400

        tampered = bytearray(blob)
        tampered[-2] ^= 0xAA
        tampered_restore = client.post(
            "/api/v1/storage/backup/restore",
            headers={**headers, "X-JOBN-Confirm": "restore-backup"},
            files={
                "backup": (
                    "workspace.jobnbackup",
                    bytes(tampered),
                    "application/octet-stream",
                )
            },
            data={
                "backup_passphrase": BACKUP_PASSPHRASE,
                "workspace_passphrase": PASSPHRASE,
            },
        )
        assert tampered_restore.status_code == 401
        still_there = client.get("/api/v1/profiles", headers=headers)
        assert still_there.status_code == 200
        assert any(item["name"] == "Later User" for item in still_there.json())

        wrong_restore = client.post(
            "/api/v1/storage/backup/restore",
            headers={**headers, "X-JOBN-Confirm": "restore-backup"},
            files={"backup": ("workspace.jobnbackup", blob, "application/octet-stream")},
            data={
                "backup_passphrase": WRONG_PASSPHRASE,
                "workspace_passphrase": PASSPHRASE,
            },
        )
        assert wrong_restore.status_code == 401

        restored = client.post(
            "/api/v1/storage/backup/restore",
            headers={**headers, "X-JOBN-Confirm": "restore-backup"},
            files={"backup": ("workspace.jobnbackup", blob, "application/octet-stream")},
            data={
                "backup_passphrase": BACKUP_PASSPHRASE,
                "workspace_passphrase": PASSPHRASE,
            },
        )
        assert restored.status_code == 200
        profiles = client.get("/api/v1/profiles", headers=headers).json()
        names = {item["name"] for item in profiles}
        assert "Backup User" in names
        assert "Later User" not in names
        fetched = client.get(f"/api/v1/profiles/{profile_id}", headers=headers)
        assert fetched.status_code == 200

        rotate = client.post(
            "/api/v1/storage/passphrase/rotate",
            headers={**headers, "X-JOBN-Confirm": "rotate-passphrase"},
            json={
                "current_passphrase": PASSPHRASE,
                "new_passphrase": NEW_PASSPHRASE,
                "confirm_passphrase": NEW_PASSPHRASE,
            },
        )
        assert rotate.status_code == 200
        client.post("/api/v1/storage/lock", headers=headers)
        old = client.post(
            "/api/v1/storage/unlock",
            headers=headers,
            json={"passphrase": PASSPHRASE},
        )
        assert old.status_code == 401
        new = client.post(
            "/api/v1/storage/unlock",
            headers=headers,
            json={"passphrase": NEW_PASSPHRASE},
        )
        assert new.status_code == 200

        wipe_denied = client.post("/api/v1/storage/wipe", headers=headers)
        assert wipe_denied.status_code == 400
        wiped = client.post(
            "/api/v1/storage/wipe",
            headers={**headers, "X-JOBN-Confirm": "wipe-local-data"},
        )
        assert wiped.status_code == 200
        assert wiped.json()["passphrase_configured"] is False

    _assert_passphrase_not_persisted(
        tmp_path, PASSPHRASE, NEW_PASSPHRASE, BACKUP_PASSPHRASE, WRONG_PASSPHRASE
    )


def test_security_routes_require_session(tmp_path):
    app = create_app(Settings(data_dir=tmp_path))
    with TestClient(app) as client:
        assert client.post("/api/v1/storage/passphrase/setup", json={}).status_code == 401
        assert client.post("/api/v1/storage/passphrase/rotate", json={}).status_code == 401
        assert client.post("/api/v1/storage/backup/export", json={}).status_code == 401
        assert client.post("/api/v1/storage/backup/restore").status_code == 401
        assert client.post("/api/v1/storage/wipe").status_code == 401
        assert client.get("/api/v1/storage/status").status_code == 401
        assert client.post("/api/v1/storage/unlock").status_code == 401
        assert client.post("/api/v1/storage/lock").status_code == 401


def test_meta_file_contains_no_passphrase(tmp_path):
    store = EncryptedStorage(tmp_path)
    store.unlock()
    store.setup_passphrase(PASSPHRASE)
    meta = json.loads((tmp_path / "storage.meta.json").read_text(encoding="utf-8"))
    assert meta["mode"] == "passphrase"
    assert PASSPHRASE not in json.dumps(meta)
    store.lock()
