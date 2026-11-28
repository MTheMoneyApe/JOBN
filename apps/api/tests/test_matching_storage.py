import json
import sqlite3
import uuid
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine
from sqlalchemy.pool import StaticPool
from sqlcipher3 import dbapi2 as sqlcipher

from jobn_api.matching_engine import score_match
from jobn_api.matching_models import (
    CandidateSnapshot,
    JobSnapshot,
    PreferenceSnapshot,
    RequirementAnalysis,
)
from jobn_api.matching_repository import MatchingRepository
from jobn_api.storage import EncryptedStorage, StorageLockedError

ROOT = Path(__file__).resolve().parents[3]


@pytest.fixture
def matching_store(tmp_path):
    storage = EncryptedStorage(tmp_path)
    connection = storage.unlock()
    assert connection.execute("SELECT version_num FROM alembic_version").fetchone()[0] == "0005"
    timestamp = "2026-11-28T00:00:00+00:00"
    profile_id = "profile-uuid"
    profile_data = {
        "name": "Ada Private",
        "email": "ada@example.com",
        "phone": "+123",
        "headline": "Python Engineer",
        "summary": "Local systems",
        "technical_skills": ["Python"],
        "nontechnical_skills": [],
    }
    connection.execute(
        "INSERT INTO profiles(payload,profile_uuid,data_json,created_at,updated_at) VALUES(?,?,?,?,?)",
        (b"encrypted", profile_id, json.dumps(profile_data), timestamp, timestamp),
    )
    connection.execute(
        "INSERT INTO preferences(profile_id,data_json,created_at,updated_at) VALUES(?,?,?,?)",
        (
            profile_id,
            json.dumps({"workplace_modes": ["remote"], "excluded_employers": []}),
            timestamp,
            timestamp,
        ),
    )
    for state, value in (
        ("confirmed", "confirmed-value"),
        ("pending", "pending-secret"),
        ("rejected", "rejected-secret"),
    ):
        connection.execute(
            "INSERT INTO resume_facts(id,profile_id,fact_type,value_json,extraction_method,"
            "review_state,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?)",
            (
                str(uuid.uuid4()),
                profile_id,
                "skill",
                json.dumps({"name": value}),
                "manual",
                state,
                timestamp,
                timestamp,
            ),
        )
    source_id, job_id = "source-1", "job-1"
    connection.execute(
        "INSERT INTO job_sources(id,source_type,label,source_identifier,enabled,"
        "configuration_json,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?)",
        (source_id, "greenhouse", "Acme", "acme", 1, "{}", timestamp, timestamp),
    )
    connection.execute(
        "INSERT INTO jobs(id,title,company,description,workplace_type,first_seen,last_seen,"
        "last_verified,status,content_hash,provenance_state,created_at,updated_at)"
        " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            job_id,
            "Python Engineer",
            "Acme",
            "Required skills: Python",
            "remote",
            timestamp,
            timestamp,
            timestamp,
            "open",
            "job-hash",
            "direct_ats_verified",
            timestamp,
            timestamp,
        ),
    )
    connection.execute(
        "INSERT INTO job_source_refs(id,job_id,source_id,external_job_id,payload_hash,"
        "first_observed,last_observed,verified_at,is_active) VALUES(?,?,?,?,?,?,?,?,1)",
        ("ref-1", job_id, source_id, "external-1", "hash", timestamp, timestamp, timestamp),
    )
    connection.commit()
    yield storage, MatchingRepository(storage), profile_id, job_id
    storage.lock()


def test_migration_is_additive_and_legacy_vectors_unchanged(matching_store):
    storage, _repository, profile_id, _job_id = matching_store
    connection = storage.connection
    assert connection.execute("SELECT version_num FROM alembic_version").fetchone()[0] == "0005"
    assert [row[1] for row in connection.execute("PRAGMA table_info(vectors)")] == [
        "id",
        "profile_id",
        "dimensions",
        "embedding",
    ]
    assert connection.execute("SELECT profile_uuid FROM profiles").fetchone()[0] == profile_id
    for table in (
        "embedding_models",
        "profile_embeddings",
        "job_embeddings",
        "job_requirement_analyses",
        "job_matches",
    ):
        assert connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)
        ).fetchone()


def test_existing_m01_m02_m03_data_survives_upgrade_to_0004(tmp_path):
    raw = sqlcipher.connect(str(tmp_path / "migration.db"))
    raw.row_factory = sqlcipher.Row
    raw.execute("PRAGMA key='migration-test-key'")
    raw.execute("PRAGMA foreign_keys=ON")
    engine = create_engine(
        "sqlite://",
        module=sqlcipher,
        creator=lambda: raw,
        poolclass=StaticPool,
    )
    connection = engine.connect()
    config = Config(str(ROOT / "apps/api/alembic.ini"))
    config.attributes["connection"] = connection
    command.upgrade(config, "0003")
    timestamp = "2026-11-28T00:00:00+00:00"
    raw.execute(
        "INSERT INTO profiles(id,payload,profile_uuid,data_json,created_at,updated_at)"
        " VALUES(?,?,?,?,?,?)",
        (7, b"legacy", "surviving-profile", "{}", timestamp, timestamp),
    )
    raw.execute(
        "INSERT INTO vectors(id,profile_id,dimensions,embedding) VALUES(?,?,?,?)",
        (8, 7, 2, b"legacy-vector"),
    )
    raw.execute(
        "INSERT INTO jobs(id,title,company,first_seen,last_seen,last_verified,status,"
        "content_hash,provenance_state,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
        (
            "surviving-job",
            "Engineer",
            "Acme",
            timestamp,
            timestamp,
            timestamp,
            "open",
            "hash",
            "direct_ats_verified",
            timestamp,
            timestamp,
        ),
    )
    legacy_vectors_sql = raw.execute(
        "SELECT sql FROM sqlite_master WHERE name='vectors'"
    ).fetchone()[0]
    raw.commit()

    command.upgrade(config, "head")

    assert raw.execute("SELECT profile_uuid FROM profiles WHERE id=7").fetchone()[0] == (
        "surviving-profile"
    )
    assert raw.execute("SELECT id FROM jobs").fetchone()[0] == "surviving-job"
    assert raw.execute("SELECT embedding FROM vectors WHERE id=8").fetchone()[0] == (
        b"legacy-vector"
    )
    assert raw.execute(
        "SELECT sql FROM sqlite_master WHERE name='vectors'"
    ).fetchone()[0] == legacy_vectors_sql
    assert raw.execute("SELECT version_num FROM alembic_version").fetchone()[0] == "0005"
    connection.close()
    engine.dispose(close=False)
    raw.close()


