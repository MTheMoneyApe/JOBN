"""Timestamped, SHA-256 checksummed SQLCipher pre-upgrade snapshots.

A snapshot is created before any Alembic schema migration. If the migration
fails, the previous encrypted workspace is restored automatically.
"""

from __future__ import annotations

import json
import os
import secrets
import shutil
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from alembic.config import Config
from alembic.script import ScriptDirectory

from .storage import (
    STORAGE_KEY_NAME,
    STORAGE_META_NAME,
    STORAGE_SALT_NAME,
    EncryptedStorage,
    StorageLockedError,
    resolve_alembic_ini_path,
)
from .updater_manifest import sha256_file
from .version import APP_VERSION

SNAPSHOT_DIR_NAME = "preupgrade-backups"
MANIFEST_NAME = "manifest.json"
MAX_SNAPSHOTS = 8
WORKSPACE_FILES = (
    "career.db",
    "career.db-wal",
    "career.db-shm",
    STORAGE_KEY_NAME,
    STORAGE_SALT_NAME,
    STORAGE_META_NAME,
)


class PreupgradeBackupError(RuntimeError):
    pass


def snapshot_root(storage: EncryptedStorage) -> Path:
    return storage.data_dir / SNAPSHOT_DIR_NAME


def head_schema_revision() -> str:
    config = Config(str(resolve_alembic_ini_path()))
    script = ScriptDirectory.from_config(config)
    heads = script.get_heads()
    if len(heads) != 1:
        raise PreupgradeBackupError("Alembic head revision is ambiguous")
    return str(heads[0])


def current_schema_revision(storage: EncryptedStorage) -> str | None:
    if storage.connection is None:
        raise StorageLockedError("Encrypted storage is locked")
    tables = storage.connection.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name='alembic_version'"
    ).fetchone()
    if tables is None:
        return None
    row = storage.connection.execute("SELECT version_num FROM alembic_version").fetchone()
    if row is None:
        return None
    return str(row[0])


def schema_migration_required(storage: EncryptedStorage) -> bool:
    current = current_schema_revision(storage)
    if current is None:
        return True
    return current != head_schema_revision()


def _integrity_check(storage: EncryptedStorage) -> str:
    if storage.connection is None:
        raise StorageLockedError("Encrypted storage is locked")
    row = storage.connection.execute("PRAGMA integrity_check").fetchone()
    result = str(row[0]) if row is not None else ""
    if result.lower() != "ok":
        raise PreupgradeBackupError("SQLCipher integrity check failed")
    return "ok"


def _snapshot_dir(storage: EncryptedStorage, snapshot_id: str) -> Path:
    if not snapshot_id or "/" in snapshot_id or "\\" in snapshot_id or ".." in snapshot_id:
        raise PreupgradeBackupError("snapshot id is invalid")
    return snapshot_root(storage) / snapshot_id


def _write_manifest(path: Path, payload: dict[str, Any]) -> None:
    tmp_path = path.with_name(f".{path.name}.{secrets.token_hex(8)}.tmp")
    try:
        tmp_path.write_text(
            json.dumps(payload, separators=(",", ":"), sort_keys=True),
            encoding="utf-8",
        )
        os.chmod(tmp_path, 0o600)
        os.replace(tmp_path, path)
        os.chmod(path, 0o600)
    finally:
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)


def _read_manifest(snapshot_dir: Path) -> dict[str, Any]:
    manifest_path = snapshot_dir / MANIFEST_NAME
    if not manifest_path.is_file():
        raise PreupgradeBackupError("pre-upgrade snapshot manifest is missing")
    try:
        payload = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise PreupgradeBackupError("pre-upgrade snapshot manifest is unreadable") from exc
    if not isinstance(payload, dict):
        raise PreupgradeBackupError("pre-upgrade snapshot manifest is invalid")
    return payload


def verify_preupgrade_snapshot(storage: EncryptedStorage, snapshot_id: str) -> dict[str, Any]:
    snapshot_dir = _snapshot_dir(storage, snapshot_id)
    if not snapshot_dir.is_dir():
        raise PreupgradeBackupError("pre-upgrade snapshot is missing")
    manifest = _read_manifest(snapshot_dir)
    files = manifest.get("files")
    if not isinstance(files, dict) or "career.db" not in files:
        raise PreupgradeBackupError("pre-upgrade snapshot manifest is missing career.db")
    for name, meta in files.items():
        if name not in WORKSPACE_FILES:
            raise PreupgradeBackupError("pre-upgrade snapshot contains an unexpected file")
        if not isinstance(meta, dict):
            raise PreupgradeBackupError("pre-upgrade snapshot file metadata is invalid")
        expected = meta.get("sha256")
        target = snapshot_dir / name
        if not target.is_file():
            raise PreupgradeBackupError(f"pre-upgrade snapshot is missing {name}")
        actual = sha256_file(target)
        if not isinstance(expected, str) or actual != expected:
            raise PreupgradeBackupError("pre-upgrade snapshot SHA-256 checksum mismatch")
    database_sha256 = manifest.get("database_sha256")
    if database_sha256 != files["career.db"].get("sha256"):
        raise PreupgradeBackupError("pre-upgrade snapshot database checksum is inconsistent")
    return manifest


