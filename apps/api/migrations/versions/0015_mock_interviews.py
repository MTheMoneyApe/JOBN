"""Local, turn-based mock interview sessions and their evaluated turns."""

from alembic import op

revision = "0015"
down_revision = "0014"
branch_labels = None
depends_on = None


def _score(column: str) -> str:
    return f"{column} INTEGER CHECK({column} IS NULL OR {column} BETWEEN 0 AND 100),"


def upgrade() -> None:
    op.execute(
        "CREATE TABLE mock_interview_sessions("
        "id TEXT PRIMARY KEY,"
        "profile_id TEXT NOT NULL,"
        "application_id TEXT NOT NULL,"
        "job_id TEXT NOT NULL,"
        "locale TEXT NOT NULL CHECK(locale IN ('es','en')),"
        "status TEXT NOT NULL DEFAULT 'in_progress' "
        "CHECK(status IN ('in_progress','completed')),"
        "total_questions INTEGER NOT NULL CHECK(total_questions BETWEEN 5 AND 7),"
        "current_index INTEGER NOT NULL DEFAULT 0 "
        "CHECK(current_index BETWEEN 0 AND total_questions),"
        + _score("overall_score")
        + "summary_json TEXT,"
        "created_at TEXT NOT NULL,"
        "completed_at TEXT,"
        "UNIQUE(id, profile_id),"
        "FOREIGN KEY(profile_id) REFERENCES profiles(profile_uuid) ON DELETE CASCADE,"
        "FOREIGN KEY(application_id) REFERENCES applications(id) ON DELETE CASCADE,"
        "FOREIGN KEY(job_id) REFERENCES jobs(id) ON DELETE CASCADE)"
    )
    op.execute(
        "CREATE INDEX ix_mock_interview_sessions_app "
        "ON mock_interview_sessions(profile_id, application_id, created_at DESC)"
    )
    op.execute(
        "CREATE TABLE mock_interview_turns("
        "id TEXT PRIMARY KEY,"
        "session_id TEXT NOT NULL,"
        "profile_id TEXT NOT NULL,"
        "turn_index INTEGER NOT NULL CHECK(turn_index >= 0),"
        "category TEXT NOT NULL CHECK(category IN "
        "('role_fit','gap_probe','evidence_metric','behavioral','closing')),"
        "question_text TEXT NOT NULL,"
        "expected_focus_json TEXT NOT NULL DEFAULT '{}',"
        "user_answer TEXT,"
        + _score("score_clarity")
        + _score("score_evidence")
        + _score("score_alignment")
        + _score("turn_score")
        + "feedback_json TEXT,"
        "answered_at TEXT,"
        "UNIQUE(session_id, turn_index),"
        "FOREIGN KEY(session_id, profile_id) "
        "REFERENCES mock_interview_sessions(id, profile_id) ON DELETE CASCADE,"
        "FOREIGN KEY(profile_id) REFERENCES profiles(profile_uuid) ON DELETE CASCADE)"
    )
    op.execute("INSERT OR IGNORE INTO schema_migrations(version) VALUES(15)")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS mock_interview_turns")
    op.execute("DROP TABLE IF EXISTS mock_interview_sessions")
    op.execute("DELETE FROM schema_migrations WHERE version=15")
