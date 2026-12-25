"""Match input fingerprints for staleness detection."""

from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "ALTER TABLE job_matches ADD COLUMN preferences_content_hash TEXT NOT NULL DEFAULT ''"
    )
    op.execute("ALTER TABLE job_matches ADD COLUMN input_fingerprint TEXT NOT NULL DEFAULT ''")
    op.execute(
        "CREATE INDEX ix_job_matches_profile_job_computed "
        "ON job_matches(profile_id, job_id, computed_at DESC)"
    )
    op.execute("INSERT OR IGNORE INTO schema_migrations(version) VALUES(8)")


def downgrade() -> None:
    raise RuntimeError("Encrypted storage downgrades are intentionally unsupported")
