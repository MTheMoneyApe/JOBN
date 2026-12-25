import ctypes
import hashlib
import json
import os
import secrets
import shutil
import sys
import threading
from contextlib import contextmanager
from pathlib import Path

import numpy as np
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine
from sqlalchemy.pool import StaticPool
from sqlcipher3 import dbapi2 as sqlcipher

ROOT = Path(__file__).resolve().parents[3]
_WINDOWS_WORKING_SET_CONFIGURED = False

STORAGE_META_NAME = "storage.meta.json"
STORAGE_KEY_NAME = "storage.key"
STORAGE_SALT_NAME = "storage.salt"
STORAGE_MODE_AUTO_KEY = "auto_key"
STORAGE_MODE_PASSPHRASE = "passphrase"
MIN_PASSPHRASE_LENGTH = 12
MAX_PASSPHRASE_LENGTH = 256
SCRYPT_N = 2**15
SCRYPT_R = 8
SCRYPT_P = 1
SCRYPT_DKLEN = 32
SCRYPT_MAXMEM = 64 * 1024 * 1024


def _ensure_windows_working_set() -> None:
    global _WINDOWS_WORKING_SET_CONFIGURED
    if os.name != "nt" or _WINDOWS_WORKING_SET_CONFIGURED:
        return
    try:
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.GetCurrentProcess.restype = ctypes.c_void_p
        k32.GetProcessWorkingSetSize.argtypes = [
            ctypes.c_void_p,
            ctypes.POINTER(ctypes.c_size_t),
            ctypes.POINTER(ctypes.c_size_t),
        ]
        k32.SetProcessWorkingSetSize.argtypes = [
            ctypes.c_void_p,
            ctypes.c_size_t,
            ctypes.c_size_t,
        ]
        proc = k32.GetCurrentProcess()
        cur_min = ctypes.c_size_t()
        cur_max = ctypes.c_size_t()
        target_min = 256 * 1024 * 1024
        target_max = 512 * 1024 * 1024
        if k32.GetProcessWorkingSetSize(proc, ctypes.byref(cur_min), ctypes.byref(cur_max)):
            if cur_min.value < target_min:
                k32.SetProcessWorkingSetSize(
                    proc,
                    target_min,
                    max(cur_max.value, target_max),
                )
        else:
            k32.SetProcessWorkingSetSize(proc, target_min, target_max)
    finally:
        _WINDOWS_WORKING_SET_CONFIGURED = True


def resolve_alembic_ini_path() -> Path:
    if getattr(sys, "frozen", False):
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            base = Path(meipass)
            for candidate in (base / "apps" / "api" / "alembic.ini", base / "alembic.ini"):
                if candidate.exists():
                    return candidate
            return base / "apps" / "api" / "alembic.ini"
    return ROOT / "apps/api/alembic.ini"


def derive_key(master: bytes, salt: bytes) -> bytes:
    return hashlib.scrypt(
        master,
        salt=salt,
        n=SCRYPT_N,
        r=SCRYPT_R,
        p=SCRYPT_P,
        dklen=SCRYPT_DKLEN,
        maxmem=SCRYPT_MAXMEM,
    )


def validate_passphrase(passphrase: str) -> str:
    if not isinstance(passphrase, str):
        raise InvalidPassphraseError("passphrase is required")
    if len(passphrase) < MIN_PASSPHRASE_LENGTH:
        raise InvalidPassphraseError(
            f"passphrase must be at least {MIN_PASSPHRASE_LENGTH} characters"
        )
    if len(passphrase) > MAX_PASSPHRASE_LENGTH:
        raise InvalidPassphraseError(
            f"passphrase must be at most {MAX_PASSPHRASE_LENGTH} characters"
        )
    if passphrase.strip() != passphrase or not passphrase.strip():
        raise InvalidPassphraseError("passphrase cannot be empty or padded with spaces")
    return passphrase


