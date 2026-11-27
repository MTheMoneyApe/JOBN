import hashlib
import os
import secrets
from pathlib import Path

import numpy as np
from sqlcipher3 import dbapi2 as sqlcipher

SCHEMA = """CREATE TABLE IF NOT EXISTS schema_migrations(version INTEGER PRIMARY KEY);
CREATE TABLE IF NOT EXISTS profiles(id INTEGER PRIMARY KEY, payload BLOB NOT NULL);
CREATE TABLE IF NOT EXISTS vectors(id INTEGER PRIMARY KEY, profile_id INTEGER NOT NULL,
dimensions INTEGER NOT NULL, embedding BLOB NOT NULL,
FOREIGN KEY(profile_id) REFERENCES profiles(id) ON DELETE CASCADE);"""

def derive_key(master: bytes, salt: bytes) -> bytes:
    return hashlib.scrypt(master, salt=salt, n=2**15, r=8, p=1, dklen=32, maxmem=64 * 1024 * 1024)

class EncryptedStorage:
    def __init__(self, data_dir: Path):
        self.data_dir, self.db_path, self.connection = data_dir, data_dir / "career.db", None

    def _secret(self, name: str, size: int) -> bytes:
        self.data_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        path = self.data_dir / name
        if not path.exists():
            path.write_bytes(secrets.token_bytes(size)); os.chmod(path, 0o600)
        return path.read_bytes()

    def unlock(self):
        key = derive_key(self._secret("storage.key", 32), self._secret("storage.salt", 16))
        conn = sqlcipher.connect(str(self.db_path))
        conn.execute(f"PRAGMA key=\"x'{key.hex()}'\"")
        conn.execute("PRAGMA cipher_memory_security=ON"); conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("SELECT count(*) FROM sqlite_master").fetchone()
        conn.executescript(SCHEMA); conn.execute("INSERT OR IGNORE INTO schema_migrations VALUES(1)"); conn.commit()
        self.connection = conn
        return conn

    def lock(self):
        if self.connection: self.connection.close(); self.connection = None

    @property
    def unlocked(self): return self.connection is not None

def encode_vector(vector: np.ndarray) -> bytes:
    return np.asarray(vector, dtype="<f4").tobytes()

def cosine_similarity(left: bytes, right: bytes) -> float:
    a, b = np.frombuffer(left, dtype="<f4"), np.frombuffer(right, dtype="<f4")
    denominator = float(np.linalg.norm(a) * np.linalg.norm(b))
    return float(np.dot(a, b) / denominator) if denominator else 0.0
