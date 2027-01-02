"""Daily quests, checkbox rules, and per-profile quest stats."""

from alembic import op

revision = "0013"
down_revision = "0012"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "CREATE TABLE checkbox_rules("
        "id TEXT PRIMARY KEY,"
        "profile_id TEXT NOT NULL,"
        "field_pattern TEXT NOT NULL,"
        "policy TEXT NOT NULL CHECK(policy IN ('auto_fill','ask_first','never_auto')),"
        "default_value INTEGER CHECK(default_value IN (0,1) OR default_value IS NULL),"
        "updated_at TEXT NOT NULL,"
        "UNIQUE(profile_id, field_pattern),"
        "FOREIGN KEY(profile_id) REFERENCES profiles(profile_uuid) ON DELETE CASCADE)"
    )
    op.execute(
        "CREATE TABLE daily_quests("
        "id TEXT PRIMARY KEY,"
        "profile_id TEXT NOT NULL,"
        "quest_date TEXT NOT NULL,"
        "quest_type TEXT NOT NULL,"
        "prompt_i18n_key TEXT NOT NULL,"
        "payload_json TEXT NOT NULL,"
        "status TEXT NOT NULL CHECK(status IN ('pending','completed','skipped')),"
        "xp_reward INTEGER NOT NULL DEFAULT 20,"
        "completed_at TEXT,"
        "UNIQUE(profile_id, quest_date, quest_type),"
        "FOREIGN KEY(profile_id) REFERENCES profiles(profile_uuid) ON DELETE CASCADE)"
    )
    op.execute(
        "CREATE TABLE profile_quest_stats("
        "profile_id TEXT PRIMARY KEY,"
        "xp_total INTEGER NOT NULL DEFAULT 0,"
        "streak_days INTEGER NOT NULL DEFAULT 0,"
        "last_quest_date TEXT,"
        "FOREIGN KEY(profile_id) REFERENCES profiles(profile_uuid) ON DELETE CASCADE)"
    )
    op.execute(
        "CREATE INDEX ix_checkbox_rules_profile ON checkbox_rules(profile_id, field_pattern)"
    )
    op.execute(
        "CREATE INDEX ix_daily_quests_profile_date ON daily_quests(profile_id, quest_date)"
    )
    op.execute("INSERT OR IGNORE INTO schema_migrations(version) VALUES(13)")


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_daily_quests_profile_date")
    op.execute("DROP INDEX IF EXISTS ix_checkbox_rules_profile")
    op.execute("DROP TABLE IF EXISTS profile_quest_stats")
    op.execute("DROP TABLE IF EXISTS daily_quests")
    op.execute("DROP TABLE IF EXISTS checkbox_rules")
    op.execute("DELETE FROM schema_migrations WHERE version=13")
