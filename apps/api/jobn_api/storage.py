import ctypes
import hashlib
import os
import secrets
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
    return hashlib.scrypt(master, salt=salt, n=2**15, r=8, p=1, dklen=32, maxmem=64 * 1024 * 1024)


class EncryptedStorage:
    def __init__(self, data_dir: Path):
        self.data_dir, self.db_path, self.connection = data_dir, data_dir / "career.db", None
        self._lock = threading.RLock()

    def _secret(self, name: str, size: int) -> bytes:
        self.data_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        path = self.data_dir / name
        if not path.exists():
            path.write_bytes(secrets.token_bytes(size))
            os.chmod(path, 0o600)
        return path.read_bytes()

    def unlock(self):
        with self._lock:
            if self.connection is not None:
                return self.connection
            _ensure_windows_working_set()
            key = derive_key(self._secret("storage.key", 32), self._secret("storage.salt", 16))
            conn = sqlcipher.connect(str(self.db_path), check_same_thread=False)
            conn.row_factory = sqlcipher.Row
            conn.execute(f"PRAGMA key=\"x'{key.hex()}'\"")
            conn.execute("PRAGMA foreign_keys=ON")
            conn.execute("SELECT count(*) FROM sqlite_master").fetchone()
            conn.execute("PRAGMA cipher_memory_security=ON")
            self.connection = conn
            try:
                self._migrate()
            except Exception:
                conn.close()
                self.connection = None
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


def encode_vector(vector: np.ndarray) -> bytes:
    return np.asarray(vector, dtype="<f4").tobytes()


def cosine_similarity(left: bytes, right: bytes) -> float:
    a, b = np.frombuffer(left, dtype="<f4"), np.frombuffer(right, dtype="<f4")
    denominator = float(np.linalg.norm(a) * np.linalg.norm(b))
    return float(np.dot(a, b) / denominator) if denominator else 0.0
