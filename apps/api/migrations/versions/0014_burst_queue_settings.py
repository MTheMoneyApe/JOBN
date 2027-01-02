"""Per-profile guardrails for the prioritized burst queue."""

from alembic import op

revision = "0014"
down_revision = "0013"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "CREATE TABLE burst_queue_settings("
        "profile_id TEXT PRIMARY KEY,"
        "min_match_score INTEGER NOT NULL DEFAULT 75 "
        "CHECK(min_match_score BETWEEN 0 AND 100),"
        "daily_limit INTEGER NOT NULL DEFAULT 20 CHECK(daily_limit BETWEEN 1 AND 100),"
        "excluded_companies_json TEXT NOT NULL DEFAULT '[]',"
        "updated_at TEXT NOT NULL,"
        "FOREIGN KEY(profile_id) REFERENCES profiles(profile_uuid) ON DELETE CASCADE)"
    )
    op.execute("INSERT OR IGNORE INTO schema_migrations(version) VALUES(14)")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS burst_queue_settings")
    op.execute("DELETE FROM schema_migrations WHERE version=14")
