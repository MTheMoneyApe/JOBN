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


def test_alembic_schema_persists_across_lock_and_restart(tmp_path):
    store = EncryptedStorage(tmp_path)
    connection = store.unlock()
    assert connection.execute("SELECT version_num FROM alembic_version").fetchone()[0] == "0015"
    expected_tables = {
        "master_resumes",
        "jobs",
        "job_sources",
        "job_source_refs",
        "job_sync_runs",
        "preferences",
        "profile_skills",
        "profiles",
        "resume_facts",
        "embedding_models",
        "profile_embeddings",
        "job_embeddings",
        "job_requirement_analyses",
        "job_matches",
        "document_drafts",
        "document_claims",
        "document_diffs",
        "document_exports",
        "applications",
        "application_questions",
        "application_answers",
        "application_events",
        "application_stage_events",
        "application_follow_ups",
        "application_notes",
        "career_agent_threads",
        "career_agent_messages",
        "career_agent_memories",
        "email_accounts",
        "email_messages",
        "email_drafts",
        "comms_provider_configs",
        "voice_sessions",
        "license_records",
        "payment_intents",
        "payment_receipts",
        "checkbox_rules",
        "daily_quests",
        "profile_quest_stats",
        "burst_queue_settings",
        "mock_interview_sessions",
        "mock_interview_turns",
    }
    actual_tables = {
        row[0]
        for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        ).fetchall()
    }
    assert expected_tables <= actual_tables
    connection.execute(
        "INSERT INTO profiles(payload,profile_uuid,data_json,created_at,updated_at) "
        "VALUES(?,?,?,?,?)",
        (b"ciphertext", "persistent-id", '{"name":"Stored"}', "now", "now"),
    )
    connection.commit()
    store.lock()

    restarted = EncryptedStorage(tmp_path)
    reopened = restarted.unlock()
    assert (
        reopened.execute(
            "SELECT profile_uuid FROM profiles WHERE profile_uuid='persistent-id'"
        ).fetchone()[0]
        == "persistent-id"
    )
    restarted.lock()
