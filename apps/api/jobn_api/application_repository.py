"""
Encrypted transactional SQLCipher repository for MISSION-06 Application Assistant.

Guarantees (MISSION-06 Sections 2, 4, 5, 6, 7, 8, 12, 17, 19-23, 30, 31):
- `SubmissionMode.manual_only` invariant; no automated external submission exists.
- Cross-profile, cross-job, cross-application, and wrong-type references are rejected.
- Attached M05 resume/cover letter must belong to `(profile_id, job_id)`, match
  `document_type`, and be `approved` and current (not stale/superseded).
- Attached `match_id` and `supersedes_application_id` must belong to `(profile_id, job_id)`.
- Closed jobs are rejected at creation and readiness/approval.
- Authoritative provenance (`confirmed_fact`, `approved_document`) is verified against
  SQLCipher DB state; caller-supplied metadata is never trusted.
- Staleness checks profile hash, job hash, job open status, attached documents, and
  cited answer provenance; staleness invalidates `approved` / `opened_external`.
- Audit events (`application_events`) record state transitions with safe metadata only
  (never duplicating PII answer bodies).
- Upstream M01-M05 master tables are never mutated by M06 operations.
"""

import hashlib
import json
import uuid
from datetime import UTC, datetime
from typing import Any

from .application_models import (
    AnswerEvidenceKind,
    AnswerEvidenceRef,
    AnswerGenerationMode,
    AnswerStatus,
    ApplicationAnswer,
    ApplicationEvent,
    ApplicationEventType,
    ApplicationPacket,
    ApplicationQuestion,
    ApplicationReadinessReport,
    ApplicationStalenessResult,
    ApplicationState,
    ApplicationTransitionRequest,
    CreateApplicationQuestionRequest,
    CreateApplicationRequest,
    QuestionSensitivity,
    QuestionSource,
    QuestionType,
    SubmissionMode,
    UpsertApplicationAnswerRequest,
)
from .application_validation import (
    ALLOWED_INITIAL_STATES,
    PRE_SUBMISSION_STATES,
    TERMINAL_STATES,
    ApplicationStateTransitionError,
    ApplicationValidationError,
    classify_question_sensitivity,
    validate_answer_upsert,
    validate_application_url,
    validate_packet_readiness,
    validate_state_transition,
)
from .document_models import DocumentState, DocumentType
from .repository import NotFoundError
from .storage import EncryptedStorage


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _canonical_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _text_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class ApplicationNotFoundError(NotFoundError):
    pass


class ApplicationQuestionNotFoundError(NotFoundError):
    pass


