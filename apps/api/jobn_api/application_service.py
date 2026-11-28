"""
Deterministic Application Assistant service for MISSION-06 (Checkpoint B).

Orchestrates:
- application packet creation with cross-entity integrity & open-job enforcement;
- untrusted pasted-question import and question editing;
- strictly evidence-backed deterministic answer suggestions preserving confirmed answers;
- explicit human answer confirmation/editing (including optional EEO `prefer_not_to_answer`);
- readiness evaluation, staleness checking/invalidation, and explicit source refresh;
- 7-step local approval gate, external-open marker, manual submission marker, and withdrawal.

Hard boundaries (MISSION-06 Sections 2, 8, 19-23, 31):
- `SubmissionMode.manual_only` is invariant; JOBN never submits applications.
- No LLM/Qwen calls, no external network, no browser automation, no file uploads.
- M04 match score is advisory context only and never gates packet creation.
- Never silently regenerates M05 documents when stale.
"""

from datetime import date

from .application_evidence import (
    ApplicationDocumentContext,
    collect_application_candidate_evidence,
    collect_application_document_context,
    collect_application_job_context,
    draft_deterministic_answer,
    parse_pasted_questions,
)
from .application_models import (
    AnswerEvidenceKind,
    AnswerEvidenceRef,
    AnswerGenerationMode,
    AnswerStatus,
    ApplicationAnswer,
    ApplicationPacket,
    ApplicationQuestion,
    ApplicationReadinessReport,
    ApplicationStalenessResult,
    ApplicationState,
    ApplicationTransitionRequest,
    CreateApplicationQuestionRequest,
    CreateApplicationRequest,
    QuestionSensitivity,
    QuestionType,
    SubmissionMode,
    SuggestAnswersResult,
    UpsertApplicationAnswerRequest,
)
from .application_repository import ApplicationRepository
from .application_validation import (
    ApplicationStateTransitionError,
    ApplicationValidationError,
    validate_application_url,
)
from .document_models import DocumentState, DocumentType
from .storage import EncryptedStorage


