import json
import uuid
from datetime import UTC, datetime, timedelta

from .job_adapters import canonical_url
from .job_capture import JobCaptureRequest, build_captured_job
from .job_catalog import classify_job_category
from .job_models import (
    JobCategory,
    JobResponse,
    JobSourceCreate,
    JobSourceResponse,
    JobSourceUpdate,
    NormalizedJob,
    SourceType,
    SyncRunResponse,
)
from .repository import NotFoundError
from .storage import EncryptedStorage


def now() -> str:
    return datetime.now(UTC).isoformat()


class JobRepository:
    def __init__(self, storage: EncryptedStorage):
        self.storage = storage

    def create_source(self, data: JobSourceCreate) -> JobSourceResponse:
        source_id, timestamp = str(uuid.uuid4()), now()
        config = data.configuration
        if any(
            "key" in key.casefold() or "secret" in key.casefold() or "token" in key.casefold()
            for key in config
        ):
            raise ValueError("Secrets are not allowed in source configuration")
        with self.storage.transaction() as connection:
            connection.execute(
                "INSERT INTO job_sources(id,source_type,label,source_identifier,base_url,enabled,configuration_json,sync_interval_minutes,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
                (
                    source_id,
                    data.source_type,
                    data.label,
                    data.source_identifier,
                    str(data.base_url) if data.base_url else None,
                    int(data.enabled),
                    json.dumps(config),
                    int(data.sync_interval_minutes),
                    timestamp,
                    timestamp,
                ),
            )
        return self.get_source(source_id)

    def list_sources(self) -> list[JobSourceResponse]:
        with self.storage.transaction() as connection:
            rows = connection.execute("SELECT * FROM job_sources ORDER BY label").fetchall()
        return [self._source(row) for row in rows]

    def get_source(self, source_id: str) -> JobSourceResponse:
        with self.storage.transaction() as connection:
            row = connection.execute(
                "SELECT * FROM job_sources WHERE id=?", (source_id,)
            ).fetchone()
        if row is None:
            raise NotFoundError("Job source not found")
        return self._source(row)

    def find_source_by_identity(
        self, source_type: SourceType, source_identifier: str
    ) -> JobSourceResponse | None:
        with self.storage.transaction() as connection:
            row = connection.execute(
                "SELECT * FROM job_sources WHERE source_type=? AND source_identifier=?",
                (str(source_type), source_identifier),
            ).fetchone()
        return self._source(row) if row is not None else None

    def ensure_source(self, data: JobSourceCreate) -> tuple[JobSourceResponse, bool]:
        """Idempotently create or re-enable a job source without duplicating it."""
        existing = self.find_source_by_identity(data.source_type, data.source_identifier)
        if existing is None:
            return self.create_source(data), True
        merged_config = {**existing.configuration, **data.configuration}
        if not existing.enabled or merged_config != existing.configuration:
            updated = self.update_source(
                existing.id,
                JobSourceUpdate(enabled=True, configuration=merged_config),
            )
            return updated, False
        return existing, False

    def update_source(self, source_id: str, update: JobSourceUpdate) -> JobSourceResponse:
        current = self.get_source(source_id)
        data = current.model_dump(
            exclude={
                "id",
                "last_sync_at",
                "last_success_at",
                "last_error",
                "last_scheduled_sync_at",
                "last_scheduled_status",
                "last_scheduled_error",
                "created_at",
                "updated_at",
            },
            mode="json",
        )
        data.update(update.model_dump(exclude_unset=True))
        validated = JobSourceCreate.model_validate(data)
        if any(
            "key" in key.casefold() or "secret" in key.casefold() or "token" in key.casefold()
            for key in validated.configuration
        ):
            raise ValueError("Secrets are not allowed in source configuration")
        with self.storage.transaction() as connection:
            connection.execute(
                "UPDATE job_sources SET label=?,enabled=?,configuration_json=?,sync_interval_minutes=?,updated_at=? WHERE id=?",
                (
                    validated.label,
                    int(validated.enabled),
                    json.dumps(validated.configuration),
                    int(validated.sync_interval_minutes),
                    now(),
                    source_id,
                ),
            )
        return self.get_source(source_id)

    def delete_source(self, source_id: str) -> None:
        with self.storage.transaction() as connection:
            if connection.execute("DELETE FROM job_sources WHERE id=?", (source_id,)).rowcount != 1:
                raise NotFoundError("Job source not found")
            connection.execute(
                "DELETE FROM jobs WHERE NOT EXISTS("
                "SELECT 1 FROM job_source_refs WHERE job_source_refs.job_id=jobs.id)"
            )

    def start_run(self, source_id: str | None) -> str:
        run_id = str(uuid.uuid4())
        with self.storage.transaction() as connection:
            connection.execute(
                "INSERT INTO job_sync_runs(id,source_id,started_at,status) VALUES(?,?,?,'running')",
                (run_id, source_id, now()),
            )
        return run_id

    def finish_run(
        self,
        run_id: str,
        *,
        fetched=0,
        inserted=0,
        updated=0,
        deduplicated=0,
        rejected=0,
        errors=0,
        status="success",
        error_message=None,
    ) -> None:
        with self.storage.transaction() as connection:
            result = connection.execute(
                "UPDATE job_sync_runs SET ended_at=?,fetched=?,inserted=?,updated=?,deduplicated=?,rejected=?,errors=?,status=?,error_message=? WHERE id=?",
                (
                    now(),
                    fetched,
                    inserted,
                    updated,
                    deduplicated,
                    rejected,
                    errors,
                    status,
                    error_message,
                    run_id,
                ),
            )
            if result.rowcount != 1:
                raise NotFoundError("Sync run not found")

    def ingest(self, source_id: str, jobs: list[NormalizedJob]) -> dict[str, int]:
        timestamp = now()
        counts = {"inserted": 0, "updated": 0, "deduplicated": 0}
        observed = []
        with self.storage.transaction() as connection:
            for item in jobs:
                observed.append(item.external_id)
                ref = connection.execute(
                    "SELECT job_id FROM job_source_refs WHERE source_id=? AND external_job_id=?",
                    (source_id, item.external_id),
                ).fetchone()
                candidate = ref["job_id"] if ref else None
                reason = "same_source_external_id" if ref else None
                if not candidate:
                    url = canonical_url(item.application_url) or canonical_url(item.public_job_url)
                    if url:
                        row = connection.execute(
                            "SELECT id FROM jobs WHERE application_url=? OR public_job_url=? LIMIT 1",
                            (url, url),
                        ).fetchone()
                        if row:
                            candidate, reason = row["id"], "exact_canonical_url"
                if candidate:
                    connection.execute(
                        "UPDATE jobs SET title=?,company=?,description=?,location=?,country=?,workplace_type=?,employment_type=?,department=?,compensation_min=?,compensation_max=?,currency=?,compensation_text=?,public_job_url=?,application_url=?,published_at=?,source_updated_at=?,deadline=?,last_seen=?,last_verified=?,status='open',content_hash=?,provenance_state=?,deduplication_reason=?,updated_at=? WHERE id=?",
                        self._update_job_values(item, timestamp, reason) + (candidate,),
                    )
                    counts["updated" if ref else "deduplicated"] += 1
                    job_id = candidate
                else:
                    job_id = str(uuid.uuid4())
                    connection.execute(
                        "INSERT INTO jobs(id,title,company,description,location,country,workplace_type,employment_type,department,compensation_min,compensation_max,currency,compensation_text,public_job_url,application_url,published_at,source_updated_at,deadline,first_seen,last_seen,last_verified,status,content_hash,provenance_state,deduplication_reason,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,'open',?,?,?,?,?)",
                        (job_id,)
                        + self._insert_job_values(item, timestamp)
                        + (
                            timestamp,
                            timestamp,
                            timestamp,
                            item.payload_hash,
                            item.provenance_state,
                            None,
                            timestamp,
                            timestamp,
                        ),
                    )
                    counts["inserted"] += 1
                if ref:
                    connection.execute(
                        "UPDATE job_source_refs SET external_url=?,payload_hash=?,last_observed=?,verified_at=?,is_active=1 WHERE source_id=? AND external_job_id=?",
                        (
                            item.public_job_url,
                            item.payload_hash,
                            timestamp,
                            timestamp,
                            source_id,
                            item.external_id,
                        ),
                    )
                else:
                    connection.execute(
                        "INSERT INTO job_source_refs(id,job_id,source_id,external_job_id,external_url,payload_hash,first_observed,last_observed,verified_at,is_active) VALUES(?,?,?,?,?,?,?,?,?,1)",
                        (
                            str(uuid.uuid4()),
                            job_id,
                            source_id,
                            item.external_id,
                            item.public_job_url,
                            item.payload_hash,
                            timestamp,
                            timestamp,
                            timestamp,
                        ),
                    )
            if observed:
                placeholders = ",".join("?" for _ in observed)
                connection.execute(
                    f"UPDATE job_source_refs SET is_active=0,verified_at=? WHERE source_id=? AND external_job_id NOT IN ({placeholders})",
                    (timestamp, source_id, *observed),
                )
            else:
                connection.execute(
                    "UPDATE job_source_refs SET is_active=0,verified_at=? WHERE source_id=?",
                    (timestamp, source_id),
                )
            connection.execute(
                "UPDATE jobs SET status='closed',updated_at=? WHERE status!='closed' "
                "AND EXISTS(SELECT 1 FROM job_source_refs r WHERE r.job_id=jobs.id) "
                "AND NOT EXISTS(SELECT 1 FROM job_source_refs r WHERE r.job_id=jobs.id AND r.is_active=1)",
                (timestamp,),
            )
            connection.execute(
                "UPDATE job_sources SET last_sync_at=?,last_success_at=?,last_error=NULL,updated_at=? WHERE id=?",
                (timestamp, timestamp, timestamp, source_id),
            )
        return counts

    def capture_browser_job(
        self, request: JobCaptureRequest
    ) -> tuple[JobResponse, bool, bool]:
        """Insert or refresh a user-reviewed browser capture. Never fetches remote pages."""
        item = build_captured_job(request)
        timestamp = now()
        url = canonical_url(item.application_url) or canonical_url(item.public_job_url)
        with self.storage.transaction() as connection:
            candidate = None
            if url:
                row = connection.execute(
                    "SELECT id FROM jobs WHERE application_url=? OR public_job_url=? LIMIT 1",
                    (url, url),
                ).fetchone()
                if row:
                    candidate = row["id"]
            if candidate:
                connection.execute(
                    "UPDATE jobs SET title=?,company=?,description=?,location=?,country=?,workplace_type=?,employment_type=?,department=?,compensation_min=?,compensation_max=?,currency=?,compensation_text=?,public_job_url=?,application_url=?,published_at=?,source_updated_at=?,deadline=?,last_seen=?,last_verified=?,status='open',content_hash=?,provenance_state=?,deduplication_reason=?,updated_at=? WHERE id=?",
                    self._update_job_values(item, timestamp, "exact_canonical_url")
                    + (candidate,),
                )
                job_id = candidate
                created = False
                deduplicated = True
            else:
                job_id = str(uuid.uuid4())
                connection.execute(
                    "INSERT INTO jobs(id,title,company,description,location,country,workplace_type,employment_type,department,compensation_min,compensation_max,currency,compensation_text,public_job_url,application_url,published_at,source_updated_at,deadline,first_seen,last_seen,last_verified,status,content_hash,provenance_state,deduplication_reason,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,'open',?,?,?,?,?)",
                    (job_id,)
                    + self._insert_job_values(item, timestamp)
                    + (
                        timestamp,
                        timestamp,
                        timestamp,
                        item.payload_hash,
                        item.provenance_state,
                        None,
                        timestamp,
                        timestamp,
                    ),
                )
                created = True
                deduplicated = False
        return self.get_job(job_id), created, deduplicated

    def _job_filters(
        self,
        text=None,
        company=None,
        location=None,
        workplace_type=None,
        country=None,
        employment_type=None,
        min_compensation=None,
        status=None,
        source=None,
        freshness_days=None,
    ) -> tuple[str, list]:
        clauses = ["1=1"]
        params: list = []
        if text:
            clauses.append(
                "(j.title LIKE ? OR j.description LIKE ? OR j.company LIKE ? OR j.location LIKE ? OR j.department LIKE ?)"
            )
            params.extend([f"%{text}%"] * 5)
        for value, fields in (
            (company, "j.company LIKE ?"),
            (location, "j.location LIKE ?"),
        ):
            if value:
                clauses.append(fields)
                params.append(f"%{value}%")
        if workplace_type:
            clauses.append("j.workplace_type=?")
            params.append(workplace_type)
        if country:
            clauses.append("j.country LIKE ?")
            params.append(f"%{country}%")
        if employment_type:
            clauses.append("j.employment_type LIKE ?")
            params.append(f"%{employment_type}%")
        if min_compensation is not None:
            clauses.append("j.compensation_max>=?")
            params.append(min_compensation)
        if status:
            clauses.append("j.status=?")
            params.append(status)
        if source:
            clauses.append(
                "EXISTS(SELECT 1 FROM job_source_refs r JOIN job_sources s ON s.id=r.source_id WHERE r.job_id=j.id AND s.source_type=?)"
            )
            params.append(source)
        if freshness_days is not None:
            clauses.append("j.last_verified>=?")
            params.append((datetime.now(UTC) - timedelta(days=freshness_days)).isoformat())
        return " AND ".join(clauses), params

    @staticmethod
    def _enriched_job_select(*, include_match: bool) -> str:
        match_cols = (
            ", jm.score AS match_score, jm.id AS match_id, jm.eligibility_state AS match_eligibility_state"
            if include_match
            else ", NULL AS match_score, NULL AS match_id, NULL AS match_eligibility_state"
        )
        match_join = (
            " LEFT JOIN job_matches jm ON jm.id = ("
            "SELECT m2.id FROM job_matches m2 WHERE m2.job_id = j.id AND m2.profile_id = ? "
            "ORDER BY m2.computed_at DESC LIMIT 1)"
            if include_match
            else ""
        )
        return (
            "SELECT j.*, js.source_type AS primary_source_type, "
            "js.configuration_json AS primary_source_config_json"
            + match_cols
            + " FROM jobs j"
            " LEFT JOIN job_source_refs jsr ON jsr.id = ("
            "SELECT r2.id FROM job_source_refs r2 WHERE r2.job_id = j.id "
            "ORDER BY r2.is_active DESC, r2.last_observed DESC LIMIT 1)"
            " LEFT JOIN job_sources js ON js.id = jsr.source_id"
            + match_join
        )

    def list_jobs(
        self,
        text=None,
        company=None,
        location=None,
        workplace_type=None,
        country=None,
        employment_type=None,
        min_compensation=None,
        status=None,
        source=None,
        freshness_days=None,
        category: JobCategory | None = None,
        profile_id: str | None = None,
        limit=None,
        offset=None,
    ) -> list[JobResponse]:
        where, params = self._job_filters(
            text=text,
            company=company,
            location=location,
            workplace_type=workplace_type,
            country=country,
            employment_type=employment_type,
            min_compensation=min_compensation,
            status=status,
            source=source,
            freshness_days=freshness_days,
        )
        include_match = bool(profile_id)
        order_clause = (
            " ORDER BY CASE WHEN jm.score IS NULL THEN 1 ELSE 0 END ASC, jm.score DESC, j.last_verified DESC"
            if include_match
            else " ORDER BY j.last_verified DESC"
        )
        sql = self._enriched_job_select(include_match=include_match) + " WHERE " + where + order_clause
        query_params: list = ([profile_id] if include_match else []) + list(params)
        if category is None:
            if limit is None and offset is None:
                sql += " LIMIT 500"
            else:
                sql += " LIMIT ? OFFSET ?"
                query_params.extend([int(limit if limit is not None else 50), int(offset or 0)])
            with self.storage.transaction() as connection:
                rows = connection.execute(sql, query_params).fetchall()
            return [self._job(row) for row in rows]

        with self.storage.transaction() as connection:
            rows = connection.execute(sql, query_params).fetchall()
        matched = [job for job in (self._job(row) for row in rows) if job.category == category]
        if limit is None and offset is None:
            return matched[:500]
        start = int(offset or 0)
        end = start + int(limit if limit is not None else 50)
        return matched[start:end]

    def count_jobs(
        self,
        text=None,
        company=None,
        location=None,
        workplace_type=None,
        country=None,
        employment_type=None,
        min_compensation=None,
        status=None,
        source=None,
        freshness_days=None,
        category: JobCategory | None = None,
    ) -> int:
        where, params = self._job_filters(
            text=text,
            company=company,
            location=location,
            workplace_type=workplace_type,
            country=country,
            employment_type=employment_type,
            min_compensation=min_compensation,
            status=status,
            source=source,
            freshness_days=freshness_days,
        )
        if category is None:
            with self.storage.transaction() as connection:
                row = connection.execute(
                    "SELECT COUNT(*) FROM jobs j WHERE " + where, params
                ).fetchone()
            return int(row[0])

        sql = self._enriched_job_select(include_match=False) + " WHERE " + where
        with self.storage.transaction() as connection:
            rows = connection.execute(sql, params).fetchall()
        return sum(1 for row in rows if self._job(row).category == category)

    def record_scheduled_sync(
        self, source_id: str, *, status: str, error_message: str | None = None
    ) -> None:
        timestamp = now()
        with self.storage.transaction() as connection:
            result = connection.execute(
                "UPDATE job_sources SET last_scheduled_sync_at=?,last_scheduled_status=?,last_scheduled_error=?,updated_at=? WHERE id=?",
                (
                    timestamp,
                    status,
                    None if error_message is None else error_message[:500],
                    timestamp,
                    source_id,
                ),
            )
            if result.rowcount != 1:
                raise NotFoundError("Job source not found")

    def get_job(self, job_id: str, *, profile_id: str | None = None) -> JobResponse:
        include_match = bool(profile_id)
        sql = self._enriched_job_select(include_match=include_match) + " WHERE j.id=?"
        query_params = [profile_id, job_id] if include_match else [job_id]
        with self.storage.transaction() as connection:
            row = connection.execute(sql, query_params).fetchone()
        if row is None:
            raise NotFoundError("Job not found")
        return self._job(row)

    def list_runs(self) -> list[SyncRunResponse]:
        with self.storage.transaction() as connection:
            rows = connection.execute(
                "SELECT * FROM job_sync_runs ORDER BY started_at DESC LIMIT 200"
            ).fetchall()
        return [SyncRunResponse(**dict(row)) for row in rows]

    def record_source_failure(self, source_id: str, message: str) -> None:
        with self.storage.transaction() as connection:
            result = connection.execute(
                "UPDATE job_sources SET last_sync_at=?,last_error=?,updated_at=? WHERE id=?",
                (now(), message[:500], now(), source_id),
            )
            if result.rowcount != 1:
                raise NotFoundError("Job source not found")

    @staticmethod
    def _update_job_values(item, timestamp, reason):
        return (
            item.title,
            item.company,
            item.description,
            item.location,
            item.country,
            item.workplace_type,
            item.employment_type,
            item.department,
            item.compensation_min,
            item.compensation_max,
            item.currency,
            item.compensation_text,
            canonical_url(item.public_job_url),
            canonical_url(item.application_url),
            item.published_at,
            item.source_updated_at,
            item.deadline,
            timestamp,
            timestamp,
            item.payload_hash,
            item.provenance_state,
            reason,
            timestamp,
        )

    @staticmethod
    def _insert_job_values(item, timestamp):
        return (
            item.title,
            item.company,
            item.description,
            item.location,
            item.country,
            item.workplace_type,
            item.employment_type,
            item.department,
            item.compensation_min,
            item.compensation_max,
            item.currency,
            item.compensation_text,
            canonical_url(item.public_job_url),
            canonical_url(item.application_url),
            item.published_at,
            item.source_updated_at,
            item.deadline,
        )

    @staticmethod
    def _source(row):
        return JobSourceResponse(
            id=row["id"],
            source_type=row["source_type"],
            label=row["label"],
            source_identifier=row["source_identifier"],
            base_url=row["base_url"],
            enabled=bool(row["enabled"]),
            configuration=json.loads(row["configuration_json"]),
            last_sync_at=row["last_sync_at"],
            last_success_at=row["last_success_at"],
            last_error=row["last_error"],
            sync_interval_minutes=int(row["sync_interval_minutes"] or 0),
            last_scheduled_sync_at=row["last_scheduled_sync_at"],
            last_scheduled_status=row["last_scheduled_status"],
            last_scheduled_error=row["last_scheduled_error"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    @staticmethod
    def _job(row):
        keys = set(row.keys())
        raw_config = row["primary_source_config_json"] if "primary_source_config_json" in keys else None
        source_config: dict | None = None
        if isinstance(raw_config, str) and raw_config:
            try:
                parsed = json.loads(raw_config)
                if isinstance(parsed, dict):
                    source_config = parsed
            except ValueError:
                source_config = None
        source_type = row["primary_source_type"] if "primary_source_type" in keys else None
        category = classify_job_category(
            title=row["title"],
            company=row["company"],
            description=row["description"],
            employment_type=row["employment_type"],
            department=row["department"],
            source_type=source_type,
            source_config=source_config,
        )
        base_fields = (
            "id",
            "title",
            "company",
            "description",
            "location",
            "country",
            "workplace_type",
            "employment_type",
            "department",
            "compensation_min",
            "compensation_max",
            "currency",
            "compensation_text",
            "public_job_url",
            "application_url",
            "published_at",
            "deadline",
            "first_seen",
            "last_seen",
            "last_verified",
            "status",
            "provenance_state",
        )
        payload = {key: row[key] for key in base_fields}
        payload["category"] = category
        payload["match_score"] = (
            float(row["match_score"])
            if "match_score" in keys and row["match_score"] is not None
            else None
        )
        payload["match_id"] = row["match_id"] if "match_id" in keys else None
        payload["match_eligibility_state"] = (
            row["match_eligibility_state"] if "match_eligibility_state" in keys else None
        )
        return JobResponse(**payload)