def _prune_snapshots(storage: EncryptedStorage) -> None:
    root = snapshot_root(storage)
    if not root.is_dir():
        return
    snapshots = sorted(
        (path for path in root.iterdir() if path.is_dir()),
        key=lambda path: path.name,
        reverse=True,
    )
    for stale in snapshots[MAX_SNAPSHOTS:]:
        shutil.rmtree(stale, ignore_errors=True)


def create_preupgrade_backup(
    storage: EncryptedStorage,
    *,
    reason: str = "manual",
) -> dict[str, Any]:
    if not storage.unlocked:
        raise StorageLockedError("Encrypted storage is locked")
    storage.checkpoint()
    integrity = _integrity_check(storage)
    current = current_schema_revision(storage)
    created_at = datetime.now(UTC).replace(microsecond=0)
    stamp = created_at.strftime("%Y%m%dT%H%M%SZ")
    snapshot_id = f"{stamp}-{secrets.token_hex(4)}"
    destination = _snapshot_dir(storage, snapshot_id)
    destination.mkdir(parents=True, exist_ok=False, mode=0o700)
    files: dict[str, dict[str, Any]] = {}
    try:
        for name in WORKSPACE_FILES:
            source = storage.data_dir / name
            if not source.exists():
                continue
            target = destination / name
            shutil.copy2(source, target)
            os.chmod(target, 0o600)
            files[name] = {
                "sha256": sha256_file(target),
                "size": target.stat().st_size,
            }
        if "career.db" not in files:
            raise PreupgradeBackupError("encrypted workspace database is missing")
        manifest = {
            "id": snapshot_id,
            "created_at": created_at.isoformat(),
            "reason": reason,
            "app_version": APP_VERSION,
            "schema_revision": current,
            "head_revision": head_schema_revision(),
            "database_sha256": files["career.db"]["sha256"],
            "integrity": integrity,
            "files": files,
        }
        _write_manifest(destination / MANIFEST_NAME, manifest)
        verified = verify_preupgrade_snapshot(storage, snapshot_id)
        _prune_snapshots(storage)
        return verified
    except Exception:
        shutil.rmtree(destination, ignore_errors=True)
        raise


def create_preupgrade_backup_if_needed(storage: EncryptedStorage) -> dict[str, Any] | None:
    """Create a checksummed snapshot when an Alembic upgrade is about to run."""
    current = current_schema_revision(storage)
    # First-run empty databases have no Alembic stamp yet and no user data to lose.
    if current is None:
        return None
    if current == head_schema_revision():
        return None
    return create_preupgrade_backup(storage, reason="pre_migrate")


def restore_preupgrade_snapshot(storage: EncryptedStorage, snapshot_id: str) -> dict[str, Any]:
    manifest = verify_preupgrade_snapshot(storage, snapshot_id)
    snapshot_dir = _snapshot_dir(storage, snapshot_id)
    storage.lock()
    for name in WORKSPACE_FILES:
        live = storage.data_dir / name
        snap = snapshot_dir / name
        if snap.exists():
            shutil.copy2(snap, live)
            os.chmod(live, 0o600)
        elif live.exists():
            live.unlink()
    restored_db = storage.data_dir / "career.db"
    if not restored_db.exists():
        raise PreupgradeBackupError("rollback failed: encrypted database was not restored")
    if sha256_file(restored_db) != manifest["database_sha256"]:
        raise PreupgradeBackupError("rollback failed: restored database checksum mismatch")
    return manifest


def list_preupgrade_snapshots(storage: EncryptedStorage) -> list[dict[str, Any]]:
    root = snapshot_root(storage)
    if not root.is_dir():
        return []
    snapshots: list[dict[str, Any]] = []
    for path in sorted((item for item in root.iterdir() if item.is_dir()), reverse=True):
        try:
            manifest = verify_preupgrade_snapshot(storage, path.name)
        except PreupgradeBackupError:
            continue
        digest = str(manifest.get("database_sha256", ""))
        snapshots.append(
            {
                "id": manifest.get("id"),
                "created_at": manifest.get("created_at"),
                "reason": manifest.get("reason"),
                "schema_revision": manifest.get("schema_revision"),
                "database_sha256": digest,
                "database_sha256_prefix": digest[:12],
                "integrity": manifest.get("integrity"),
            }
        )
    return snapshots
