"""Encrypted, integrity-verified JOBN workspace backups (`.jobnbackup`)."""

from __future__ import annotations

import hashlib
import io
import json
import os
import secrets
import shutil
import zipfile
from datetime import UTC, datetime
from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from .storage import (
    SCRYPT_N,
    SCRYPT_P,
    SCRYPT_R,
    STORAGE_KEY_NAME,
    STORAGE_META_NAME,
    STORAGE_MODE_AUTO_KEY,
    STORAGE_MODE_PASSPHRASE,
    STORAGE_SALT_NAME,
    EncryptedStorage,
    InvalidPassphraseError,
    derive_key,
    validate_passphrase,
)

BACKUP_MAGIC = b"JOBNBACKUP"
BACKUP_VERSION = 1
BACKUP_NONCE_SIZE = 12
BACKUP_SALT_SIZE = 16
MAX_BACKUP_BYTES = 64 * 1024 * 1024
PAYLOAD_MEMBERS = (
    "career.db",
    STORAGE_SALT_NAME,
    STORAGE_META_NAME,
    STORAGE_KEY_NAME,
)


class BackupError(RuntimeError):
    pass


def _canonical_header(header: dict) -> bytes:
    return json.dumps(header, separators=(",", ":"), sort_keys=True).encode("utf-8")


def _build_payload_zip(storage: EncryptedStorage) -> bytes:
    storage.checkpoint()
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        db_path = storage.db_path
        if not db_path.exists():
            raise BackupError("encrypted workspace database is missing")
        archive.write(db_path, arcname="career.db")
        if storage.salt_path.exists():
            archive.write(storage.salt_path, arcname=STORAGE_SALT_NAME)
        if storage.meta_path.exists():
            archive.write(storage.meta_path, arcname=STORAGE_META_NAME)
        elif storage.mode == STORAGE_MODE_AUTO_KEY:
            archive.writestr(
                STORAGE_META_NAME,
                json.dumps(
                    {"version": 1, "mode": STORAGE_MODE_AUTO_KEY, "kdf": "scrypt"},
                    separators=(",", ":"),
                ),
            )
        if storage.mode == STORAGE_MODE_AUTO_KEY:
            if not storage.key_path.exists():
                raise BackupError("auto-key material is missing")
            archive.write(storage.key_path, arcname=STORAGE_KEY_NAME)
    return buffer.getvalue()


def export_backup(storage: EncryptedStorage, passphrase: str) -> bytes:
    validate_passphrase(passphrase)
    if not storage.unlocked:
        raise BackupError("encrypted storage is locked")
    payload = _build_payload_zip(storage)
    salt = secrets.token_bytes(BACKUP_SALT_SIZE)
    nonce = secrets.token_bytes(BACKUP_NONCE_SIZE)
    key = derive_key(passphrase.encode("utf-8"), salt)
    header = {
        "format": "jobnbackup",
        "version": BACKUP_VERSION,
        "kdf": "scrypt",
        "n": SCRYPT_N,
        "r": SCRYPT_R,
        "p": SCRYPT_P,
        "salt": salt.hex(),
        "nonce": nonce.hex(),
        "cipher": "aes-256-gcm",
        "created_at": datetime.now(UTC).replace(microsecond=0).isoformat(),
        "payload_sha256": hashlib.sha256(payload).hexdigest(),
        "storage_mode": storage.mode,
    }
    header_bytes = _canonical_header(header)
    ciphertext = AESGCM(key).encrypt(nonce, payload, header_bytes)
    blob = (
        BACKUP_MAGIC
        + bytes([BACKUP_VERSION])
        + len(header_bytes).to_bytes(4, "big")
        + header_bytes
        + ciphertext
    )
    if len(blob) > MAX_BACKUP_BYTES:
        raise BackupError("backup exceeds the configured size limit")
    return blob


