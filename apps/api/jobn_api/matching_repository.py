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
from .matching_representation import (
    candidate_text,
    content_hash,
    input_fingerprint,
    job_text,
)
from .repository import NotFoundError
from .storage import EncryptedStorage, encode_vector

ALGORITHM_VERSION = "m08-c1"
MATCH_SORTS = {
    "score_desc": "m.score DESC, m.evidence_coverage DESC, m.computed_at DESC",
    "coverage_desc": "m.evidence_coverage DESC, m.score DESC, m.computed_at DESC",
    "newest": "m.computed_at DESC, m.score DESC",
}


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
        return self._job_snapshots(limit=limit, open_only=open_only)

    def _job_snapshots(
        self, *, limit: int | None = None, open_only: bool = True, job_ids: list[str] | None = None
    ) -> list[JobSnapshot]:
        clauses: list[str] = []
        params: list = []
        if open_only:
            clauses.append("status='open'")
        if job_ids is not None:
            if not job_ids:
                return []
            placeholders = ",".join("?" for _ in job_ids)
            clauses.append(f"id IN ({placeholders})")
            params.extend(job_ids)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        sql = f"SELECT * FROM jobs {where} ORDER BY last_verified DESC"
        if limit is not None:
            sql += " LIMIT ?"
            params.append(limit)
        with self.storage.transaction() as connection:
            rows = connection.execute(sql, params).fetchall()
        return [JobSnapshot(**{key: row[key] for key in JobSnapshot.model_fields}) for row in rows]

    def job_snapshot(self, job_id: str) -> JobSnapshot:
        jobs = self._job_snapshots(open_only=False, job_ids=[job_id])
        if not jobs:
            raise NotFoundError("Job not found")
        return jobs[0]

    def preferences_content_hash(self, profile_id: str) -> str:
        with self.storage.transaction() as connection:
            row = connection.execute(
                "SELECT data_json FROM preferences WHERE profile_id=?", (profile_id,)
            ).fetchone()
        data = json.loads(row["data_json"]) if row else {}
        canonical = json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        return content_hash(canonical[:40_000])

    def current_hashes(self, profile_id: str) -> tuple[str, str]:
        candidate = self.candidate(profile_id)
        return (
            content_hash(candidate_text(candidate)),
            self.preferences_content_hash(profile_id),
        )

    def current_fingerprint(self, profile_id: str, job: JobSnapshot) -> str:
        profile_hash, preferences_hash = self.current_hashes(profile_id)
        return input_fingerprint(
            profile_hash,
            content_hash(job_text(job)),
            preferences_hash,
            ALGORITHM_VERSION,
        )

    def latest_match_row(self, profile_id: str, job_id: str) -> dict | None:
        with self.storage.transaction() as connection:
            row = connection.execute(
                "SELECT * FROM job_matches WHERE profile_id=? AND job_id=? "
                "ORDER BY computed_at DESC, rowid DESC LIMIT 1",
                (profile_id, job_id),
            ).fetchone()
        return dict(row) if row else None

    def match_is_stale(self, profile_id: str, job: JobSnapshot, match_row: dict | None) -> tuple[bool, list[str]]:
        if match_row is None:
            return True, ["unmatched"]
        reasons: list[str] = []
        profile_hash, preferences_hash = self.current_hashes(profile_id)
        job_hash = content_hash(job_text(job))
        fingerprint = input_fingerprint(
            profile_hash, job_hash, preferences_hash, ALGORITHM_VERSION
        )
        if match_row.get("profile_content_hash") != profile_hash:
            reasons.append("profile_or_evidence_changed")
        stored_preferences = match_row.get("preferences_content_hash") or ""
        if stored_preferences != preferences_hash:
            reasons.append("preferences_changed")
        if match_row.get("job_content_hash") != job_hash:
            reasons.append("job_changed")
        stored_fingerprint = match_row.get("input_fingerprint") or ""
        if stored_fingerprint and stored_fingerprint != fingerprint:
            if "profile_or_evidence_changed" not in reasons and "preferences_changed" not in reasons and "job_changed" not in reasons:
                reasons.append("input_fingerprint_changed")
        elif not stored_fingerprint:
            reasons.append("missing_fingerprint")
        if match_row.get("algorithm_version") != ALGORITHM_VERSION:
            reasons.append("algorithm_changed")
        return bool(reasons), reasons

    def jobs_needing_refresh(self, profile_id: str, *, limit: int = 100) -> list[JobSnapshot]:
        if not 1 <= limit <= 100:
            raise ValueError("Matching batch limit must be between 1 and 100")
        needed: list[JobSnapshot] = []
        for job in self._job_snapshots(open_only=True):
            latest = self.latest_match_row(profile_id, job.id)
            stale, _reasons = self.match_is_stale(profile_id, job, latest)
            if latest is None or stale:
                needed.append(job)
            if len(needed) >= limit:
                break
        return needed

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
        preferences_hash = self.preferences_content_hash(result.profile_id)
        fingerprint = input_fingerprint(
            result.profile_content_hash,
            result.job_content_hash,
            preferences_hash,
            result.algorithm_version,
        )
        with self.storage.transaction() as connection:
            connection.execute(
                "INSERT OR REPLACE INTO job_matches("
                "id,profile_id,job_id,score,semantic_score,skills_score,experience_score,"
                "preferences_score,evidence_coverage,eligibility_state,hard_constraints_json,"
                "matched_skills_json,skill_gaps_json,unknowns_json,explanation_json,"
                "profile_content_hash,job_content_hash,embedding_model_identity,algorithm_version,"
                "computed_at,preferences_content_hash,input_fingerprint) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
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
                    preferences_hash,
                    fingerprint,
                ),
            )

    def _annotate_match(self, profile_id: str, row: dict) -> dict:
        job = JobSnapshot(
            id=row["job_id"],
            title=row["title"],
            company=row["company"],
            description=row.get("description"),
            location=row.get("location"),
            country=row.get("country"),
            workplace_type=row.get("workplace_type") or "unknown",
            employment_type=row.get("employment_type"),
            department=row.get("department"),
            compensation_min=row.get("compensation_min"),
            compensation_max=row.get("compensation_max"),
            currency=row.get("currency"),
            status=row.get("status") or "unknown",
            content_hash=row.get("job_source_hash") or row.get("content_hash") or "",
            provenance_state=row["provenance_state"],
        )
        stale, reasons = self.match_is_stale(profile_id, job, row)
        annotated = dict(row)
        annotated["stale"] = stale
        annotated["stale_reasons"] = reasons
        annotated["location"] = row.get("location")
        annotated["country"] = row.get("country")
        annotated["workplace_type"] = row.get("workplace_type")
        annotated["source_types"] = self._job_source_types(row["job_id"])
        return annotated

    def _job_source_types(self, job_id: str) -> list[str]:
        with self.storage.transaction() as connection:
            rows = connection.execute(
                "SELECT DISTINCT s.source_type FROM job_source_refs r "
                "JOIN job_sources s ON s.id=r.source_id "
                "WHERE r.job_id=? AND r.is_active=1 ORDER BY s.source_type",
                (job_id,),
            ).fetchall()
        return [row["source_type"] for row in rows]

    def list_matches(
        self,
        profile_id: str,
        *,
        minimum_score: float = 0,
        eligibility: str | None = None,
        minimum_coverage: float = 0,
        open_only: bool = True,
        source: str | None = None,
        remote: bool | None = None,
        location: str | None = None,
        stale_only: bool = False,
        q: str | None = None,
        sort: str = "score_desc",
    ) -> list[dict]:
        if sort not in MATCH_SORTS:
            raise ValueError("Unsupported match sort")
        clauses = [
            "m.profile_id=?",
            "m.score>=?",
            "m.evidence_coverage>=?",
            (
                "m.computed_at=("
                "SELECT MAX(m2.computed_at) FROM job_matches m2 "
                "WHERE m2.profile_id=m.profile_id AND m2.job_id=m.job_id)"
            ),
        ]
        params: list = [profile_id, minimum_score, minimum_coverage]
        if eligibility:
            clauses.append("m.eligibility_state=?")
            params.append(eligibility)
        if open_only:
            clauses.append("j.status='open'")
        if remote is True:
            clauses.append("j.workplace_type='remote'")
        elif remote is False:
            clauses.append("j.workplace_type!='remote'")
        if location:
            clauses.append("(j.location LIKE ? OR j.country LIKE ?)")
            like = f"%{location}%"
            params.extend([like, like])
        if q:
            clauses.append("(j.title LIKE ? OR j.company LIKE ? OR IFNULL(j.location,'') LIKE ?)")
            like = f"%{q}%"
            params.extend([like, like, like])
        if source:
            clauses.append(
                "EXISTS (SELECT 1 FROM job_source_refs r "
                "JOIN job_sources s ON s.id=r.source_id "
                "WHERE r.job_id=j.id AND r.is_active=1 AND s.source_type=?)"
            )
            params.append(source)
        with self.storage.transaction() as connection:
            rows = connection.execute(
                "SELECT m.*,j.title,j.company,j.description,j.location,j.country,j.workplace_type,"
                "j.employment_type,j.department,j.compensation_min,j.compensation_max,j.currency,"
                "j.status,j.content_hash AS job_source_hash,j.provenance_state,j.public_job_url "
                "FROM job_matches m JOIN jobs j ON j.id=m.job_id WHERE "
                + " AND ".join(clauses)
                + f" ORDER BY {MATCH_SORTS[sort]}",
                params,
            ).fetchall()
        annotated = [self._annotate_match(profile_id, dict(row)) for row in rows]
        if stale_only:
            annotated = [item for item in annotated if item["stale"]]
        return annotated

    def get_match(self, profile_id: str, job_id: str) -> dict:
        with self.storage.transaction() as connection:
            row = connection.execute(
                "SELECT m.*,j.title,j.company,j.description,j.location,j.country,j.workplace_type,"
                "j.employment_type,j.department,j.compensation_min,j.compensation_max,j.currency,"
                "j.status,j.content_hash AS job_source_hash,j.provenance_state,j.public_job_url "
                "FROM job_matches m JOIN jobs j ON j.id=m.job_id "
                "WHERE m.profile_id=? AND m.job_id=? ORDER BY m.computed_at DESC, m.rowid DESC LIMIT 1",
                (profile_id, job_id),
            ).fetchone()
        if row is None:
            raise NotFoundError("Job match not found")
        return self._annotate_match(profile_id, dict(row))

    def overview_counts(self, profile_id: str) -> dict[str, int]:
        stale_count = 0
        new_count = 0
        current_count = 0
        for job in self._job_snapshots(open_only=True):
            latest = self.latest_match_row(profile_id, job.id)
            if latest is None:
                new_count += 1
                continue
            stale, _reasons = self.match_is_stale(profile_id, job, latest)
            if stale:
                stale_count += 1
            else:
                current_count += 1
        return {
            "stale_count": stale_count,
            "new_count": new_count,
            "current_count": current_count,
            "open_job_count": stale_count + new_count + current_count,
        }
