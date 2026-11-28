"""Encrypted ATS document drafts, claims, diffs, and export metadata."""

from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "CREATE TABLE document_drafts("
        "id TEXT PRIMARY KEY,"
        "profile_id TEXT NOT NULL,"
        "job_id TEXT NOT NULL,"
        "match_id TEXT,"
        "document_type TEXT NOT NULL CHECK(document_type IN ('resume','cover_letter')),"
        "state TEXT NOT NULL CHECK(state IN ('draft','reviewed','approved','stale','superseded')),"
        "generation_mode TEXT NOT NULL,"
        "source_profile_hash TEXT NOT NULL,"
        "source_job_hash TEXT NOT NULL,"
        "algorithm_version TEXT NOT NULL,"
        "title TEXT NOT NULL,"
        "content_json TEXT NOT NULL,"
        "plain_text TEXT NOT NULL,"
        "supersedes_document_id TEXT,"
        "created_at TEXT NOT NULL,"
        "updated_at TEXT NOT NULL,"
        "approved_at TEXT,"
        "FOREIGN KEY(profile_id) REFERENCES profiles(profile_uuid) ON DELETE CASCADE,"
        "FOREIGN KEY(job_id) REFERENCES jobs(id) ON DELETE CASCADE,"
        "FOREIGN KEY(match_id) REFERENCES job_matches(id) ON DELETE SET NULL,"
        "FOREIGN KEY(supersedes_document_id) REFERENCES document_drafts(id) ON DELETE SET NULL)"
    )
    op.execute(
        "CREATE TABLE document_claims("
        "id TEXT PRIMARY KEY,"
        "document_id TEXT NOT NULL,"
        "generated_text TEXT NOT NULL,"
        "transformation_type TEXT NOT NULL,"
        "evidence_json TEXT NOT NULL,"
        "validation_state TEXT NOT NULL CHECK(validation_state IN ('verified','unverified','unsupported','rejected')),"
        "created_at TEXT NOT NULL,"
        "FOREIGN KEY(document_id) REFERENCES document_drafts(id) ON DELETE CASCADE)"
    )
    op.execute(
        "CREATE TABLE document_diffs("
        "id TEXT PRIMARY KEY,"
        "document_id TEXT NOT NULL,"
        "section TEXT NOT NULL,"
        "operation TEXT NOT NULL CHECK(operation IN ('KEEP','REORDER','REPHRASE','SHORTEN','OMIT','ADD_FROM_VERIFIED_SOURCE')),"
        "before_text TEXT,"
        "after_text TEXT,"
        "reason TEXT NOT NULL,"
        "evidence_json TEXT NOT NULL DEFAULT '{}',"
        "created_at TEXT NOT NULL,"
        "FOREIGN KEY(document_id) REFERENCES document_drafts(id) ON DELETE CASCADE)"
    )
    op.execute(
        "CREATE TABLE document_exports("
        "id TEXT PRIMARY KEY,"
        "document_id TEXT NOT NULL,"
        "export_type TEXT NOT NULL,"
        "content_hash TEXT NOT NULL,"
        "generated_at TEXT NOT NULL,"
        "FOREIGN KEY(document_id) REFERENCES document_drafts(id) ON DELETE CASCADE)"
    )
    op.execute("CREATE INDEX ix_document_drafts_profile ON document_drafts(profile_id)")
    op.execute("CREATE INDEX ix_document_drafts_job ON document_drafts(job_id)")
    op.execute("CREATE INDEX ix_document_drafts_state ON document_drafts(profile_id, state)")
    op.execute("CREATE INDEX ix_document_claims_document ON document_claims(document_id)")
    op.execute("CREATE INDEX ix_document_diffs_document ON document_diffs(document_id)")
    op.execute("CREATE INDEX ix_document_exports_document ON document_exports(document_id)")
    op.execute("INSERT OR IGNORE INTO schema_migrations(version) VALUES(5)")


def downgrade() -> None:
    raise RuntimeError("Encrypted storage downgrades are intentionally unsupported")
