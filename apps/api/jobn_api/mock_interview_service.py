"""Persistence and profile scoping for deterministic local mock interviews."""

from __future__ import annotations

import json
import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from .career_agent_context import _json_list
from .career_agent_sanitize import neutralize_untrusted_text
from .mock_interview_engine import (
    Category,
    Fact,
    InterviewContext,
    Locale,
    clean,
    evaluate,
    fact_text,
    generate_questions,
    summarize,
)
from .models import ReviewState
from .repository import NotFoundError, Repository, utc_now
from .requirement_analysis import deterministic_requirements


class MockInterviewConflictError(ValueError):
    pass


class MockInterviewCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    locale: Locale = "es"
    profile_id: str | None = Field(default=None, min_length=1, max_length=128)


class MockAnswerRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    answer: str = Field(min_length=1, max_length=6000)
    profile_id: str | None = Field(default=None, min_length=1, max_length=128)


class SupportPoint(BaseModel):
    fact_id: str
    text: str


class TurnFeedback(BaseModel):
    strengths: list[str]
    improvements: list[str]
    support_points: list[SupportPoint]


class MockSummary(BaseModel):
    strengths: list[str]
    gaps_to_strengthen: list[str]
    next_step: str
    averages: dict[str, int]


class MockTurn(BaseModel):
    id: str
    turn_index: int
    category: Category
    question_text: str
    expected_focus: dict[str, Any]
    user_answer: str | None = None
    score_clarity: int | None = None
    score_evidence: int | None = None
    score_alignment: int | None = None
    turn_score: int | None = None
    feedback: TurnFeedback | None = None
    answered_at: datetime | None = None


class MockSessionSummary(BaseModel):
    id: str
    profile_id: str
    application_id: str
    job_id: str
    locale: Locale
    status: Literal["in_progress", "completed"]
    total_questions: int
    current_index: int
    overall_score: int | None = None
    created_at: datetime
    completed_at: datetime | None = None


class MockSession(MockSessionSummary):
    summary: MockSummary | None = None
    current_turn: MockTurn | None = None
    turns: list[MockTurn]


def _dump(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False)


def _load(value: str | None) -> Any:
    return json.loads(value) if value else None


def _turn(row: Any) -> MockTurn:
    columns = dict(row)
    data = {key: columns[key] for key in MockTurn.model_fields if key in columns}
    return MockTurn(
        **data,
        expected_focus=_load(row["expected_focus_json"]),
        feedback=_load(row["feedback_json"]),
    )


def _header(row: Any) -> dict[str, Any]:
    return {key: row[key] for key in MockSessionSummary.model_fields}