def test_candidate_uses_only_confirmed_facts_and_excludes_pii(matching_store):
    _storage, repository, profile_id, _job_id = matching_store
    result = repository.candidate(profile_id)
    serialized = result.model_dump_json()
    assert "confirmed-value" in serialized
    assert "pending-secret" not in serialized
    assert "rejected-secret" not in serialized
    assert "Ada Private" not in serialized
    assert "ada@example.com" not in serialized
    assert "+123" not in serialized


def test_closed_jobs_are_excluded_by_default(matching_store):
    storage, repository, _profile_id, job_id = matching_store
    assert [item.id for item in repository.jobs()] == [job_id]
    with storage.transaction() as connection:
        connection.execute("UPDATE jobs SET status='closed' WHERE id=?", (job_id,))
    assert repository.jobs() == []
    assert [item.id for item in repository.jobs(open_only=False)] == [job_id]


def test_embedding_cache_invalidation_corruption_and_model_change(matching_store):
    storage, repository, profile_id, _job_id = matching_store
    first_model = repository.embedding_model("ollama-local", "nomic", "digest-a", 2)
    repository.store_embedding(
        "profile_embeddings", "profile_id", profile_id, first_model, "hash-a", [1.0, 0.0]
    )
    assert repository.cached_embedding(
        "profile_embeddings", "profile_id", profile_id, first_model, "hash-a"
    ) == [1.0, 0.0]
    assert (
        repository.cached_embedding(
            "profile_embeddings", "profile_id", profile_id, first_model, "hash-b"
        )
        is None
    )
    second_model = repository.embedding_model("ollama-local", "nomic", "digest-b", 2)
    assert (
        repository.cached_embedding(
            "profile_embeddings", "profile_id", profile_id, second_model, "hash-a"
        )
        is None
    )
    with storage.transaction() as connection:
        connection.execute(
            "UPDATE profile_embeddings SET embedding=? WHERE profile_id=?", (b"bad", profile_id)
        )
    with pytest.raises(ValueError, match="Corrupted"):
        repository.cached_embedding(
            "profile_embeddings", "profile_id", profile_id, first_model, "hash-a"
        )


def test_profile_and_job_deletion_cascade_matching_rows(matching_store):
    storage, repository, profile_id, job_id = matching_store
    model_id = repository.embedding_model("ollama-local", "nomic", "digest", 2)
    repository.store_embedding(
        "profile_embeddings", "profile_id", profile_id, model_id, "ph", [1, 0]
    )
    repository.store_embedding("job_embeddings", "job_id", job_id, model_id, "jh", [1, 0])
    result = score_match(
        CandidateSnapshot(profile_id=profile_id, technical_skills=["Python"]),
        JobSnapshot(
            id=job_id,
            title="Python Engineer",
            company="Acme",
            workplace_type="remote",
            status="open",
            content_hash="job-hash",
            provenance_state="direct_ats_verified",
        ),
        PreferenceSnapshot(),
        RequirementAnalysis(required_skills=["Python"]),
    )
    repository.save_match(result)
    with storage.transaction() as connection:
        connection.execute("DELETE FROM jobs WHERE id=?", (job_id,))
        assert connection.execute("SELECT count(*) FROM job_embeddings").fetchone()[0] == 0
        assert connection.execute("SELECT count(*) FROM job_matches").fetchone()[0] == 0
        connection.execute("DELETE FROM profiles WHERE profile_uuid=?", (profile_id,))
        assert connection.execute("SELECT count(*) FROM profile_embeddings").fetchone()[0] == 0
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []


def test_transaction_rollback_and_locked_sqlcipher(matching_store):
    storage, repository, profile_id, _job_id = matching_store
    model_id = repository.embedding_model("ollama-local", "nomic", "digest", 2)
    with storage.transaction() as connection:
        connection.execute(
            "CREATE TRIGGER reject_embedding BEFORE INSERT ON profile_embeddings "
            "BEGIN SELECT RAISE(ABORT, 'forced matching rollback'); END"
        )
    with pytest.raises(sqlcipher.IntegrityError, match="forced matching rollback"):
        repository.store_embedding(
            "profile_embeddings", "profile_id", profile_id, model_id, "hash", [1, 0]
        )
    assert storage.connection.execute("SELECT count(*) FROM profile_embeddings").fetchone()[0] == 0
    storage.lock()
    with pytest.raises(StorageLockedError):
        repository.jobs()


def test_matching_database_is_not_plain_sqlite(matching_store):
    storage, _repository, _profile_id, _job_id = matching_store
    storage.lock()
    with pytest.raises(sqlite3.DatabaseError):
        sqlite3.connect(storage.db_path).execute("SELECT * FROM job_matches").fetchall()
