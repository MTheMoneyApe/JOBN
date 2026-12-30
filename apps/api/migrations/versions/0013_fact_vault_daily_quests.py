"""Fact Vault (profile_facts), checkbox traffic-light rules, and daily quests."""

from alembic import op

revision = "0013"
down_revision = "0012"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "CREATE TABLE profile_facts("
        "id TEXT PRIMARY KEY,"
        "profile_id TEXT NOT NULL,"
        "fact_key TEXT NOT NULL,"
        "fact_value TEXT NOT NULL,"
        "status TEXT NOT NULL CHECK(status IN ('confirmed','needs_review')),"
        "source TEXT NOT NULL CHECK(source IN ('cv','quest','user_edit')),"
        "category TEXT NOT NULL DEFAULT 'general',"
        "created_at TEXT NOT NULL,"
        "updated_at TEXT NOT NULL,"
        "UNIQUE(profile_id, fact_key))"
    )
    op.execute(
        "CREATE INDEX ix_profile_facts_profile "
        "ON profile_facts(profile_id, updated_at DESC)"
    )

    op.execute(
        "CREATE TABLE checkbox_rules("
        "id TEXT PRIMARY KEY,"
        "profile_id TEXT NOT NULL,"
        "field_pattern TEXT NOT NULL,"
        "policy TEXT NOT NULL CHECK(policy IN ('auto_fill','ask_first','never_auto')),"
        "default_value TEXT,"
        "fact_key TEXT,"
        "label TEXT,"
        "created_at TEXT NOT NULL,"
        "updated_at TEXT NOT NULL,"
        "UNIQUE(profile_id, field_pattern))"
    )
    op.execute(
        "CREATE INDEX ix_checkbox_rules_profile "
        "ON checkbox_rules(profile_id, field_pattern)"
    )

    op.execute(
        "CREATE TABLE daily_quests("
        "id TEXT PRIMARY KEY,"
        "profile_id TEXT NOT NULL,"
        "quest_date TEXT NOT NULL,"
        "quest_type TEXT NOT NULL CHECK(quest_type IN ("
        "'evidence_metric','checkbox_pref','salary_bounds','objection_drill','availability_notice')),"
        "fact_key TEXT NOT NULL,"
        "title_es TEXT NOT NULL,"
        "title_en TEXT NOT NULL,"
        "prompt_es TEXT NOT NULL,"
        "prompt_en TEXT NOT NULL,"
        "input_kind TEXT NOT NULL CHECK(input_kind IN ('text','boolean','select')),"
        "xp_reward INTEGER NOT NULL DEFAULT 20,"
        "status TEXT NOT NULL CHECK(status IN ('pending','completed','skipped')),"
        "answer_value TEXT,"
        "completed_at TEXT,"
        "created_at TEXT NOT NULL,"
        "updated_at TEXT NOT NULL,"
        "UNIQUE(profile_id, quest_date, fact_key))"
    )
    op.execute(
        "CREATE INDEX ix_daily_quests_profile_date "
        "ON daily_quests(profile_id, quest_date, status)"
    )

    op.execute(
        "CREATE TABLE profile_quest_stats("
        "profile_id TEXT PRIMARY KEY,"
        "total_xp INTEGER NOT NULL DEFAULT 0,"
        "streak_days INTEGER NOT NULL DEFAULT 0,"
        "completed_count INTEGER NOT NULL DEFAULT 0,"
        "last_completed_date TEXT,"
        "updated_at TEXT NOT NULL)"
    )

    op.execute("INSERT OR IGNORE INTO schema_migrations(version) VALUES(13)")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS profile_quest_stats")
    op.execute("DROP INDEX IF EXISTS ix_daily_quests_profile_date")
    op.execute("DROP TABLE IF EXISTS daily_quests")
    op.execute("DROP INDEX IF EXISTS ix_checkbox_rules_profile")
    op.execute("DROP TABLE IF EXISTS checkbox_rules")
    op.execute("DROP INDEX IF EXISTS ix_profile_facts_profile")
    op.execute("DROP TABLE IF EXISTS profile_facts")
    op.execute("DELETE FROM schema_migrations WHERE version=13")
