import hashlib
import json
import sqlite3
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine
from sqlalchemy.pool import StaticPool
from sqlcipher3 import dbapi2 as sqlcipher

from jobn_api.document_models import (
    ClaimValidationState,
    CreateDocumentDraftRequest,
    DiffOperation,
    DocumentDraft,
    DocumentState,
    DocumentType,
    EvidenceKind,
    ExportType,
    GenerationMode,
)
from jobn_api.document_repository import DocumentRepository
from jobn_api.storage import EncryptedStorage

ROOT = Path(__file__).resolve().parents[3]


@pytest.fixture
def test_env(tmp_path):
    storage = EncryptedStorage(tmp_path)
    conn = storage.unlock()
    timestamp = "2026-11-28T00:00:00+00:00"
    profile_id = "test-profile-1"
    profile_data = {
        "name": "Jane Developer",
        "email": "jane@example.com",
        "headline": "Lead Systems Engineer",
        "summary": "Distributed systems and Rust",
        "technical_skills": ["Rust", "Python", "SQL"],
        "nontechnical_skills": ["Mentoring"],
    }
    conn.execute(
        "INSERT INTO profiles(id,payload,profile_uuid,data_json,created_at,updated_at) VALUES(?,?,?,?,?,?)",
        (1, b"encrypted-profile", profile_id, json.dumps(profile_data), timestamp, timestamp),
    )
    conn.execute(
        "INSERT INTO master_resumes(id,profile_id,file_name,media_type,sha256,original,"
        "extracted_text,extractable,is_active,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,1,?,?)",
        (
            "resume-1",
            profile_id,
            "master_resume.pdf",
            "application/pdf",
            "hash-resume-1",
            b"%PDF-master-original",
            "Jane Developer - Systems Engineer with Rust experience",
            1,
            timestamp,
            timestamp,
        ),
    )
    fact_confirmed_id = "fact-confirmed-1"
    conn.execute(
        "INSERT INTO resume_facts(id,profile_id,fact_type,value_json,source_resume_id,source_excerpt,"
        "extraction_method,review_state,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
        (
            fact_confirmed_id,
            profile_id,
            "skill",
            json.dumps({"name": "Rust", "years": 5}),
            "resume-1",
            "5 years of professional Rust experience",
            "deterministic",
            "confirmed",
            timestamp,
            timestamp,
        ),
    )
    fact_pending_id = "fact-pending-1"
    conn.execute(
        "INSERT INTO resume_facts(id,profile_id,fact_type,value_json,source_resume_id,source_excerpt,"
        "extraction_method,review_state,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
        (
            fact_pending_id,
            profile_id,
            "skill",
            json.dumps({"name": "Solana"}),
            "resume-1",
            "Solana smart contract exposure",
            "deterministic",
            "pending",
            timestamp,
            timestamp,
        ),
    )
    job_id = "job-target-1"
    job_hash = hashlib.sha256(b"job-payload-1").hexdigest()
    conn.execute(
        "INSERT INTO jobs(id,title,company,description,status,content_hash,provenance_state,"
        "first_seen,last_seen,last_verified,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            job_id,
            "Senior Rust Engineer",
            "Distributed Systems Corp",
            "Looking for Rust systems expert with 4+ years experience",
            "open",
            job_hash,
            "verified",
            timestamp,
            timestamp,
            timestamp,
            timestamp,
            timestamp,
        ),
    )
    em_id = "embed-model-1"
    conn.execute(
        "INSERT INTO embedding_models(id,provider,model_name,model_digest,dimensions,kind,created_at,last_verified_at) "
        "VALUES(?,?,?,?,?,?,?,?)",
        (em_id, "ollama", "nomic-embed-text", "digest-1", 768, "text", timestamp, timestamp),
    )
    match_id = "match-target-1"
    conn.execute(
        "INSERT INTO job_matches(id,profile_id,job_id,score,evidence_coverage,eligibility_state,"
        "hard_constraints_json,matched_skills_json,skill_gaps_json,unknowns_json,explanation_json,"
        "profile_content_hash,job_content_hash,embedding_model_identity,algorithm_version,computed_at) "
        "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            match_id,
            profile_id,
            job_id,
            92.0,
            95.0,
            "eligible",
            "{}",
            '["Rust","Python"]',
            "[]",
            "[]",
            '{"summary":"Strong fit"}',
            "profile-hash-1",
            job_hash,
            em_id,
            "m04-v1",
            timestamp,
        ),
    )
    conn.commit()
    repo = DocumentRepository(storage)
    yield storage, repo, profile_id, job_id, match_id, fact_confirmed_id, fact_pending_id
    storage.lock()