class ApplicationRepository:
    def __init__(self, storage: EncryptedStorage):
        self.storage = storage

    def _compute_current_profile_hash(self, conn: Any, profile_id: str) -> str | None:
        prof_row = conn.execute(
            "SELECT data_json FROM profiles WHERE profile_uuid=?",
            (profile_id,),
        ).fetchone()
        if not prof_row:
            return None
        facts = conn.execute(
            "SELECT fact_type, value_json, source_excerpt FROM resume_facts "
            "WHERE profile_id=? AND review_state='confirmed' ORDER BY id",
            (profile_id,),
        ).fetchall()
        data = json.loads(prof_row["data_json"])
        confirmed_facts = [
            {
                "fact_type": item["fact_type"],
                "value": json.loads(item["value_json"]),
                "source_excerpt": item["source_excerpt"],
            }
            for item in facts
        ]
        payload = {**data, "confirmed_facts": confirmed_facts}
        return hashlib.sha256(_canonical_json(payload).encode("utf-8")).hexdigest()

    def _compute_m05_document_profile_hash(self, conn: Any, profile_id: str) -> str | None:
        """
        Compatibility bridge for protected M05 (`document_evidence.collect_candidate_evidence`).

        Deliberately replicates M05's exact canonical profile hash persisted in
        `document_drafts.source_profile_hash`. This is NOT the M06 application-packet
        profile hash (`applications.source_profile_hash`, computed by
        `_compute_current_profile_hash`). Its sole purpose is verifying whether an
        attached M05 `document_drafts` row is still current relative to its source
        profile. Any future change to M05 canonicalization must preserve the parity
        tests in `test_application_main_integration.py`.
        """
        prof_row = conn.execute(
            "SELECT data_json FROM profiles WHERE profile_uuid=?",
            (profile_id,),
        ).fetchone()
        if not prof_row:
            return None
        fact_rows = conn.execute(
            "SELECT fact_type, value_json FROM resume_facts "
            "WHERE profile_id=? AND review_state='confirmed' ORDER BY id",
            (profile_id,),
        ).fetchall()
        data = json.loads(prof_row["data_json"])
        name_val = data.get("name")
        email_val = data.get("email")
        phone_val = data.get("phone")
        loc_val = data.get("location")
        identity = {
            "name": name_val.strip() if isinstance(name_val, str) and name_val.strip() else None,
            "email": email_val.strip() if isinstance(email_val, str) and email_val.strip() else None,
            "phone": phone_val.strip() if isinstance(phone_val, str) and phone_val.strip() else None,
            "location": loc_val.strip() if isinstance(loc_val, str) and loc_val.strip() else None,
        }
        tech_skills = data.get("technical_skills") or []
        nontech_skills = data.get("nontechnical_skills") or []
        confirmed_facts = [
            {
                "fact_type": item["fact_type"],
                "value": json.loads(item["value_json"]),
            }
            for item in fact_rows
        ]
        authoritative_payload = {
            "identity": identity,
            "headline": data.get("headline"),
            "summary": data.get("summary"),
            "technical_skills": sorted([s.strip().casefold() for s in tech_skills]),
            "nontechnical_skills": sorted([s.strip().casefold() for s in nontech_skills]),
            "work_experience": data.get("work_experience") or [],
            "education": data.get("education") or [],
            "certifications": data.get("certifications") or [],
            "languages": data.get("languages") or [],
            "projects": data.get("projects") or [],
            "freelance_experience": data.get("freelance_experience"),
            "web3_experience": data.get("web3_experience"),
            "confirmed_facts": sorted(
                confirmed_facts,
                key=lambda x: _canonical_json(x),
            ),
        }
        return _text_hash(_canonical_json(authoritative_payload))

    def _compute_m05_document_job_hash(self, conn: Any, job_id: str) -> str | None:
        """
        Compatibility bridge for protected M05 (`document_evidence.collect_job_requirements`).

        Deliberately replicates M05's exact canonical job hash persisted in
        `document_drafts.source_job_hash`. This is NOT the M06 application-packet
        job hash (`applications.source_job_hash`, which tracks `jobs.content_hash`).
        Its sole purpose is verifying whether an attached M05 `document_drafts` row
        is still current relative to its source job. Any future change to M05
        canonicalization must preserve the parity tests in
        `test_application_main_integration.py`.
        """
        job_row = conn.execute(
            "SELECT title, company, description, location, workplace_type, "
            "employment_type, department FROM jobs WHERE id=?",
            (job_id,),
        ).fetchone()
        if not job_row:
            return None
        job_hash_payload = {
            "title": job_row["title"],
            "company": job_row["company"],
            "description": job_row["description"] or "",
            "location": job_row["location"],
            "workplace_type": job_row["workplace_type"] or "unknown",
            "employment_type": job_row["employment_type"],
            "department": job_row["department"],
        }
        return _text_hash(_canonical_json(job_hash_payload))

    def _validate_document_attachment(
        self,
        conn: Any,
        *,
        document_id: str,
        profile_id: str,
        job_id: str,
        expected_type: DocumentType,
        expected_m05_profile_hash: str | None = None,
        expected_m05_job_hash: str | None = None,
    ) -> str:
        """
        Verify a document exists, belongs to `(profile_id, job_id)`, matches
        `expected_type`, is currently `approved`, and is not stale relative to
        M05's canonical profile/job source hashes. Returns SHA-256 of `plain_text`.
        """
        doc_row = conn.execute(
            "SELECT id, profile_id, job_id, document_type, state, "
            "source_profile_hash, source_job_hash, plain_text "
            "FROM document_drafts WHERE id=?",
            (document_id,),
        ).fetchone()
        if not doc_row:
            raise NotFoundError(f"Document {document_id} not found")
        if doc_row["profile_id"] != profile_id or doc_row["job_id"] != job_id:
            raise ApplicationValidationError(
                f"Document '{document_id}' does not belong to profile '{profile_id}' and job '{job_id}'."
            )
        if doc_row["document_type"] != expected_type.value:
            raise ApplicationValidationError(
                f"Document '{document_id}' has type '{doc_row['document_type']}', "
                f"expected '{expected_type.value}'."
            )
        if doc_row["state"] != DocumentState.approved.value:
            raise ApplicationValidationError(
                f"Document '{document_id}' is in state '{doc_row['state']}'; "
                "only approved and current documents may be attached."
            )
        m05_profile_hash = (
            expected_m05_profile_hash
            if expected_m05_profile_hash is not None
            else self._compute_m05_document_profile_hash(conn, profile_id)
        )
        m05_job_hash = (
            expected_m05_job_hash
            if expected_m05_job_hash is not None
            else self._compute_m05_document_job_hash(conn, job_id)
        )
        if m05_profile_hash is not None and doc_row["source_profile_hash"] != m05_profile_hash:
            raise ApplicationValidationError(
                f"Document '{document_id}' is stale relative to current profile source hash."
            )
        if m05_job_hash is not None and doc_row["source_job_hash"] != m05_job_hash:
            raise ApplicationValidationError(
                f"Document '{document_id}' is stale relative to current job source hash."
            )
        return _text_hash(doc_row["plain_text"])

    def _validate_answer_evidence_with_conn(
        self,
        conn: Any,
        *,
        profile_id: str,
        job_id: str,
        evidence: list[AnswerEvidenceRef],
        require_authoritative: bool,
    ) -> list[AnswerEvidenceRef]:
        validated: list[AnswerEvidenceRef] = []
        for ref in evidence:
            ref_copy = ref.model_copy(deep=True)
            if ref_copy.kind == AnswerEvidenceKind.confirmed_fact:
                if not ref_copy.source_id or not ref_copy.source_id.strip():
                    if require_authoritative:
                        raise ApplicationValidationError(
                            "Answer citing confirmed_fact must provide a non-empty source_id."
                        )
                    validated.append(ref_copy)
                    continue
                fact_id = ref_copy.source_id.strip()
                fact_row = conn.execute(
                    "SELECT profile_id, review_state FROM resume_facts WHERE id=?",
                    (fact_id,),
                ).fetchone()
                if not fact_row:
                    if require_authoritative:
                        raise ApplicationValidationError(
                            f"Referenced fact '{fact_id}' does not exist."
                        )
                    validated.append(ref_copy)
                    continue
                if fact_row["profile_id"] != profile_id:
                    raise ApplicationValidationError(
                        f"Referenced fact '{fact_id}' belongs to another profile."
                    )
                review_state = fact_row["review_state"]
                # DB state is authoritative; overwrite any caller-forged metadata
                ref_copy.metadata["review_state"] = review_state
                if require_authoritative and review_state != "confirmed":
                    raise ApplicationValidationError(
                        f"Referenced fact '{fact_id}' has review_state '{review_state}' "
                        "and cannot support an authoritative answer."
                    )
            elif ref_copy.kind == AnswerEvidenceKind.approved_document:
                if not ref_copy.source_id or not ref_copy.source_id.strip():
                    if require_authoritative:
                        raise ApplicationValidationError(
                            "Answer citing approved_document must provide a non-empty source_id."
                        )
                    validated.append(ref_copy)
                    continue
                doc_id = ref_copy.source_id.strip()
                doc_row = conn.execute(
                    "SELECT profile_id, job_id, state FROM document_drafts WHERE id=?",
                    (doc_id,),
                ).fetchone()
                if not doc_row:
                    if require_authoritative:
                        raise ApplicationValidationError(
                            f"Referenced document '{doc_id}' does not exist."
                        )
                    validated.append(ref_copy)
                    continue
                if doc_row["profile_id"] != profile_id or doc_row["job_id"] != job_id:
                    raise ApplicationValidationError(
                        f"Referenced document '{doc_id}' belongs to another profile or job."
                    )
                doc_state = doc_row["state"]
                ref_copy.metadata["document_state"] = doc_state
                if require_authoritative and doc_state != DocumentState.approved.value:
                    raise ApplicationValidationError(
                        f"Referenced document '{doc_id}' has state '{doc_state}' "
                        "and cannot support an authoritative answer."
                    )
            validated.append(ref_copy)
        return validated

    def _record_event_with_conn(
        self,
        conn: Any,
        *,
        application_id: str,
        event_type: ApplicationEventType,
        from_state: ApplicationState | None = None,
        to_state: ApplicationState | None = None,
        metadata: dict[str, Any] | None = None,
        timestamp: str | None = None,
    ) -> ApplicationEvent:
        """Record safe non-PII state transition / lifecycle event."""
        ev_id = str(uuid.uuid4())
        ts = timestamp or _now()
        meta = metadata or {}
        conn.execute(
            "INSERT INTO application_events("
            "id, application_id, event_type, from_state, to_state, metadata_json, created_at"
            ") VALUES(?,?,?,?,?,?,?)",
            (
                ev_id,
                application_id,
                event_type.value,
                from_state.value if from_state else None,
                to_state.value if to_state else None,
                _canonical_json(meta),
                ts,
            ),
        )
        return ApplicationEvent(
            id=ev_id,
            application_id=application_id,
            event_type=event_type,
            from_state=from_state,
            to_state=to_state,
            metadata=meta,
            created_at=ts,
        )

    def _load_questions_with_conn(
        self, conn: Any, application_id: str
    ) -> list[ApplicationQuestion]:
        q_rows = conn.execute(
            "SELECT * FROM application_questions WHERE application_id=? "
            "ORDER BY ordinal ASC, created_at ASC, rowid ASC",
            (application_id,),
        ).fetchall()
        questions: list[ApplicationQuestion] = []
        for q in q_rows:
            a_row = conn.execute(
                "SELECT * FROM application_answers WHERE question_id=?", (q["id"],)
            ).fetchone()
            answer = (
                ApplicationAnswer(
                    id=a_row["id"],
                    question_id=a_row["question_id"],
                    status=AnswerStatus(a_row["status"]),
                    generation_mode=AnswerGenerationMode(a_row["generation_mode"]),
                    answer_text=a_row["answer_text"],
                    evidence=[
                        AnswerEvidenceRef(**item)
                        for item in json.loads(a_row["evidence_json"])
                    ],
                    user_confirmed_at=a_row["user_confirmed_at"],
                    created_at=a_row["created_at"],
                    updated_at=a_row["updated_at"],
                )
                if a_row
                else None
            )
            questions.append(
                ApplicationQuestion(
                    id=q["id"],
                    application_id=q["application_id"],
                    prompt=q["prompt"],
                    question_type=QuestionType(q["question_type"]),
                    required=bool(q["required"]),
                    options=json.loads(q["options_json"]),
                    source=QuestionSource(q["source"]),
                    sensitivity=QuestionSensitivity(q["sensitivity"]),
                    ordinal=q["ordinal"],
                    created_at=q["created_at"],
                    updated_at=q["updated_at"],
                    answer=answer,
                )
            )
        return questions

    def _load_events_with_conn(
        self, conn: Any, application_id: str
    ) -> list[ApplicationEvent]:
        rows = conn.execute(
            "SELECT * FROM application_events WHERE application_id=? "
            "ORDER BY created_at ASC, rowid ASC",
            (application_id,),
        ).fetchall()
        return [
            ApplicationEvent(
                id=r["id"],
                application_id=r["application_id"],
                event_type=ApplicationEventType(r["event_type"]),
                from_state=ApplicationState(r["from_state"]) if r["from_state"] else None,
                to_state=ApplicationState(r["to_state"]) if r["to_state"] else None,
                metadata=json.loads(r["metadata_json"]),
                created_at=r["created_at"],
            )
            for r in rows
        ]

    def _evaluate_staleness_with_conn(
        self,
        conn: Any,
        app_row: Any,
        *,
        current_profile_hash: str | None = None,
        current_job_hash: str | None = None,
    ) -> tuple[ApplicationStalenessResult, bool, bool, bool]:
        """
        Inspect profile, job, open status, attached documents, and cited answer
        provenance inside an open SQLCipher transaction.
        Returns `(staleness_result, has_approved_resume, has_approved_cover_letter, job_is_open)`.
        """
        job_row = conn.execute(
            "SELECT content_hash, status FROM jobs WHERE id=?",
            (app_row["job_id"],),
        ).fetchone()
        job_is_open = bool(job_row and job_row["status"] != "closed")
        if current_job_hash is None and job_row:
            current_job_hash = job_row["content_hash"]

        if current_profile_hash is None:
            current_profile_hash = self._compute_current_profile_hash(
                conn, app_row["profile_id"]
            )

        reasons: list[str] = []
        profile_stale = (
            current_profile_hash is not None
            and current_profile_hash != app_row["source_profile_hash"]
        )
        if profile_stale:
            reasons.append("source_profile_changed")

        job_stale = (
            current_job_hash is not None
            and current_job_hash != app_row["source_job_hash"]
        )
        if job_stale:
            reasons.append("source_job_changed")

        job_closed = not job_is_open
        if job_closed:
            reasons.append("target_job_closed")

        current_m05_doc_profile_hash = self._compute_m05_document_profile_hash(
            conn, app_row["profile_id"]
        )
        current_m05_doc_job_hash = self._compute_m05_document_job_hash(
            conn, app_row["job_id"]
        )

        resume_stale = False
        has_approved_resume = False
        if app_row["resume_document_id"]:
            res_row = conn.execute(
                "SELECT state, plain_text, source_profile_hash, source_job_hash "
                "FROM document_drafts WHERE id=?",
                (app_row["resume_document_id"],),
            ).fetchone()
            if not res_row:
                resume_stale = True
                reasons.append("resume_document_missing")
            elif res_row["state"] != DocumentState.approved.value:
                resume_stale = True
                reasons.append(f"resume_document_state_{res_row['state']}")
            elif (
                app_row["source_resume_hash"]
                and _text_hash(res_row["plain_text"]) != app_row["source_resume_hash"]
            ):
                resume_stale = True
                reasons.append("resume_content_changed")
            elif (
                current_m05_doc_profile_hash is not None
                and res_row["source_profile_hash"] != current_m05_doc_profile_hash
            ) or (
                current_m05_doc_job_hash is not None
                and res_row["source_job_hash"] != current_m05_doc_job_hash
            ):
                resume_stale = True
                reasons.append("resume_source_hashes_stale")
            else:
                has_approved_resume = True
        elif app_row["source_resume_hash"]:
            resume_stale = True
            reasons.append("resume_document_deleted")

        cover_letter_stale = False
        has_approved_cover_letter = False
        if app_row["cover_letter_document_id"]:
            cl_row = conn.execute(
                "SELECT state, plain_text, source_profile_hash, source_job_hash "
                "FROM document_drafts WHERE id=?",
                (app_row["cover_letter_document_id"],),
            ).fetchone()
            if not cl_row:
                cover_letter_stale = True
                reasons.append("cover_letter_document_missing")
            elif cl_row["state"] != DocumentState.approved.value:
                cover_letter_stale = True
                reasons.append(f"cover_letter_document_state_{cl_row['state']}")
            elif (
                app_row["source_cover_letter_hash"]
                and _text_hash(cl_row["plain_text"]) != app_row["source_cover_letter_hash"]
            ):
                cover_letter_stale = True
                reasons.append("cover_letter_content_changed")
            elif (
                current_m05_doc_profile_hash is not None
                and cl_row["source_profile_hash"] != current_m05_doc_profile_hash
            ) or (
                current_m05_doc_job_hash is not None
                and cl_row["source_job_hash"] != current_m05_doc_job_hash
            ):
                cover_letter_stale = True
                reasons.append("cover_letter_source_hashes_stale")
            else:
                has_approved_cover_letter = True
        elif app_row["source_cover_letter_hash"]:
            cover_letter_stale = True
            reasons.append("cover_letter_document_deleted")

        # Check provenance on confirmed/suggested answers (Section 6 & 8)
        provenance_stale = False
        questions = self._load_questions_with_conn(conn, app_row["id"])
        for q in questions:
            ans = q.answer
            if not ans or ans.status not in (
                AnswerStatus.suggested,
                AnswerStatus.user_confirmed,
            ):
                continue
            for ref in ans.evidence:
                if ref.kind == AnswerEvidenceKind.confirmed_fact and ref.source_id:
                    frow = conn.execute(
                        "SELECT review_state FROM resume_facts WHERE id=?",
                        (ref.source_id,),
                    ).fetchone()
                    if not frow or frow["review_state"] != "confirmed":
                        provenance_stale = True
                        reasons.append(f"fact_provenance_changed:{ref.source_id}")
                elif ref.kind == AnswerEvidenceKind.approved_document and ref.source_id:
                    drow = conn.execute(
                        "SELECT state FROM document_drafts WHERE id=?",
                        (ref.source_id,),
                    ).fetchone()
                    if not drow or drow["state"] != DocumentState.approved.value:
                        provenance_stale = True
                        reasons.append(f"document_provenance_changed:{ref.source_id}")

        is_stale = (
            profile_stale
            or job_stale
            or job_closed
            or resume_stale
            or cover_letter_stale
            or provenance_stale
        )
        return (
            ApplicationStalenessResult(
                application_id=app_row["id"],
                is_stale=is_stale,
                profile_stale=profile_stale,
                job_stale=job_stale,
                job_closed=job_closed,
                resume_stale=resume_stale,
                cover_letter_stale=cover_letter_stale,
                provenance_stale=provenance_stale,
                reasons=reasons,
                source_profile_hash=app_row["source_profile_hash"],
                current_profile_hash=current_profile_hash,
                source_job_hash=app_row["source_job_hash"],
                current_job_hash=current_job_hash,
            ),
            has_approved_resume,
            has_approved_cover_letter,
            job_is_open,
        )

    def create_application(
        self,
        request: CreateApplicationRequest | dict[str, Any],
        application_id: str | None = None,
    ) -> ApplicationPacket:
        if isinstance(request, dict):
            request = CreateApplicationRequest(**request)

        if request.submission_mode != SubmissionMode.manual_only:
            raise ApplicationValidationError(
                "Only submission_mode='manual_only' is permitted."
            )
        if request.initial_state not in ALLOWED_INITIAL_STATES:
            raise ApplicationValidationError(
                f"Application creation must start in 'draft' or 'needs_input', "
                f"not '{request.initial_state.value}'."
            )

        safe_url = validate_application_url(request.application_url)
        app_id = application_id or str(uuid.uuid4())
        timestamp = _now()

        with self.storage.transaction() as conn:
            prof_row = conn.execute(
                "SELECT profile_uuid FROM profiles WHERE profile_uuid=?",
                (request.profile_id,),
            ).fetchone()
            if not prof_row:
                raise NotFoundError(f"Profile {request.profile_id} not found")

            job_row = conn.execute(
                "SELECT id, status, content_hash FROM jobs WHERE id=?",
                (request.job_id,),
            ).fetchone()
            if not job_row:
                raise NotFoundError(f"Job {request.job_id} not found")
            if job_row["status"] == "closed":
                raise ApplicationValidationError(
                    f"Cannot create application for closed job '{request.job_id}'."
                )

            if request.match_id:
                match_row = conn.execute(
                    "SELECT id, profile_id, job_id FROM job_matches WHERE id=?",
                    (request.match_id,),
                ).fetchone()
                if not match_row:
                    raise NotFoundError(f"Match {request.match_id} not found")
                if (
                    match_row["profile_id"] != request.profile_id
                    or match_row["job_id"] != request.job_id
                ):
                    raise ApplicationValidationError(
                        f"Match '{request.match_id}' does not belong to profile "
                        f"'{request.profile_id}' and job '{request.job_id}'."
                    )

            if request.supersedes_application_id:
                sup_row = conn.execute(
                    "SELECT id, profile_id, job_id FROM applications WHERE id=?",
                    (request.supersedes_application_id,),
                ).fetchone()
                if not sup_row:
                    raise NotFoundError(
                        f"Application to supersede {request.supersedes_application_id} not found"
                    )
                if (
                    sup_row["profile_id"] != request.profile_id
                    or sup_row["job_id"] != request.job_id
                ):
                    raise ApplicationValidationError(
                        f"Cannot supersede application '{request.supersedes_application_id}': "
                        "profile/job lineage mismatch."
                    )

            resume_hash = self._validate_document_attachment(
                conn,
                document_id=request.resume_document_id,
                profile_id=request.profile_id,
                job_id=request.job_id,
                expected_type=DocumentType.resume,
            )

            cover_letter_hash: str | None = None
            if request.cover_letter_document_id:
                cover_letter_hash = self._validate_document_attachment(
                    conn,
                    document_id=request.cover_letter_document_id,
                    profile_id=request.profile_id,
                    job_id=request.job_id,
                    expected_type=DocumentType.cover_letter,
                )

            conn.execute(
                "INSERT INTO applications("
                "id, profile_id, job_id, match_id, resume_document_id, cover_letter_document_id, "
                "state, submission_mode, application_url, source_profile_hash, source_job_hash, "
                "source_resume_hash, source_cover_letter_hash, supersedes_application_id, "
                "created_at, updated_at, approved_at, opened_external_at, submitted_at, withdrawn_at"
                ") VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    app_id,
                    request.profile_id,
                    request.job_id,
                    request.match_id,
                    request.resume_document_id,
                    request.cover_letter_document_id,
                    request.initial_state.value,
                    SubmissionMode.manual_only.value,
                    safe_url,
                    request.source_profile_hash,
                    request.source_job_hash,
                    resume_hash,
                    cover_letter_hash,
                    request.supersedes_application_id,
                    timestamp,
                    timestamp,
                    None,
                    None,
                    None,
                    None,
                ),
            )

            for idx, q_req in enumerate(request.questions):
                sensitivity = classify_question_sensitivity(
                    q_req.prompt, q_req.question_type, q_req.sensitivity
                )
                q_id = str(uuid.uuid4())
                ordinal = q_req.ordinal if q_req.ordinal else idx
                conn.execute(
                    "INSERT INTO application_questions("
                    "id, application_id, prompt, question_type, required, options_json, "
                    "source, sensitivity, ordinal, created_at, updated_at"
                    ") VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                    (
                        q_id,
                        app_id,
                        q_req.prompt,
                        q_req.question_type.value,
                        1 if q_req.required else 0,
                        _canonical_json(q_req.options),
                        q_req.source.value,
                        sensitivity.value,
                        ordinal,
                        timestamp,
                        timestamp,
                    ),
                )

            self._record_event_with_conn(
                conn,
                application_id=app_id,
                event_type=ApplicationEventType.created,
                to_state=request.initial_state,
                metadata={
                    "has_cover_letter": bool(request.cover_letter_document_id),
                    "question_count": len(request.questions),
                },
                timestamp=timestamp,
            )

        return self.get_application(app_id)

    def get_application(self, application_id: str) -> ApplicationPacket:
        with self.storage.transaction() as conn:
            row = conn.execute(
                "SELECT * FROM applications WHERE id=?", (application_id,)
            ).fetchone()
            if not row:
                raise ApplicationNotFoundError(f"Application {application_id} not found")
            questions = self._load_questions_with_conn(conn, application_id)
            events = self._load_events_with_conn(conn, application_id)

        return ApplicationPacket(
            id=row["id"],
            profile_id=row["profile_id"],
            job_id=row["job_id"],
            match_id=row["match_id"],
            resume_document_id=row["resume_document_id"],
            cover_letter_document_id=row["cover_letter_document_id"],
            state=ApplicationState(row["state"]),
            submission_mode=SubmissionMode(row["submission_mode"]),
            application_url=row["application_url"],
            source_profile_hash=row["source_profile_hash"],
            source_job_hash=row["source_job_hash"],
            source_resume_hash=row["source_resume_hash"],
            source_cover_letter_hash=row["source_cover_letter_hash"],
            supersedes_application_id=row["supersedes_application_id"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
            approved_at=row["approved_at"],
            opened_external_at=row["opened_external_at"],
            submitted_at=row["submitted_at"],
            withdrawn_at=row["withdrawn_at"],
            pipeline_stage=(
                row["pipeline_stage"] if "pipeline_stage" in set(row.keys()) else None
            ),
            pipeline_stage_updated_at=(
                row["pipeline_stage_updated_at"]
                if "pipeline_stage_updated_at" in set(row.keys())
                else None
            ),
            questions=questions,
            events=events,
        )

    def list_applications_for_profile(
        self,
        profile_id: str,
        *,
        job_id: str | None = None,
        state: str | ApplicationState | None = None,
    ) -> list[ApplicationPacket]:
        clauses = ["profile_id=?"]
        params: list[Any] = [profile_id]
        if job_id:
            clauses.append("job_id=?")
            params.append(job_id)
        if state:
            st = state.value if isinstance(state, ApplicationState) else state
            clauses.append("state=?")
            params.append(st)

        query = (
            f"SELECT id FROM applications WHERE {' AND '.join(clauses)} "
            "ORDER BY created_at DESC, rowid DESC"
        )
        with self.storage.transaction() as conn:
            prof_row = conn.execute(
                "SELECT profile_uuid FROM profiles WHERE profile_uuid=?",
                (profile_id,),
            ).fetchone()
            if not prof_row:
                raise NotFoundError(f"Profile {profile_id} not found")
            rows = conn.execute(query, tuple(params)).fetchall()

        return [self.get_application(r["id"]) for r in rows]

    def update_documents(
        self,
        application_id: str,
        *,
        resume_document_id: str | None = None,
        cover_letter_document_id: str | None = None,
    ) -> ApplicationPacket:
        if resume_document_id is None and cover_letter_document_id is None:
            raise ApplicationValidationError(
                "At least one of resume_document_id or cover_letter_document_id must be provided."
            )
        timestamp = _now()
        with self.storage.transaction() as conn:
            row = conn.execute(
                "SELECT * FROM applications WHERE id=?", (application_id,)
            ).fetchone()
            if not row:
                raise ApplicationNotFoundError(f"Application {application_id} not found")
            current_state = ApplicationState(row["state"])
            if current_state in TERMINAL_STATES or current_state == ApplicationState.opened_external:
                raise ApplicationStateTransitionError(
                    f"Cannot update documents on application in state '{current_state.value}'."
                )

            new_resume_id = row["resume_document_id"]
            new_resume_hash = row["source_resume_hash"]
            if resume_document_id is not None:
                new_resume_hash = self._validate_document_attachment(
                    conn,
                    document_id=resume_document_id,
                    profile_id=row["profile_id"],
                    job_id=row["job_id"],
                    expected_type=DocumentType.resume,
                )
                new_resume_id = resume_document_id

            new_cl_id = row["cover_letter_document_id"]
            new_cl_hash = row["source_cover_letter_hash"]
            if cover_letter_document_id is not None:
                new_cl_hash = self._validate_document_attachment(
                    conn,
                    document_id=cover_letter_document_id,
                    profile_id=row["profile_id"],
                    job_id=row["job_id"],
                    expected_type=DocumentType.cover_letter,
                )
                new_cl_id = cover_letter_document_id

            new_state = (
                ApplicationState.ready_for_review
                if current_state == ApplicationState.approved
                else current_state
            )
            new_approved_at = (
                None if current_state == ApplicationState.approved else row["approved_at"]
            )
            conn.execute(
                "UPDATE applications SET "
                "resume_document_id=?, source_resume_hash=?, "
                "cover_letter_document_id=?, source_cover_letter_hash=?, "
                "state=?, approved_at=?, updated_at=? WHERE id=?",
                (
                    new_resume_id,
                    new_resume_hash,
                    new_cl_id,
                    new_cl_hash,
                    new_state.value,
                    new_approved_at,
                    timestamp,
                    application_id,
                ),
            )
            self._record_event_with_conn(
                conn,
                application_id=application_id,
                event_type=ApplicationEventType.documents_updated,
                from_state=current_state if new_state != current_state else None,
                to_state=new_state if new_state != current_state else None,
                metadata={
                    "resume_document_id": new_resume_id,
                    "cover_letter_document_id": new_cl_id,
                },
                timestamp=timestamp,
            )

        return self.get_application(application_id)

    def add_question(
        self,
        application_id: str,
        request: CreateApplicationQuestionRequest | dict[str, Any],
        question_id: str | None = None,
    ) -> ApplicationQuestion:
        if isinstance(request, dict):
            request = CreateApplicationQuestionRequest(**request)

        q_id = question_id or str(uuid.uuid4())
        timestamp = _now()
        sensitivity = classify_question_sensitivity(
            request.prompt, request.question_type, request.sensitivity
        )

        with self.storage.transaction() as conn:
            row = conn.execute(
                "SELECT id, state FROM applications WHERE id=?", (application_id,)
            ).fetchone()
            if not row:
                raise ApplicationNotFoundError(f"Application {application_id} not found")
            current_state = ApplicationState(row["state"])
            if current_state in TERMINAL_STATES or current_state == ApplicationState.opened_external:
                raise ApplicationStateTransitionError(
                    f"Cannot add questions to application in state '{current_state.value}'."
                )

            conn.execute(
                "INSERT INTO application_questions("
                "id, application_id, prompt, question_type, required, options_json, "
                "source, sensitivity, ordinal, created_at, updated_at"
                ") VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                (
                    q_id,
                    application_id,
                    request.prompt,
                    request.question_type.value,
                    1 if request.required else 0,
                    _canonical_json(request.options),
                    request.source.value,
                    sensitivity.value,
                    request.ordinal,
                    timestamp,
                    timestamp,
                ),
            )

            # Adding a required question invalidates ready_for_review / approved
            new_state = current_state
            if request.required and current_state in (
                ApplicationState.ready_for_review,
                ApplicationState.approved,
            ):
                new_state = ApplicationState.needs_input
                conn.execute(
                    "UPDATE applications SET state=?, approved_at=NULL, updated_at=? WHERE id=?",
                    (new_state.value, timestamp, application_id),
                )
            else:
                conn.execute(
                    "UPDATE applications SET updated_at=? WHERE id=?",
                    (timestamp, application_id),
                )

            self._record_event_with_conn(
                conn,
                application_id=application_id,
                event_type=ApplicationEventType.question_added,
                from_state=current_state if new_state != current_state else None,
                to_state=new_state if new_state != current_state else None,
                metadata={
                    "question_id": q_id,
                    "question_type": request.question_type.value,
                    "required": request.required,
                    "sensitivity": sensitivity.value,
                },
                timestamp=timestamp,
            )

        questions = self.get_application(application_id).questions
        return next(q for q in questions if q.id == q_id)

    def update_question(
        self,
        application_id: str,
        question_id: str,
        *,
        prompt: str | None = None,
        question_type: QuestionType | None = None,
        required: bool | None = None,
        options: list[str] | None = None,
        sensitivity: QuestionSensitivity | None = None,
        ordinal: int | None = None,
    ) -> ApplicationQuestion:
        timestamp = _now()
        with self.storage.transaction() as conn:
            app_row = conn.execute(
                "SELECT id, state FROM applications WHERE id=?", (application_id,)
            ).fetchone()
            if not app_row:
                raise ApplicationNotFoundError(f"Application {application_id} not found")
            current_state = ApplicationState(app_row["state"])
            if current_state in TERMINAL_STATES or current_state == ApplicationState.opened_external:
                raise ApplicationStateTransitionError(
                    f"Cannot edit questions on application in state '{current_state.value}'."
                )

            q_row = conn.execute(
                "SELECT * FROM application_questions WHERE id=?", (question_id,)
            ).fetchone()
            if not q_row:
                raise ApplicationQuestionNotFoundError(f"Question {question_id} not found")
            if q_row["application_id"] != application_id:
                raise ApplicationValidationError(
                    f"Question '{question_id}' does not belong to application '{application_id}'."
                )

            eff_prompt = q_row["prompt"] if prompt is None else prompt.strip()
            if not eff_prompt:
                raise ApplicationValidationError("Question prompt must not be empty.")
            eff_type = QuestionType(q_row["question_type"]) if question_type is None else question_type
            eff_req = bool(q_row["required"]) if required is None else required
            eff_opts = json.loads(q_row["options_json"]) if options is None else options
            eff_ord = q_row["ordinal"] if ordinal is None else ordinal
            eff_sens = classify_question_sensitivity(
                eff_prompt,
                eff_type,
                QuestionSensitivity(q_row["sensitivity"]) if sensitivity is None else sensitivity,
            )

            conn.execute(
                "UPDATE application_questions SET "
                "prompt=?, question_type=?, required=?, options_json=?, "
                "sensitivity=?, ordinal=?, updated_at=? WHERE id=?",
                (
                    eff_prompt,
                    eff_type.value,
                    1 if eff_req else 0,
                    _canonical_json(eff_opts),
                    eff_sens.value,
                    eff_ord,
                    timestamp,
                    question_id,
                ),
            )

            new_state = current_state
            if current_state == ApplicationState.approved:
                new_state = ApplicationState.needs_input
                conn.execute(
                    "UPDATE applications SET state=?, approved_at=NULL, updated_at=? WHERE id=?",
                    (new_state.value, timestamp, application_id),
                )
            else:
                conn.execute(
                    "UPDATE applications SET updated_at=? WHERE id=?",
                    (timestamp, application_id),
                )

            self._record_event_with_conn(
                conn,
                application_id=application_id,
                event_type=ApplicationEventType.question_updated,
                from_state=current_state if new_state != current_state else None,
                to_state=new_state if new_state != current_state else None,
                metadata={
                    "question_id": question_id,
                    "sensitivity": eff_sens.value,
                    "required": eff_req,
                },
                timestamp=timestamp,
            )

        questions = self.get_application(application_id).questions
        return next(q for q in questions if q.id == question_id)

    def upsert_answer(
        self,
        application_id: str,
        question_id: str,
        request: UpsertApplicationAnswerRequest | dict[str, Any],
    ) -> ApplicationAnswer:
        if isinstance(request, dict):
            request = UpsertApplicationAnswerRequest(**request)

        timestamp = _now()
        with self.storage.transaction() as conn:
            app_row = conn.execute(
                "SELECT id, profile_id, job_id, state FROM applications WHERE id=?",
                (application_id,),
            ).fetchone()
            if not app_row:
                raise ApplicationNotFoundError(f"Application {application_id} not found")
            current_state = ApplicationState(app_row["state"])
            if current_state in TERMINAL_STATES or current_state == ApplicationState.opened_external:
                raise ApplicationStateTransitionError(
                    f"Cannot modify answers on application in state '{current_state.value}'."
                )

            q_row = conn.execute(
                "SELECT * FROM application_questions WHERE id=?", (question_id,)
            ).fetchone()
            if not q_row:
                raise ApplicationQuestionNotFoundError(f"Question {question_id} not found")
            if q_row["application_id"] != application_id:
                raise ApplicationValidationError(
                    f"Question '{question_id}' does not belong to application '{application_id}'."
                )

            question = ApplicationQuestion(
                id=q_row["id"],
                application_id=q_row["application_id"],
                prompt=q_row["prompt"],
                question_type=QuestionType(q_row["question_type"]),
                required=bool(q_row["required"]),
                options=json.loads(q_row["options_json"]),
                source=QuestionSource(q_row["source"]),
                sensitivity=QuestionSensitivity(q_row["sensitivity"]),
                ordinal=q_row["ordinal"],
                created_at=q_row["created_at"],
                updated_at=q_row["updated_at"],
            )
            validate_answer_upsert(question=question, request=request)

            require_auth = request.status in (
                AnswerStatus.suggested,
                AnswerStatus.user_confirmed,
            )
            validated_ev = self._validate_answer_evidence_with_conn(
                conn,
                profile_id=app_row["profile_id"],
                job_id=app_row["job_id"],
                evidence=request.evidence,
                require_authoritative=require_auth,
            )
            ev_json = _canonical_json([r.model_dump(mode="json") for r in validated_ev])
            confirmed_at = (
                timestamp if request.status == AnswerStatus.user_confirmed else None
            )

            existing = conn.execute(
                "SELECT id FROM application_answers WHERE question_id=?",
                (question_id,),
            ).fetchone()
            if existing:
                ans_id = existing["id"]
                conn.execute(
                    "UPDATE application_answers SET "
                    "status=?, generation_mode=?, answer_text=?, evidence_json=?, "
                    "user_confirmed_at=?, updated_at=? WHERE id=?",
                    (
                        request.status.value,
                        request.generation_mode.value,
                        request.answer_text,
                        ev_json,
                        confirmed_at,
                        timestamp,
                        ans_id,
                    ),
                )
            else:
                ans_id = str(uuid.uuid4())
                conn.execute(
                    "INSERT INTO application_answers("
                    "id, question_id, status, generation_mode, answer_text, "
                    "evidence_json, user_confirmed_at, created_at, updated_at"
                    ") VALUES(?,?,?,?,?,?,?,?,?)",
                    (
                        ans_id,
                        question_id,
                        request.status.value,
                        request.generation_mode.value,
                        request.answer_text,
                        ev_json,
                        confirmed_at,
                        timestamp,
                        timestamp,
                    ),
                )

            # Mutating an answer on an approved application invalidates approval
            new_state = current_state
            if current_state == ApplicationState.approved:
                new_state = ApplicationState.ready_for_review
                conn.execute(
                    "UPDATE applications SET state=?, approved_at=NULL, updated_at=? WHERE id=?",
                    (new_state.value, timestamp, application_id),
                )
            else:
                conn.execute(
                    "UPDATE applications SET updated_at=? WHERE id=?",
                    (timestamp, application_id),
                )

            ev_type = (
                ApplicationEventType.answer_confirmed
                if request.status == AnswerStatus.user_confirmed
                else ApplicationEventType.answer_updated
            )
            # Safe metadata only: NEVER copy answer_text into application_events
            self._record_event_with_conn(
                conn,
                application_id=application_id,
                event_type=ev_type,
                from_state=current_state if new_state != current_state else None,
                to_state=new_state if new_state != current_state else None,
                metadata={
                    "question_id": question_id,
                    "status": request.status.value,
                    "generation_mode": request.generation_mode.value,
                    "evidence_count": len(validated_ev),
                },
                timestamp=timestamp,
            )

        questions = self.get_application(application_id).questions
        target_q = next(q for q in questions if q.id == question_id)
        assert target_q.answer is not None
        return target_q.answer

    def detect_staleness(
        self,
        application_id: str,
        *,
        current_profile_hash: str | None = None,
        current_job_hash: str | None = None,
    ) -> ApplicationStalenessResult:
        timestamp = _now()
        with self.storage.transaction() as conn:
            row = conn.execute(
                "SELECT * FROM applications WHERE id=?", (application_id,)
            ).fetchone()
            if not row:
                raise ApplicationNotFoundError(f"Application {application_id} not found")

            staleness, _, _, _ = self._evaluate_staleness_with_conn(
                conn,
                row,
                current_profile_hash=current_profile_hash,
                current_job_hash=current_job_hash,
            )
            current_state = ApplicationState(row["state"])

            if (
                staleness.is_stale
                and current_state in PRE_SUBMISSION_STATES
                and current_state != ApplicationState.stale
            ):
                conn.execute(
                    "UPDATE applications SET state=?, approved_at=NULL, updated_at=? WHERE id=?",
                    (ApplicationState.stale.value, timestamp, application_id),
                )
                self._record_event_with_conn(
                    conn,
                    application_id=application_id,
                    event_type=ApplicationEventType.staleness_detected,
                    from_state=current_state,
                    to_state=ApplicationState.stale,
                    metadata={"reasons": staleness.reasons},
                    timestamp=timestamp,
                )

        return staleness

    def refresh_application_sources(
        self,
        application_id: str,
        *,
        new_profile_hash: str,
        new_job_hash: str,
        resume_document_id: str | None = None,
        cover_letter_document_id: str | None = None,
    ) -> ApplicationPacket:
        """
        Refresh a stale (or draft/needs_input) application with updated source hashes
        and freshly approved/current M05 documents. Always returns to `needs_input`
        so the user must re-review and explicitly re-approve.
        """
        timestamp = _now()
        with self.storage.transaction() as conn:
            row = conn.execute(
                "SELECT * FROM applications WHERE id=?", (application_id,)
            ).fetchone()
            if not row:
                raise ApplicationNotFoundError(f"Application {application_id} not found")
            current_state = ApplicationState(row["state"])
            if current_state in TERMINAL_STATES:
                raise ApplicationStateTransitionError(
                    f"Cannot refresh sources on application in terminal state '{current_state.value}'."
                )

            job_row = conn.execute(
                "SELECT status FROM jobs WHERE id=?", (row["job_id"],)
            ).fetchone()
            if not job_row or job_row["status"] == "closed":
                raise ApplicationValidationError(
                    f"Cannot refresh application for closed job '{row['job_id']}'."
                )

            eff_resume_id = (
                row["resume_document_id"]
                if resume_document_id is None
                else resume_document_id
            )
            if not eff_resume_id:
                raise ApplicationValidationError(
                    "A valid approved resume_document_id is required to refresh sources."
                )
            new_resume_hash = self._validate_document_attachment(
                conn,
                document_id=eff_resume_id,
                profile_id=row["profile_id"],
                job_id=row["job_id"],
                expected_type=DocumentType.resume,
            )

            eff_cl_id = (
                row["cover_letter_document_id"]
                if cover_letter_document_id is None
                else cover_letter_document_id
            )
            new_cl_hash: str | None = None
            if eff_cl_id:
                new_cl_hash = self._validate_document_attachment(
                    conn,
                    document_id=eff_cl_id,
                    profile_id=row["profile_id"],
                    job_id=row["job_id"],
                    expected_type=DocumentType.cover_letter,
                )

            conn.execute(
                "UPDATE applications SET "
                "source_profile_hash=?, source_job_hash=?, "
                "resume_document_id=?, source_resume_hash=?, "
                "cover_letter_document_id=?, source_cover_letter_hash=?, "
                "state=?, approved_at=NULL, updated_at=? WHERE id=?",
                (
                    new_profile_hash,
                    new_job_hash,
                    eff_resume_id,
                    new_resume_hash,
                    eff_cl_id,
                    new_cl_hash,
                    ApplicationState.needs_input.value,
                    timestamp,
                    application_id,
                ),
            )
            self._record_event_with_conn(
                conn,
                application_id=application_id,
                event_type=ApplicationEventType.state_changed,
                from_state=current_state,
                to_state=ApplicationState.needs_input,
                metadata={"action": "refresh_sources"},
                timestamp=timestamp,
            )

        return self.get_application(application_id)

    def transition_state(
        self,
        application_id: str,
        request: ApplicationTransitionRequest | dict[str, Any],
        *,
        current_profile_hash: str | None = None,
        current_job_hash: str | None = None,
    ) -> ApplicationPacket:
        if isinstance(request, dict):
            request = ApplicationTransitionRequest(**request)

        safe_url = validate_application_url(request.application_url)
        timestamp = _now()

        with self.storage.transaction() as conn:
            row = conn.execute(
                "SELECT * FROM applications WHERE id=?", (application_id,)
            ).fetchone()
            if not row:
                raise ApplicationNotFoundError(f"Application {application_id} not found")

            current_state = ApplicationState(row["state"])
            questions = self._load_questions_with_conn(conn, application_id)
            staleness, has_approved_resume, has_approved_cover_letter, job_is_open = (
                self._evaluate_staleness_with_conn(
                    conn,
                    row,
                    current_profile_hash=current_profile_hash,
                    current_job_hash=current_job_hash,
                )
            )

            eff_url = row["application_url"] if safe_url is None else safe_url

            validate_state_transition(
                current_state=current_state,
                request=request,
                questions=questions,
                has_approved_resume=has_approved_resume,
                cover_letter_attached=bool(row["cover_letter_document_id"]),
                cover_letter_approved=has_approved_cover_letter,
                is_stale=staleness.is_stale,
                job_is_open=job_is_open,
                effective_application_url=eff_url,
            )

            approved_at = row["approved_at"]
            opened_external_at = row["opened_external_at"]
            submitted_at = row["submitted_at"]
            withdrawn_at = row["withdrawn_at"]

            if request.to_state == ApplicationState.approved:
                approved_at = timestamp
            elif request.to_state == ApplicationState.opened_external:
                opened_external_at = timestamp
            elif request.to_state == ApplicationState.submitted:
                submitted_at = timestamp
                conn.execute(
                    "UPDATE applications SET pipeline_stage=?, pipeline_stage_updated_at=? "
                    "WHERE id=?",
                    ("applied", timestamp, application_id),
                )
                conn.execute(
                    "INSERT INTO application_stage_events("
                    "id, application_id, stage_name, round_type, scheduled_at, completed_at, "
                    "outcome, created_at, updated_at) VALUES(?,?,?,?,?,?,?,?,?)",
                    (
                        str(uuid.uuid4()),
                        application_id,
                        "applied",
                        None,
                        None,
                        timestamp,
                        "pending",
                        timestamp,
                        timestamp,
                    ),
                )
            elif request.to_state == ApplicationState.withdrawn:
                withdrawn_at = timestamp
            elif request.to_state in (
                ApplicationState.draft,
                ApplicationState.needs_input,
                ApplicationState.ready_for_review,
                ApplicationState.stale,
            ):
                approved_at = None

            conn.execute(
                "UPDATE applications SET "
                "state=?, application_url=?, approved_at=?, opened_external_at=?, "
                "submitted_at=?, withdrawn_at=?, updated_at=? WHERE id=?",
                (
                    request.to_state.value,
                    eff_url,
                    approved_at,
                    opened_external_at,
                    submitted_at,
                    withdrawn_at,
                    timestamp,
                    application_id,
                ),
            )

            if request.to_state == ApplicationState.opened_external:
                ev_type = ApplicationEventType.opened_external
            elif request.to_state == ApplicationState.submitted:
                ev_type = ApplicationEventType.manual_submission_recorded
            elif request.to_state == ApplicationState.withdrawn:
                ev_type = ApplicationEventType.withdrawn
            elif request.to_state == ApplicationState.stale:
                ev_type = ApplicationEventType.staleness_detected
            else:
                ev_type = ApplicationEventType.state_changed

            self._record_event_with_conn(
                conn,
                application_id=application_id,
                event_type=ev_type,
                from_state=current_state,
                to_state=request.to_state,
                metadata={"explicit_confirmation": request.explicit_confirmation},
                timestamp=timestamp,
            )

        return self.get_application(application_id)

    def bulk_add_questions(
        self,
        application_id: str,
        requests: list[CreateApplicationQuestionRequest],
    ) -> list[ApplicationQuestion]:
        """Atomically insert multiple questions inside a single SQLCipher transaction."""
        if not requests:
            raise ApplicationValidationError("At least one question is required.")

        timestamp = _now()
        inserted_ids: list[str] = []
        with self.storage.transaction() as conn:
            row = conn.execute(
                "SELECT id, state FROM applications WHERE id=?", (application_id,)
            ).fetchone()
            if not row:
                raise ApplicationNotFoundError(f"Application {application_id} not found")
            current_state = ApplicationState(row["state"])
            if current_state in TERMINAL_STATES or current_state == ApplicationState.opened_external:
                raise ApplicationStateTransitionError(
                    f"Cannot add questions to application in state '{current_state.value}'."
                )

            max_ord_row = conn.execute(
                "SELECT COALESCE(MAX(ordinal), -1) AS max_ord FROM application_questions WHERE application_id=?",
                (application_id,),
            ).fetchone()
            next_ordinal = int(max_ord_row["max_ord"]) + 1
            any_required = False

            for idx, q_req in enumerate(requests):
                sensitivity = classify_question_sensitivity(
                    q_req.prompt, q_req.question_type, q_req.sensitivity
                )
                q_id = str(uuid.uuid4())
                ordinal = q_req.ordinal if q_req.ordinal else (next_ordinal + idx)
                conn.execute(
                    "INSERT INTO application_questions("
                    "id, application_id, prompt, question_type, required, options_json, "
                    "source, sensitivity, ordinal, created_at, updated_at"
                    ") VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                    (
                        q_id,
                        application_id,
                        q_req.prompt,
                        q_req.question_type.value,
                        1 if q_req.required else 0,
                        _canonical_json(q_req.options),
                        q_req.source.value,
                        sensitivity.value,
                        ordinal,
                        timestamp,
                        timestamp,
                    ),
                )
                inserted_ids.append(q_id)
                if q_req.required:
                    any_required = True

            new_state = current_state
            if any_required and current_state in (
                ApplicationState.ready_for_review,
                ApplicationState.approved,
            ):
                new_state = ApplicationState.needs_input
                conn.execute(
                    "UPDATE applications SET state=?, approved_at=NULL, updated_at=? WHERE id=?",
                    (new_state.value, timestamp, application_id),
                )
            else:
                conn.execute(
                    "UPDATE applications SET updated_at=? WHERE id=?",
                    (timestamp, application_id),
                )

            self._record_event_with_conn(
                conn,
                application_id=application_id,
                event_type=ApplicationEventType.question_added,
                from_state=current_state if new_state != current_state else None,
                to_state=new_state if new_state != current_state else None,
                metadata={
                    "imported_count": len(inserted_ids),
                    "any_required": any_required,
                },
                timestamp=timestamp,
            )

        all_questions = self.get_application(application_id).questions
        inserted_set = set(inserted_ids)
        return [q for q in all_questions if q.id in inserted_set]

    def bulk_upsert_answers(
        self,
        application_id: str,
        updates: list[tuple[str, UpsertApplicationAnswerRequest]],
    ) -> ApplicationPacket:
        """
        Atomically upsert multiple question answers inside one SQLCipher transaction.
        If any validation or provenance check fails, zero partial answers are persisted.
        """
        timestamp = _now()
        with self.storage.transaction() as conn:
            app_row = conn.execute(
                "SELECT id, profile_id, job_id, state FROM applications WHERE id=?",
                (application_id,),
            ).fetchone()
            if not app_row:
                raise ApplicationNotFoundError(f"Application {application_id} not found")
            current_state = ApplicationState(app_row["state"])
            if current_state in TERMINAL_STATES or current_state == ApplicationState.opened_external:
                raise ApplicationStateTransitionError(
                    f"Cannot modify answers on application in state '{current_state.value}'."
                )

            for question_id, req in updates:
                q_row = conn.execute(
                    "SELECT * FROM application_questions WHERE id=?", (question_id,)
                ).fetchone()
                if not q_row:
                    raise ApplicationQuestionNotFoundError(f"Question {question_id} not found")
                if q_row["application_id"] != application_id:
                    raise ApplicationValidationError(
                        f"Question '{question_id}' does not belong to application '{application_id}'."
                    )

                question = ApplicationQuestion(
                    id=q_row["id"],
                    application_id=q_row["application_id"],
                    prompt=q_row["prompt"],
                    question_type=QuestionType(q_row["question_type"]),
                    required=bool(q_row["required"]),
                    options=json.loads(q_row["options_json"]),
                    source=QuestionSource(q_row["source"]),
                    sensitivity=QuestionSensitivity(q_row["sensitivity"]),
                    ordinal=q_row["ordinal"],
                    created_at=q_row["created_at"],
                    updated_at=q_row["updated_at"],
                )
                validate_answer_upsert(question=question, request=req)

                require_auth = req.status in (
                    AnswerStatus.suggested,
                    AnswerStatus.user_confirmed,
                )
                validated_ev = self._validate_answer_evidence_with_conn(
                    conn,
                    profile_id=app_row["profile_id"],
                    job_id=app_row["job_id"],
                    evidence=req.evidence,
                    require_authoritative=require_auth,
                )
                ev_json = _canonical_json([r.model_dump(mode="json") for r in validated_ev])
                confirmed_at = (
                    timestamp if req.status == AnswerStatus.user_confirmed else None
                )

                existing = conn.execute(
                    "SELECT id FROM application_answers WHERE question_id=?",
                    (question_id,),
                ).fetchone()
                if existing:
                    conn.execute(
                        "UPDATE application_answers SET "
                        "status=?, generation_mode=?, answer_text=?, evidence_json=?, "
                        "user_confirmed_at=?, updated_at=? WHERE id=?",
                        (
                            req.status.value,
                            req.generation_mode.value,
                            req.answer_text,
                            ev_json,
                            confirmed_at,
                            timestamp,
                            existing["id"],
                        ),
                    )
                else:
                    conn.execute(
                        "INSERT INTO application_answers("
                        "id, question_id, status, generation_mode, answer_text, "
                        "evidence_json, user_confirmed_at, created_at, updated_at"
                        ") VALUES(?,?,?,?,?,?,?,?,?)",
                        (
                            str(uuid.uuid4()),
                            question_id,
                            req.status.value,
                            req.generation_mode.value,
                            req.answer_text,
                            ev_json,
                            confirmed_at,
                            timestamp,
                            timestamp,
                        ),
                    )

            if updates:
                new_state = current_state
                if current_state == ApplicationState.approved:
                    new_state = ApplicationState.ready_for_review
                    conn.execute(
                        "UPDATE applications SET state=?, approved_at=NULL, updated_at=? WHERE id=?",
                        (new_state.value, timestamp, application_id),
                    )
                else:
                    conn.execute(
                        "UPDATE applications SET updated_at=? WHERE id=?",
                        (timestamp, application_id),
                    )
                self._record_event_with_conn(
                    conn,
                    application_id=application_id,
                    event_type=ApplicationEventType.answer_updated,
                    from_state=current_state if new_state != current_state else None,
                    to_state=new_state if new_state != current_state else None,
                    metadata={"bulk_updated_count": len(updates)},
                    timestamp=timestamp,
                )

        return self.get_application(application_id)

    def evaluate_readiness(
        self,
        application_id: str,
        *,
        current_profile_hash: str | None = None,
        current_job_hash: str | None = None,
    ) -> ApplicationReadinessReport:
        with self.storage.transaction() as conn:
            row = conn.execute(
                "SELECT * FROM applications WHERE id=?", (application_id,)
            ).fetchone()
            if not row:
                raise ApplicationNotFoundError(f"Application {application_id} not found")
            questions = self._load_questions_with_conn(conn, application_id)
            staleness, has_approved_resume, has_approved_cover_letter, job_is_open = (
                self._evaluate_staleness_with_conn(
                    conn,
                    row,
                    current_profile_hash=current_profile_hash,
                    current_job_hash=current_job_hash,
                )
            )
            current_state = ApplicationState(row["state"])
            issues = validate_packet_readiness(
                questions=questions,
                has_approved_resume=has_approved_resume,
                cover_letter_attached=bool(row["cover_letter_document_id"]),
                cover_letter_approved=has_approved_cover_letter,
                is_stale=staleness.is_stale,
                job_is_open=job_is_open,
            )

            missing_required: list[str] = []
            unconfirmed_sensitive: list[str] = []
            for q in questions:
                ans = q.answer
                if q.required and (
                    ans is None
                    or ans.status in (AnswerStatus.needs_input, AnswerStatus.manual_only)
                    or (
                        ans.status != AnswerStatus.not_applicable
                        and not (ans.answer_text and ans.answer_text.strip())
                    )
                ):
                    missing_required.append(q.id)
                if q.sensitivity in (
                    QuestionSensitivity.manual_only,
                    QuestionSensitivity.requires_user_confirmation,
                ) and (
                    (q.required and (ans is None or ans.status != AnswerStatus.user_confirmed))
                    or (ans is not None and ans.status == AnswerStatus.suggested)
                ):
                    unconfirmed_sensitive.append(q.id)

        return ApplicationReadinessReport(
            application_id=application_id,
            state=current_state,
            is_ready=len(issues) == 0,
            is_stale=staleness.is_stale,
            has_approved_resume=has_approved_resume,
            has_approved_cover_letter=has_approved_cover_letter,
            job_is_open=job_is_open,
            missing_required_question_ids=missing_required,
            unconfirmed_sensitive_question_ids=unconfirmed_sensitive,
            blocking_issues=issues,
            staleness=staleness,
        )

    def delete_application(self, application_id: str) -> bool:
        """
        Delete an application and cascade its questions, answers, and events.
        Upstream M01-M05 master records remain strictly untouched.
        """
        with self.storage.transaction() as conn:
            row = conn.execute(
                "SELECT id FROM applications WHERE id=?", (application_id,)
            ).fetchone()
            if not row:
                return False
            conn.execute("DELETE FROM applications WHERE id=?", (application_id,))
            return True