def _parse_backup(blob: bytes) -> tuple[dict, bytes, bytes]:
    if len(blob) > MAX_BACKUP_BYTES:
        raise BackupError("backup exceeds the configured size limit")
    if len(blob) < len(BACKUP_MAGIC) + 1 + 4 + 16:
        raise BackupError("backup file is truncated")
    if not blob.startswith(BACKUP_MAGIC):
        raise BackupError("backup magic is invalid")
    version = blob[len(BACKUP_MAGIC)]
    if version != BACKUP_VERSION:
        raise BackupError("backup version is unsupported")
    header_len_start = len(BACKUP_MAGIC) + 1
    header_len = int.from_bytes(blob[header_len_start : header_len_start + 4], "big")
    header_start = header_len_start + 4
    header_end = header_start + header_len
    if header_len <= 0 or header_end > len(blob):
        raise BackupError("backup header is invalid")
    header_bytes = blob[header_start:header_end]
    try:
        header = json.loads(header_bytes.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise BackupError("backup header is invalid") from exc
    if not isinstance(header, dict):
        raise BackupError("backup header is invalid")
    if header.get("format") != "jobnbackup" or header.get("version") != BACKUP_VERSION:
        raise BackupError("backup header is invalid")
    if header.get("cipher") != "aes-256-gcm" or header.get("kdf") != "scrypt":
        raise BackupError("backup cryptography is unsupported")
    ciphertext = blob[header_end:]
    if len(ciphertext) < 16:
        raise BackupError("backup ciphertext is truncated")
    return header, header_bytes, ciphertext


def decrypt_backup(blob: bytes, passphrase: str) -> tuple[dict, bytes]:
    validate_passphrase(passphrase)
    header, header_bytes, ciphertext = _parse_backup(blob)
    try:
        salt = bytes.fromhex(str(header["salt"]))
        nonce = bytes.fromhex(str(header["nonce"]))
    except (KeyError, ValueError) as exc:
        raise BackupError("backup header is invalid") from exc
    if len(salt) != BACKUP_SALT_SIZE or len(nonce) != BACKUP_NONCE_SIZE:
        raise BackupError("backup header is invalid")
    key = derive_key(passphrase.encode("utf-8"), salt)
    try:
        payload = AESGCM(key).decrypt(nonce, ciphertext, header_bytes)
    except InvalidTag as exc:
        raise InvalidPassphraseError("invalid backup passphrase or tampered backup") from exc
    expected = header.get("payload_sha256")
    if not isinstance(expected, str) or hashlib.sha256(payload).hexdigest() != expected:
        raise BackupError("backup integrity check failed")
    return header, payload


def _extract_payload(payload: bytes, destination: Path) -> dict[str, Path]:
    destination.mkdir(parents=True, exist_ok=True, mode=0o700)
    extracted: dict[str, Path] = {}
    try:
        with zipfile.ZipFile(io.BytesIO(payload), "r") as archive:
            names = archive.namelist()
            if "career.db" not in names:
                raise BackupError("backup payload is missing the encrypted database")
            for name in names:
                if name not in PAYLOAD_MEMBERS:
                    raise BackupError("backup payload contains an unexpected file")
                if name.startswith("/") or ".." in Path(name).parts:
                    raise BackupError("backup payload path is invalid")
                target = destination / name
                with archive.open(name) as source, target.open("wb") as dest:
                    shutil.copyfileobj(source, dest)
                os.chmod(target, 0o600)
                extracted[name] = target
    except zipfile.BadZipFile as exc:
        raise BackupError("backup payload is not a valid archive") from exc
    meta_path = extracted.get(STORAGE_META_NAME)
    mode = STORAGE_MODE_AUTO_KEY
    if meta_path is not None:
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise BackupError("backup storage metadata is invalid") from exc
        mode = meta.get("mode", STORAGE_MODE_AUTO_KEY)
    if mode == STORAGE_MODE_AUTO_KEY and STORAGE_KEY_NAME not in extracted:
        raise BackupError("backup is missing auto-key material")
    if mode == STORAGE_MODE_PASSPHRASE and STORAGE_SALT_NAME not in extracted:
        raise BackupError("backup is missing passphrase salt")
    if STORAGE_SALT_NAME not in extracted:
        raise BackupError("backup is missing storage salt")
    return extracted


def _verify_extracted_workspace(extracted: dict[str, Path], workspace_passphrase: str | None) -> str:
    meta_path = extracted.get(STORAGE_META_NAME)
    mode = STORAGE_MODE_AUTO_KEY
    if meta_path is not None:
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        mode = meta.get("mode", STORAGE_MODE_AUTO_KEY)
    probe_dir = extracted["career.db"].parent / ".probe"
    probe_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    try:
        for name, path in extracted.items():
            shutil.copy2(path, probe_dir / name)
        probe = EncryptedStorage(probe_dir)
        if mode == STORAGE_MODE_PASSPHRASE:
            if not workspace_passphrase:
                raise InvalidPassphraseError(
                    "workspace passphrase is required to restore this backup"
                )
            probe.unlock(workspace_passphrase)
        else:
            probe.unlock()
        probe.lock()
    except InvalidPassphraseError:
        raise
    except Exception as exc:
        raise BackupError("restored workspace failed verification") from exc
    finally:
        shutil.rmtree(probe_dir, ignore_errors=True)
    return mode


def restore_backup(
    storage: EncryptedStorage,
    blob: bytes,
    backup_passphrase: str,
    workspace_passphrase: str | None = None,
) -> dict:
    header, payload = decrypt_backup(blob, backup_passphrase)
    staging_root = storage.data_dir / f".restore-{secrets.token_hex(8)}"
    snapshot_dir = storage.data_dir / f".restore-bak-{secrets.token_hex(8)}"
    extracted_dir = staging_root / "payload"
    try:
        extracted = _extract_payload(payload, extracted_dir)
        restored_mode = _verify_extracted_workspace(extracted, workspace_passphrase)
        storage.lock()
        storage._snapshot_workspace(snapshot_dir)
        try:
            for name in (
                "career.db",
                "career.db-wal",
                "career.db-shm",
                STORAGE_KEY_NAME,
                STORAGE_SALT_NAME,
                STORAGE_META_NAME,
            ):
                live = storage.data_dir / name
                if live.exists():
                    live.unlink()
            for name, path in extracted.items():
                target = storage.data_dir / name
                shutil.copy2(path, target)
                os.chmod(target, 0o600)
            if restored_mode == STORAGE_MODE_AUTO_KEY:
                storage.unlock()
            elif workspace_passphrase:
                storage.unlock(workspace_passphrase)
        except Exception:
            storage._restore_workspace(snapshot_dir)
            if storage.can_autounlock:
                try:
                    storage.unlock()
                except Exception:  # noqa: BLE001
                    storage.lock()
            raise
        status = storage.security_status()
        status["restored_mode"] = restored_mode
        status["backup_created_at"] = header.get("created_at")
        return status
    finally:
        shutil.rmtree(staging_root, ignore_errors=True)
        shutil.rmtree(snapshot_dir, ignore_errors=True)


def inspect_backup_requires_workspace_passphrase(blob: bytes, backup_passphrase: str) -> bool:
    _header, payload = decrypt_backup(blob, backup_passphrase)
    staging = Path(os.environ.get("TMPDIR", "/tmp")) / f"jobn-backup-inspect-{secrets.token_hex(8)}"
    try:
        extracted = _extract_payload(payload, staging)
        meta_path = extracted.get(STORAGE_META_NAME)
        if meta_path is None:
            return False
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        return meta.get("mode") == STORAGE_MODE_PASSPHRASE
    finally:
        shutil.rmtree(staging, ignore_errors=True)
