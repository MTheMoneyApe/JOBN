"""Encrypted SQLCipher repository for MISSION-16 application tracking."""

from __future__ import annotations

import re
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from .application_models import ApplicationState, SubmissionMode
from .application_repository import ApplicationNotFoundError
from .application_tracking_models import (
    MAX_FOLLOW_UP_SUMMARY_LENGTH,
    MAX_NOTE_LENGTH,
    MAX_ROUND_TYPE_LENGTH,
    UPCOMING_WINDOW_DAYS,
    ApplicationFollowUp,
    ApplicationNote,
    ApplicationStageEvent,
    ApplicationTrackingOverview,
    ApplicationTrackingSnapshot,
    CreateFollowUpRequest,
    CreateNoteRequest,
    CreateStageEventRequest,
    FollowUpDueFilter,
    FollowUpStatus,
    PipelineStage,
    SetPipelineStageRequest,
    StageOutcome,
    TrackingApplicationSummary,
    UpdateFollowUpRequest,
    UpdateNoteRequest,
    UpdateStageEventRequest,
)
from .application_validation import ApplicationValidationError
from .repository import NotFoundError
from .storage import EncryptedStorage

_CONTROL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_TRACKING_NOTICE = (
    "Local human-in-the-loop tracking only. JOBN never submits applications, "
    "never sends follow-up emails, and never contacts employers."
)


def _now() -> datetime:
    return datetime.now(UTC)


def _now_iso() -> str:
    return _now().isoformat()


class ApplicationTrackingNotFoundError(NotFoundError):
    pass


class ApplicationStageEventNotFoundError(ApplicationTrackingNotFoundError):
    pass


class ApplicationFollowUpNotFoundError(ApplicationTrackingNotFoundError):
    pass


class ApplicationNoteNotFoundError(ApplicationTrackingNotFoundError):
    pass


class ApplicationTrackingValidationError(ApplicationValidationError):
    pass


def sanitize_tracking_text(value: str, *, max_length: int, field: str) -> str:
    cleaned = _CONTROL_RE.sub("", value).strip()
    if not cleaned:
        raise ApplicationTrackingValidationError(f"{field} is required.")
    if len(cleaned) > max_length:
        raise ApplicationTrackingValidationError(f"{field} exceeds maximum length.")
    return cleaned


def parse_tracking_timestamp(value: str | None, *, field: str, required: bool = False) -> str | None:
    if value is None or not str(value).strip():
        if required:
            raise ApplicationTrackingValidationError(f"{field} is required.")
        return None
    raw = str(value).strip()
    try:
        parsed = datetime.fromisoformat(raw)
    except ValueError as exc:
        raise ApplicationTrackingValidationError(f"{field} must be an ISO-8601 timestamp.") from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC).isoformat()


def _parse_stored_timestamp(value: str) -> datetime:
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