def test_sqlcipher_0004_to_0005_migration_preserves_all_previous_data(tmp_path):
    raw = sqlcipher.connect(str(tmp_path / "migration_05.db"))
    raw.row_factory = sqlcipher.Row
    raw.execute("PRAGMA key='migration-key-m05'")
    raw.execute("PRAGMA foreign_keys=ON")
    engine = create_engine(
        "sqlite://",
        module=sqlcipher,
        creator=lambda: raw,
        poolclass=StaticPool,
    )
    conn = engine.connect()
    config = Config(str(ROOT / "apps/api/alembic.ini"))
    config.attributes["connection"] = conn

    # Upgrade to 0004 first
    command.upgrade(config, "0004")
    assert raw.execute("SELECT version_num FROM alembic_version").fetchone()[0] == "0004"

    timestamp = "2026-11-28T00:00:00+00:00"
    raw.execute(
        "INSERT INTO profiles(id,payload,profile_uuid,data_json,created_at,updated_at) VALUES(?,?,?,?,?,?)",
        (10, b"legacy-profile", "m04-profile", '{"title":"Legacy"}', timestamp, timestamp),
    )
    raw.execute(
        "INSERT INTO vectors(id,profile_id,dimensions,embedding) VALUES(?,?,?,?)",
        (20, 10, 2, b"legacy-vector-bytes"),
    )
    raw.execute(
        "INSERT INTO jobs(id,title,company,first_seen,last_seen,last_verified,status,content_hash,"
        "provenance_state,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
        (
            "m04-job",
            "Architect",
            "Legacy Corp",
            timestamp,
            timestamp,
            timestamp,
            "open",
            "job-hash-legacy",
            "direct_ats_verified",
            timestamp,
            timestamp,
        ),
    )
    raw.execute(
        "INSERT INTO embedding_models(id,provider,model_name,model_digest,dimensions,kind,created_at,last_verified_at) "
        "VALUES(?,?,?,?,?,?,?,?)",
        ("em-legacy", "ollama", "nomic", "dig", 768, "text", timestamp, timestamp),
    )
    raw.execute(
        "INSERT INTO job_matches(id,profile_id,job_id,score,evidence_coverage,eligibility_state,"
        "hard_constraints_json,matched_skills_json,skill_gaps_json,unknowns_json,explanation_json,"
        "profile_content_hash,job_content_hash,embedding_model_identity,algorithm_version,computed_at) "
        "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            "m04-match",
            "m04-profile",
            "m04-job",
            88.0,
            90.0,
            "eligible",
            "{}",
            "[]",
            "[]",
            "[]",
            "{}",
            "prof-hash",
            "job-hash-legacy",
            "em-legacy",
            "m04-v1",
            timestamp,
        ),
    )
    legacy_vectors_sql = raw.execute("SELECT sql FROM sqlite_master WHERE name='vectors'").fetchone()[0]
    raw.commit()

    # Upgrade to 0005
    command.upgrade(config, "0005")
    assert raw.execute("SELECT version_num FROM alembic_version").fetchone()[0] == "0005"

    # Verify existing data survived intact
    assert raw.execute("SELECT profile_uuid FROM profiles WHERE id=10").fetchone()[0] == "m04-profile"
    assert raw.execute("SELECT id FROM jobs WHERE id='m04-job'").fetchone()[0] == "m04-job"
    assert raw.execute("SELECT id FROM job_matches WHERE id='m04-match'").fetchone()[0] == "m04-match"
    assert raw.execute("SELECT embedding FROM vectors WHERE id=20").fetchone()[0] == b"legacy-vector-bytes"
    assert raw.execute("SELECT sql FROM sqlite_master WHERE name='vectors'").fetchone()[0] == legacy_vectors_sql

    # Verify all 4 M05 tables exist
    for table in ("document_drafts", "document_claims", "document_diffs", "document_exports"):
        assert raw.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone()

    conn.close()
    engine.dispose(close=False)
    raw.close()


