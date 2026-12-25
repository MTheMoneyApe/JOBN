"""Encrypted career-agent threads, messages, and user-owned memories."""

from alembic import op

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "CREATE TABLE career_agent_threads("
        "id TEXT PRIMARY KEY,"
        "profile_id TEXT NOT NULL,"
        "title TEXT NOT NULL,"
        "created_at TEXT NOT NULL,"
        "updated_at TEXT NOT NULL,"
        "FOREIGN KEY(profile_id) REFERENCES profiles(profile_uuid) ON DELETE CASCADE)"
    )
    op.execute(
        "CREATE TABLE career_agent_messages("
        "id TEXT PRIMARY KEY,"
        "thread_id TEXT NOT NULL,"
        "role TEXT NOT NULL CHECK(role IN ('user','assistant','system')),"
        "content TEXT NOT NULL,"
        "generation_mode TEXT CHECK("
        "generation_mode IS NULL OR generation_mode IN ("
        "'deterministic','assisted','deterministic_fallback')),"
        "grounded_sources_json TEXT NOT NULL DEFAULT '[]',"
        "created_at TEXT NOT NULL,"
        "FOREIGN KEY(thread_id) REFERENCES career_agent_threads(id) ON DELETE CASCADE)"
    )
    op.execute(
        "CREATE TABLE career_agent_memories("
        "id TEXT PRIMARY KEY,"
        "profile_id TEXT NOT NULL,"
        "category TEXT NOT NULL,"
        "key TEXT NOT NULL,"
        "value TEXT NOT NULL,"
        "source TEXT NOT NULL,"
        "created_at TEXT NOT NULL,"
        "updated_at TEXT NOT NULL,"
        "FOREIGN KEY(profile_id) REFERENCES profiles(profile_uuid) ON DELETE CASCADE,"
        "UNIQUE(profile_id, category, key))"
    )
    op.execute(
        "CREATE INDEX ix_career_agent_threads_profile "
        "ON career_agent_threads(profile_id, updated_at DESC)"
    )
    op.execute(
        "CREATE INDEX ix_career_agent_messages_thread "
        "ON career_agent_messages(thread_id, created_at)"
    )
    op.execute(
        "CREATE INDEX ix_career_agent_memories_profile "
        "ON career_agent_memories(profile_id, category, key)"
    )
    op.execute("INSERT OR IGNORE INTO schema_migrations(version) VALUES(10)")


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_career_agent_memories_profile")
    op.execute("DROP INDEX IF EXISTS ix_career_agent_messages_thread")
    op.execute("DROP INDEX IF EXISTS ix_career_agent_threads_profile")
    op.execute("DROP TABLE IF EXISTS career_agent_messages")
    op.execute("DROP TABLE IF EXISTS career_agent_memories")
    op.execute("DROP TABLE IF EXISTS career_agent_threads")
    op.execute("DELETE FROM schema_migrations WHERE version=10")
