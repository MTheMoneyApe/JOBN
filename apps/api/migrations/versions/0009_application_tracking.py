"""Post-submission pipeline stages, interview timeline, follow-ups, and encrypted notes."""

from alembic import op

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE applications ADD COLUMN pipeline_stage TEXT")
    op.execute("ALTER TABLE applications ADD COLUMN pipeline_stage_updated_at TEXT")
    op.execute(
        "UPDATE applications SET pipeline_stage='applied', "
        "pipeline_stage_updated_at=COALESCE(submitted_at, updated_at) "
        "WHERE state='submitted' AND pipeline_stage IS NULL"
    )
    op.execute(
        "CREATE TABLE application_stage_events("
        "id TEXT PRIMARY KEY,"
        "application_id TEXT NOT NULL,"
        "stage_name TEXT NOT NULL CHECK(stage_name IN ("
        "'applied','screening','interviewing','offer','rejected')),"
        "round_type TEXT,"
        "scheduled_at TEXT,"
        "completed_at TEXT,"
        "outcome TEXT CHECK(outcome IS NULL OR outcome IN ("
        "'pending','passed','failed','cancelled','no_show','offer','rejected','other')),"
        "created_at TEXT NOT NULL,"
        "updated_at TEXT NOT NULL,"
        "FOREIGN KEY(application_id) REFERENCES applications(id) ON DELETE CASCADE)"
    )
    op.execute(
        "CREATE TABLE application_follow_ups("
        "id TEXT PRIMARY KEY,"
        "application_id TEXT NOT NULL,"
        "due_at TEXT NOT NULL,"
        "summary TEXT NOT NULL,"
        "status TEXT NOT NULL DEFAULT 'pending' CHECK(status IN ("
        "'pending','completed','dismissed')),"
        "created_at TEXT NOT NULL,"
        "updated_at TEXT NOT NULL,"
        "completed_at TEXT,"
        "FOREIGN KEY(application_id) REFERENCES applications(id) ON DELETE CASCADE)"
    )
    op.execute(
        "CREATE TABLE application_notes("
        "id TEXT PRIMARY KEY,"
        "application_id TEXT NOT NULL,"
        "body TEXT NOT NULL,"
        "created_at TEXT NOT NULL,"
        "updated_at TEXT NOT NULL,"
        "FOREIGN KEY(application_id) REFERENCES applications(id) ON DELETE CASCADE)"
    )
    op.execute(
        "CREATE INDEX ix_applications_pipeline_stage "
        "ON applications(profile_id, pipeline_stage)"
    )
    op.execute(
        "CREATE INDEX ix_application_stage_events_application "
        "ON application_stage_events(application_id, created_at)"
    )
    op.execute(
        "CREATE INDEX ix_application_follow_ups_application "
        "ON application_follow_ups(application_id, status, due_at)"
    )
    op.execute(
        "CREATE INDEX ix_application_follow_ups_due "
        "ON application_follow_ups(status, due_at)"
    )
    op.execute(
        "CREATE INDEX ix_application_notes_application "
        "ON application_notes(application_id, created_at)"
    )
    op.execute("INSERT OR IGNORE INTO schema_migrations(version) VALUES(9)")


def downgrade() -> None:
    raise RuntimeError("Encrypted storage downgrades are intentionally unsupported")
