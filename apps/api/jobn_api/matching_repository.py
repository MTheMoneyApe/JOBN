import json
import uuid
from datetime import UTC, datetime

import numpy as np

from .matching_models import (
    CandidateSnapshot,
    EvidenceState,
    JobSnapshot,
    MatchResult,
    PreferenceSnapshot,
    RequirementAnalysis,
)
from .repository import NotFoundError
from .storage import EncryptedStorage, encode_vector


def now() -> str:
    return datetime.now(UTC).isoformat()


class MatchingRepository:
    def __init__(self, storage: EncryptedStorage):
        self.storage = storage

    def candidate(self, profile_id: str) -> CandidateSnapshot:
        with self.storage.transaction() as connection:
            row = connection.execute(
                "SELECT data_json FROM profiles WHERE profile_uuid=?", (profile_id,)
            ).fetchone()
            facts = connection.execute(
                "SELECT fact_type,value_json,source_excerpt FROM resume_facts "
                "WHERE profile_id=? AND review_state='confirmed' ORDER BY id",
                (profile_id,),
            ).fetchall()
        if row is None:
            raise NotFoundError("Profile not found")
        data = json.loads(row["data_json"])
        allowed = set(CandidateSnapshot.model_fields) - {"profile_id", "confirmed_facts"}
        return CandidateSnapshot(
            profile_id=profile_id,
            **{key: data.get(key) for key in allowed if data.get(key) is not None},
            confirmed_facts=[
                {
                    "fact_type": item["fact_type"],
                    "value": json.loads(item["value_json"]),
                    "source_excerpt": item["source_excerpt"],
                }
                for item in facts
            ],
        )

    def preferences(self, profile_id: str) -> PreferenceSnapshot:
        with self.storage.transaction() as connection:
            row = connection.execute(
                "SELECT data_json FROM preferences WHERE profile_id=?", (profile_id,)
            ).fetchone()
        if row is None:
            return PreferenceSnapshot()
        data = json.loads(row["data_json"])
        return PreferenceSnapshot(
            **{key: data.get(key) for key in PreferenceSnapshot.model_fields if data.get(key) is not None}
        )

    def jobs(self, *, limit: int = 100, open_only: bool = True) -> list[JobSnapshot]:
        if not 1 <= limit <= 100:
            raise ValueError("Matching batch limit must be between 1 and 100")
        where = "WHERE status='open'" if open_only else ""
        with self.storage.transaction() as connection:
            rows = connection.execute(
                f"SELECT * FROM jobs {where} ORDER BY last_verified DESC LIMIT ?", (limit,)
            ).fetchall()
        return [JobSnapshot(**{key: row[key] for key in JobSnapshot.model_fields}) for row in rows]

    def embedding_model(
        self, provider: str, name: str, digest: str, dimensions: int, kind: str = "text"
    ) -> str:
        with self.storage.transaction() as connection:
            row = connection.execute(
                "SELECT id FROM embedding_models WHERE provider=? AND model_name=? "
                "AND model_digest=? AND dimensions=? AND kind=?",
                (provider, name, digest, dimensions, kind),
            ).fetchone()
            if row:
                connection.execute(
                    "UPDATE embedding_models SET last_verified_at=? WHERE id=?", (now(), row["id"])
                )
                return row["id"]
            model_id, timestamp = str(uuid.uuid4()), now()
            connection.execute(
                "INSERT INTO embedding_models VALUES(?,?,?,?,?,?,?,?)",
                (model_id, provider, name, digest, dimensions, kind, timestamp, timestamp),
            )
            return model_id

    def cached_embedding(
        self, table: str, entity_column: str, entity_id: str, model_id: str, hash_value: str
    ) -> list[float] | None:
        if (table, entity_column) not in {
            ("profile_embeddings", "profile_id"),
            ("job_embeddings", "job_id"),
        }:
            raise ValueError("Invalid embedding cache target")
        with self.storage.transaction() as connection:
            row = connection.execute(
                f"SELECT dimensions,embedding FROM {table} WHERE {entity_column}=? "
                "AND embedding_model_id=? AND content_hash=?",
                (entity_id, model_id, hash_value),
            ).fetchone()
        if row is None:
            return None
        expected_bytes = row["dimensions"] * np.dtype("<f4").itemsize
        if len(row["embedding"]) != expected_bytes:
            raise ValueError("Corrupted embedding BLOB")
        vector = np.frombuffer(row["embedding"], dtype="<f4")
        if not np.isfinite(vector).all():
            raise ValueError("Corrupted embedding contains non-finite values")
        return vector.astype(float).tolist()

    def cached_embedding_identity(
        self,
        table: str,
        entity_column: str,
        entity_id: str,
        provider: str,
        name: str,
        digest: str,
        hash_value: str,
    ) -> tuple[str, list[float]] | None:
        if (table, entity_column) not in {
            ("profile_embeddings", "profile_id"),
            ("job_embeddings", "job_id"),
        }:
            raise ValueError("Invalid embedding cache target")
        with self.storage.transaction() as connection:
            row = connection.execute(
                f"SELECT e.embedding_model_id,e.dimensions,e.embedding FROM {table} e "
                "JOIN embedding_models m ON m.id=e.embedding_model_id "
                f"WHERE e.{entity_column}=? AND e.content_hash=? AND m.provider=? "
                "AND m.model_name=? AND m.model_digest=? LIMIT 1",
                (entity_id, hash_value, provider, name, digest),
            ).fetchone()
        if row is None:
            return None
        if len(row["embedding"]) != row["dimensions"] * np.dtype("<f4").itemsize:
            raise ValueError("Corrupted embedding BLOB")
        vector = np.frombuffer(row["embedding"], dtype="<f4")
        if not np.isfinite(vector).all():
            raise ValueError("Corrupted embedding contains non-finite values")
        return row["embedding_model_id"], vector.astype(float).tolist()

    def store_embedding(
        self,
        table: str,
        entity_column: str,
        entity_id: str,
        model_id: str,
        hash_value: str,
        vector: list[float],
    ) -> None:
        if (table, entity_column) not in {
            ("profile_embeddings", "profile_id"),
            ("job_embeddings", "job_id"),
        }:
            raise ValueError("Invalid embedding cache target")
        if not vector or not np.isfinite(np.asarray(vector, dtype=np.float32)).all():
            raise ValueError("Embedding must contain finite values")
        with self.storage.transaction() as connection:
            connection.execute(
                f"INSERT OR REPLACE INTO {table}"
                f"(id,{entity_column},embedding_model_id,content_hash,dimensions,embedding,created_at)"
                " VALUES(?,?,?,?,?,?,?)",
                (
                    str(uuid.uuid4()),
                    entity_id,
                    model_id,
                    hash_value,
                    len(vector),
                    encode_vector(np.asarray(vector, dtype=np.float32)),
                    now(),
                ),
            )

    def save_analysis(
        self, job_id: str, job_hash: str, analysis: RequirementAnalysis
    ) -> None:
        with self.storage.transaction() as connection:
            connection.execute(
                "INSERT OR REPLACE INTO job_requirement_analyses VALUES(?,?,?,?,?,?,?,?,?)",
                (
                    str(uuid.uuid4()),
                    job_id,
                    job_hash,
                    analysis.analyzer_identity,
                    json.dumps(analysis.required_skills),
                    json.dumps(analysis.preferred_skills),
                    analysis.minimum_experience_years,
                    json.dumps([item.model_dump() for item in analysis.evidence]),
                    now(),
                ),
            )

    def save_match(self, result: MatchResult) -> None:
        with self.storage.transaction() as connection:
            connection.execute(
                "INSERT OR REPLACE INTO job_matches("
                "id,profile_id,job_id,score,semantic_score,skills_score,experience_score,"
                "preferences_score,evidence_coverage,eligibility_state,hard_constraints_json,"
                "matched_skills_json,skill_gaps_json,unknowns_json,explanation_json,"
                "profile_content_hash,job_content_hash,embedding_model_identity,algorithm_version,"
                "computed_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    str(uuid.uuid4()),
                    result.profile_id,
                    result.job_id,
                    result.score,
                    result.semantic.score if result.semantic.state == EvidenceState.available else None,
                    result.skills.score if result.skills.state == EvidenceState.available else None,
                    result.experience.score if result.experience.state == EvidenceState.available else None,
                    result.preferences.score
                    if result.preferences.state == EvidenceState.available
                    else None,
                    result.evidence_coverage,
                    result.eligibility_state,
                    json.dumps(
                        {key: value.model_dump(mode="json") for key, value in result.hard_constraints.items()}
                    ),
                    json.dumps(result.matched_skills),
                    json.dumps(result.skill_gaps),
                    json.dumps(result.unknowns),
                    json.dumps(result.explanation),
                    result.profile_content_hash,
                    result.job_content_hash,
                    result.embedding_model_identity or "deterministic",
                    result.algorithm_version,
                    now(),
                ),
            )

    def list_matches(
        self,
        profile_id: str,
        *,
        minimum_score: float = 0,
        eligibility: str | None = None,
        minimum_coverage: float = 0,
        open_only: bool = True,
    ) -> list[dict]:
        clauses = ["m.profile_id=?", "m.score>=?", "m.evidence_coverage>=?"]
        params: list = [profile_id, minimum_score, minimum_coverage]
        if eligibility:
            clauses.append("m.eligibility_state=?")
            params.append(eligibility)
        if open_only:
            clauses.append("j.status='open'")
        with self.storage.transaction() as connection:
            rows = connection.execute(
                "SELECT m.*,j.title,j.company,j.provenance_state,j.public_job_url "
                "FROM job_matches m JOIN jobs j ON j.id=m.job_id WHERE "
                + " AND ".join(clauses)
                + " ORDER BY m.score DESC,m.evidence_coverage DESC",
                params,
            ).fetchall()
        return [dict(row) for row in rows]

    def get_match(self, profile_id: str, job_id: str) -> dict:
        with self.storage.transaction() as connection:
            row = connection.execute(
                "SELECT m.*,j.title,j.company,j.provenance_state,j.public_job_url "
                "FROM job_matches m JOIN jobs j ON j.id=m.job_id "
                "WHERE m.profile_id=? AND m.job_id=? ORDER BY m.computed_at DESC LIMIT 1",
                (profile_id, job_id),
            ).fetchone()
        if row is None:
            raise NotFoundError("Job match not found")
        return dict(row)
