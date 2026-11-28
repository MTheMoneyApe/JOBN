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

from jobn_api.application_models import (
    AnswerEvidenceKind,
    AnswerEvidenceRef,
    AnswerGenerationMode,
    AnswerStatus,
    ApplicationEventType,
    ApplicationState,
    ApplicationTransitionRequest,
    CreateApplicationQuestionRequest,
    CreateApplicationRequest,
    QuestionSensitivity,
    QuestionSource,
    QuestionType,
    SubmissionMode,
    UpsertApplicationAnswerRequest,
)
from jobn_api.application_repository import (
    ApplicationNotFoundError,
    ApplicationQuestionNotFoundError,
    ApplicationRepository,
)
from jobn_api.application_validation import (
    ApplicationStateTransitionError,
    ApplicationValidationError,
    classify_question_sensitivity,
    validate_application_url,
)
from jobn_api.document_evidence import (
    collect_candidate_evidence,
    collect_job_requirements,
)
from jobn_api.document_models import (
    CreateDocumentDraftRequest,
    DocumentType,
    GenerationMode,
)
from jobn_api.document_repository import DocumentRepository
from jobn_api.repository import NotFoundError
from jobn_api.storage import EncryptedStorage

ROOT = Path(__file__).resolve().parents[3]


def _compute_profile_hash(conn, profile_id: str) -> str:
    prof_row = conn.execute(
        "SELECT data_json FROM profiles WHERE profile_uuid=?", (profile_id,)
    ).fetchone()
    facts = conn.execute(
        "SELECT fact_type, value_json, source_excerpt FROM resume_facts "
        "WHERE profile_id=? AND review_state='confirmed' ORDER BY id",
        (profile_id,),
    ).fetchall()
    data = json.loads(prof_row["data_json"])
    confirmed_facts = [
        {
            "fact_type": item["fact_type"],
            "value": json.loads(item["value_json"]),
            "source_excerpt": item["source_excerpt"],
        }
        for item in facts
    ]
    canonical = json.dumps(
        {**data, "confirmed_facts": confirmed_facts},
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _create_doc(
    doc_repo: DocumentRepository,
    *,
    profile_id: str,
    job_id: str,
    match_id: str | None,
    document_type: DocumentType,
    profile_hash: str,
    job_hash: str,
    plain_text: str,
    approve: bool = True,
) -> str:
    draft = doc_repo.create_document_draft(
        CreateDocumentDraftRequest(
            profile_id=profile_id,
            job_id=job_id,
            match_id=match_id,
            document_type=document_type,
            generation_mode=GenerationMode.deterministic,
            source_profile_hash=profile_hash,
            source_job_hash=job_hash,
            title=f"Tailored {document_type.value}",
            content_json={"sections": [{"title": "Summary", "body": plain_text}]},
            plain_text=plain_text,
            claims=[],
            diffs=[],
        )
    )
    if approve:
        doc_repo.approve_document(draft.id)
    return draft.id


@pytest.fixture
def m06_env(tmp_path):
    storage = EncryptedStorage(tmp_path)
    conn = storage.unlock()
    ts = "2026-11-28T00:00:00+00:00"

    profile_1 = "profile-m06-1"
    profile_2 = "profile-m06-2"
    p1_data = {
        "name": "Elena Systems",
        "email": "elena@example.com",
        "headline": "Staff Backend Engineer",
        "technical_skills": ["Python", "Rust", "PostgreSQL"],
    }
    p2_data = {
        "name": "Other Candidate",
        "email": "other@example.com",
        "headline": "Frontend Engineer",
        "technical_skills": ["TypeScript"],
    }
    conn.execute(
        "INSERT INTO profiles(id,payload,profile_uuid,data_json,created_at,updated_at) VALUES(?,?,?,?,?,?)",
        (1, b"enc-p1", profile_1, json.dumps(p1_data), ts, ts),
    )
    conn.execute(
        "INSERT INTO profiles(id,payload,profile_uuid,data_json,created_at,updated_at) VALUES(?,?,?,?,?,?)",
        (2, b"enc-p2", profile_2, json.dumps(p2_data), ts, ts),
    )

    for rid, pid in (("res-m06-1", profile_1), ("res-m06-2", profile_2)):
        conn.execute(
            "INSERT INTO master_resumes(id,profile_id,file_name,media_type,sha256,original,"
            "extracted_text,extractable,is_active,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,1,?,?)",
            (rid, pid, f"{rid}.pdf", "application/pdf", f"sha-{rid}", b"%PDF", "Text", 1, ts, ts),
        )

    fact_confirmed = "fact-m06-confirmed"
    fact_pending = "fact-m06-pending"
    fact_rejected = "fact-m06-rejected"
    fact_other_profile = "fact-m06-other-profile"
    for fid, pid, rstate, val in (
        (fact_confirmed, profile_1, "confirmed", {"name": "Rust", "years": 5}),
        (fact_pending, profile_1, "pending", {"name": "Kubernetes"}),
        (fact_rejected, profile_1, "rejected", {"name": "COBOL"}),
        (fact_other_profile, profile_2, "confirmed", {"name": "TypeScript", "years": 7}),
    ):
        conn.execute(
            "INSERT INTO resume_facts(id,profile_id,fact_type,value_json,source_resume_id,"
            "source_excerpt,extraction_method,review_state,created_at,updated_at) "
            "VALUES(?,?,?,?,?,?,?,?,?,?)",
            (
                fid,
                pid,
                "skill",
                json.dumps(val),
                "res-m06-1" if pid == profile_1 else "res-m06-2",
                f"Excerpt for {fid}",
                "deterministic",
                rstate,
                ts,
                ts,
            ),
        )

    job_1 = "job-m06-1"
    job_2 = "job-m06-2"
    job_closed = "job-m06-closed"
    job_1_hash = hashlib.sha256(b"job-m06-1-v1").hexdigest()
    job_2_hash = hashlib.sha256(b"job-m06-2-v1").hexdigest()
    job_closed_hash = hashlib.sha256(b"job-m06-closed-v1").hexdigest()
    for jid, title, jhash, status in (
        (job_1, "Staff Rust Engineer", job_1_hash, "open"),
        (job_2, "Principal Python Engineer", job_2_hash, "open"),
        (job_closed, "Closed Legacy Role", job_closed_hash, "closed"),
    ):
        conn.execute(
            "INSERT INTO jobs(id,title,company,description,status,content_hash,provenance_state,"
            "first_seen,last_seen,last_verified,created_at,updated_at) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
            (jid, title, "Acme Systems", f"Desc {title}", status, jhash, "direct_ats_verified", ts, ts, ts, ts, ts),
        )

    em_id = "embed-m06"
    conn.execute(
        "INSERT INTO embedding_models(id,provider,model_name,model_digest,dimensions,kind,"
        "created_at,last_verified_at) VALUES(?,?,?,?,?,?,?,?)",
        (em_id, "ollama", "nomic-embed-text", "dig-m06", 768, "text", ts, ts),
    )

    p1_hash = _compute_profile_hash(conn, profile_1)
    p2_hash = _compute_profile_hash(conn, profile_2)

    match_1 = "match-m06-1"
    match_other_job = "match-m06-job2"
    match_other_profile = "match-m06-prof2"
    for mid, pid, jid, phash, jhash in (
        (match_1, profile_1, job_1, p1_hash, job_1_hash),
        (match_other_job, profile_1, job_2, p1_hash, job_2_hash),
        (match_other_profile, profile_2, job_1, p2_hash, job_1_hash),
    ):
        conn.execute(
            "INSERT INTO job_matches(id,profile_id,job_id,score,evidence_coverage,eligibility_state,"
            "hard_constraints_json,matched_skills_json,skill_gaps_json,unknowns_json,explanation_json,"
            "profile_content_hash,job_content_hash,embedding_model_identity,algorithm_version,computed_at) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (mid, pid, jid, 91.0, 94.0, "eligible", "{}", '["Rust"]', "[]", "[]", "{}", phash, jhash, em_id, "m04-v1", ts),
        )
    conn.commit()

    doc_repo = DocumentRepository(storage)
    app_repo = ApplicationRepository(storage)

    m05_p1 = collect_candidate_evidence(storage, profile_1)
    m05_p2 = collect_candidate_evidence(storage, profile_2)
    m05_j1_hash = collect_job_requirements(storage, job_1, m05_p1).source_job_hash
    m05_j2_hash = collect_job_requirements(storage, job_2, m05_p1).source_job_hash
    m05_jclosed_hash = collect_job_requirements(storage, job_closed, m05_p1).source_job_hash

    resume_doc_1 = _create_doc(
        doc_repo,
        profile_id=profile_1,
        job_id=job_1,
        match_id=match_1,
        document_type=DocumentType.resume,
        profile_hash=m05_p1.source_profile_hash,
        job_hash=m05_j1_hash,
        plain_text="Elena Systems - Approved ATS Resume for Staff Rust Engineer",
        approve=True,
    )
    cover_doc_1 = _create_doc(
        doc_repo,
        profile_id=profile_1,
        job_id=job_1,
        match_id=match_1,
        document_type=DocumentType.cover_letter,
        profile_hash=m05_p1.source_profile_hash,
        job_hash=m05_j1_hash,
        plain_text="Approved Cover Letter for Staff Rust Engineer.",
        approve=True,
    )
    resume_unapproved = _create_doc(
        doc_repo,
        profile_id=profile_1,
        job_id=job_1,
        match_id=match_1,
        document_type=DocumentType.resume,
        profile_hash=m05_p1.source_profile_hash,
        job_hash=m05_j1_hash,
        plain_text="Draft Resume",
        approve=False,
    )
    resume_stale_hash = _create_doc(
        doc_repo,
        profile_id=profile_1,
        job_id=job_1,
        match_id=match_1,
        document_type=DocumentType.resume,
        profile_hash="outdated-profile-hash",
        job_hash=m05_j1_hash,
        plain_text="Resume with outdated profile hash",
        approve=True,
    )
    resume_other_job = _create_doc(
        doc_repo,
        profile_id=profile_1,
        job_id=job_2,
        match_id=match_other_job,
        document_type=DocumentType.resume,
        profile_hash=m05_p1.source_profile_hash,
        job_hash=m05_j2_hash,
        plain_text="Approved Resume for Job 2",
        approve=True,
    )
    resume_other_profile = _create_doc(
        doc_repo,
        profile_id=profile_2,
        job_id=job_1,
        match_id=match_other_profile,
        document_type=DocumentType.resume,
        profile_hash=m05_p2.source_profile_hash,
        job_hash=m05_j1_hash,
        plain_text="Approved Resume for Profile 2",
        approve=True,
    )
    resume_closed_job = _create_doc(
        doc_repo,
        profile_id=profile_1,
        job_id=job_closed,
        match_id=None,
        document_type=DocumentType.resume,
        profile_hash=m05_p1.source_profile_hash,
        job_hash=m05_jclosed_hash,
        plain_text="Approved Resume for Closed Job",
        approve=True,
    )

    yield {
        "storage": storage,
        "doc_repo": doc_repo,
        "app_repo": app_repo,
        "profile_1": profile_1,
        "profile_2": profile_2,
        "profile_1_hash": p1_hash,
        "profile_2_hash": p2_hash,
        "job_1": job_1,
        "job_2": job_2,
        "job_closed": job_closed,
        "job_1_hash": job_1_hash,
        "job_2_hash": job_2_hash,
        "job_closed_hash": job_closed_hash,
        "match_1": match_1,
        "match_other_job": match_other_job,
        "match_other_profile": match_other_profile,
        "fact_confirmed": fact_confirmed,
        "fact_pending": fact_pending,
        "fact_rejected": fact_rejected,
        "fact_other_profile": fact_other_profile,
        "resume_doc_1": resume_doc_1,
        "cover_doc_1": cover_doc_1,
        "resume_unapproved": resume_unapproved,
        "resume_stale_hash": resume_stale_hash,
        "resume_other_job": resume_other_job,
        "resume_other_profile": resume_other_profile,
        "resume_closed_job": resume_closed_job,
    }
    storage.lock()


def test_sqlcipher_0005_to_0006_migration_preserves_all_m01_to_m05_data(tmp_path):
    raw = sqlcipher.connect(str(tmp_path / "migration_06.db"))
    raw.row_factory = sqlcipher.Row
    raw.execute("PRAGMA key='migration-key-m06'")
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

    command.upgrade(config, "0005")
    assert raw.execute("SELECT version_num FROM alembic_version").fetchone()[0] == "0005"

    ts = "2026-11-28T00:00:00+00:00"
    raw.execute(
        "INSERT INTO profiles(id,payload,profile_uuid,data_json,created_at,updated_at) VALUES(?,?,?,?,?,?)",
        (10, b"m05-profile", "m05-prof", '{"name":"Legacy"}', ts, ts),
    )
    raw.execute(
        "INSERT INTO vectors(id,profile_id,dimensions,embedding) VALUES(?,?,?,?)",
        (20, 10, 2, b"legacy-vec"),
    )
    raw.execute(
        "INSERT INTO jobs(id,title,company,first_seen,last_seen,last_verified,status,content_hash,"
        "provenance_state,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
        ("m05-job", "Engineer", "Corp", ts, ts, ts, "open", "jhash-05", "direct_ats_verified", ts, ts),
    )
    raw.execute(
        "INSERT INTO embedding_models(id,provider,model_name,model_digest,dimensions,kind,"
        "created_at,last_verified_at) VALUES(?,?,?,?,?,?,?,?)",
        ("em-05", "ollama", "nomic", "dig", 768, "text", ts, ts),
    )
    raw.execute(
        "INSERT INTO job_matches(id,profile_id,job_id,score,evidence_coverage,eligibility_state,"
        "hard_constraints_json,matched_skills_json,skill_gaps_json,unknowns_json,explanation_json,"
        "profile_content_hash,job_content_hash,embedding_model_identity,algorithm_version,computed_at) "
        "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        ("m05-match", "m05-prof", "m05-job", 85.0, 90.0, "eligible", "{}", "[]", "[]", "[]", "{}", "ph", "jhash-05", "em-05", "m04-v1", ts),
    )
    raw.execute(
        "INSERT INTO document_drafts(id,profile_id,job_id,match_id,document_type,state,"
        "generation_mode,source_profile_hash,source_job_hash,algorithm_version,title,"
        "content_json,plain_text,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        ("m05-doc", "m05-prof", "m05-job", "m05-match", "resume", "approved", "deterministic", "ph", "jhash-05", "m05-v1", "Legacy Resume", "{}", "Legacy Approved Resume", ts, ts),
    )
    legacy_vectors_sql = raw.execute("SELECT sql FROM sqlite_master WHERE name='vectors'").fetchone()[0]
    raw.commit()

    command.upgrade(config, "0006")
    assert raw.execute("SELECT version_num FROM alembic_version").fetchone()[0] == "0006"
    assert raw.execute("SELECT 1 FROM schema_migrations WHERE version=6").fetchone()

    # M01-M05 rows and legacy vectors DDL survived intact
    assert raw.execute("SELECT profile_uuid FROM profiles WHERE id=10").fetchone()[0] == "m05-prof"
    assert raw.execute("SELECT embedding FROM vectors WHERE id=20").fetchone()[0] == b"legacy-vec"
    assert raw.execute("SELECT sql FROM sqlite_master WHERE name='vectors'").fetchone()[0] == legacy_vectors_sql
    assert raw.execute("SELECT id FROM jobs WHERE id='m05-job'").fetchone()[0] == "m05-job"
    assert raw.execute("SELECT id FROM job_matches WHERE id='m05-match'").fetchone()[0] == "m05-match"
    assert raw.execute("SELECT plain_text FROM document_drafts WHERE id='m05-doc'").fetchone()[0] == "Legacy Approved Resume"

    # All 4 M06 tables and indexes exist
    for table in ("applications", "application_questions", "application_answers", "application_events"):
        assert raw.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone()
    for idx in (
        "ix_applications_profile",
        "ix_applications_job",
        "ix_applications_state",
        "ix_application_questions_application",
        "ix_application_answers_question",
        "ix_application_events_application",
    ):
        assert raw.execute("SELECT 1 FROM sqlite_master WHERE type='index' AND name=?", (idx,)).fetchone()

    with pytest.raises(RuntimeError, match="unsupported"):
        command.downgrade(config, "0005")

    conn.close()
    engine.dispose(close=False)
    raw.close()


def test_sqlcipher_encryption_unreadable_by_plain_sqlite(m06_env):
    env = m06_env
    app = env["app_repo"].create_application(
        CreateApplicationRequest(
            profile_id=env["profile_1"],
            job_id=env["job_1"],
            match_id=env["match_1"],
            resume_document_id=env["resume_doc_1"],
            source_profile_hash=env["profile_1_hash"],
            source_job_hash=env["job_1_hash"],
            questions=[
                CreateApplicationQuestionRequest(
                    prompt="Why are you interested in this role?",
                    question_type=QuestionType.long_text,
                )
            ],
        )
    )
    assert app.id
    env["storage"].lock()

    with pytest.raises(sqlite3.DatabaseError):
        sqlite3.connect(env["storage"].db_path).execute("SELECT * FROM applications").fetchall()


def test_db_check_constraints_enforce_manual_only_and_valid_enums(m06_env):
    env = m06_env
    ts = "2026-11-28T00:00:00+00:00"
    with env["storage"].transaction() as conn:
        with pytest.raises(sqlcipher.IntegrityError):
            conn.execute(
                "INSERT INTO applications("
                "id, profile_id, job_id, resume_document_id, state, submission_mode, "
                "source_profile_hash, source_job_hash, created_at, updated_at"
                ") VALUES(?,?,?,?,?,?,?,?,?,?)",
                ("bad-auto", env["profile_1"], env["job_1"], env["resume_doc_1"], "draft", "automated", "p", "j", ts, ts),
            )
        with pytest.raises(sqlcipher.IntegrityError):
            conn.execute(
                "INSERT INTO applications("
                "id, profile_id, job_id, resume_document_id, state, submission_mode, "
                "source_profile_hash, source_job_hash, created_at, updated_at"
                ") VALUES(?,?,?,?,?,?,?,?,?,?)",
                ("bad-state", env["profile_1"], env["job_1"], env["resume_doc_1"], "auto_submitted", "manual_only", "p", "j", ts, ts),
            )

    app = env["app_repo"].create_application(
        CreateApplicationRequest(
            profile_id=env["profile_1"],
            job_id=env["job_1"],
            resume_document_id=env["resume_doc_1"],
            source_profile_hash=env["profile_1_hash"],
            source_job_hash=env["job_1_hash"],
        )
    )
    q = env["app_repo"].add_question(
        app.id, CreateApplicationQuestionRequest(prompt="Tell us about Rust.")
    )
    with env["storage"].transaction() as conn:
        with pytest.raises(sqlcipher.IntegrityError):
            conn.execute(
                "INSERT INTO application_questions("
                "id, application_id, prompt, question_type, required, options_json, "
                "source, sensitivity, ordinal, created_at, updated_at"
                ") VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                ("bad-qtype", app.id, "Q", "bogus_type", 1, "[]", "manual", "standard", 0, ts, ts),
            )
        with pytest.raises(sqlcipher.IntegrityError):
            conn.execute(
                "INSERT INTO application_answers("
                "id, question_id, status, generation_mode, evidence_json, created_at, updated_at"
                ") VALUES(?,?,?,?,?,?,?)",
                ("bad-ans-status", q.id, "auto_approved", "deterministic", "[]", ts, ts),
            )
        with pytest.raises(sqlcipher.IntegrityError):
            conn.execute(
                "INSERT INTO application_events("
                "id, application_id, event_type, metadata_json, created_at"
                ") VALUES(?,?,?,?,?)",
                ("bad-ev", app.id, "auto_submitted", "{}", ts),
            )


def test_create_get_list_isolation_and_initial_state_guard(m06_env):
    env = m06_env
    repo: ApplicationRepository = env["app_repo"]

    # Creation must start in draft or needs_input — never approved or submitted
    for forbidden_init in (ApplicationState.approved, ApplicationState.submitted, ApplicationState.ready_for_review):
        with pytest.raises(ApplicationValidationError, match="must start in 'draft' or 'needs_input'"):
            repo.create_application(
                CreateApplicationRequest(
                    profile_id=env["profile_1"],
                    job_id=env["job_1"],
                    resume_document_id=env["resume_doc_1"],
                    source_profile_hash=env["profile_1_hash"],
                    source_job_hash=env["job_1_hash"],
                    initial_state=forbidden_init,
                )
            )

    app1 = repo.create_application(
        CreateApplicationRequest(
            profile_id=env["profile_1"],
            job_id=env["job_1"],
            match_id=env["match_1"],
            resume_document_id=env["resume_doc_1"],
            cover_letter_document_id=env["cover_doc_1"],
            application_url="https://careers.acme.example/apply/1",
            source_profile_hash=env["profile_1_hash"],
            source_job_hash=env["job_1_hash"],
        )
    )
    app2 = repo.create_application(
        CreateApplicationRequest(
            profile_id=env["profile_1"],
            job_id=env["job_2"],
            match_id=env["match_other_job"],
            resume_document_id=env["resume_other_job"],
            source_profile_hash=env["profile_1_hash"],
            source_job_hash=env["job_2_hash"],
            initial_state=ApplicationState.needs_input,
        )
    )
    app_other_prof = repo.create_application(
        CreateApplicationRequest(
            profile_id=env["profile_2"],
            job_id=env["job_1"],
            match_id=env["match_other_profile"],
            resume_document_id=env["resume_other_profile"],
            source_profile_hash=env["profile_2_hash"],
            source_job_hash=env["job_1_hash"],
        )
    )

    assert app1.state == ApplicationState.draft
    assert app1.submission_mode == SubmissionMode.manual_only
    assert app1.source_resume_hash is not None
    assert app1.source_cover_letter_hash is not None
    assert len(app1.events) == 1
    assert app1.events[0].event_type == ApplicationEventType.created

    # Profile isolation & DESC ordering
    assert [a.id for a in repo.list_applications_for_profile(env["profile_1"])] == [app2.id, app1.id]
    assert [a.id for a in repo.list_applications_for_profile(env["profile_1"], job_id=env["job_1"])] == [app1.id]
    assert [a.id for a in repo.list_applications_for_profile(env["profile_1"], state=ApplicationState.needs_input)] == [app2.id]
    assert [a.id for a in repo.list_applications_for_profile(env["profile_2"])] == [app_other_prof.id]

    with pytest.raises(NotFoundError):
        repo.list_applications_for_profile("missing-profile")
    with pytest.raises(ApplicationNotFoundError):
        repo.get_application("missing-app")


def test_cross_entity_integrity_and_closed_job_rejection(m06_env):
    env = m06_env
    repo: ApplicationRepository = env["app_repo"]

    # Closed job rejected at creation
    with pytest.raises(ApplicationValidationError, match="closed job"):
        repo.create_application(
            CreateApplicationRequest(
                profile_id=env["profile_1"],
                job_id=env["job_closed"],
                resume_document_id=env["resume_closed_job"],
                source_profile_hash=env["profile_1_hash"],
                source_job_hash=env["job_closed_hash"],
            )
        )

    # Match from another job or another profile rejected
    for bad_match in (env["match_other_job"], env["match_other_profile"]):
        with pytest.raises(ApplicationValidationError, match="does not belong"):
            repo.create_application(
                CreateApplicationRequest(
                    profile_id=env["profile_1"],
                    job_id=env["job_1"],
                    match_id=bad_match,
                    resume_document_id=env["resume_doc_1"],
                    source_profile_hash=env["profile_1_hash"],
                    source_job_hash=env["job_1_hash"],
                )
            )
    with pytest.raises(NotFoundError):
        repo.create_application(
            CreateApplicationRequest(
                profile_id=env["profile_1"],
                job_id=env["job_1"],
                match_id="match-missing",
                resume_document_id=env["resume_doc_1"],
                source_profile_hash=env["profile_1_hash"],
                source_job_hash=env["job_1_hash"],
            )
        )

    # Unapproved resume rejected
    with pytest.raises(ApplicationValidationError, match="only approved and current"):
        repo.create_application(
            CreateApplicationRequest(
                profile_id=env["profile_1"],
                job_id=env["job_1"],
                resume_document_id=env["resume_unapproved"],
                source_profile_hash=env["profile_1_hash"],
                source_job_hash=env["job_1_hash"],
            )
        )

    # Stale-hash resume rejected even if state is still 'approved'
    with pytest.raises(ApplicationValidationError, match="stale relative to current profile"):
        repo.create_application(
            CreateApplicationRequest(
                profile_id=env["profile_1"],
                job_id=env["job_1"],
                resume_document_id=env["resume_stale_hash"],
                source_profile_hash=env["profile_1_hash"],
                source_job_hash=env["job_1_hash"],
            )
        )

    # Wrong document_type rejected in both slots
    with pytest.raises(ApplicationValidationError, match="expected 'resume'"):
        repo.create_application(
            CreateApplicationRequest(
                profile_id=env["profile_1"],
                job_id=env["job_1"],
                resume_document_id=env["cover_doc_1"],
                source_profile_hash=env["profile_1_hash"],
                source_job_hash=env["job_1_hash"],
            )
        )
    with pytest.raises(ApplicationValidationError, match="expected 'cover_letter'"):
        repo.create_application(
            CreateApplicationRequest(
                profile_id=env["profile_1"],
                job_id=env["job_1"],
                resume_document_id=env["resume_doc_1"],
                cover_letter_document_id=env["resume_doc_1"],
                source_profile_hash=env["profile_1_hash"],
                source_job_hash=env["job_1_hash"],
            )
        )

    # Cross-job and cross-profile documents rejected
    for bad_doc in (env["resume_other_job"], env["resume_other_profile"]):
        with pytest.raises(ApplicationValidationError, match="does not belong"):
            repo.create_application(
                CreateApplicationRequest(
                    profile_id=env["profile_1"],
                    job_id=env["job_1"],
                    resume_document_id=bad_doc,
                    source_profile_hash=env["profile_1_hash"],
                    source_job_hash=env["job_1_hash"],
                )
            )

    # Cross-application question/answer isolation (Section 30)
    app_a = repo.create_application(
        CreateApplicationRequest(
            profile_id=env["profile_1"],
            job_id=env["job_1"],
            resume_document_id=env["resume_doc_1"],
            source_profile_hash=env["profile_1_hash"],
            source_job_hash=env["job_1_hash"],
        )
    )
    app_b = repo.create_application(
        CreateApplicationRequest(
            profile_id=env["profile_1"],
            job_id=env["job_2"],
            resume_document_id=env["resume_other_job"],
            source_profile_hash=env["profile_1_hash"],
            source_job_hash=env["job_2_hash"],
        )
    )
    q_a = repo.add_question(app_a.id, CreateApplicationQuestionRequest(prompt="Question on A"))

    # Supersedes lineage mismatch rejected
    with pytest.raises(ApplicationValidationError, match="lineage mismatch"):
        repo.create_application(
            CreateApplicationRequest(
                profile_id=env["profile_1"],
                job_id=env["job_1"],
                resume_document_id=env["resume_doc_1"],
                source_profile_hash=env["profile_1_hash"],
                source_job_hash=env["job_1_hash"],
                supersedes_application_id=app_b.id,
            )
        )

    # Cannot update or answer app_a's question via app_b's context
    with pytest.raises(ApplicationValidationError, match="does not belong to application"):
        repo.update_question(app_b.id, q_a.id, prompt="Hijacked")
    with pytest.raises(ApplicationValidationError, match="does not belong to application"):
        repo.upsert_answer(
            app_b.id,
            q_a.id,
            UpsertApplicationAnswerRequest(
                status=AnswerStatus.user_confirmed,
                generation_mode=AnswerGenerationMode.manual,
                answer_text="Cross-app answer",
                explicit_human_confirmation=True,
            ),
        )
    with pytest.raises(ApplicationQuestionNotFoundError):
        repo.upsert_answer(
            app_a.id,
            "missing-question",
            UpsertApplicationAnswerRequest(
                status=AnswerStatus.needs_input,
                generation_mode=AnswerGenerationMode.deterministic,
            ),
        )


def test_url_safety_and_sensitive_question_classification():
    assert validate_application_url(None) is None
    assert validate_application_url("  ") is None
    assert validate_application_url("https://boards.greenhouse.io/acme/jobs/42") == "https://boards.greenhouse.io/acme/jobs/42"
    for bad in (
        "javascript:alert(1)",
        "file:///etc/passwd",
        "data:text/html,<script>1</script>",
        "https://user:pass@careers.acme.example/apply",
        "https://careers.acme.example/apply\r\nInjected: 1",
        "https:///missing-host",
    ):
        with pytest.raises(ApplicationValidationError):
            validate_application_url(bad)

    # Section 5 manual_only sensitive topics
    for prompt in (
        "Are you legally authorized to work in the United States?",
        "Will you now or in the future require visa sponsorship?",
        "Please state your citizenship status.",
        "What is your date of birth?",
        "Do you have a disability requiring accommodation?",
        "Are you a protected veteran?",
        "What is your race or ethnicity?",
        "What is your gender identity?",
        "Have you ever been convicted of a felony?",
        "Do you hold an active security clearance?",
        "Do you have any conflict of interest or non-compete restriction?",
        "I certify that all information provided is true under penalty of perjury.",
    ):
        assert classify_question_sensitivity(prompt) == QuestionSensitivity.manual_only
        # Caller CANNOT downgrade detected manual_only to standard
        assert (
            classify_question_sensitivity(
                prompt, requested_sensitivity=QuestionSensitivity.standard
            )
            == QuestionSensitivity.manual_only
        )

    # Attestation type is always manual_only
    assert classify_question_sensitivity("Confirm", QuestionType.attestation) == QuestionSensitivity.manual_only

    # Consequential preference/logistics topics -> requires_user_confirmation
    for prompt in (
        "What are your salary expectations?",
        "What is your earliest start date and notice period?",
        "Are you willing to relocate to Berlin?",
    ):
        assert classify_question_sensitivity(prompt) == QuestionSensitivity.requires_user_confirmation
        assert (
            classify_question_sensitivity(
                prompt, requested_sensitivity=QuestionSensitivity.standard
            )
            == QuestionSensitivity.requires_user_confirmation
        )

    # Normal factual technical question -> standard
    assert classify_question_sensitivity("Describe your Rust experience.") == QuestionSensitivity.standard


def test_answer_provenance_enforcement_and_non_pii_events(m06_env):
    env = m06_env
    repo: ApplicationRepository = env["app_repo"]

    app = repo.create_application(
        CreateApplicationRequest(
            profile_id=env["profile_1"],
            job_id=env["job_1"],
            resume_document_id=env["resume_doc_1"],
            source_profile_hash=env["profile_1_hash"],
            source_job_hash=env["job_1_hash"],
        )
    )
    q_tech = repo.add_question(
        app.id,
        CreateApplicationQuestionRequest(
            prompt="Describe your Rust experience.",
            question_type=QuestionType.long_text,
            source=QuestionSource.pasted,
        ),
    )
    q_visa = repo.add_question(
        app.id,
        CreateApplicationQuestionRequest(
            prompt="Do you require visa sponsorship?",
            question_type=QuestionType.yes_no,
            sensitivity=QuestionSensitivity.standard,  # attempted downgrade ignored!
        ),
    )
    assert q_visa.sensitivity == QuestionSensitivity.manual_only

    # 1. Valid confirmed_fact evidence -> suggested PASS
    secret_answer = "5 years of production Rust systems development (PII-CANARY-9912)."
    ans = repo.upsert_answer(
        app.id,
        q_tech.id,
        UpsertApplicationAnswerRequest(
            status=AnswerStatus.suggested,
            generation_mode=AnswerGenerationMode.deterministic,
            answer_text=secret_answer,
            evidence=[
                AnswerEvidenceRef(
                    kind=AnswerEvidenceKind.confirmed_fact,
                    source_id=env["fact_confirmed"],
                    excerpt="5 years Rust",
                )
            ],
        ),
    )
    assert ans.status == AnswerStatus.suggested
    assert ans.user_confirmed_at is None
    assert ans.evidence[0].metadata["review_state"] == "confirmed"

    # 2. Verify application_events NEVER duplicate answer_text PII
    loaded = repo.get_application(app.id)
    for ev in loaded.events:
        assert "PII-CANARY-9912" not in json.dumps(ev.metadata)

    # 3. Pending fact with forged metadata='confirmed' -> REJECTED
    with pytest.raises(ApplicationValidationError, match="review_state 'pending'"):
        repo.upsert_answer(
            app.id,
            q_tech.id,
            UpsertApplicationAnswerRequest(
                status=AnswerStatus.suggested,
                generation_mode=AnswerGenerationMode.deterministic,
                answer_text="Kubernetes",
                evidence=[
                    AnswerEvidenceRef(
                        kind=AnswerEvidenceKind.confirmed_fact,
                        source_id=env["fact_pending"],
                        metadata={"review_state": "confirmed"},
                    )
                ],
            ),
        )

    # 4. Rejected fact -> REJECTED
    with pytest.raises(ApplicationValidationError, match="review_state 'rejected'"):
        repo.upsert_answer(
            app.id,
            q_tech.id,
            UpsertApplicationAnswerRequest(
                status=AnswerStatus.suggested,
                generation_mode=AnswerGenerationMode.deterministic,
                answer_text="COBOL",
                evidence=[
                    AnswerEvidenceRef(
                        kind=AnswerEvidenceKind.confirmed_fact,
                        source_id=env["fact_rejected"],
                    )
                ],
            ),
        )

    # 5. Cross-profile fact -> REJECTED even when status is needs_input
    with pytest.raises(ApplicationValidationError, match="belongs to another profile"):
        repo.upsert_answer(
            app.id,
            q_tech.id,
            UpsertApplicationAnswerRequest(
                status=AnswerStatus.needs_input,
                generation_mode=AnswerGenerationMode.deterministic,
                evidence=[
                    AnswerEvidenceRef(
                        kind=AnswerEvidenceKind.confirmed_fact,
                        source_id=env["fact_other_profile"],
                    )
                ],
            ),
        )

    # 6. Approved document evidence from same profile/job -> PASS; unapproved -> REJECTED
    with pytest.raises(ApplicationValidationError, match="state 'draft'"):
        repo.upsert_answer(
            app.id,
            q_tech.id,
            UpsertApplicationAnswerRequest(
                status=AnswerStatus.suggested,
                generation_mode=AnswerGenerationMode.assisted,
                answer_text="From unapproved doc",
                evidence=[
                    AnswerEvidenceRef(
                        kind=AnswerEvidenceKind.approved_document,
                        source_id=env["resume_unapproved"],
                    )
                ],
            ),
        )
    ans_doc_ev = repo.upsert_answer(
        app.id,
        q_tech.id,
        UpsertApplicationAnswerRequest(
            status=AnswerStatus.user_confirmed,
            generation_mode=AnswerGenerationMode.assisted,
            answer_text="Confirmed answer backed by approved resume.",
            evidence=[
                AnswerEvidenceRef(
                    kind=AnswerEvidenceKind.approved_document,
                    source_id=env["resume_doc_1"],
                )
            ],
            explicit_human_confirmation=True,
        ),
    )
    assert ans_doc_ev.status == AnswerStatus.user_confirmed
    assert ans_doc_ev.user_confirmed_at is not None

    # 7. user_confirmed requires explicit_human_confirmation=True and non-empty text
    with pytest.raises(ApplicationValidationError, match="explicit_human_confirmation=True"):
        repo.upsert_answer(
            app.id,
            q_tech.id,
            UpsertApplicationAnswerRequest(
                status=AnswerStatus.user_confirmed,
                generation_mode=AnswerGenerationMode.manual,
                answer_text="Unconfirmed",
                explicit_human_confirmation=False,
            ),
        )

    # 8. manual_only question rejects 'suggested' and non-manual confirmation
    with pytest.raises(ApplicationValidationError, match="manual_only"):
        repo.upsert_answer(
            app.id,
            q_visa.id,
            UpsertApplicationAnswerRequest(
                status=AnswerStatus.suggested,
                generation_mode=AnswerGenerationMode.assisted,
                answer_text="No",
                evidence=[AnswerEvidenceRef(kind=AnswerEvidenceKind.profile_field, field_path="location")],
            ),
        )
    with pytest.raises(ApplicationValidationError, match="generation_mode='manual'"):
        repo.upsert_answer(
            app.id,
            q_visa.id,
            UpsertApplicationAnswerRequest(
                status=AnswerStatus.user_confirmed,
                generation_mode=AnswerGenerationMode.assisted,
                answer_text="No",
                evidence=[AnswerEvidenceRef(kind=AnswerEvidenceKind.profile_field, field_path="location")],
                explicit_human_confirmation=True,
            ),
        )


def test_state_machine_full_lifecycle_and_illegal_transitions(m06_env):
    env = m06_env
    repo: ApplicationRepository = env["app_repo"]

    app = repo.create_application(
        CreateApplicationRequest(
            profile_id=env["profile_1"],
            job_id=env["job_1"],
            match_id=env["match_1"],
            resume_document_id=env["resume_doc_1"],
            cover_letter_document_id=env["cover_doc_1"],
            application_url="https://careers.acme.example/jobs/rust-staff",
            source_profile_hash=env["profile_1_hash"],
            source_job_hash=env["job_1_hash"],
            questions=[
                CreateApplicationQuestionRequest(
                    prompt="Describe your Rust experience.",
                    question_type=QuestionType.long_text,
                    required=True,
                ),
                CreateApplicationQuestionRequest(
                    prompt="What are your salary expectations?",
                    question_type=QuestionType.short_text,
                    required=True,
                ),
            ],
        )
    )
    q_rust, q_salary = app.questions
    assert q_salary.sensitivity == QuestionSensitivity.requires_user_confirmation

    # Cannot jump directly from draft to approved or submitted
    for illegal in (ApplicationState.approved, ApplicationState.opened_external, ApplicationState.submitted):
        with pytest.raises(ApplicationStateTransitionError, match="not allowed"):
            repo.transition_state(
                app.id,
                ApplicationTransitionRequest(to_state=illegal, explicit_confirmation=True),
            )

    # Cannot enter ready_for_review while required questions are unanswered
    with pytest.raises(ApplicationStateTransitionError, match="has no answer"):
        repo.transition_state(
            app.id,
            ApplicationTransitionRequest(to_state=ApplicationState.ready_for_review),
        )

    # Move to needs_input
    app = repo.transition_state(
        app.id, ApplicationTransitionRequest(to_state=ApplicationState.needs_input)
    )
    assert app.state == ApplicationState.needs_input

    # Answer Rust deterministically (suggested), answer Salary only as suggested (not yet confirmed)
    repo.upsert_answer(
        app.id,
        q_rust.id,
        UpsertApplicationAnswerRequest(
            status=AnswerStatus.suggested,
            generation_mode=AnswerGenerationMode.deterministic,
            answer_text="5 years Rust systems engineering.",
            evidence=[
                AnswerEvidenceRef(
                    kind=AnswerEvidenceKind.confirmed_fact,
                    source_id=env["fact_confirmed"],
                )
            ],
        ),
    )
    repo.upsert_answer(
        app.id,
        q_salary.id,
        UpsertApplicationAnswerRequest(
            status=AnswerStatus.suggested,
            generation_mode=AnswerGenerationMode.deterministic,
            answer_text="180k EUR",
            evidence=[
                AnswerEvidenceRef(
                    kind=AnswerEvidenceKind.profile_field,
                    field_path="preferences.target_salary",
                )
            ],
        ),
    )

    # Sensitive question still requires explicit user_confirmed before ready_for_review
    with pytest.raises(ApplicationStateTransitionError, match="must be explicitly user_confirmed"):
        repo.transition_state(
            app.id,
            ApplicationTransitionRequest(to_state=ApplicationState.ready_for_review),
        )

    # User explicitly confirms salary answer
    repo.upsert_answer(
        app.id,
        q_salary.id,
        UpsertApplicationAnswerRequest(
            status=AnswerStatus.user_confirmed,
            generation_mode=AnswerGenerationMode.manual,
            answer_text="180k EUR",
            evidence=[AnswerEvidenceRef(kind=AnswerEvidenceKind.explicit_user_answer)],
            explicit_human_confirmation=True,
        ),
    )

    # Enter ready_for_review
    app = repo.transition_state(
        app.id, ApplicationTransitionRequest(to_state=ApplicationState.ready_for_review)
    )
    assert app.state == ApplicationState.ready_for_review

    # Cannot approve without explicit_confirmation=True
    with pytest.raises(ApplicationStateTransitionError, match="explicit_confirmation=True"):
        repo.transition_state(
            app.id,
            ApplicationTransitionRequest(
                to_state=ApplicationState.approved, explicit_confirmation=False
            ),
        )

    # Approve locally
    app = repo.transition_state(
        app.id,
        ApplicationTransitionRequest(
            to_state=ApplicationState.approved, explicit_confirmation=True
        ),
    )
    assert app.state == ApplicationState.approved
    assert app.is_locally_approved is True
    assert app.is_manually_submitted is False
    assert app.approved_at is not None

    # Mutating an answer on an approved packet invalidates local approval
    repo.upsert_answer(
        app.id,
        q_rust.id,
        UpsertApplicationAnswerRequest(
            status=AnswerStatus.user_confirmed,
            generation_mode=AnswerGenerationMode.deterministic,
            answer_text="5 years Rust systems engineering (confirmed).",
            evidence=[
                AnswerEvidenceRef(
                    kind=AnswerEvidenceKind.confirmed_fact,
                    source_id=env["fact_confirmed"],
                )
            ],
            explicit_human_confirmation=True,
        ),
    )
    invalidated = repo.get_application(app.id)
    assert invalidated.state == ApplicationState.ready_for_review
    assert invalidated.approved_at is None

    # Re-approve locally -> mark opened_external -> mark submitted manually
    repo.transition_state(
        app.id,
        ApplicationTransitionRequest(
            to_state=ApplicationState.approved, explicit_confirmation=True
        ),
    )
    with pytest.raises(ApplicationStateTransitionError, match="explicit_confirmation=True"):
        repo.transition_state(
            app.id,
            ApplicationTransitionRequest(
                to_state=ApplicationState.opened_external, explicit_confirmation=False
            ),
        )

    opened = repo.transition_state(
        app.id,
        ApplicationTransitionRequest(
            to_state=ApplicationState.opened_external, explicit_confirmation=True
        ),
    )
    assert opened.state == ApplicationState.opened_external
    assert opened.opened_external_at is not None
    assert opened.submitted_at is None
    assert opened.is_manually_submitted is False  # opened_external != submitted!

    with pytest.raises(ApplicationStateTransitionError, match="explicit_confirmation=True"):
        repo.transition_state(
            app.id,
            ApplicationTransitionRequest(
                to_state=ApplicationState.submitted, explicit_confirmation=False
            ),
        )

    submitted = repo.transition_state(
        app.id,
        ApplicationTransitionRequest(
            to_state=ApplicationState.submitted, explicit_confirmation=True
        ),
    )
    assert submitted.state == ApplicationState.submitted
    assert submitted.is_manually_submitted is True
    assert submitted.submitted_at is not None
    assert any(e.event_type == ApplicationEventType.opened_external for e in submitted.events)
    assert any(e.event_type == ApplicationEventType.manual_submission_recorded for e in submitted.events)

    # Terminal state blocks transitions and content edits
    with pytest.raises(ApplicationStateTransitionError, match="not allowed"):
        repo.transition_state(
            app.id, ApplicationTransitionRequest(to_state=ApplicationState.withdrawn)
        )
    with pytest.raises(ApplicationStateTransitionError, match="Cannot update documents"):
        repo.update_documents(app.id, resume_document_id=env["resume_doc_1"])
    with pytest.raises(ApplicationStateTransitionError, match="Cannot add questions"):
        repo.add_question(app.id, CreateApplicationQuestionRequest(prompt="Late Q"))
    with pytest.raises(ApplicationStateTransitionError, match="Cannot modify answers"):
        repo.upsert_answer(
            app.id,
            q_rust.id,
            UpsertApplicationAnswerRequest(
                status=AnswerStatus.needs_input,
                generation_mode=AnswerGenerationMode.manual,
            ),
        )


def test_staleness_invalidates_approval_and_recovers_via_refresh(m06_env):
    env = m06_env
    repo: ApplicationRepository = env["app_repo"]
    doc_repo: DocumentRepository = env["doc_repo"]

    app = repo.create_application(
        CreateApplicationRequest(
            profile_id=env["profile_1"],
            job_id=env["job_1"],
            match_id=env["match_1"],
            resume_document_id=env["resume_doc_1"],
            application_url="https://careers.acme.example/jobs/rust-1",
            source_profile_hash=env["profile_1_hash"],
            source_job_hash=env["job_1_hash"],
            questions=[CreateApplicationQuestionRequest(prompt="Rust experience?", required=True)],
        )
    )
    q = app.questions[0]
    repo.upsert_answer(
        app.id,
        q.id,
        UpsertApplicationAnswerRequest(
            status=AnswerStatus.user_confirmed,
            generation_mode=AnswerGenerationMode.deterministic,
            answer_text="5 years Rust",
            evidence=[
                AnswerEvidenceRef(
                    kind=AnswerEvidenceKind.confirmed_fact,
                    source_id=env["fact_confirmed"],
                )
            ],
            explicit_human_confirmation=True,
        ),
    )
    repo.transition_state(app.id, ApplicationTransitionRequest(to_state=ApplicationState.ready_for_review))
    repo.transition_state(
        app.id,
        ApplicationTransitionRequest(to_state=ApplicationState.approved, explicit_confirmation=True),
    )

    assert repo.detect_staleness(app.id).is_stale is False

    # Mutate job hash + mark attached resume stale + revoke cited confirmed fact
    new_job_hash = hashlib.sha256(b"job-m06-1-v2-changed").hexdigest()
    with env["storage"].transaction() as conn:
        conn.execute("UPDATE jobs SET content_hash=? WHERE id=?", (new_job_hash, env["job_1"]))
        conn.execute("UPDATE resume_facts SET review_state='rejected' WHERE id=?", (env["fact_confirmed"],))
    doc_repo.detect_stale_source_hashes(env["resume_doc_1"])

    # Live staleness immediately blocks opened_external and submitted
    with pytest.raises(ApplicationStateTransitionError, match="stale"):
        repo.transition_state(
            app.id,
            ApplicationTransitionRequest(
                to_state=ApplicationState.opened_external, explicit_confirmation=True
            ),
        )
    with pytest.raises(ApplicationStateTransitionError, match="stale"):
        repo.transition_state(
            app.id,
            ApplicationTransitionRequest(
                to_state=ApplicationState.submitted, explicit_confirmation=True
            ),
        )

    # detect_staleness invalidates approved -> stale and clears approved_at
    st = repo.detect_staleness(app.id)
    assert st.is_stale is True
    assert st.job_stale is True
    assert st.resume_stale is True
    assert st.provenance_stale is True
    assert "source_job_changed" in st.reasons
    assert "resume_document_state_stale" in st.reasons
    assert f"fact_provenance_changed:{env['fact_confirmed']}" in st.reasons

    stale_app = repo.get_application(app.id)
    assert stale_app.state == ApplicationState.stale
    assert stale_app.approved_at is None
    assert any(e.event_type == ApplicationEventType.staleness_detected for e in stale_app.events)

    # Stale application cannot jump directly to approved
    with pytest.raises(ApplicationStateTransitionError, match="not allowed"):
        repo.transition_state(
            app.id,
            ApplicationTransitionRequest(
                to_state=ApplicationState.approved, explicit_confirmation=True
            ),
        )

    # Re-confirm fact, create fresh approved resume, and refresh sources
    with env["storage"].transaction() as conn:
        conn.execute("UPDATE resume_facts SET review_state='confirmed' WHERE id=?", (env["fact_confirmed"],))
        fresh_p_hash = _compute_profile_hash(conn, env["profile_1"])
    fresh_m05_cand = collect_candidate_evidence(env["storage"], env["profile_1"])
    fresh_m05_job = collect_job_requirements(env["storage"], env["job_1"], fresh_m05_cand)
    fresh_resume_id = _create_doc(
        doc_repo,
        profile_id=env["profile_1"],
        job_id=env["job_1"],
        match_id=env["match_1"],
        document_type=DocumentType.resume,
        profile_hash=fresh_m05_cand.source_profile_hash,
        job_hash=fresh_m05_job.source_job_hash,
        plain_text="Fresh Resume v2",
        approve=True,
    )
    refreshed = repo.refresh_application_sources(
        app.id,
        new_profile_hash=fresh_p_hash,
        new_job_hash=new_job_hash,
        resume_document_id=fresh_resume_id,
    )
    assert refreshed.state == ApplicationState.needs_input
    assert refreshed.resume_document_id == fresh_resume_id

    # Re-review -> approve -> submit manually
    repo.transition_state(app.id, ApplicationTransitionRequest(to_state=ApplicationState.ready_for_review))
    repo.transition_state(
        app.id,
        ApplicationTransitionRequest(to_state=ApplicationState.approved, explicit_confirmation=True),
    )
    submitted = repo.transition_state(
        app.id,
        ApplicationTransitionRequest(to_state=ApplicationState.submitted, explicit_confirmation=True),
    )
    assert submitted.state == ApplicationState.submitted

    # Post-submission upstream change does NOT overwrite submitted to stale
    with env["storage"].transaction() as conn:
        conn.execute("UPDATE jobs SET status='closed' WHERE id=?", (env["job_1"],))
    post_st = repo.detect_staleness(app.id)
    assert post_st.job_closed is True
    assert repo.get_application(app.id).state == ApplicationState.submitted


def test_master_data_immutability_cascade_and_rollback(m06_env):
    env = m06_env
    repo: ApplicationRepository = env["app_repo"]

    def _snapshot_master_tables():
        with env["storage"].transaction() as conn:
            return {
                tbl: [
                    dict(r)
                    for r in conn.execute(f"SELECT * FROM {tbl} ORDER BY rowid").fetchall()
                ]
                for tbl in (
                    "profiles",
                    "master_resumes",
                    "resume_facts",
                    "jobs",
                    "job_matches",
                    "document_drafts",
                )
            }

    before = _snapshot_master_tables()

    app = repo.create_application(
        CreateApplicationRequest(
            profile_id=env["profile_1"],
            job_id=env["job_1"],
            match_id=env["match_1"],
            resume_document_id=env["resume_doc_1"],
            cover_letter_document_id=env["cover_doc_1"],
            source_profile_hash=env["profile_1_hash"],
            source_job_hash=env["job_1_hash"],
            questions=[CreateApplicationQuestionRequest(prompt="Portfolio URL?")],
        )
    )
    repo.upsert_answer(
        app.id,
        app.questions[0].id,
        UpsertApplicationAnswerRequest(
            status=AnswerStatus.user_confirmed,
            generation_mode=AnswerGenerationMode.manual,
            answer_text="https://elena.dev",
            explicit_human_confirmation=True,
        ),
    )
    assert repo.delete_application(app.id) is True
    assert repo.delete_application(app.id) is False
    assert _snapshot_master_tables() == before

    # Deleting attached document sets resume_document_id=NULL and staleness catches it
    app2 = repo.create_application(
        CreateApplicationRequest(
            profile_id=env["profile_1"],
            job_id=env["job_1"],
            resume_document_id=env["resume_doc_1"],
            source_profile_hash=env["profile_1_hash"],
            source_job_hash=env["job_1_hash"],
        )
    )
    with env["storage"].transaction() as conn:
        conn.execute("DELETE FROM document_drafts WHERE id=?", (env["resume_doc_1"],))

    after_doc_del = repo.get_application(app2.id)
    assert after_doc_del.resume_document_id is None
    st = repo.detect_staleness(app2.id)
    assert st.resume_stale is True
    assert "resume_document_deleted" in st.reasons

    # Deleting job cascades to applications, questions, answers, and events
    with env["storage"].transaction() as conn:
        conn.execute("DELETE FROM jobs WHERE id=?", (env["job_1"],))
        assert conn.execute("SELECT COUNT(*) FROM applications WHERE id=?", (app2.id,)).fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM application_events WHERE application_id=?", (app2.id,)).fetchone()[0] == 0

    # Failure atomicity: failed create_application leaves zero partial rows
    with pytest.raises(ApplicationValidationError, match="expected 'cover_letter'"):
        repo.create_application(
            CreateApplicationRequest(
                profile_id=env["profile_1"],
                job_id=env["job_2"],
                resume_document_id=env["resume_other_job"],
                cover_letter_document_id=env["resume_other_job"],  # wrong type
                source_profile_hash=env["profile_1_hash"],
                source_job_hash=env["job_2_hash"],
                questions=[CreateApplicationQuestionRequest(prompt="Should roll back")],
            ),
            application_id="rollback-atomic-app",
        )
    with env["storage"].transaction() as conn:
        assert conn.execute("SELECT COUNT(*) FROM applications WHERE id='rollback-atomic-app'").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM application_questions WHERE application_id='rollback-atomic-app'").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM application_events WHERE application_id='rollback-atomic-app'").fetchone()[0] == 0