def test_sqlcipher_encryption_unreadable_by_plain_sqlite(tmp_path):
    storage = EncryptedStorage(tmp_path)
    conn = storage.unlock()
    timestamp = "2026-11-28T00:00:00+00:00"
    conn.execute(
        "INSERT INTO profiles(payload,profile_uuid,data_json,created_at,updated_at) VALUES(?,?,?,?,?)",
        (b"data", "p-cipher", "{}", timestamp, timestamp),
    )
    conn.execute(
        "INSERT INTO jobs(id,title,company,status,content_hash,provenance_state,"
        "first_seen,last_seen,last_verified,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
        ("j-cipher", "Dev", "Co", "open", "hash", "verified", timestamp, timestamp, timestamp, timestamp, timestamp),
    )
    conn.execute(
        "INSERT INTO document_drafts(id,profile_id,job_id,document_type,state,generation_mode,"
        "source_profile_hash,source_job_hash,algorithm_version,title,content_json,plain_text,"
        "created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            "doc-cipher",
            "p-cipher",
            "j-cipher",
            "resume",
            "draft",
            "deterministic",
            "ph",
            "jh",
            "m05-v1",
            "Tailored Resume",
            "{}",
            "Text",
            timestamp,
            timestamp,
        ),
    )
    conn.commit()
    storage.lock()

    with pytest.raises(sqlite3.DatabaseError):
        sqlite3.connect(str(storage.db_path)).execute("SELECT * FROM document_drafts").fetchall()


def test_document_lifecycle_and_crud(test_env):
    _storage, repo, profile_id, job_id, match_id, fact_confirmed_id, _ = test_env

    req = CreateDocumentDraftRequest(
        profile_id=profile_id,
        job_id=job_id,
        match_id=match_id,
        document_type=DocumentType.resume,
        generation_mode=GenerationMode.deterministic,
        source_profile_hash="p-hash-initial",
        source_job_hash="j-hash-initial",
        title="Tailored Resume for Senior Rust Engineer",
        content_json={"summary": "Expert Rust engineer", "experience": ["5 years Rust"]},
        plain_text="Jane Developer\nExpert Rust engineer",
        claims=[
            {
                "generated_text": "5 years professional Rust experience",
                "transformation_type": "evidence_extract",
                "evidence": [
                    {
                        "kind": EvidenceKind.confirmed_fact.value,
                        "source_id": fact_confirmed_id,
                        "excerpt": "5 years of professional Rust experience",
                    }
                ],
                "validation_state": ClaimValidationState.verified.value,
            }
        ],
        diffs=[
            {
                "section": "summary",
                "operation": DiffOperation.REPHRASE.value,
                "before_text": "Distributed systems and Rust",
                "after_text": "Expert Rust engineer with 5 years experience",
                "reason": "Align with job requirements",
            }
        ],
    )

    doc = repo.create_document_draft(req)
    assert isinstance(doc, DocumentDraft)
    assert doc.profile_id == profile_id
    assert doc.job_id == job_id
    assert doc.match_id == match_id
    assert doc.state == DocumentState.draft
    assert len(doc.claims) == 1
    assert doc.claims[0].validation_state == ClaimValidationState.verified
    assert len(doc.diffs) == 1
    assert doc.diffs[0].operation == DiffOperation.REPHRASE

    # Get document
    retrieved = repo.get_document(doc.id)
    assert retrieved.id == doc.id
    assert retrieved.title == doc.title
    assert len(retrieved.claims) == 1
    assert len(retrieved.diffs) == 1

    # List documents
    docs = repo.list_documents_for_profile(profile_id)
    assert len(docs) == 1
    assert docs[0].id == doc.id

    # Record export metadata
    export = repo.record_export_metadata(doc.id, ExportType.pdf, "sha256-pdf-export")
    assert export.document_id == doc.id
    assert export.export_type == ExportType.pdf
    assert export.content_hash == "sha256-pdf-export"

    retrieved_after_export = repo.get_document(doc.id)
    assert len(retrieved_after_export.exports) == 1
    assert retrieved_after_export.exports[0].content_hash == "sha256-pdf-export"


