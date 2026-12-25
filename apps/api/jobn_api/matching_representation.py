import hashlib
import json
import re
from datetime import date
from typing import Any

from .matching_models import CandidateSnapshot, JobSnapshot, PreferenceSnapshot

_CURRENT_DATE_TOKENS = {"present", "current", "now", "ongoing", "actual", "actualidad"}
_MONTH_MAP = {
    "jan": 1,
    "january": 1,
    "ene": 1,
    "enero": 1,
    "feb": 2,
    "february": 2,
    "febrero": 2,
    "mar": 3,
    "march": 3,
    "marzo": 3,
    "apr": 4,
    "april": 4,
    "abr": 4,
    "abril": 4,
    "may": 5,
    "mayo": 5,
    "jun": 6,
    "june": 6,
    "junio": 6,
    "jul": 7,
    "july": 7,
    "julio": 7,
    "aug": 8,
    "august": 8,
    "ago": 8,
    "agosto": 8,
    "sep": 9,
    "sept": 9,
    "september": 9,
    "septiembre": 9,
    "oct": 10,
    "october": 10,
    "octubre": 10,
    "nov": 11,
    "november": 11,
    "noviembre": 11,
    "dec": 12,
    "december": 12,
    "dic": 12,
    "diciembre": 12,
}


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


def preferences_text(preferences: PreferenceSnapshot) -> str:
    return _canonical(preferences.model_dump(mode="json"))[:40_000]


def input_fingerprint(
    profile_hash: str,
    job_hash: str,
    preferences_hash: str,
    algorithm_version: str,
) -> str:
    return content_hash(
        _canonical(
            {
                "profile_content_hash": profile_hash,
                "job_content_hash": job_hash,
                "preferences_content_hash": preferences_hash,
                "algorithm_version": algorithm_version,
            }
        )
    )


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

    items: list[dict[str, Any]] = list(candidate.work_experience)
    for fact in candidate.confirmed_facts:
        if fact.get("fact_type") != "experience":
            continue
        value = fact.get("value")
        if isinstance(value, dict):
            items.append(value)

    seen: set[tuple[str, str, str, str]] = set()
    intervals: list[tuple[date, date]] = []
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
        raw_end = item.get("end_date")
        if raw_end is None or (
            isinstance(raw_end, str)
            and (not raw_end.strip() or raw_end.strip().casefold() in _CURRENT_DATE_TOKENS)
        ):
            end = today
        else:
            end = _date(raw_end)
        if start and end and end >= start:
            intervals.append((start, end))

    if not intervals:
        return None

    merged: list[tuple[date, date]] = []
    for start, end in sorted(intervals):
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))

    days = sum((end - start).days for start, end in merged)
    return round(days / 365.25, 2)


def _date(value: Any) -> date | None:
    if not isinstance(value, str):
        return None
    cleaned = value.strip()
    if not cleaned:
        return None
    for candidate in (cleaned, f"{cleaned}-01", f"{cleaned}-01-01"):
        try:
            return date.fromisoformat(candidate)
        except ValueError:
            continue

    slash_match = re.match(r"^(?P<month>0?[1-9]|1[0-2])/(?P<year>(?:19|20)\d{2})$", cleaned)
    if slash_match:
        return date(int(slash_match.group("year")), int(slash_match.group("month")), 1)

    word_match = re.match(r"^(?P<month>[A-Za-z]+)\s+(?P<year>(?:19|20)\d{2})$", cleaned)
    if word_match:
        month = _MONTH_MAP.get(word_match.group("month").casefold())
        if month is not None:
            return date(int(word_match.group("year")), month, 1)

    return None
