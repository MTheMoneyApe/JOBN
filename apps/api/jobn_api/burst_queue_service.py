"""Deterministic, read-only prioritized queue of jobs to apply to manually."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from .application_models import ApplicationState, SubmissionMode
from .repository import Repository, utc_now

CompanyName = Annotated[str, Field(max_length=200)]


def _clean_company(value: str) -> str:
    return " ".join(value.split())


def _company_key(value: str) -> str:
    return _clean_company(value).casefold()


class BurstSettingsUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    min_match_score: int = Field(default=75, ge=0, le=100, strict=True)
    daily_limit: int = Field(default=20, ge=1, le=100, strict=True)
    excluded_companies: list[CompanyName] = Field(default_factory=list, max_length=500)

    @field_validator("excluded_companies")
    @classmethod
    def _normalize_companies(cls, values: list[str]) -> list[str]:
        unique: dict[str, str] = {}
        for value in values:
            cleaned = _clean_company(value)
            if cleaned:
                unique.setdefault(cleaned.casefold(), cleaned)
        return list(unique.values())


class BurstSettings(BaseModel):
    profile_id: str
    min_match_score: int = 75
    daily_limit: int = 20
    excluded_companies: list[str] = Field(default_factory=list)
    updated_at: datetime | None = None


class BurstQueueItem(BaseModel):
    job_id: str
    match_id: str
    title: str
    company: str
    location: str | None = None
    score: float
    eligibility_state: str
    application_id: str | None = None
    application_state: ApplicationState | None = None


class BurstQueue(BaseModel):
    profile_id: str
    queue_date: str
    min_match_score: int
    daily_limit: int
    submitted_today: int
    remaining_today: int
    limit_reached: bool
    submission_mode: Literal[SubmissionMode.manual_only] = SubmissionMode.manual_only
    items: list[BurstQueueItem]


def _utc_date(value: str) -> date:
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC).date()


class BurstQueueService:
    def __init__(self, repository: Repository):
        self.repository = repository
        self.storage = repository.storage

    def get_settings(self, profile_id: str) -> BurstSettings:
        self.repository.get_profile(profile_id)
        with self.storage.transaction() as connection:
            row = connection.execute(
                "SELECT * FROM burst_queue_settings WHERE profile_id=?", (profile_id,)
            ).fetchone()
        if row is None:
            return BurstSettings(profile_id=profile_id)
        return BurstSettings(
            profile_id=profile_id,
            min_match_score=row["min_match_score"],
            daily_limit=row["daily_limit"],
            excluded_companies=json.loads(row["excluded_companies_json"]),
            updated_at=row["updated_at"],
        )

    def put_settings(self, profile_id: str, update: BurstSettingsUpdate) -> BurstSettings:
        self.repository.get_profile(profile_id)
        with self.storage.transaction() as connection:
            connection.execute(
                "INSERT INTO burst_queue_settings(profile_id,min_match_score,daily_limit,"
                "excluded_companies_json,updated_at) VALUES(?,?,?,?,?) "
                "ON CONFLICT(profile_id) DO UPDATE SET "
                "min_match_score=excluded.min_match_score, daily_limit=excluded.daily_limit, "
                "excluded_companies_json=excluded.excluded_companies_json, "
                "updated_at=excluded.updated_at",
                (
                    profile_id,
                    update.min_match_score,
                    update.daily_limit,
                    json.dumps(update.excluded_companies, ensure_ascii=False),
                    utc_now(),
                ),
            )
        return self.get_settings(profile_id)

    def get_queue(self, profile_id: str, today: date | None = None) -> BurstQueue:
        settings = self.get_settings(profile_id)
        day = today or datetime.now(UTC).date()
        with self.storage.transaction() as connection:
            applications = connection.execute(
                "SELECT id, job_id, state, submitted_at, updated_at FROM applications "
                "WHERE profile_id=? ORDER BY created_at DESC, rowid DESC",
                (profile_id,),
            ).fetchall()
            # Filter after ranking so an older, higher score cannot resurface.
            matches = connection.execute(
                "SELECT * FROM (SELECT m.id AS match_id, m.job_id, m.score, "
                "m.eligibility_state, j.title, j.company, j.location, j.status, "
                "ROW_NUMBER() OVER (PARTITION BY m.job_id "
                "ORDER BY m.computed_at DESC, m.rowid DESC) AS rank "
                "FROM job_matches m JOIN jobs j ON j.id=m.job_id WHERE m.profile_id=?) "
                "WHERE rank=1 AND score>=? AND status!='closed' "
                "AND eligibility_state!='blocked' "
                "ORDER BY score DESC, company COLLATE NOCASE, title COLLATE NOCASE, job_id",
                (profile_id, settings.min_match_score),
            ).fetchall()

        submitted_today = 0
        submitted_jobs: set[str] = set()
        latest: dict[str, Any] = {}
        for application in applications:
            latest.setdefault(application["job_id"], application)
            if application["state"] == ApplicationState.submitted:
                submitted_jobs.add(application["job_id"])
                stamp = application["submitted_at"] or application["updated_at"]
                if _utc_date(stamp) == day:
                    submitted_today += 1

        excluded = {_company_key(company) for company in settings.excluded_companies}
        items: list[BurstQueueItem] = []
        for match in matches:
            application = latest.get(match["job_id"])
            if match["job_id"] in submitted_jobs or _company_key(match["company"]) in excluded:
                continue
            if application is not None and application["state"] == ApplicationState.withdrawn:
                continue
            items.append(
                BurstQueueItem(
                    job_id=match["job_id"],
                    match_id=match["match_id"],
                    title=match["title"],
                    company=match["company"],
                    location=match["location"],
                    score=match["score"],
                    eligibility_state=match["eligibility_state"],
                    application_id=application["id"] if application else None,
                    application_state=application["state"] if application else None,
                )
            )
        remaining = max(settings.daily_limit - submitted_today, 0)
        return BurstQueue(
            profile_id=profile_id,
            queue_date=day.isoformat(),
            min_match_score=settings.min_match_score,
            daily_limit=settings.daily_limit,
            submitted_today=submitted_today,
            remaining_today=remaining,
            limit_reached=remaining == 0,
            items=items,
        )