def test_master_data_immutability_throughout_document_lifecycle(test_env):
    storage, repo, profile_id, job_id, match_id, fact_confirmed_id, _ = test_env
    conn = storage.connection

    # Capture initial master state
    initial_profile = conn.execute("SELECT data_json FROM profiles WHERE profile_uuid=?", (profile_id,)).fetchone()[0]
    initial_resume = conn.execute("SELECT original, extracted_text FROM master_resumes WHERE profile_id=?", (profile_id,)).fetchone()
    initial_facts = conn.execute("SELECT id, value_json, review_state FROM resume_facts WHERE profile_id=? ORDER BY id", (profile_id,)).fetchall()
    initial_match = conn.execute("SELECT score, matched_skills_json, explanation_json FROM job_matches WHERE id=?", (match_id,)).fetchone()
    initial_job = conn.execute("SELECT title, description, content_hash FROM jobs WHERE id=?", (job_id,)).fetchone()

    def assert_master_data_unmodified():
        cur_profile = conn.execute("SELECT data_json FROM profiles WHERE profile_uuid=?", (profile_id,)).fetchone()[0]
        assert cur_profile == initial_profile

        cur_resume = conn.execute("SELECT original, extracted_text FROM master_resumes WHERE profile_id=?", (profile_id,)).fetchone()
        assert cur_resume["original"] == initial_resume["original"]
        assert cur_resume["extracted_text"] == initial_resume["extracted_text"]

        cur_facts = conn.execute("SELECT id, value_json, review_state FROM resume_facts WHERE profile_id=? ORDER BY id", (profile_id,)).fetchall()
        assert len(cur_facts) == len(initial_facts)
        for cur_f, init_f in zip(cur_facts, initial_facts, strict=True):
            assert cur_f["id"] == init_f["id"]
            assert cur_f["value_json"] == init_f["value_json"]
            assert cur_f["review_state"] == init_f["review_state"]

        cur_match = conn.execute("SELECT score, matched_skills_json, explanation_json FROM job_matches WHERE id=?", (match_id,)).fetchone()
        assert cur_match["score"] == initial_match["score"]
        assert cur_match["matched_skills_json"] == initial_match["matched_skills_json"]
        assert cur_match["explanation_json"] == initial_match["explanation_json"]

        cur_job = conn.execute("SELECT title, description, content_hash FROM jobs WHERE id=?", (job_id,)).fetchone()
        assert cur_job["title"] == initial_job["title"]
        assert cur_job["description"] == initial_job["description"]
        assert cur_job["content_hash"] == initial_job["content_hash"]

    # 1. After creating a document draft
    doc = repo.create_document_draft(
        CreateDocumentDraftRequest(
            profile_id=profile_id,
            job_id=job_id,
            match_id=match_id,
            document_type=DocumentType.resume,
            generation_mode=GenerationMode.deterministic,
            source_profile_hash="p-hash",
            source_job_hash="j-hash",
            title="Tailored Resume",
            plain_text="Text",
        )
    )
    assert_master_data_unmodified()

    # 2. After adding claims and diffs
    repo.store_structured_claims(
        doc.id,
        [
            {
                "generated_text": "Rust expertise",
                "transformation_type": "highlight",
                "evidence": [
                    {
                        "kind": EvidenceKind.confirmed_fact.value,
                        "source_id": fact_confirmed_id,
                    }
                ],
                "validation_state": ClaimValidationState.verified.value,
            }
        ],
    )
    repo.store_structured_diffs(
        doc.id,
        [
            {
                "section": "skills",
                "operation": DiffOperation.KEEP.value,
                "before_text": "Rust",
                "after_text": "Rust",
                "reason": "Required skill",
            }
        ],
    )
    assert_master_data_unmodified()

    # 3. After approving document
    approved_doc = repo.approve_document(doc.id)
    assert approved_doc.state == DocumentState.approved
    assert approved_doc.is_document_approved
    assert_master_data_unmodified()

    # 4. After recording export metadata
    repo.record_export_metadata(doc.id, ExportType.docx, "hash-export-docx")
    assert_master_data_unmodified()

    # 5. After deleting document draft
    deleted = repo.delete_document(doc.id)
    assert deleted is True
    assert_master_data_unmodified()


