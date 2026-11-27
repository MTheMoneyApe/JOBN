import sqlite3

import numpy as np
import pytest

from jobn_api.storage import EncryptedStorage, cosine_similarity, encode_vector


def test_sqlcipher_is_not_plain_sqlite(tmp_path):
    store = EncryptedStorage(tmp_path); conn = store.unlock()
    conn.execute("INSERT INTO profiles(payload) VALUES(?)", (b"encrypted",)); conn.commit(); store.lock()
    with pytest.raises(sqlite3.DatabaseError): sqlite3.connect(store.db_path).execute("SELECT * FROM profiles").fetchall()

def test_foreign_keys_and_cosine(tmp_path):
    store = EncryptedStorage(tmp_path); conn = store.unlock()
    assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1
    assert cosine_similarity(encode_vector(np.array([1,0])), encode_vector(np.array([1,0]))) == pytest.approx(1)
