"""Encrypted human-in-the-loop applications, questions, answers, and audit events."""

from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "CREATE TABLE applications("
        "id TEXT PRIMARY KEY,"
        "profile_id TEXT NOT NULL,"
        "job_id TEXT NOT NULL,"
        "match_id TEXT,"
        "resume_document_id TEXT,"
        "cover_letter_document_id TEXT,"
        "state TEXT NOT NULL CHECK(state IN ("
        "'draft','needs_input','ready_for_review','approved',"
        "'stale','opened_external','submitted','withdrawn')),"
        "submission_mode TEXT NOT NULL DEFAULT 'manual_only' CHECK(submission_mode = 'manual_only'),"
        "application_url TEXT,"
        "source_profile_hash TEXT NOT NULL,"
        "source_job_hash TEXT NOT NULL,"
        "source_resume_hash TEXT,"
        "source_cover_letter_hash TEXT,"
        "supersedes_application_id TEXT,"
        "created_at TEXT NOT NULL,"
        "updated_at TEXT NOT NULL,"
        "approved_at TEXT,"
        "opened_external_at TEXT,"
        "submitted_at TEXT,"
        "withdrawn_at TEXT,"
        "FOREIGN KEY(profile_id) REFERENCES profiles(profile_uuid) ON DELETE CASCADE,"
        "FOREIGN KEY(job_id) REFERENCES jobs(id) ON DELETE CASCADE,"
        "FOREIGN KEY(match_id) REFERENCES job_matches(id) ON DELETE SET NULL,"
        "FOREIGN KEY(resume_document_id) REFERENCES document_drafts(id) ON DELETE SET NULL,"
        "FOREIGN KEY(cover_letter_document_id) REFERENCES document_drafts(id) ON DELETE SET NULL,"
        "FOREIGN KEY(supersedes_application_id) REFERENCES applications(id) ON DELETE SET NULL)"
    )
    op.execute(
        "CREATE TABLE application_questions("
        "id TEXT PRIMARY KEY,"
        "application_id TEXT NOT NULL,"
        "prompt TEXT NOT NULL,"
        "question_type TEXT NOT NULL DEFAULT 'unknown' CHECK(question_type IN ("
        "'short_text','long_text','yes_no','single_select','multi_select',"
        "'number','date','url','email','phone','file_request','attestation','unknown')),"
        "required INTEGER NOT NULL DEFAULT 1 CHECK(required IN (0, 1)),"
        "options_json TEXT NOT NULL DEFAULT '[]',"
        "source TEXT NOT NULL DEFAULT 'manual' CHECK(source IN ('manual','pasted','imported')),"
        "sensitivity TEXT NOT NULL DEFAULT 'standard' CHECK(sensitivity IN ("
        "'standard','requires_user_confirmation','manual_only')),"
        "ordinal INTEGER NOT NULL DEFAULT 0,"
        "created_at TEXT NOT NULL,"
        "updated_at TEXT NOT NULL,"
        "FOREIGN KEY(application_id) REFERENCES applications(id) ON DELETE CASCADE)"
    )
    op.execute(
        "CREATE TABLE application_answers("
        "id TEXT PRIMARY KEY,"
        "question_id TEXT NOT NULL UNIQUE,"
        "status TEXT NOT NULL CHECK(status IN ("
        "'needs_input','suggested','user_confirmed','manual_only','not_applicable')),"
        "generation_mode TEXT NOT NULL CHECK(generation_mode IN ('deterministic','assisted','manual')),"
        "answer_text TEXT,"
        "evidence_json TEXT NOT NULL DEFAULT '[]',"
        "user_confirmed_at TEXT,"
        "created_at TEXT NOT NULL,"
        "updated_at TEXT NOT NULL,"
        "FOREIGN KEY(question_id) REFERENCES application_questions(id) ON DELETE CASCADE)"
    )
    op.execute(
        "CREATE TABLE application_events("
        "id TEXT PRIMARY KEY,"
        "application_id TEXT NOT NULL,"
        "event_type TEXT NOT NULL CHECK(event_type IN ("
        "'created','documents_updated','question_added','question_updated',"
        "'answer_updated','answer_confirmed','staleness_detected','state_changed',"
        "'opened_external','manual_submission_recorded','withdrawn')),"
        "from_state TEXT,"
        "to_state TEXT,"
        "metadata_json TEXT NOT NULL DEFAULT '{}',"
        "created_at TEXT NOT NULL,"
        "FOREIGN KEY(application_id) REFERENCES applications(id) ON DELETE CASCADE)"
    )
    op.execute(
        "CREATE INDEX ix_applications_profile ON applications(profile_id)"
    )
    op.execute(
        "CREATE INDEX ix_applications_job ON applications(job_id)"
    )
    op.execute(
        "CREATE INDEX ix_applications_state ON applications(profile_id, state)"
    )
    op.execute(
        "CREATE INDEX ix_application_questions_application ON application_questions(application_id, ordinal)"
    )
    op.execute(
        "CREATE INDEX ix_application_answers_question ON application_answers(question_id)"
    )
    op.execute(
        "CREATE INDEX ix_application_events_application ON application_events(application_id)"
    )
    op.execute("INSERT OR IGNORE INTO schema_migrations(version) VALUES(6)")


def downgrade() -> None:
    raise RuntimeError("Encrypted storage downgrades are intentionally unsupported")