def test_document_deletion_does_not_remove_upstream_master_records(test_env):
    storage, repo, profile_id, job_id, match_id, _fact_confirmed_id, _ = test_env
    conn = storage.connection

    doc = repo.create_document_draft(
        CreateDocumentDraftRequest(
            profile_id=profile_id,
            job_id=job_id,
            match_id=match_id,
            document_type=DocumentType.cover_letter,
            generation_mode=GenerationMode.deterministic,
            source_profile_hash="p-hash",
            source_job_hash="j-hash",
            title="Cover Letter",
            plain_text="Dear Hiring Team",
        )
    )
    repo.store_structured_claims(
        doc.id,
        [
            {
                "generated_text": "Claim 1",
                "transformation_type": "format",
                "validation_state": ClaimValidationState.unverified.value,
            }
        ],
    )
    repo.store_structured_diffs(
        doc.id,
        [
            {
                "section": "opening",
                "operation": DiffOperation.ADD_FROM_VERIFIED_SOURCE.value,
                "after_text": "Added opening",
                "reason": "Intro",
            }
        ],
    )
    repo.record_export_metadata(doc.id, ExportType.txt, "hash-txt")

    # Confirm child rows exist
    assert conn.execute("SELECT count(*) FROM document_claims WHERE document_id=?", (doc.id,)).fetchone()[0] == 1
    assert conn.execute("SELECT count(*) FROM document_diffs WHERE document_id=?", (doc.id,)).fetchone()[0] == 1
    assert conn.execute("SELECT count(*) FROM document_exports WHERE document_id=?", (doc.id,)).fetchone()[0] == 1

    # Delete document
    assert repo.delete_document(doc.id) is True

    # Child rows must be removed via cascade
    assert conn.execute("SELECT count(*) FROM document_drafts WHERE id=?", (doc.id,)).fetchone()[0] == 0
    assert conn.execute("SELECT count(*) FROM document_claims WHERE document_id=?", (doc.id,)).fetchone()[0] == 0
    assert conn.execute("SELECT count(*) FROM document_diffs WHERE document_id=?", (doc.id,)).fetchone()[0] == 0
    assert conn.execute("SELECT count(*) FROM document_exports WHERE document_id=?", (doc.id,)).fetchone()[0] == 0

    # Master records MUST remain intact
    assert conn.execute("SELECT 1 FROM profiles WHERE profile_uuid=?", (profile_id,)).fetchone()
    assert conn.execute("SELECT 1 FROM master_resumes WHERE profile_id=?", (profile_id,)).fetchone()
    assert conn.execute("SELECT 1 FROM resume_facts WHERE profile_id=?", (profile_id,)).fetchone()
    assert conn.execute("SELECT 1 FROM jobs WHERE id=?", (job_id,)).fetchone()
    assert conn.execute("SELECT 1 FROM job_matches WHERE id=?", (match_id,)).fetchone()


def test_profile_deletion_cascades_to_document_drafts(test_env):
    storage, repo, profile_id, job_id, match_id, _, _ = test_env
    conn = storage.connection

    doc = repo.create_document_draft(
        CreateDocumentDraftRequest(
            profile_id=profile_id,
            job_id=job_id,
            match_id=match_id,
            document_type=DocumentType.resume,
            generation_mode=GenerationMode.deterministic,
            source_profile_hash="p-hash",
            source_job_hash="j-hash",
            title="Resume to cascade",
            plain_text="Text",
        )
    )
    repo.store_structured_claims(
        doc.id,
        [{"generated_text": "C", "transformation_type": "T", "validation_state": ClaimValidationState.unverified.value}],
    )

    # Delete profile
    with storage.transaction() as tx:
        tx.execute("DELETE FROM profiles WHERE profile_uuid=?", (profile_id,))

    # Draft and claims must be cascade-deleted
    assert conn.execute("SELECT count(*) FROM document_drafts WHERE id=?", (doc.id,)).fetchone()[0] == 0
    assert conn.execute("SELECT count(*) FROM document_claims WHERE document_id=?", (doc.id,)).fetchone()[0] == 0
    # Job itself must survive
    assert conn.execute("SELECT 1 FROM jobs WHERE id=?", (job_id,)).fetchone()


