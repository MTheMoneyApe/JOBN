"""Opt-in per-source scheduled job sync metadata."""

from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "ALTER TABLE job_sources ADD COLUMN sync_interval_minutes INTEGER NOT NULL DEFAULT 0"
    )
    op.execute("ALTER TABLE job_sources ADD COLUMN last_scheduled_sync_at TEXT")
    op.execute("ALTER TABLE job_sources ADD COLUMN last_scheduled_status TEXT")
    op.execute("ALTER TABLE job_sources ADD COLUMN last_scheduled_error TEXT")
    op.execute("INSERT OR IGNORE INTO schema_migrations(version) VALUES(7)")


def downgrade() -> None:
    raise RuntimeError("Encrypted storage downgrades are intentionally unsupported")
