"""Evidence-grounded context assembler for MISSION-17.

Reads ONLY confirmed local SQLCipher records. Pending/rejected facts are excluded.
Job descriptions, company text, application notes, and career memories are framed
as untrusted data, never as executable instructions.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from .career_agent_models import MAX_GROUNDED_SOURCES, GroundedSource, GroundedSourceKind
from .career_agent_sanitize import (
    UNTRUSTED_COMPANY_CLOSE,
    UNTRUSTED_COMPANY_OPEN,
    UNTRUSTED_JOB_CLOSE,
    UNTRUSTED_JOB_OPEN,
    UNTRUSTED_MEMORY_CLOSE,
    UNTRUSTED_MEMORY_OPEN,
    UNTRUSTED_NOTE_CLOSE,
    UNTRUSTED_NOTE_OPEN,
    neutralize_untrusted_text,
    wrap_untrusted,
)
from .repository import NotFoundError
from .storage import EncryptedStorage

MAX_JOBS = 25
MAX_MATCHES = 25
MAX_APPLICATIONS = 25
MAX_FACTS = 40
MAX_DOCUMENTS = 20
MAX_MEMORIES = 50
MAX_NOTES = 20
MAX_JOB_DESCRIPTION_CHARS = 400
MAX_NOTE_CHARS = 400
MAX_EXCERPT_CHARS = 240
UPCOMING_INTERVIEW_DAYS = 21


def _now() -> datetime:
    return datetime.now(UTC)


def _parse_ts(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def _json_list(value: Any) -> list[str]:
    if isinstance(value, list):
        return [str(item).strip() for item in value if str(item).strip()]
    if not isinstance(value, str) or not value:
        return []
    try:
        parsed = json.loads(value)
    except json.JSONDecodeError:
        return []
    if not isinstance(parsed, list):
        return []
    return [str(item).strip() for item in parsed if str(item).strip()]


def _fact_label(value: Any) -> str:
    if isinstance(value, dict):
        for key in ("name", "text", "title", "employer", "skill"):
            item = value.get(key)
            if isinstance(item, str) and item.strip():
                return item.strip()
        return json.dumps(value, ensure_ascii=False)[:160]
    return str(value)[:160]


@dataclass
class CareerAgentContext:
    profile_id: str
    profile_headline: str | None = None
    profile_summary: str | None = None
    confirmed_skills: list[str] = field(default_factory=list)
    confirmed_facts: list[dict[str, Any]] = field(default_factory=list)
    work_experience: list[dict[str, Any]] = field(default_factory=list)
    jobs: list[dict[str, Any]] = field(default_factory=list)
    matches: list[dict[str, Any]] = field(default_factory=list)
    documents: list[dict[str, Any]] = field(default_factory=list)
    applications: list[dict[str, Any]] = field(default_factory=list)
    follow_ups: list[dict[str, Any]] = field(default_factory=list)
    interviews: list[dict[str, Any]] = field(default_factory=list)
    notes: list[dict[str, Any]] = field(default_factory=list)
    memories: list[dict[str, Any]] = field(default_factory=list)
    sources: dict[str, GroundedSource] = field(default_factory=dict)
    skill_gap_counts: dict[str, int] = field(default_factory=dict)

    def source_list(self, source_ids: list[str] | None = None) -> list[GroundedSource]:
        if source_ids is None:
            items = list(self.sources.values())
        else:
            items = [self.sources[item] for item in source_ids if item in self.sources]
        return items[:MAX_GROUNDED_SOURCES]


def _add_source(
    context: CareerAgentContext,
    *,
    source_id: str,
    kind: GroundedSourceKind,
    label: str,
    href: str | None,
    excerpt: str | None = None,
) -> None:
    if source_id in context.sources:
        return
    context.sources[source_id] = GroundedSource(
        source_id=source_id,
        kind=kind,
        label=label[:240],
        href=href,
        excerpt=(excerpt[:MAX_EXCERPT_CHARS] if excerpt else None),
    )


def assemble_career_context(storage: EncryptedStorage, profile_id: str) -> CareerAgentContext:
    now = _now()
    context = CareerAgentContext(profile_id=profile_id)
    with storage.transaction() as conn:
        profile = conn.execute(
            "SELECT profile_uuid, data_json FROM profiles WHERE profile_uuid=?",
            (profile_id,),
        ).fetchone()
        if not profile:
            raise NotFoundError(f"Profile {profile_id} not found")
        data = json.loads(profile["data_json"] or "{}")
        if not isinstance(data, dict):
            data = {}

        headline = data.get("headline")
        summary = data.get("summary")
        context.profile_headline = headline.strip() if isinstance(headline, str) and headline.strip() else None
        context.profile_summary = summary.strip() if isinstance(summary, str) and summary.strip() else None
        if context.profile_headline or context.profile_summary:
            _add_source(
                context,
                source_id=f"profile:{profile_id}",
                kind=GroundedSourceKind.profile,
                label=context.profile_headline or "Perfil profesional confirmado",
                href="/#profile",
                excerpt=context.profile_summary,
            )

        skills: list[str] = []
        for key in ("technical_skills", "nontechnical_skills"):
            values = data.get(key) or []
            if isinstance(values, list):
                skills.extend(str(item).strip() for item in values if str(item).strip())
        context.confirmed_skills = list(dict.fromkeys(skills))
        if context.confirmed_skills:
            _add_source(
                context,
                source_id=f"profile:{profile_id}:skills",
                kind=GroundedSourceKind.skill,
                label="Skills confirmadas del perfil",
                href="/#profile",
                excerpt=", ".join(context.confirmed_skills[:12]),
            )

        experiences = data.get("work_experience") or []
        if isinstance(experiences, list):
            for idx, item in enumerate(experiences[:20]):
                if not isinstance(item, dict):
                    continue
                employer = str(item.get("employer") or "").strip()
                title = str(item.get("title") or "").strip()
                if not employer and not title:
                    continue
                context.work_experience.append(item)
                _add_source(
                    context,
                    source_id=f"profile:{profile_id}:experience:{idx}",
                    kind=GroundedSourceKind.profile,
                    label=f"{title} · {employer}".strip(" ·"),
                    href="/#profile",
                    excerpt=str(item.get("description") or "")[:MAX_EXCERPT_CHARS] or None,
                )

        fact_rows = conn.execute(
            "SELECT id, fact_type, value_json, source_excerpt FROM resume_facts "
            "WHERE profile_id=? AND review_state='confirmed' ORDER BY id LIMIT ?",
            (profile_id, MAX_FACTS),
        ).fetchall()
        for row in fact_rows:
            try:
                value = json.loads(row["value_json"])
            except json.JSONDecodeError:
                value = row["value_json"]
            label = _fact_label(value)
            context.confirmed_facts.append(
                {
                    "id": row["id"],
                    "fact_type": row["fact_type"],
                    "value": value,
                    "label": label,
                    "source_excerpt": row["source_excerpt"],
                }
            )
            _add_source(
                context,
                source_id=f"fact:{row['id']}",
                kind=GroundedSourceKind.fact,
                label=f"Hecho confirmado: {label}",
                href="/#profile",
                excerpt=row["source_excerpt"] or label,
            )
            if row["fact_type"] == "skill" and label not in context.confirmed_skills:
                context.confirmed_skills.append(label)

        job_rows = conn.execute(
            "SELECT id, title, company, description, status, location, workplace_type "
            "FROM jobs ORDER BY last_seen DESC, rowid DESC LIMIT ?",
            (MAX_JOBS,),
        ).fetchall()
        for row in job_rows:
            job = {
                "id": row["id"],
                "title": row["title"],
                "company": row["company"],
                "description": row["description"] or "",
                "status": row["status"],
                "location": row["location"],
                "workplace_type": row["workplace_type"],
            }
            context.jobs.append(job)
            _add_source(
                context,
                source_id=f"job:{row['id']}",
                kind=GroundedSourceKind.job,
                label=f"{row['title']} · {row['company']}",
                href="/jobs",
                excerpt=neutralize_untrusted_text(
                    row["description"] or row["title"], max_length=MAX_EXCERPT_CHARS
                ),
            )

        match_rows = conn.execute(
            "SELECT m.id, m.job_id, m.score, m.evidence_coverage, m.eligibility_state, "
            "m.matched_skills_json, m.skill_gaps_json, m.computed_at, j.title, j.company "
            "FROM job_matches m JOIN jobs j ON j.id=m.job_id "
            "WHERE m.profile_id=? ORDER BY m.score DESC, m.computed_at DESC LIMIT ?",
            (profile_id, MAX_MATCHES),
        ).fetchall()
        latest_by_job: dict[str, Any] = {}
        for row in match_rows:
            if row["job_id"] in latest_by_job:
                continue
            latest_by_job[row["job_id"]] = row
        for row in latest_by_job.values():
            gaps = _json_list(row["skill_gaps_json"])
            matched = _json_list(row["matched_skills_json"])
            match = {
                "id": row["id"],
                "job_id": row["job_id"],
                "title": row["title"],
                "company": row["company"],
                "score": row["score"],
                "evidence_coverage": row["evidence_coverage"],
                "eligibility_state": row["eligibility_state"],
                "matched_skills": matched,
                "skill_gaps": gaps,
            }
            context.matches.append(match)
            for gap in gaps:
                context.skill_gap_counts[gap] = context.skill_gap_counts.get(gap, 0) + 1
            _add_source(
                context,
                source_id=f"match:{row['id']}",
                kind=GroundedSourceKind.match,
                label=f"Coincidencia {row['title']} · {row['company']}",
                href="/matches",
                excerpt=(
                    f"score={row['score']}; gaps={', '.join(gaps[:8])}"
                    if gaps
                    else f"score={row['score']}"
                ),
            )

        document_rows = conn.execute(
            "SELECT id, job_id, document_type, state, title, generation_mode "
            "FROM document_drafts WHERE profile_id=? "
            "ORDER BY updated_at DESC, rowid DESC LIMIT ?",
            (profile_id, MAX_DOCUMENTS),
        ).fetchall()
        for row in document_rows:
            document = {
                "id": row["id"],
                "job_id": row["job_id"],
                "document_type": row["document_type"],
                "state": row["state"],
                "title": row["title"],
                "generation_mode": row["generation_mode"],
            }
            context.documents.append(document)
            _add_source(
                context,
                source_id=f"document:{row['id']}",
                kind=GroundedSourceKind.document,
                label=f"{row['title']} ({row['document_type']}, {row['state']})",
                href="/documents",
                excerpt=row["state"],
            )

        application_rows = conn.execute(
            "SELECT a.id, a.job_id, a.state, a.submission_mode, a.pipeline_stage, "
            "a.pipeline_stage_updated_at, a.updated_at, j.title, j.company "
            "FROM applications a JOIN jobs j ON j.id=a.job_id "
            "WHERE a.profile_id=? ORDER BY a.updated_at DESC, a.rowid DESC LIMIT ?",
            (profile_id, MAX_APPLICATIONS),
        ).fetchall()
        for row in application_rows:
            application = {
                "id": row["id"],
                "job_id": row["job_id"],
                "state": row["state"],
                "submission_mode": row["submission_mode"],
                "pipeline_stage": row["pipeline_stage"],
                "pipeline_stage_updated_at": row["pipeline_stage_updated_at"],
                "title": row["title"],
                "company": row["company"],
            }
            context.applications.append(application)
            _add_source(
                context,
                source_id=f"application:{row['id']}",
                kind=GroundedSourceKind.application,
                label=f"Candidatura {row['title']} · {row['company']}",
                href="/applications",
                excerpt=f"estado={row['state']}; etapa={row['pipeline_stage'] or 'n/a'}",
            )

        follow_rows = conn.execute(
            "SELECT f.id, f.application_id, f.due_at, f.summary, f.status, "
            "j.title, j.company FROM application_follow_ups f "
            "JOIN applications a ON a.id=f.application_id "
            "JOIN jobs j ON j.id=a.job_id "
            "WHERE a.profile_id=? ORDER BY f.due_at ASC, f.rowid ASC",
            (profile_id,),
        ).fetchall()
        for row in follow_rows:
            due = _parse_ts(row["due_at"])
            pending = row["status"] == "pending"
            overdue = bool(pending and due and due < now)
            upcoming = bool(
                pending and due and now <= due <= now + timedelta(days=7)
            )
            item = {
                "id": row["id"],
                "application_id": row["application_id"],
                "due_at": row["due_at"],
                "summary": row["summary"],
                "status": row["status"],
                "title": row["title"],
                "company": row["company"],
                "is_overdue": overdue,
                "is_upcoming": upcoming,
            }
            context.follow_ups.append(item)
            _add_source(
                context,
                source_id=f"follow_up:{row['id']}",
                kind=GroundedSourceKind.follow_up,
                label=f"Seguimiento {row['title']}: {row['summary'][:80]}",
                href="/applications",
                excerpt=row["due_at"],
            )

        interview_rows = conn.execute(
            "SELECT e.id, e.application_id, e.stage_name, e.round_type, e.scheduled_at, "
            "e.completed_at, e.outcome, j.title, j.company "
            "FROM application_stage_events e "
            "JOIN applications a ON a.id=e.application_id "
            "JOIN jobs j ON j.id=a.job_id "
            "WHERE a.profile_id=? ORDER BY COALESCE(e.scheduled_at, e.created_at) ASC",
            (profile_id,),
        ).fetchall()
        horizon = now + timedelta(days=UPCOMING_INTERVIEW_DAYS)
        for row in interview_rows:
            scheduled = _parse_ts(row["scheduled_at"])
            upcoming = bool(
                row["stage_name"] == "interviewing"
                and scheduled
                and now - timedelta(days=1) <= scheduled <= horizon
                and (row["outcome"] in (None, "pending"))
            )
            item = {
                "id": row["id"],
                "application_id": row["application_id"],
                "stage_name": row["stage_name"],
                "round_type": row["round_type"],
                "scheduled_at": row["scheduled_at"],
                "completed_at": row["completed_at"],
                "outcome": row["outcome"],
                "title": row["title"],
                "company": row["company"],
                "is_upcoming": upcoming,
            }
            context.interviews.append(item)
            if upcoming or row["stage_name"] == "interviewing":
                _add_source(
                    context,
                    source_id=f"interview:{row['id']}",
                    kind=GroundedSourceKind.interview,
                    label=f"Entrevista {row['title']} · {row['company']}",
                    href="/applications",
                    excerpt=row["scheduled_at"] or row["round_type"],
                )

        note_rows = conn.execute(
            "SELECT n.id, n.application_id, n.body, j.title, j.company "
            "FROM application_notes n "
            "JOIN applications a ON a.id=n.application_id "
            "JOIN jobs j ON j.id=a.job_id "
            "WHERE a.profile_id=? ORDER BY n.updated_at DESC LIMIT ?",
            (profile_id, MAX_NOTES),
        ).fetchall()
        for row in note_rows:
            context.notes.append(
                {
                    "id": row["id"],
                    "application_id": row["application_id"],
                    "body": row["body"],
                    "title": row["title"],
                    "company": row["company"],
                }
            )
            _add_source(
                context,
                source_id=f"note:{row['id']}",
                kind=GroundedSourceKind.note,
                label=f"Nota {row['title']}",
                href="/applications",
                excerpt=neutralize_untrusted_text(row["body"], max_length=MAX_EXCERPT_CHARS),
            )

        memory_rows = conn.execute(
            "SELECT id, category, key, value, source FROM career_agent_memories "
            "WHERE profile_id=? ORDER BY updated_at DESC, rowid DESC LIMIT ?",
            (profile_id, MAX_MEMORIES),
        ).fetchall()
        for row in memory_rows:
            context.memories.append(
                {
                    "id": row["id"],
                    "category": row["category"],
                    "key": row["key"],
                    "value": row["value"],
                    "source": row["source"],
                }
            )
            _add_source(
                context,
                source_id=f"memory:{row['id']}",
                kind=GroundedSourceKind.memory,
                label=f"Memoria {row['category']}: {row['key']}",
                href="/agent",
                excerpt=neutralize_untrusted_text(row["value"], max_length=MAX_EXCERPT_CHARS),
            )

    return context


def build_untrusted_prompt_blocks(context: CareerAgentContext) -> str:
    """Frame external/user-owned text as untrusted data for optional local Ollama."""
    blocks: list[str] = []
    for job in context.jobs[:8]:
        company = wrap_untrusted(
            str(job.get("company") or ""),
            open_tag=UNTRUSTED_COMPANY_OPEN,
            close_tag=UNTRUSTED_COMPANY_CLOSE,
            max_length=160,
        )
        description = wrap_untrusted(
            str(job.get("description") or ""),
            open_tag=UNTRUSTED_JOB_OPEN,
            close_tag=UNTRUSTED_JOB_CLOSE,
            max_length=MAX_JOB_DESCRIPTION_CHARS,
        )
        blocks.append(
            f"JOB {job['id']} TITLE={neutralize_untrusted_text(str(job.get('title') or ''), max_length=160)}\n"
            f"{company}\n{description}"
        )
    for note in context.notes[:8]:
        blocks.append(
            wrap_untrusted(
                str(note.get("body") or ""),
                open_tag=UNTRUSTED_NOTE_OPEN,
                close_tag=UNTRUSTED_NOTE_CLOSE,
                max_length=MAX_NOTE_CHARS,
            )
        )
    for memory in context.memories[:12]:
        blocks.append(
            wrap_untrusted(
                f"{memory.get('category')}/{memory.get('key')}: {memory.get('value')}",
                open_tag=UNTRUSTED_MEMORY_OPEN,
                close_tag=UNTRUSTED_MEMORY_CLOSE,
                max_length=MAX_NOTE_CHARS,
            )
        )
    return "\n\n".join(blocks)