def test_job_deletion_behavior_is_explicit(test_env):
    storage, repo, profile_id, job_id, match_id, _, _ = test_env
    conn = storage.connection

    doc = repo.create_document_draft(
        CreateDocumentDraftRequest(
            profile_id=profile_id,
            job_id=job_id,
            match_id=match_id,
            document_type=DocumentType.resume,
            generation_mode=GenerationMode.deterministic,
            source_profile_hash="p-hash",
            source_job_hash="j-hash",
            title="Job Tailored Resume",
            plain_text="Text",
        )
    )

    # Delete the job
    with storage.transaction() as tx:
        tx.execute("DELETE FROM jobs WHERE id=?", (job_id,))

    # Document draft tailored for that job is cascade-deleted
    assert conn.execute("SELECT count(*) FROM document_drafts WHERE id=?", (doc.id,)).fetchone()[0] == 0
    # Profile still exists
    assert conn.execute("SELECT 1 FROM profiles WHERE profile_uuid=?", (profile_id,)).fetchone()


def test_transaction_rollback_works(test_env):
    storage, repo, profile_id, job_id, match_id, _, _ = test_env
    conn = storage.connection

    doc = repo.create_document_draft(
        CreateDocumentDraftRequest(
            profile_id=profile_id,
            job_id=job_id,
            match_id=match_id,
            document_type=DocumentType.resume,
            generation_mode=GenerationMode.deterministic,
            source_profile_hash="p-hash",
            source_job_hash="j-hash",
            title="Rollback Test Resume",
            plain_text="Text",
        )
    )

    # Attempt a transaction that raises an exception halfway through
    with (
        pytest.raises(RuntimeError, match="Simulated failure"),
        storage.transaction() as tx,
    ):
        tx.execute(
            "INSERT INTO document_claims(id,document_id,generated_text,transformation_type,evidence_json,validation_state,created_at) "
            "VALUES(?,?,?,?,?,?,?)",
            ("claim-rollback", doc.id, "Rolling back", "test", "[]", "unverified", "now"),
        )
        raise RuntimeError("Simulated failure")

    # The claim inserted before the exception must have been rolled back
    assert conn.execute("SELECT count(*) FROM document_claims WHERE id='claim-rollback'").fetchone()[0] == 0


def test_diff_operations_whitelist_and_invent_rejection(test_env):
    storage, repo, profile_id, job_id, _, _, _ = test_env

    doc = repo.create_document_draft(
        CreateDocumentDraftRequest(
            profile_id=profile_id,
            job_id=job_id,
            document_type=DocumentType.resume,
            generation_mode=GenerationMode.deterministic,
            source_profile_hash="p-hash",
            source_job_hash="j-hash",
            title="Allowed Diffs",
            plain_text="Text",
        )
    )

    # Test all 6 allowed operations succeed
    allowed_ops = [
        DiffOperation.KEEP,
        DiffOperation.REORDER,
        DiffOperation.REPHRASE,
        DiffOperation.SHORTEN,
        DiffOperation.OMIT,
        DiffOperation.ADD_FROM_VERIFIED_SOURCE,
    ]
    diffs_to_store = [
        {
            "section": f"sec-{op.value}",
            "operation": op.value,
            "reason": f"Testing {op.value}",
        }
        for op in allowed_ops
    ]
    stored = repo.store_structured_diffs(doc.id, diffs_to_store)
    assert len(stored) == 6

    # Test that INVENT operation is strictly rejected
    with pytest.raises(ValueError, match="INVENT is strictly prohibited"):
        repo.store_structured_diffs(
            doc.id,
            [
                {
                    "section": "experience",
                    "operation": "INVENT",
                    "after_text": "Fabricated credential",
                    "reason": "Padding resume",
                }
            ],
        )

    # Test DB check constraint directly rejects INVENT
    with (
        pytest.raises((sqlite3.IntegrityError, sqlcipher.IntegrityError)),
        storage.transaction() as tx,
    ):
        tx.execute(
            "INSERT INTO document_diffs(id,document_id,section,operation,reason,evidence_json,created_at) "
            "VALUES(?,?,?,?,?,?,?)",
            ("diff-bad", doc.id, "exp", "INVENT", "reason", "{}", "now"),
        )


