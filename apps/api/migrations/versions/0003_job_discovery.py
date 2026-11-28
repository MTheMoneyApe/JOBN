"""Live job sources, normalized jobs, provenance and sync runs."""

from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "CREATE TABLE job_sources("
        "id TEXT PRIMARY KEY, source_type TEXT NOT NULL, label TEXT NOT NULL, source_identifier TEXT NOT NULL, "
        "base_url TEXT, enabled INTEGER NOT NULL DEFAULT 1, configuration_json TEXT NOT NULL DEFAULT '{}', "
        "last_sync_at TEXT, last_success_at TEXT, last_error TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL, "
        "UNIQUE(source_type, source_identifier))"
    )
    op.execute(
        "CREATE TABLE jobs("
        "id TEXT PRIMARY KEY, title TEXT NOT NULL, company TEXT NOT NULL, description TEXT, location TEXT, country TEXT, "
        "workplace_type TEXT, employment_type TEXT, department TEXT, compensation_min REAL, compensation_max REAL, "
        "currency TEXT, compensation_text TEXT, public_job_url TEXT, application_url TEXT, published_at TEXT, "
        "source_updated_at TEXT, deadline TEXT, first_seen TEXT NOT NULL, last_seen TEXT NOT NULL, last_verified TEXT NOT NULL, "
        "status TEXT NOT NULL CHECK(status IN ('open','closed','unknown')), content_hash TEXT NOT NULL, "
        "provenance_state TEXT NOT NULL, deduplication_reason TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL)"
    )
    op.execute(
        "CREATE TABLE job_source_refs("
        "id TEXT PRIMARY KEY, job_id TEXT NOT NULL, source_id TEXT NOT NULL, external_job_id TEXT NOT NULL, "
        "external_url TEXT, payload_hash TEXT NOT NULL, first_observed TEXT NOT NULL, last_observed TEXT NOT NULL, "
        "verified_at TEXT NOT NULL, is_active INTEGER NOT NULL DEFAULT 1, "
        "FOREIGN KEY(job_id) REFERENCES jobs(id) ON DELETE CASCADE, "
        "FOREIGN KEY(source_id) REFERENCES job_sources(id) ON DELETE CASCADE, UNIQUE(source_id, external_job_id))"
    )
    op.execute(
        "CREATE TABLE job_sync_runs("
        "id TEXT PRIMARY KEY, source_id TEXT, started_at TEXT NOT NULL, ended_at TEXT, fetched INTEGER NOT NULL DEFAULT 0, "
        "inserted INTEGER NOT NULL DEFAULT 0, updated INTEGER NOT NULL DEFAULT 0, deduplicated INTEGER NOT NULL DEFAULT 0, "
        "rejected INTEGER NOT NULL DEFAULT 0, errors INTEGER NOT NULL DEFAULT 0, status TEXT NOT NULL, error_message TEXT, "
        "FOREIGN KEY(source_id) REFERENCES job_sources(id) ON DELETE SET NULL)"
    )
    op.execute("CREATE INDEX ix_jobs_status_seen ON jobs(status,last_seen)")
    op.execute("CREATE INDEX ix_jobs_company_title ON jobs(company,title)")
    op.execute("CREATE INDEX ix_job_refs_job ON job_source_refs(job_id)")
    op.execute("CREATE INDEX ix_sync_runs_source ON job_sync_runs(source_id,started_at)")
    op.execute("INSERT OR IGNORE INTO schema_migrations(version) VALUES(3)")


def downgrade() -> None:
    raise RuntimeError("Encrypted storage downgrades are intentionally unsupported")