class MockInterviewService:
    def __init__(self, repository: Repository):
        self.repository = repository
        self.storage = repository.storage

    def _application(self, application_id: str, profile_id: str | None) -> Any:
        with self.storage.transaction() as c:
            row = c.execute(
                "SELECT id, profile_id, job_id, match_id FROM applications WHERE id=?",
                (application_id,),
            ).fetchone()
        if row is None or (profile_id is not None and row["profile_id"] != profile_id):
            raise NotFoundError("Application not found")
        return row

    def _session_row(self, c: Any, session_id: str, profile_id: str | None) -> Any:
        row = c.execute(
            "SELECT s.* FROM mock_interview_sessions s JOIN applications a "
            "ON a.id=s.application_id AND a.profile_id=s.profile_id WHERE s.id=?",
            (session_id,),
        ).fetchone()
        if row is None or (profile_id is not None and row["profile_id"] != profile_id):
            raise NotFoundError("Mock interview not found")
        return row

    def _candidate(self, profile_id: str) -> tuple[list[Fact], list[tuple[str, str]], list[str]]:
        profile = self.repository.get_profile(profile_id)
        excluded = (profile.name,)
        facts: list[Fact] = []
        for fact in self.repository.list_facts(profile_id):
            if fact.profile_id != profile_id or fact.review_state != ReviewState.confirmed:
                continue
            text = fact_text(fact.fact_type, fact.value, excluded)
            if text:
                facts.append(Fact(fact.id, fact.fact_type.casefold(), text))
        experience = [
            (clean(item.title, 100, excluded), clean(item.employer, 100, excluded))
            for item in profile.work_experience
        ]
        experience = [(role, employer) for role, employer in experience if role and employer]
        anchors = [
            *(employer for _, employer in experience),
            *profile.technical_skills,
            *profile.nontechnical_skills,
            *(cert.name for cert in profile.certifications),
            *(project.name for project in profile.projects),
        ]
        return facts, experience, [a for a in anchors if len(a.strip()) > 1]

    def _context(self, application: Any) -> InterviewContext:
        profile_id, job_id = application["profile_id"], application["job_id"]
        with self.storage.transaction() as c:
            job = c.execute(
                "SELECT title, company, description FROM jobs WHERE id=?", (job_id,)
            ).fetchone()
            match = c.execute(
                "SELECT matched_skills_json, skill_gaps_json FROM job_matches "
                "WHERE profile_id=? AND job_id=? "
                "ORDER BY (id IS ?) DESC, computed_at DESC, rowid DESC LIMIT 1",
                (profile_id, job_id, application["match_id"]),
            ).fetchone()
            analysis = c.execute(
                "SELECT required_skills_json, preferred_skills_json FROM job_requirement_analyses "
                "WHERE job_id=? ORDER BY created_at DESC LIMIT 1",
                (job_id,),
            ).fetchone()
        if job is None:
            raise NotFoundError("Job not found")
        description = neutralize_untrusted_text(job["description"] or "", max_length=20_000)
        if analysis is not None:
            requirements = _json_list(analysis["required_skills_json"]) + _json_list(
                analysis["preferred_skills_json"]
            )
        else:
            parsed = deterministic_requirements(description)
            requirements = parsed.required_skills + parsed.preferred_skills
        facts, experience, anchors = self._candidate(profile_id)
        return InterviewContext(
            title=clean(job["title"], 120) or "—",
            company=clean(job["company"], 120) or "—",
            description=clean(description, 4000),
            requirements=requirements,
            matched=_json_list(match["matched_skills_json"]) if match else [],
            gaps=_json_list(match["skill_gaps_json"]) if match else [],
            facts=facts,
            experience=experience,
            anchors=anchors,
        )

    def create(self, application_id: str, request: MockInterviewCreate) -> MockSession:
        application = self._application(application_id, request.profile_id)
        profile_id = application["profile_id"]
        context = self._context(application)
        session_id = str(uuid.uuid4())
        with self.storage.transaction() as c:
            previous = c.execute(
                "SELECT COUNT(*) FROM mock_interview_sessions "
                "WHERE profile_id=? AND application_id=?",
                (profile_id, application_id),
            ).fetchone()[0]
            questions = generate_questions(context, request.locale, previous)
            c.execute(
                "INSERT INTO mock_interview_sessions(id,profile_id,application_id,job_id,"
                "locale,status,total_questions,current_index,created_at) "
                "VALUES(?,?,?,?,?,'in_progress',?,0,?)",
                (session_id, profile_id, application_id, application["job_id"],
                 request.locale, len(questions), utc_now()),
            )
            c.executemany(
                "INSERT INTO mock_interview_turns(id,session_id,profile_id,turn_index,"
                "category,question_text,expected_focus_json) VALUES(?,?,?,?,?,?,?)",
                [
                    (str(uuid.uuid4()), session_id, profile_id, index, q.category, q.text,
                     _dump(q.focus))
                    for index, q in enumerate(questions)
                ],
            )
        return self.get(session_id, profile_id)

    def list_for_application(
        self, application_id: str, profile_id: str | None = None
    ) -> list[MockSessionSummary]:
        owner = self._application(application_id, profile_id)["profile_id"]
        with self.storage.transaction() as c:
            rows = c.execute(
                "SELECT * FROM mock_interview_sessions WHERE profile_id=? AND application_id=? "
                "ORDER BY created_at DESC, rowid DESC LIMIT 50",
                (owner, application_id),
            ).fetchall()
        return [MockSessionSummary(**_header(row)) for row in rows]

    def _turns(self, c: Any, row: Any) -> list[MockTurn]:
        rows = c.execute(
            "SELECT * FROM mock_interview_turns WHERE session_id=? AND profile_id=? "
            "ORDER BY turn_index",
            (row["id"], row["profile_id"]),
        ).fetchall()
        return [_turn(item) for item in rows]

    def get(self, session_id: str, profile_id: str | None = None) -> MockSession:
        with self.storage.transaction() as c:
            row = self._session_row(c, session_id, profile_id)
            turns = self._turns(c, row)
        index = row["current_index"]
        return MockSession(
            **_header(row),
            summary=_load(row["summary_json"]),
            current_turn=turns[index] if index < len(turns) else None,
            turns=turns,
        )

    def answer(self, session_id: str, turn_index: int, request: MockAnswerRequest) -> MockSession:
        with self.storage.transaction() as c:
            row = self._session_row(c, session_id, request.profile_id)
        profile_id, locale = row["profile_id"], row["locale"]
        # Re-read facts so a fact rejected mid-session is no longer offered.
        facts, _, anchors = self._candidate(profile_id)
        now = utc_now()
        with self.storage.transaction() as c:
            row = self._session_row(c, session_id, profile_id)
            if not 0 <= turn_index < row["total_questions"]:
                raise NotFoundError("Mock interview turn not found")
            if row["status"] != "in_progress" or turn_index != row["current_index"]:
                raise MockInterviewConflictError("Only the current turn can be answered")
            turn = self._turns(c, row)[turn_index]
            result = evaluate(
                turn.category, turn.expected_focus, request.answer, locale, facts, anchors
            )
            c.execute(
                "UPDATE mock_interview_turns SET user_answer=?,score_clarity=?,score_evidence=?,"
                "score_alignment=?,turn_score=?,feedback_json=?,answered_at=? "
                "WHERE id=? AND profile_id=?",
                (request.answer, result["clarity"], result["evidence"], result["alignment"],
                 result["turn_score"], _dump(result["feedback"]), now, turn.id, profile_id),
            )
            next_index = turn_index + 1
            if next_index < row["total_questions"]:
                c.execute(
                    "UPDATE mock_interview_sessions SET current_index=? "
                    "WHERE id=? AND profile_id=?",
                    (next_index, session_id, profile_id),
                )
            else:
                overall, summary = summarize(
                    [
                        {
                            "category": item.category,
                            "focus": item.expected_focus,
                            "clarity": item.score_clarity,
                            "evidence": item.score_evidence,
                            "alignment": item.score_alignment,
                            "turn_score": item.turn_score,
                        }
                        for item in self._turns(c, row)
                    ],
                    locale,
                )
                c.execute(
                    "UPDATE mock_interview_sessions SET current_index=?,status='completed',"
                    "overall_score=?,summary_json=?,completed_at=? WHERE id=? AND profile_id=?",
                    (next_index, overall, _dump(summary), now, session_id, profile_id),
                )
        return self.get(session_id, profile_id)
