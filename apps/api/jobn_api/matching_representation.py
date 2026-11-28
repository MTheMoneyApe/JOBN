import hashlib
import json
from datetime import date
from typing import Any

from .matching_models import CandidateSnapshot, JobSnapshot


def _canonical(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def content_hash(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def candidate_text(candidate: CandidateSnapshot) -> str:
    payload = candidate.model_dump(exclude={"profile_id"}, mode="json")
    return _canonical(payload)[:40_000]


def job_text(job: JobSnapshot) -> str:
    payload = {
        "title": job.title,
        "department": job.department,
        "description": job.description,
        "employment_type": job.employment_type,
        "workplace_type": job.workplace_type,
        "location": job.location,
        "country": job.country,
    }
    return _canonical(payload)[:40_000]


def normalized_skills(candidate: CandidateSnapshot) -> set[str]:
    return {
        skill.strip().casefold()
        for skill in candidate.technical_skills + candidate.nontechnical_skills
        if skill.strip()
    }


def experience_years(candidate: CandidateSnapshot, today: date | None = None) -> float | None:
    today = today or date.today()
    days = 0
    usable = False
    for item in candidate.work_experience:
        start = _date(item.get("start_date"))
        end = _date(item.get("end_date")) if item.get("end_date") else today
        if start and end and end >= start:
            usable = True
            days += (end - start).days
    return round(days / 365.25, 2) if usable else None


def _date(value: Any) -> date | None:
    if not isinstance(value, str):
        return None
    for candidate in (value, f"{value}-01", f"{value}-01-01"):
        try:
            return date.fromisoformat(candidate)
        except ValueError:
            continue
    return None