def _secure_write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    tmp_path = path.with_name(f".{path.name}.{secrets.token_hex(8)}.tmp")
    try:
        tmp_path.write_bytes(data)
        os.chmod(tmp_path, 0o600)
        os.replace(tmp_path, path)
        os.chmod(path, 0o600)
    finally:
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)


def _secure_delete(path: Path) -> None:
    if not path.exists() or not path.is_file():
        return
    try:
        size = path.stat().st_size
        if size > 0:
            path.write_bytes(secrets.token_bytes(size))
    except OSError:
        pass
    path.unlink(missing_ok=True)


def _pragma_key(connection: sqlcipher.Connection, key: bytes) -> None:
    connection.execute(f"PRAGMA key=\"x'{key.hex()}'\"")


def _pragma_rekey(connection: sqlcipher.Connection, key: bytes) -> None:
    connection.execute(f"PRAGMA rekey=\"x'{key.hex()}'\"")


class EncryptedStorage:
    def __init__(self, data_dir: Path):
        self.data_dir, self.db_path, self.connection = data_dir, data_dir / "career.db", None
        self._lock = threading.RLock()

    @property
    def meta_path(self) -> Path:
        return self.data_dir / STORAGE_META_NAME

    @property
    def key_path(self) -> Path:
        return self.data_dir / STORAGE_KEY_NAME

    @property
    def salt_path(self) -> Path:
        return self.data_dir / STORAGE_SALT_NAME

    def _ensure_data_dir(self) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True, mode=0o700)

    def _secret(self, name: str, size: int) -> bytes:
        self._ensure_data_dir()
        path = self.data_dir / name
        if not path.exists():
            path.write_bytes(secrets.token_bytes(size))
            os.chmod(path, 0o600)
        return path.read_bytes()

    def _read_meta(self) -> dict:
        if not self.meta_path.exists():
            return {"version": 1, "mode": STORAGE_MODE_AUTO_KEY, "kdf": "scrypt"}
        try:
            payload = json.loads(self.meta_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise StorageSecurityError("storage metadata is unreadable") from exc
        if not isinstance(payload, dict):
            raise StorageSecurityError("storage metadata is invalid")
        mode = payload.get("mode", STORAGE_MODE_AUTO_KEY)
        if mode not in {STORAGE_MODE_AUTO_KEY, STORAGE_MODE_PASSPHRASE}:
            raise StorageSecurityError("storage metadata mode is invalid")
        return payload

    def _write_meta(self, mode: str) -> None:
        payload = {
            "version": 1,
            "mode": mode,
            "kdf": "scrypt",
            "n": SCRYPT_N,
            "r": SCRYPT_R,
            "p": SCRYPT_P,
        }
        _secure_write(self.meta_path, json.dumps(payload, separators=(",", ":")).encode("utf-8"))

    @property
    def mode(self) -> str:
        return str(self._read_meta().get("mode", STORAGE_MODE_AUTO_KEY))

    @property
    def passphrase_configured(self) -> bool:
        return self.mode == STORAGE_MODE_PASSPHRASE

    @property
    def can_autounlock(self) -> bool:
        return not self.passphrase_configured

    def security_status(self) -> dict:
        unlocked = self.unlocked
        return {
            "encrypted": True,
            "unlocked": unlocked,
            "locked": not unlocked,
            "mode": self.mode,
            "passphrase_configured": self.passphrase_configured,
            "kdf": "scrypt",
            "recovery": "none",
        }

    def _open_with_key(self, key: bytes):
        _ensure_windows_working_set()
        conn = sqlcipher.connect(str(self.db_path), check_same_thread=False)
        conn.row_factory = sqlcipher.Row
        try:
            _pragma_key(conn, key)
            conn.execute("PRAGMA foreign_keys=ON")
            conn.execute("SELECT count(*) FROM sqlite_master").fetchone()
            conn.execute("PRAGMA cipher_memory_security=ON")
        except Exception:
            conn.close()
            raise
        return conn

    def _auto_key(self) -> bytes:
        return derive_key(self._secret(STORAGE_KEY_NAME, 32), self._secret(STORAGE_SALT_NAME, 16))

    def _passphrase_key(self, passphrase: str) -> bytes:
        if not self.salt_path.exists():
            raise StorageSecurityError("passphrase salt is missing")
        return derive_key(passphrase.encode("utf-8"), self.salt_path.read_bytes())

    def unlock(self, passphrase: str | None = None):
        with self._lock:
            if self.connection is not None:
                return self.connection
            if self.passphrase_configured:
                if passphrase is None:
                    raise PassphraseRequiredError("passphrase is required to unlock storage")
                try:
                    validate_passphrase(passphrase)
                    key = self._passphrase_key(passphrase)
                    conn = self._open_with_key(key)
                except PassphraseRequiredError:
                    raise
                except InvalidPassphraseError:
                    raise
                except Exception as exc:
                    raise InvalidPassphraseError("invalid passphrase") from exc
            else:
                if passphrase:
                    raise StorageSecurityError(
                        "passphrase unlock is unavailable until a passphrase is configured"
                    )
                key = self._auto_key()
                conn = self._open_with_key(key)
            self.connection = conn
            snapshot = None
            try:
                from .preupgrade_backup import (
                    create_preupgrade_backup_if_needed,
                    restore_preupgrade_snapshot,
                )

                snapshot = create_preupgrade_backup_if_needed(self)
                self._migrate()
            except Exception:
                conn.close()
                self.connection = None
                if snapshot is not None:
                    restore_preupgrade_snapshot(self, str(snapshot["id"]))
                raise
            return conn

    def _migrate(self) -> None:
        raw_connection = self.connection
        engine = create_engine(
            "sqlite://",
            module=sqlcipher,
            creator=lambda: raw_connection,
            poolclass=StaticPool,
        )
        connection = engine.connect()
        config = Config(str(resolve_alembic_ini_path()))
        config.attributes["connection"] = connection
        try:
            command.upgrade(config, "head")
        finally:
            connection.close()
            # StaticPool must relinquish the SQLAlchemy wrapper without closing
            # the SQLCipher connection owned by EncryptedStorage.
            engine.dispose(close=False)
        self.connection.execute("PRAGMA foreign_keys=ON")
        self.connection.commit()

    def lock(self):
        with self._lock:
            if self.connection:
                self.connection.close()
                self.connection = None

    def checkpoint(self) -> None:
        with self._lock:
            if self.connection is None:
                raise StorageLockedError("Encrypted storage is locked")
            self.connection.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            self.connection.commit()

    def _snapshot_workspace(self, snapshot_dir: Path) -> None:
        snapshot_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        for name in (
            "career.db",
            "career.db-wal",
            "career.db-shm",
            STORAGE_KEY_NAME,
            STORAGE_SALT_NAME,
            STORAGE_META_NAME,
        ):
            source = self.data_dir / name
            if source.exists():
                shutil.copy2(source, snapshot_dir / name)

    def _restore_workspace(self, snapshot_dir: Path) -> None:
        self.lock()
        for name in (
            "career.db",
            "career.db-wal",
            "career.db-shm",
            STORAGE_KEY_NAME,
            STORAGE_SALT_NAME,
            STORAGE_META_NAME,
        ):
            live = self.data_dir / name
            snap = snapshot_dir / name
            if snap.exists():
                shutil.copy2(snap, live)
                os.chmod(live, 0o600)
            elif live.exists():
                live.unlink()

    def setup_passphrase(self, passphrase: str) -> dict:
        validate_passphrase(passphrase)
        with self._lock:
            if self.passphrase_configured:
                raise StorageSecurityError("passphrase is already configured")
            was_unlocked = self.unlocked
            if not was_unlocked:
                self.unlock()
            snapshot_dir = self.data_dir / f".rotate-{secrets.token_hex(8)}"
            try:
                self.checkpoint()
                self._snapshot_workspace(snapshot_dir)
                new_salt = secrets.token_bytes(16)
                new_key = derive_key(passphrase.encode("utf-8"), new_salt)
                _pragma_rekey(self.connection, new_key)
                self.connection.execute("SELECT count(*) FROM sqlite_master").fetchone()
                self.lock()
                _secure_write(self.salt_path, new_salt)
                self._write_meta(STORAGE_MODE_PASSPHRASE)
                _secure_delete(self.key_path)
                self.unlock(passphrase)
            except Exception:
                self._restore_workspace(snapshot_dir)
                if was_unlocked and not self.passphrase_configured:
                    self.unlock()
                raise
            finally:
                shutil.rmtree(snapshot_dir, ignore_errors=True)
            return self.security_status()

    def rotate_passphrase(self, current_passphrase: str, new_passphrase: str) -> dict:
        validate_passphrase(current_passphrase)
        validate_passphrase(new_passphrase)
        if current_passphrase == new_passphrase:
            raise InvalidPassphraseError("new passphrase must be different")
        with self._lock:
            if not self.passphrase_configured:
                raise StorageSecurityError("passphrase is not configured")
            if not self.unlocked:
                raise StorageLockedError("Encrypted storage is locked")
            # Re-validate the current passphrase against disk material before rekey.
            expected = self._passphrase_key(current_passphrase)
            probe = None
            try:
                probe = self._open_with_key(expected)
            except Exception as exc:
                raise InvalidPassphraseError("invalid passphrase") from exc
            finally:
                if probe is not None:
                    probe.close()
            snapshot_dir = self.data_dir / f".rotate-{secrets.token_hex(8)}"
            try:
                self.checkpoint()
                self._snapshot_workspace(snapshot_dir)
                new_salt = secrets.token_bytes(16)
                new_key = derive_key(new_passphrase.encode("utf-8"), new_salt)
                _pragma_rekey(self.connection, new_key)
                self.connection.execute("SELECT count(*) FROM sqlite_master").fetchone()
                self.lock()
                _secure_write(self.salt_path, new_salt)
                self.unlock(new_passphrase)
            except Exception:
                self._restore_workspace(snapshot_dir)
                try:
                    self.unlock(current_passphrase)
                except Exception:  # noqa: BLE001
                    self.lock()
                raise
            finally:
                shutil.rmtree(snapshot_dir, ignore_errors=True)
            return self.security_status()

    def wipe_local_data(self) -> dict:
        with self._lock:
            self.lock()
            for name in (
                "career.db",
                "career.db-wal",
                "career.db-shm",
                STORAGE_KEY_NAME,
                STORAGE_SALT_NAME,
                STORAGE_META_NAME,
            ):
                _secure_delete(self.data_dir / name)
            return self.security_status()

    @contextmanager
    def transaction(self):
        with self._lock:
            if self.connection is None:
                raise StorageLockedError("Encrypted storage is locked")
            try:
                yield self.connection
                self.connection.commit()
            except Exception:
                self.connection.rollback()
                raise

    @property
    def unlocked(self):
        return self.connection is not None


class StorageLockedError(RuntimeError):
    pass


class StorageSecurityError(RuntimeError):
    pass


class InvalidPassphraseError(RuntimeError):
    pass


class PassphraseRequiredError(RuntimeError):
    pass


def encode_vector(vector: np.ndarray) -> bytes:
    return np.asarray(vector, dtype="<f4").tobytes()


def cosine_similarity(left: bytes, right: bytes) -> float:
    a, b = np.frombuffer(left, dtype="<f4"), np.frombuffer(right, dtype="<f4")
    denominator = float(np.linalg.norm(a) * np.linalg.norm(b))
    return float(np.dot(a, b) / denominator) if denominator else 0.0