def test_provenance_rejects_pending_or_rejected_facts_as_authoritative(test_env):
    _, repo, profile_id, job_id, _, fact_confirmed_id, fact_pending_id = test_env

    doc = repo.create_document_draft(
        CreateDocumentDraftRequest(
            profile_id=profile_id,
            job_id=job_id,
            document_type=DocumentType.resume,
            generation_mode=GenerationMode.deterministic,
            source_profile_hash="p-hash",
            source_job_hash="j-hash",
            title="Provenance Test",
            plain_text="Text",
        )
    )

    # Authoritative verified claim with confirmed fact -> PASS
    stored_verified = repo.store_structured_claims(
        doc.id,
        [
            {
                "generated_text": "Rust professional",
                "transformation_type": "verified_claim",
                "evidence": [
                    {
                        "kind": EvidenceKind.confirmed_fact.value,
                        "source_id": fact_confirmed_id,
                        "excerpt": "5 years Rust",
                    }
                ],
                "validation_state": ClaimValidationState.verified.value,
            }
        ],
    )
    assert len(stored_verified) == 1
    assert stored_verified[0].validation_state == ClaimValidationState.verified

    # Authoritative verified claim attempting to cite a pending fact -> FAIL
    with pytest.raises(ValueError, match="cannot be used as authoritative evidence for a verified claim"):
        repo.store_structured_claims(
            doc.id,
            [
                {
                    "generated_text": "Solana smart contract engineer",
                    "transformation_type": "verified_claim",
                    "evidence": [
                        {
                            "kind": EvidenceKind.confirmed_fact.value,
                            "source_id": fact_pending_id,
                            "excerpt": "Solana exposure",
                        }
                    ],
                    "validation_state": ClaimValidationState.verified.value,
                }
            ],
        )


def test_staleness_detection_and_superseding(test_env):
    storage, repo, profile_id, job_id, _, _, _ = test_env
    conn = storage.connection

    initial_job_hash = conn.execute("SELECT content_hash FROM jobs WHERE id=?", (job_id,)).fetchone()[0]

    doc1 = repo.create_document_draft(
        CreateDocumentDraftRequest(
            profile_id=profile_id,
            job_id=job_id,
            document_type=DocumentType.resume,
            generation_mode=GenerationMode.deterministic,
            source_profile_hash="initial-profile-hash",
            source_job_hash=initial_job_hash,
            title="Draft v1",
            plain_text="Text v1",
        )
    )

    # Currently fresh when compared to current job and profile hashes
    res_fresh = repo.detect_stale_source_hashes(
        doc1.id,
        current_profile_hash="initial-profile-hash",
        current_job_hash=initial_job_hash,
    )
    assert res_fresh.is_stale is False

    # Simulate job update (content_hash changes)
    with storage.transaction() as tx:
        tx.execute("UPDATE jobs SET content_hash='new-job-content-hash' WHERE id=?", (job_id,))

    # Staleness detection automatically detects changed job hash and transitions state to stale
    res_stale = repo.detect_stale_source_hashes(doc1.id, current_profile_hash="initial-profile-hash")
    assert res_stale.is_stale is True
    assert res_stale.job_stale is True

    doc1_reloaded = repo.get_document(doc1.id)
    assert doc1_reloaded.state == DocumentState.stale

    # Create new draft superseding doc1
    doc2 = repo.create_document_draft(
        CreateDocumentDraftRequest(
            profile_id=profile_id,
            job_id=job_id,
            document_type=DocumentType.resume,
            generation_mode=GenerationMode.deterministic,
            source_profile_hash="initial-profile-hash",
            source_job_hash="new-job-content-hash",
            title="Draft v2 (Supersedes v1)",
            plain_text="Text v2",
            supersedes_document_id=doc1.id,
        )
    )
    assert doc2.supersedes_document_id == doc1.id

    doc1_after_superseded = repo.get_document(doc1.id)
    assert doc1_after_superseded.state == DocumentState.superseded


def test_approve_document_semantics(test_env):
    _, repo, profile_id, job_id, _, _, _ = test_env

    doc = repo.create_document_draft(
        CreateDocumentDraftRequest(
            profile_id=profile_id,
            job_id=job_id,
            document_type=DocumentType.cover_letter,
            generation_mode=GenerationMode.deterministic,
            source_profile_hash="p-hash",
            source_job_hash="j-hash",
            title="Cover Letter to Approve",
            plain_text="Content",
        )
    )
    assert doc.state == DocumentState.draft
    assert doc.is_document_approved is False

    approved = repo.approve_document(doc.id)
    assert approved.state == DocumentState.approved
    assert approved.approved_at is not None
    assert approved.is_document_approved is True
