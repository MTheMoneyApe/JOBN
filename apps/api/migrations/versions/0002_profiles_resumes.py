"""Professional profiles, resumes, facts, preferences, and skills."""

from alembic import op
from sqlalchemy import inspect

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def _columns(table: str) -> set[str]:
    return {column["name"] for column in inspect(op.get_bind()).get_columns(table)}


def upgrade() -> None:
    profile_columns = _columns("profiles")
    additions = {
        "profile_uuid": "TEXT",
        "data_json": "TEXT",
        "created_at": "TEXT",
        "updated_at": "TEXT",
    }
    for name, sql_type in additions.items():
        if name not in profile_columns:
            op.execute(f"ALTER TABLE profiles ADD COLUMN {name} {sql_type}")
    op.execute("CREATE UNIQUE INDEX IF NOT EXISTS ix_profiles_uuid ON profiles(profile_uuid)")
    op.execute(
        "CREATE TABLE IF NOT EXISTS preferences("
        "profile_id TEXT PRIMARY KEY, data_json TEXT NOT NULL, created_at TEXT NOT NULL, "
        "updated_at TEXT NOT NULL, FOREIGN KEY(profile_id) REFERENCES profiles(profile_uuid) ON DELETE CASCADE)"
    )
    op.execute(
        "CREATE TABLE IF NOT EXISTS master_resumes("
        "id TEXT PRIMARY KEY, profile_id TEXT NOT NULL, file_name TEXT NOT NULL, media_type TEXT NOT NULL, "
        "sha256 TEXT NOT NULL, original BLOB NOT NULL, extracted_text TEXT NOT NULL, extractable INTEGER NOT NULL, "
        "is_active INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL, updated_at TEXT NOT NULL, "
        "FOREIGN KEY(profile_id) REFERENCES profiles(profile_uuid) ON DELETE CASCADE, "
        "UNIQUE(profile_id, sha256))"
    )
    op.execute(
        "CREATE TABLE IF NOT EXISTS resume_facts("
        "id TEXT PRIMARY KEY, profile_id TEXT NOT NULL, fact_type TEXT NOT NULL, value_json TEXT NOT NULL, "
        "source_resume_id TEXT, source_excerpt TEXT, source_locator TEXT, source_content_hash TEXT, "
        "extraction_method TEXT NOT NULL, review_state TEXT NOT NULL CHECK(review_state IN ('pending','confirmed','rejected')), "
        "created_at TEXT NOT NULL, updated_at TEXT NOT NULL, "
        "FOREIGN KEY(profile_id) REFERENCES profiles(profile_uuid) ON DELETE CASCADE, "
        "FOREIGN KEY(source_resume_id) REFERENCES master_resumes(id) ON DELETE SET NULL)"
    )
    op.execute(
        "CREATE TABLE IF NOT EXISTS profile_skills("
        "id TEXT PRIMARY KEY, profile_id TEXT NOT NULL, name TEXT NOT NULL, kind TEXT NOT NULL, created_at TEXT NOT NULL, "
        "FOREIGN KEY(profile_id) REFERENCES profiles(profile_uuid) ON DELETE CASCADE, UNIQUE(profile_id, name, kind))"
    )
    op.execute("CREATE INDEX IF NOT EXISTS ix_resumes_profile ON master_resumes(profile_id)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_facts_profile ON resume_facts(profile_id)")
    op.execute("INSERT OR IGNORE INTO schema_migrations(version) VALUES(2)")


def downgrade() -> None:
    raise RuntimeError("Encrypted storage downgrades are intentionally unsupported")