class ApplicationService:
    def __init__(self, storage: EncryptedStorage):
        self.storage = storage
        self.repository = ApplicationRepository(storage)

    def create_application_packet(
        self,
        *,
        profile_id: str,
        job_id: str,
        resume_document_id: str,
        match_id: str | None = None,
        cover_letter_document_id: str | None = None,
        application_url: str | None = None,
        supersedes_application_id: str | None = None,
        questions: list[CreateApplicationQuestionRequest] | None = None,
        as_of_date: date | None = None,
    ) -> ApplicationPacket:
        """
        Create a local human-in-the-loop application packet (MISSION-06 Section 19).
        Never gates on M04 match score and never creates an approved/submitted packet.
        """
        candidate = collect_application_candidate_evidence(
            self.storage, profile_id, as_of_date=as_of_date
        )
        job_ctx = collect_application_job_context(
            self.storage, profile_id, job_id, match_id=match_id
        )
        if job_ctx.status == "closed":
            raise ApplicationValidationError(
                f"Cannot create application for closed job '{job_id}'."
            )

        resolved_url = (
            validate_application_url(application_url)
            if application_url is not None
            else job_ctx.application_url
        )

        question_list = list(questions or [])
        initial_state = (
            ApplicationState.needs_input
            if any(q.required for q in question_list)
            else ApplicationState.draft
        )

        return self.repository.create_application(
            CreateApplicationRequest(
                profile_id=profile_id,
                job_id=job_id,
                match_id=match_id,
                resume_document_id=resume_document_id,
                cover_letter_document_id=cover_letter_document_id,
                submission_mode=SubmissionMode.manual_only,
                application_url=resolved_url,
                source_profile_hash=candidate.source_profile_hash,
                source_job_hash=job_ctx.source_job_hash,
                supersedes_application_id=supersedes_application_id,
                initial_state=initial_state,
                questions=question_list,
            )
        )

    def get_application(self, application_id: str) -> ApplicationPacket:
        return self.repository.get_application(application_id)

    def list_applications(
        self,
        profile_id: str,
        *,
        job_id: str | None = None,
        state: str | ApplicationState | None = None,
    ) -> list[ApplicationPacket]:
        return self.repository.list_applications_for_profile(
            profile_id, job_id=job_id, state=state
        )

    def update_documents(
        self,
        application_id: str,
        *,
        resume_document_id: str | None = None,
        cover_letter_document_id: str | None = None,
    ) -> ApplicationPacket:
        return self.repository.update_documents(
            application_id,
            resume_document_id=resume_document_id,
            cover_letter_document_id=cover_letter_document_id,
        )

    def add_question(
        self,
        application_id: str,
        request: CreateApplicationQuestionRequest,
    ) -> ApplicationQuestion:
        return self.repository.add_question(application_id, request)

    def import_pasted_questions(
        self,
        application_id: str,
        raw_text: str,
        *,
        required_default: bool = True,
    ) -> list[ApplicationQuestion]:
        """
        Deterministically parse untrusted user-pasted questions and persist them
        atomically in one SQLCipher transaction (MISSION-06 Sections 9, 10, 31).
        """
        parsed = parse_pasted_questions(raw_text, required_default=required_default)
        return self.repository.bulk_add_questions(application_id, parsed)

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
        return self.repository.update_question(
            application_id,
            question_id,
            prompt=prompt,
            question_type=question_type,
            required=required,
            options=options,
            sensitivity=sensitivity,
            ordinal=ordinal,
        )

    def suggest_answers_deterministic(
        self,
        application_id: str,
        *,
        overwrite_confirmed: bool = False,
        as_of_date: date | None = None,
    ) -> SuggestAnswersResult:
        """
        Generate deterministic, strictly evidence-backed answer proposals for all
        eligible questions on an application packet.

        - Checks staleness first; refuses to generate answers on a stale packet.
        - Preserves existing `user_confirmed` answers by default (Section 31).
        - Never auto-confirms answers; sensitive `manual_only` questions stay `manual_only`.
        - Persists all updates atomically in one transaction.
        """
        staleness = self.repository.detect_staleness(application_id)
        if staleness.is_stale:
            raise ApplicationStateTransitionError(
                "Application packet is stale; refresh sources and documents before suggesting answers."
            )

        app = self.repository.get_application(application_id)
        candidate = collect_application_candidate_evidence(
            self.storage, app.profile_id, as_of_date=as_of_date
        )
        job_ctx = collect_application_job_context(
            self.storage, app.profile_id, app.job_id, match_id=app.match_id
        )

        resume_doc: ApplicationDocumentContext | None = None
        if app.resume_document_id:
            resume_doc = collect_application_document_context(
                self.storage,
                app.resume_document_id,
                profile_id=app.profile_id,
                job_id=app.job_id,
                expected_type=DocumentType.resume,
            )
            if resume_doc.state != DocumentState.approved:
                raise ApplicationStateTransitionError(
                    "Attached resume document is no longer approved."
                )

        cover_doc: ApplicationDocumentContext | None = None
        if app.cover_letter_document_id:
            cover_doc = collect_application_document_context(
                self.storage,
                app.cover_letter_document_id,
                profile_id=app.profile_id,
                job_id=app.job_id,
                expected_type=DocumentType.cover_letter,
            )
            if cover_doc.state != DocumentState.approved:
                raise ApplicationStateTransitionError(
                    "Attached cover letter document is no longer approved."
                )

        updates: list[tuple[str, UpsertApplicationAnswerRequest]] = []
        skipped_confirmed = 0
        needs_input_count = 0
        manual_only_count = 0
        suggested_count = 0

        for question in app.questions:
            if (
                not overwrite_confirmed
                and question.answer is not None
                and question.answer.status == AnswerStatus.user_confirmed
            ):
                skipped_confirmed += 1
                continue

            proposal = draft_deterministic_answer(
                question,
                candidate,
                job_ctx,
                resume_doc=resume_doc,
                cover_letter_doc=cover_doc,
            )
            if proposal.status == AnswerStatus.needs_input:
                needs_input_count += 1
            elif proposal.status == AnswerStatus.manual_only:
                manual_only_count += 1
            elif proposal.status == AnswerStatus.suggested:
                suggested_count += 1
            updates.append((question.id, proposal))

        updated_app = (
            self.repository.bulk_upsert_answers(application_id, updates)
            if updates
            else app
        )

        return SuggestAnswersResult(
            application_id=application_id,
            generation_mode=AnswerGenerationMode.deterministic,
            updated_count=len(updates),
            skipped_confirmed_count=skipped_confirmed,
            needs_input_count=needs_input_count,
            manual_only_count=manual_only_count,
            suggested_count=suggested_count,
            application=updated_app,
        )

    def update_answer(
        self,
        application_id: str,
        question_id: str,
        request: UpsertApplicationAnswerRequest,
    ) -> ApplicationAnswer:
        return self.repository.upsert_answer(application_id, question_id, request)

    def confirm_answer(
        self,
        application_id: str,
        question_id: str,
        *,
        answer_text: str | None = None,
        explicit_human_confirmation: bool = True,
        prefer_not_to_answer: bool = False,
    ) -> ApplicationAnswer:
        """
        Explicitly confirm (or edit and confirm) an answer by human action.
        Supports `prefer_not_to_answer` ONLY when explicitly chosen by the user for
        an optional `manual_only` EEO/demographic question (MISSION-06 Section 5).
        """
        if not explicit_human_confirmation:
            raise ApplicationValidationError(
                "Explicit human confirmation is required to confirm an answer."
            )

        app = self.repository.get_application(application_id)
        question = next((q for q in app.questions if q.id == question_id), None)
        if question is None:
            raise ApplicationValidationError(
                f"Question '{question_id}' does not belong to application '{application_id}'."
            )

        if prefer_not_to_answer:
            if question.required:
                raise ApplicationValidationError(
                    "prefer_not_to_answer is only permitted on optional demographic/EEO questions."
                )
            return self.repository.upsert_answer(
                application_id,
                question_id,
                UpsertApplicationAnswerRequest(
                    status=AnswerStatus.user_confirmed,
                    generation_mode=AnswerGenerationMode.manual,
                    answer_text="prefer_not_to_answer",
                    evidence=[AnswerEvidenceRef(kind=AnswerEvidenceKind.explicit_user_answer)],
                    explicit_human_confirmation=True,
                ),
            )

        existing = question.answer
        if answer_text is not None:
            # Explicit human-authored / human-edited answer
            return self.repository.upsert_answer(
                application_id,
                question_id,
                UpsertApplicationAnswerRequest(
                    status=AnswerStatus.user_confirmed,
                    generation_mode=AnswerGenerationMode.manual,
                    answer_text=answer_text,
                    evidence=[AnswerEvidenceRef(kind=AnswerEvidenceKind.explicit_user_answer)],
                    explicit_human_confirmation=True,
                ),
            )

        if existing is None or not (existing.answer_text and existing.answer_text.strip()):
            raise ApplicationValidationError(
                "Cannot confirm an empty answer; provide answer_text."
            )

        if question.sensitivity == QuestionSensitivity.manual_only:
            raise ApplicationValidationError(
                "manual_only questions require explicit human-authored answer_text."
            )

        return self.repository.upsert_answer(
            application_id,
            question_id,
            UpsertApplicationAnswerRequest(
                status=AnswerStatus.user_confirmed,
                generation_mode=existing.generation_mode,
                answer_text=existing.answer_text,
                evidence=existing.evidence,
                explicit_human_confirmation=True,
            ),
        )

    def check_staleness(self, application_id: str) -> ApplicationStalenessResult:
        return self.repository.detect_staleness(application_id)

    def evaluate_readiness(self, application_id: str) -> ApplicationReadinessReport:
        return self.repository.evaluate_readiness(application_id)

    def prepare_for_review(self, application_id: str) -> ApplicationPacket:
        """
        MISSION-06 Section 8 & 20:
        Check staleness first (invalidating packet if stale), then validate full
        readiness and transition to `ready_for_review`.
        """
        staleness = self.repository.detect_staleness(application_id)
        if staleness.is_stale:
            raise ApplicationStateTransitionError(
                "Application is stale and cannot enter 'ready_for_review': "
                + ", ".join(staleness.reasons)
            )
        return self.repository.transition_state(
            application_id,
            ApplicationTransitionRequest(to_state=ApplicationState.ready_for_review),
        )

    def approve_application(
        self,
        application_id: str,
        *,
        explicit_confirmation: bool = False,
    ) -> ApplicationPacket:
        """
        MISSION-06 Section 21 — 7-step Local Approval Gate:
        1. Re-check staleness (transition to `stale` and reject if stale).
        2-5. Validate approved/current documents, required questions, DB-backed
             answer provenance, and sensitive-question confirmations.
        6. Require explicit human confirmation (`explicit_confirmation=True`).
        7. Transition to `approved` (local packet approval ONLY — never submits).
        """
        staleness = self.repository.detect_staleness(application_id)
        if staleness.is_stale:
            raise ApplicationStateTransitionError(
                "Application is stale and cannot be locally approved: "
                + ", ".join(staleness.reasons)
            )
        return self.repository.transition_state(
            application_id,
            ApplicationTransitionRequest(
                to_state=ApplicationState.approved,
                explicit_confirmation=explicit_confirmation,
            ),
        )

    def mark_opened_external(
        self,
        application_id: str,
        *,
        explicit_confirmation: bool = False,
        application_url: str | None = None,
    ) -> ApplicationPacket:
        """
        MISSION-06 Section 8 & 22:
        Record that the user explicitly opened the official public application URL.
        Re-checks staleness first; NEVER implies `submitted`.
        """
        staleness = self.repository.detect_staleness(application_id)
        if staleness.is_stale:
            raise ApplicationStateTransitionError(
                "Application is stale and cannot be marked 'opened_external': "
                + ", ".join(staleness.reasons)
            )
        return self.repository.transition_state(
            application_id,
            ApplicationTransitionRequest(
                to_state=ApplicationState.opened_external,
                explicit_confirmation=explicit_confirmation,
                application_url=application_url,
            ),
        )

    def mark_submitted_manually(
        self,
        application_id: str,
        *,
        explicit_confirmation: bool = False,
    ) -> ApplicationPacket:
        """
        MISSION-06 Section 23:
        Manual user assertion recording that the user submitted outside JOBN.
        """
        staleness = self.repository.detect_staleness(application_id)
        if staleness.is_stale:
            raise ApplicationStateTransitionError(
                "Application is stale and cannot be marked 'submitted': "
                + ", ".join(staleness.reasons)
            )
        return self.repository.transition_state(
            application_id,
            ApplicationTransitionRequest(
                to_state=ApplicationState.submitted,
                explicit_confirmation=explicit_confirmation,
            ),
        )

    def withdraw_application(
        self,
        application_id: str,
        *,
        reason: str | None = None,
    ) -> ApplicationPacket:
        return self.repository.transition_state(
            application_id,
            ApplicationTransitionRequest(
                to_state=ApplicationState.withdrawn,
                reason=reason,
            ),
        )

    def refresh_sources(
        self,
        application_id: str,
        *,
        resume_document_id: str | None = None,
        cover_letter_document_id: str | None = None,
    ) -> ApplicationPacket:
        """
        Refresh a stale application with current profile/job hashes and newly selected
        approved/current M05 documents. Never silently regenerates M05 documents.
        """
        app = self.repository.get_application(application_id)
        candidate = collect_application_candidate_evidence(self.storage, app.profile_id)
        job_ctx = collect_application_job_context(self.storage, app.profile_id, app.job_id)
        if job_ctx.status == "closed":
            raise ApplicationValidationError(
                f"Cannot refresh application for closed job '{app.job_id}'."
            )
        return self.repository.refresh_application_sources(
            application_id,
            new_profile_hash=candidate.source_profile_hash,
            new_job_hash=job_ctx.source_job_hash,
            resume_document_id=resume_document_id,
            cover_letter_document_id=cover_letter_document_id,
        )
