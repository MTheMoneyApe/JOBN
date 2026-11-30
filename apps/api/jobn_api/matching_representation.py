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
    skills = {
        skill.strip().casefold()
        for skill in candidate.technical_skills + candidate.nontechnical_skills
        if skill.strip()
    }
    for language in candidate.languages:
        if not isinstance(language, dict):
            continue
        name = language.get("name")
        if isinstance(name, str) and name.strip():
            skills.add(name.strip().casefold())

    for fact in candidate.confirmed_facts:
        if fact.get("fact_type") != "skill":
            continue
        value = fact.get("value", {})
        if isinstance(value, dict):
            raw = value.get("name") or value.get("text")
        else:
            raw = value
        if isinstance(raw, str) and raw.strip():
            skills.add(raw.strip().casefold())
    return skills


def experience_years(candidate: CandidateSnapshot, today: date | None = None) -> float | None:
    today = today or date.today()
    days = 0
    usable = False

    items: list[dict[str, Any]] = list(candidate.work_experience)
    for fact in candidate.confirmed_facts:
        if fact.get("fact_type") != "experience":
            continue
        value = fact.get("value")
        if isinstance(value, dict):
            items.append(value)

    seen: set[tuple[str, str, str, str]] = set()
    for item in items:
        identity = (
            str(item.get("employer") or "").strip().casefold(),
            str(item.get("title") or "").strip().casefold(),
            str(item.get("start_date") or "").strip(),
            str(item.get("end_date") or "").strip(),
        )
        if identity in seen:
            continue
        seen.add(identity)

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