class ApplicationTrackingRepository:
    def __init__(self, storage: EncryptedStorage):
        self.storage = storage

    def _require_application(self, conn: Any, application_id: str) -> Any:
        row = conn.execute(
            "SELECT * FROM applications WHERE id=?", (application_id,)
        ).fetchone()
        if not row:
            raise ApplicationNotFoundError(f"Application {application_id} not found")
        if row["submission_mode"] != SubmissionMode.manual_only.value:
            raise ApplicationTrackingValidationError(
                "Only submission_mode='manual_only' is permitted."
            )
        return row

    def _require_submitted(self, row: Any) -> None:
        if row["state"] != ApplicationState.submitted.value:
            raise ApplicationTrackingValidationError(
                "Pipeline tracking is available only after the application is marked submitted."
            )

    def _stage_event_from_row(self, row: Any) -> ApplicationStageEvent:
        return ApplicationStageEvent(
            id=row["id"],
            application_id=row["application_id"],
            stage_name=PipelineStage(row["stage_name"]),
            round_type=row["round_type"],
            scheduled_at=row["scheduled_at"],
            completed_at=row["completed_at"],
            outcome=StageOutcome(row["outcome"]) if row["outcome"] else None,
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    def _follow_up_from_row(self, row: Any, *, now: datetime | None = None) -> ApplicationFollowUp:
        current = now or _now()
        due = _parse_stored_timestamp(row["due_at"])
        pending = row["status"] == FollowUpStatus.pending.value
        overdue = pending and due < current
        upcoming = pending and current <= due <= current + timedelta(days=UPCOMING_WINDOW_DAYS)
        return ApplicationFollowUp(
            id=row["id"],
            application_id=row["application_id"],
            due_at=row["due_at"],
            summary=row["summary"],
            status=FollowUpStatus(row["status"]),
            created_at=row["created_at"],
            updated_at=row["updated_at"],
            completed_at=row["completed_at"],
            is_overdue=overdue,
            is_upcoming=upcoming,
        )

    def _note_from_row(self, row: Any) -> ApplicationNote:
        return ApplicationNote(
            id=row["id"],
            application_id=row["application_id"],
            body=row["body"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    def get_tracking(self, application_id: str) -> ApplicationTrackingSnapshot:
        now = _now()
        with self.storage.transaction() as conn:
            row = self._require_application(conn, application_id)
            events = [
                self._stage_event_from_row(item)
                for item in conn.execute(
                    "SELECT * FROM application_stage_events WHERE application_id=? "
                    "ORDER BY created_at ASC, rowid ASC",
                    (application_id,),
                ).fetchall()
            ]
            follow_ups = [
                self._follow_up_from_row(item, now=now)
                for item in conn.execute(
                    "SELECT * FROM application_follow_ups WHERE application_id=? "
                    "ORDER BY due_at ASC, rowid ASC",
                    (application_id,),
                ).fetchall()
            ]
            notes = [
                self._note_from_row(item)
                for item in conn.execute(
                    "SELECT * FROM application_notes WHERE application_id=? "
                    "ORDER BY created_at DESC, rowid DESC",
                    (application_id,),
                ).fetchall()
            ]
        pipeline = row["pipeline_stage"]
        return ApplicationTrackingSnapshot(
            application_id=row["id"],
            profile_id=row["profile_id"],
            state=row["state"],
            submission_mode=row["submission_mode"],
            pipeline_stage=PipelineStage(pipeline) if pipeline else None,
            pipeline_stage_updated_at=row["pipeline_stage_updated_at"],
            tracking_available=row["state"] == ApplicationState.submitted.value,
            stage_events=events,
            follow_ups=follow_ups,
            notes=notes,
            overdue_follow_up_count=sum(1 for item in follow_ups if item.is_overdue),
            upcoming_follow_up_count=sum(1 for item in follow_ups if item.is_upcoming),
            human_boundary_notice=_TRACKING_NOTICE,
        )

    def get_overview(
        self,
        profile_id: str,
        *,
        pipeline_stage: str | PipelineStage | None = None,
        follow_up: str | FollowUpDueFilter | None = None,
    ) -> ApplicationTrackingOverview:
        now = _now()
        stage_filter = (
            pipeline_stage.value if isinstance(pipeline_stage, PipelineStage) else pipeline_stage
        )
        due_filter = follow_up.value if isinstance(follow_up, FollowUpDueFilter) else follow_up
        if stage_filter and stage_filter not in {item.value for item in PipelineStage}:
            raise ApplicationTrackingValidationError("Unknown pipeline stage filter.")
        if due_filter and due_filter not in {item.value for item in FollowUpDueFilter}:
            raise ApplicationTrackingValidationError("Unknown follow-up filter.")

        with self.storage.transaction() as conn:
            profile = conn.execute(
                "SELECT profile_uuid FROM profiles WHERE profile_uuid=?",
                (profile_id,),
            ).fetchone()
            if not profile:
                raise NotFoundError(f"Profile {profile_id} not found")
            app_rows = conn.execute(
                "SELECT id, job_id, state, pipeline_stage FROM applications "
                "WHERE profile_id=? ORDER BY created_at DESC, rowid DESC",
                (profile_id,),
            ).fetchall()
            follow_rows = conn.execute(
                "SELECT f.* FROM application_follow_ups f "
                "JOIN applications a ON a.id=f.application_id "
                "WHERE a.profile_id=?",
                (profile_id,),
            ).fetchall()
            note_counts = {
                item["application_id"]: item["n"]
                for item in conn.execute(
                    "SELECT n.application_id AS application_id, COUNT(*) AS n "
                    "FROM application_notes n "
                    "JOIN applications a ON a.id=n.application_id "
                    "WHERE a.profile_id=? GROUP BY n.application_id",
                    (profile_id,),
                ).fetchall()
            }

        follow_ups = [self._follow_up_from_row(item, now=now) for item in follow_rows]
        by_app: dict[str, list[ApplicationFollowUp]] = {}
        for item in follow_ups:
            by_app.setdefault(item.application_id, []).append(item)

        pipeline_counts = {stage.value: 0 for stage in PipelineStage}
        summaries: list[TrackingApplicationSummary] = []
        for row in app_rows:
            stage = row["pipeline_stage"]
            if stage in pipeline_counts:
                pipeline_counts[stage] += 1
            app_follow_ups = by_app.get(row["id"], [])
            overdue_count = sum(1 for item in app_follow_ups if item.is_overdue)
            upcoming_count = sum(1 for item in app_follow_ups if item.is_upcoming)
            pending_count = sum(
                1 for item in app_follow_ups if item.status == FollowUpStatus.pending
            )
            if stage_filter and stage != stage_filter:
                continue
            if due_filter == FollowUpDueFilter.overdue.value and overdue_count == 0:
                continue
            if due_filter == FollowUpDueFilter.upcoming.value and upcoming_count == 0:
                continue
            if due_filter == FollowUpDueFilter.pending.value and pending_count == 0:
                continue
            summaries.append(
                TrackingApplicationSummary(
                    application_id=row["id"],
                    job_id=row["job_id"],
                    state=row["state"],
                    pipeline_stage=PipelineStage(stage) if stage else None,
                    overdue_follow_up_count=overdue_count,
                    upcoming_follow_up_count=upcoming_count,
                    pending_follow_up_count=pending_count,
                    note_count=int(note_counts.get(row["id"], 0)),
                )
            )

        return ApplicationTrackingOverview(
            profile_id=profile_id,
            pipeline_counts=pipeline_counts,
            follow_up_overdue_count=sum(1 for item in follow_ups if item.is_overdue),
            follow_up_upcoming_count=sum(1 for item in follow_ups if item.is_upcoming),
            follow_up_pending_count=sum(
                1 for item in follow_ups if item.status == FollowUpStatus.pending
            ),
            applications=summaries,
            human_boundary_notice=_TRACKING_NOTICE,
        )

    def set_pipeline_stage(
        self, application_id: str, request: SetPipelineStageRequest
    ) -> ApplicationTrackingSnapshot:
        timestamp = _now_iso()
        round_type = (
            sanitize_tracking_text(
                request.round_type, max_length=MAX_ROUND_TYPE_LENGTH, field="round_type"
            )
            if request.round_type
            else None
        )
        scheduled_at = parse_tracking_timestamp(request.scheduled_at, field="scheduled_at")
        completed_at = parse_tracking_timestamp(request.completed_at, field="completed_at")
        with self.storage.transaction() as conn:
            row = self._require_application(conn, application_id)
            self._require_submitted(row)
            conn.execute(
                "UPDATE applications SET pipeline_stage=?, pipeline_stage_updated_at=?, "
                "updated_at=? WHERE id=?",
                (request.pipeline_stage.value, timestamp, timestamp, application_id),
            )
            conn.execute(
                "INSERT INTO application_stage_events("
                "id, application_id, stage_name, round_type, scheduled_at, completed_at, "
                "outcome, created_at, updated_at) VALUES(?,?,?,?,?,?,?,?,?)",
                (
                    str(uuid.uuid4()),
                    application_id,
                    request.pipeline_stage.value,
                    round_type,
                    scheduled_at,
                    completed_at,
                    request.outcome.value if request.outcome else None,
                    timestamp,
                    timestamp,
                ),
            )
        return self.get_tracking(application_id)

    def list_stage_events(self, application_id: str) -> list[ApplicationStageEvent]:
        return self.get_tracking(application_id).stage_events

    def create_stage_event(
        self, application_id: str, request: CreateStageEventRequest
    ) -> ApplicationStageEvent:
        timestamp = _now_iso()
        event_id = str(uuid.uuid4())
        round_type = (
            sanitize_tracking_text(
                request.round_type, max_length=MAX_ROUND_TYPE_LENGTH, field="round_type"
            )
            if request.round_type
            else None
        )
        scheduled_at = parse_tracking_timestamp(request.scheduled_at, field="scheduled_at")
        completed_at = parse_tracking_timestamp(request.completed_at, field="completed_at")
        with self.storage.transaction() as conn:
            row = self._require_application(conn, application_id)
            self._require_submitted(row)
            conn.execute(
                "INSERT INTO application_stage_events("
                "id, application_id, stage_name, round_type, scheduled_at, completed_at, "
                "outcome, created_at, updated_at) VALUES(?,?,?,?,?,?,?,?,?)",
                (
                    event_id,
                    application_id,
                    request.stage_name.value,
                    round_type,
                    scheduled_at,
                    completed_at,
                    request.outcome.value if request.outcome else None,
                    timestamp,
                    timestamp,
                ),
            )
            stored = conn.execute(
                "SELECT * FROM application_stage_events WHERE id=?", (event_id,)
            ).fetchone()
        return self._stage_event_from_row(stored)

    def update_stage_event(
        self,
        application_id: str,
        event_id: str,
        request: UpdateStageEventRequest,
    ) -> ApplicationStageEvent:
        timestamp = _now_iso()
        with self.storage.transaction() as conn:
            self._require_application(conn, application_id)
            row = conn.execute(
                "SELECT * FROM application_stage_events WHERE id=? AND application_id=?",
                (event_id, application_id),
            ).fetchone()
            if not row:
                raise ApplicationStageEventNotFoundError(
                    f"Stage event {event_id} not found"
                )
            stage_name = request.stage_name.value if request.stage_name else row["stage_name"]
            if request.round_type is None:
                round_type = row["round_type"]
            elif request.round_type == "":
                round_type = None
            else:
                round_type = sanitize_tracking_text(
                    request.round_type, max_length=MAX_ROUND_TYPE_LENGTH, field="round_type"
                )
            scheduled_at = (
                parse_tracking_timestamp(request.scheduled_at, field="scheduled_at")
                if request.scheduled_at is not None
                else row["scheduled_at"]
            )
            completed_at = (
                parse_tracking_timestamp(request.completed_at, field="completed_at")
                if request.completed_at is not None
                else row["completed_at"]
            )
            outcome = request.outcome.value if request.outcome else row["outcome"]
            conn.execute(
                "UPDATE application_stage_events SET stage_name=?, round_type=?, "
                "scheduled_at=?, completed_at=?, outcome=?, updated_at=? WHERE id=?",
                (
                    stage_name,
                    round_type,
                    scheduled_at,
                    completed_at,
                    outcome,
                    timestamp,
                    event_id,
                ),
            )
            stored = conn.execute(
                "SELECT * FROM application_stage_events WHERE id=?", (event_id,)
            ).fetchone()
        return self._stage_event_from_row(stored)

    def list_follow_ups(
        self,
        application_id: str,
        *,
        due: str | FollowUpDueFilter | None = None,
        status: str | FollowUpStatus | None = None,
    ) -> list[ApplicationFollowUp]:
        items = self.get_tracking(application_id).follow_ups
        due_filter = due.value if isinstance(due, FollowUpDueFilter) else due
        status_filter = status.value if isinstance(status, FollowUpStatus) else status
        if due_filter and due_filter not in {item.value for item in FollowUpDueFilter}:
            raise ApplicationTrackingValidationError("Unknown follow-up filter.")
        if status_filter and status_filter not in {item.value for item in FollowUpStatus}:
            raise ApplicationTrackingValidationError("Unknown follow-up status.")
        filtered = items
        if status_filter:
            filtered = [item for item in filtered if item.status.value == status_filter]
        if due_filter == FollowUpDueFilter.overdue.value:
            filtered = [item for item in filtered if item.is_overdue]
        elif due_filter == FollowUpDueFilter.upcoming.value:
            filtered = [item for item in filtered if item.is_upcoming]
        elif due_filter == FollowUpDueFilter.pending.value:
            filtered = [item for item in filtered if item.status == FollowUpStatus.pending]
        return filtered

    def create_follow_up(
        self, application_id: str, request: CreateFollowUpRequest
    ) -> ApplicationFollowUp:
        timestamp = _now_iso()
        follow_up_id = str(uuid.uuid4())
        due_at = parse_tracking_timestamp(request.due_at, field="due_at", required=True)
        summary = sanitize_tracking_text(
            request.summary, max_length=MAX_FOLLOW_UP_SUMMARY_LENGTH, field="summary"
        )
        with self.storage.transaction() as conn:
            self._require_application(conn, application_id)
            conn.execute(
                "INSERT INTO application_follow_ups("
                "id, application_id, due_at, summary, status, created_at, updated_at, completed_at"
                ") VALUES(?,?,?,?,?,?,?,?)",
                (
                    follow_up_id,
                    application_id,
                    due_at,
                    summary,
                    FollowUpStatus.pending.value,
                    timestamp,
                    timestamp,
                    None,
                ),
            )
            stored = conn.execute(
                "SELECT * FROM application_follow_ups WHERE id=?", (follow_up_id,)
            ).fetchone()
        return self._follow_up_from_row(stored)

    def update_follow_up(
        self,
        application_id: str,
        follow_up_id: str,
        request: UpdateFollowUpRequest,
    ) -> ApplicationFollowUp:
        timestamp = _now_iso()
        with self.storage.transaction() as conn:
            self._require_application(conn, application_id)
            row = conn.execute(
                "SELECT * FROM application_follow_ups WHERE id=? AND application_id=?",
                (follow_up_id, application_id),
            ).fetchone()
            if not row:
                raise ApplicationFollowUpNotFoundError(f"Follow-up {follow_up_id} not found")
            due_at = (
                parse_tracking_timestamp(request.due_at, field="due_at", required=True)
                if request.due_at is not None
                else row["due_at"]
            )
            summary = (
                sanitize_tracking_text(
                    request.summary,
                    max_length=MAX_FOLLOW_UP_SUMMARY_LENGTH,
                    field="summary",
                )
                if request.summary is not None
                else row["summary"]
            )
            status = request.status.value if request.status else row["status"]
            completed_at = row["completed_at"]
            if status == FollowUpStatus.completed.value:
                completed_at = completed_at or timestamp
            elif status == FollowUpStatus.pending.value:
                completed_at = None
            conn.execute(
                "UPDATE application_follow_ups SET due_at=?, summary=?, status=?, "
                "updated_at=?, completed_at=? WHERE id=?",
                (due_at, summary, status, timestamp, completed_at, follow_up_id),
            )
            stored = conn.execute(
                "SELECT * FROM application_follow_ups WHERE id=?", (follow_up_id,)
            ).fetchone()
        return self._follow_up_from_row(stored)

    def list_notes(self, application_id: str) -> list[ApplicationNote]:
        return self.get_tracking(application_id).notes

    def create_note(self, application_id: str, request: CreateNoteRequest) -> ApplicationNote:
        timestamp = _now_iso()
        note_id = str(uuid.uuid4())
        body = sanitize_tracking_text(request.body, max_length=MAX_NOTE_LENGTH, field="body")
        with self.storage.transaction() as conn:
            self._require_application(conn, application_id)
            conn.execute(
                "INSERT INTO application_notes(id, application_id, body, created_at, updated_at) "
                "VALUES(?,?,?,?,?)",
                (note_id, application_id, body, timestamp, timestamp),
            )
            stored = conn.execute(
                "SELECT * FROM application_notes WHERE id=?", (note_id,)
            ).fetchone()
        return self._note_from_row(stored)

    def update_note(
        self, application_id: str, note_id: str, request: UpdateNoteRequest
    ) -> ApplicationNote:
        timestamp = _now_iso()
        body = sanitize_tracking_text(request.body, max_length=MAX_NOTE_LENGTH, field="body")
        with self.storage.transaction() as conn:
            self._require_application(conn, application_id)
            row = conn.execute(
                "SELECT * FROM application_notes WHERE id=? AND application_id=?",
                (note_id, application_id),
            ).fetchone()
            if not row:
                raise ApplicationNoteNotFoundError(f"Note {note_id} not found")
            conn.execute(
                "UPDATE application_notes SET body=?, updated_at=? WHERE id=?",
                (body, timestamp, note_id),
            )
            stored = conn.execute(
                "SELECT * FROM application_notes WHERE id=?", (note_id,)
            ).fetchone()
        return self._note_from_row(stored)

    def delete_note(self, application_id: str, note_id: str) -> None:
        with self.storage.transaction() as conn:
            self._require_application(conn, application_id)
            row = conn.execute(
                "SELECT id FROM application_notes WHERE id=? AND application_id=?",
                (note_id, application_id),
            ).fetchone()
            if not row:
                raise ApplicationNoteNotFoundError(f"Note {note_id} not found")
            conn.execute("DELETE FROM application_notes WHERE id=?", (note_id,))
