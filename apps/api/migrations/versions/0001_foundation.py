"""Foundation encrypted storage schema."""

from alembic import op
from sqlalchemy import inspect

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    connection = op.get_bind()
    tables = set(inspect(connection).get_table_names())
    if "schema_migrations" not in tables:
        op.execute("CREATE TABLE schema_migrations(version INTEGER PRIMARY KEY)")
    if "profiles" not in tables:
        op.execute("CREATE TABLE profiles(id INTEGER PRIMARY KEY, payload BLOB NOT NULL)")
    if "vectors" not in tables:
        op.execute(
            "CREATE TABLE vectors(id INTEGER PRIMARY KEY, profile_id INTEGER NOT NULL, "
            "dimensions INTEGER NOT NULL, embedding BLOB NOT NULL, "
            "FOREIGN KEY(profile_id) REFERENCES profiles(id) ON DELETE CASCADE)"
        )
    op.execute("INSERT OR IGNORE INTO schema_migrations(version) VALUES(1)")


def downgrade() -> None:
    raise RuntimeError("Encrypted storage downgrades are intentionally unsupported")
