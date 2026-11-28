"""Local explainable matching, embeddings and evidence caches."""

from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "CREATE TABLE embedding_models("
        "id TEXT PRIMARY KEY,provider TEXT NOT NULL,model_name TEXT NOT NULL,model_digest TEXT NOT NULL,"
        "dimensions INTEGER NOT NULL CHECK(dimensions>0),kind TEXT NOT NULL,created_at TEXT NOT NULL,"
        "last_verified_at TEXT NOT NULL,UNIQUE(provider,model_name,model_digest,dimensions,kind))"
    )
    op.execute(
        "CREATE TABLE profile_embeddings("
        "id TEXT PRIMARY KEY,profile_id TEXT NOT NULL,embedding_model_id TEXT NOT NULL,content_hash TEXT NOT NULL,"
        "dimensions INTEGER NOT NULL CHECK(dimensions>0),embedding BLOB NOT NULL,created_at TEXT NOT NULL,"
        "FOREIGN KEY(profile_id) REFERENCES profiles(profile_uuid) ON DELETE CASCADE,"
        "FOREIGN KEY(embedding_model_id) REFERENCES embedding_models(id) ON DELETE CASCADE,"
        "UNIQUE(profile_id,embedding_model_id,content_hash))"
    )
    op.execute(
        "CREATE TABLE job_embeddings("
        "id TEXT PRIMARY KEY,job_id TEXT NOT NULL,embedding_model_id TEXT NOT NULL,content_hash TEXT NOT NULL,"
        "dimensions INTEGER NOT NULL CHECK(dimensions>0),embedding BLOB NOT NULL,created_at TEXT NOT NULL,"
        "FOREIGN KEY(job_id) REFERENCES jobs(id) ON DELETE CASCADE,"
        "FOREIGN KEY(embedding_model_id) REFERENCES embedding_models(id) ON DELETE CASCADE,"
        "UNIQUE(job_id,embedding_model_id,content_hash))"
    )
    op.execute(
        "CREATE TABLE job_requirement_analyses("
        "id TEXT PRIMARY KEY,job_id TEXT NOT NULL,job_content_hash TEXT NOT NULL,analyzer_identity TEXT NOT NULL,"
        "required_skills_json TEXT NOT NULL,preferred_skills_json TEXT NOT NULL,minimum_experience_years REAL,"
        "evidence_json TEXT NOT NULL,created_at TEXT NOT NULL,"
        "FOREIGN KEY(job_id) REFERENCES jobs(id) ON DELETE CASCADE,"
        "UNIQUE(job_id,job_content_hash,analyzer_identity))"
    )
    op.execute(
        "CREATE TABLE job_matches("
        "id TEXT PRIMARY KEY,profile_id TEXT NOT NULL,job_id TEXT NOT NULL,score REAL NOT NULL,"
        "semantic_score REAL,skills_score REAL,experience_score REAL,preferences_score REAL,"
        "evidence_coverage REAL NOT NULL,eligibility_state TEXT NOT NULL "
        "CHECK(eligibility_state IN ('eligible','blocked','needs_review')),"
        "hard_constraints_json TEXT NOT NULL,matched_skills_json TEXT NOT NULL,skill_gaps_json TEXT NOT NULL,"
        "unknowns_json TEXT NOT NULL,explanation_json TEXT NOT NULL,profile_content_hash TEXT NOT NULL,"
        "job_content_hash TEXT NOT NULL,embedding_model_identity TEXT NOT NULL,algorithm_version TEXT NOT NULL,"
        "computed_at TEXT NOT NULL,FOREIGN KEY(profile_id) REFERENCES profiles(profile_uuid) ON DELETE CASCADE,"
        "FOREIGN KEY(job_id) REFERENCES jobs(id) ON DELETE CASCADE,"
        "UNIQUE(profile_id,job_id,profile_content_hash,job_content_hash,embedding_model_identity,algorithm_version))"
    )
    op.execute("CREATE INDEX ix_profile_embeddings_profile ON profile_embeddings(profile_id)")
    op.execute("CREATE INDEX ix_job_embeddings_job ON job_embeddings(job_id)")
    op.execute("CREATE INDEX ix_job_matches_profile_score ON job_matches(profile_id,score DESC)")
    op.execute("CREATE INDEX ix_job_matches_job ON job_matches(job_id)")
    op.execute("INSERT OR IGNORE INTO schema_migrations(version) VALUES(4)")


def downgrade() -> None:
    raise RuntimeError("Encrypted storage downgrades are intentionally unsupported")
