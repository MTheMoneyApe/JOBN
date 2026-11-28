"""
Application Assistant service for MISSION-06 (Checkpoints B & C).

Orchestrates:
- application packet creation with cross-entity integrity & open-job enforcement;
- untrusted pasted-question import and question editing;
- strictly evidence-backed deterministic answer suggestions preserving confirmed answers;
- optional loopback-only local Qwen (`qwen3:1.7b`) wording assistance sharing
  `LOCAL_MODEL_LOCK`, with strict anti-hallucination validation and deterministic fallback;
- explicit human answer confirmation/editing (including optional EEO `prefer_not_to_answer`);
- readiness evaluation, staleness checking/invalidation, and explicit source refresh;
- 7-step local approval gate, external-open marker, manual submission marker, and withdrawal.

Hard boundaries (MISSION-06 Sections 2, 8, 14, 19-23, 28-32):
- `SubmissionMode.manual_only` is invariant; JOBN never submits applications.
- No cloud/external LLM, no browser automation, no file uploads, no auto-confirmation.
- M04 match score is advisory context only and never gates packet creation.
- Never silently regenerates M05 documents when stale.
"""

from datetime import date

from .application_assisted import (
    is_motivation_question,
    is_question_eligible_for_qwen,
    validate_and_resolve_assisted_proposal,
)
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
from .local_application_client import (
    MAX_QUESTIONS_PER_CALL,
    LocalApplicationClient,
    LocalApplicationClientError,
    PromptApplicationQuestionEntry,
    build_assisted_application_prompt,
    build_minimized_application_evidence,
)
from .storage import EncryptedStorage


def _match_baseline_evidence_ids(
    baseline_refs: list[AnswerEvidenceRef],
    evidence_map: dict[str, AnswerEvidenceRef],
) -> list[str]:
    matched: list[str] = []
    for bref in baseline_refs:
        for ev_id, mref in evidence_map.items():
            if (
                bref.kind == mref.kind
                and bref.source_id == mref.source_id
                and bref.field_path == mref.field_path
                and (
                    bref.excerpt == mref.excerpt
                    or not bref.excerpt
                    or not mref.excerpt
                )
            ):
                if ev_id not in matched:
                    matched.append(ev_id)
                break
    return matched


class ApplicationService:
    def __init__(
        self,
        storage: EncryptedStorage,
        local_client: LocalApplicationClient | None = None,
    ):
        self.storage = storage
        self.repository = ApplicationRepository(storage)
        self.local_client = local_client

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
            requested_assisted=False,
            assisted_status="deterministic_only",
            model_name=None,
            updated_count=len(updates),
            skipped_confirmed_count=skipped_confirmed,
            needs_input_count=needs_input_count,
            manual_only_count=manual_only_count,
            suggested_count=suggested_count,
            assisted_count=0,
            fallback_count=0,
            fallback_reasons=[],
            application=updated_app,
        )

    async def suggest_answers(
        self,
        application_id: str,
        *,
        use_ai: bool = False,
        overwrite_confirmed: bool = False,
        as_of_date: date | None = None,
    ) -> SuggestAnswersResult:
        """
        Suggest answers deterministically first, and when `use_ai=True`, optionally
        refine eligible standard questions via local loopback Qwen (`qwen3:1.7b`)
        sharing `LOCAL_MODEL_LOCK`.

        Guarantees:
        - Deterministic baseline always runs first and remains the fallback.
        - `user_confirmed`, `manual_only`, `requires_user_confirmation`, prompt-injection,
          contact-PII, and missing-skill questions are NEVER sent to Qwen.
        - Ollama unavailability, timeout, malformed JSON, schema violations, unknown IDs,
          hallucinations, or policy violations never crash the call and fall back cleanly
          to deterministic (`deterministic` / `needs_input`), never labeled `assisted`.
        - All final updates persist atomically in one SQLCipher transaction.
        """
        if not use_ai:
            return self.suggest_answers_deterministic(
                application_id,
                overwrite_confirmed=overwrite_confirmed,
                as_of_date=as_of_date,
            )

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

        # 1. Deterministic baseline first for every eligible non-confirmed question
        baseline_map: dict[str, UpsertApplicationAnswerRequest] = {}
        question_by_id: dict[str, ApplicationQuestion] = {}
        skipped_confirmed = 0

        for question in app.questions:
            question_by_id[question.id] = question
            if (
                not overwrite_confirmed
                and question.answer is not None
                and question.answer.status == AnswerStatus.user_confirmed
            ):
                skipped_confirmed += 1
                continue
            baseline_map[question.id] = draft_deterministic_answer(
                question,
                candidate,
                job_ctx,
                resume_doc=resume_doc,
                cover_letter_doc=cover_doc,
            )

        # 2. Build PII-minimized opaque evidence pool and select Qwen-eligible questions
        evidence_entries, evidence_map = build_minimized_application_evidence(candidate)
        has_minimized_evidence = len(evidence_entries) > 0

        eligible_questions: list[ApplicationQuestion] = []
        prompt_questions: list[PromptApplicationQuestionEntry] = []
        baseline_ev_ids_by_q: dict[str, list[str]] = {}

        for question in app.questions:
            if question.id not in baseline_map:
                continue
            baseline = baseline_map[question.id]
            if not is_question_eligible_for_qwen(
                question, baseline, candidate, has_minimized_evidence
            ):
                continue
            if len(eligible_questions) >= MAX_QUESTIONS_PER_CALL:
                break
            b_ev_ids = _match_baseline_evidence_ids(baseline.evidence, evidence_map)
            baseline_ev_ids_by_q[question.id] = b_ev_ids
            eligible_questions.append(question)
            prompt_questions.append(
                PromptApplicationQuestionEntry(
                    question_id=question.id,
                    question_type=question.question_type.value,
                    is_motivation=is_motivation_question(question.prompt),
                    untrusted_prompt=question.prompt,
                    baseline_answer_text=baseline.answer_text,
                    baseline_evidence_ids=b_ev_ids,
                )
            )

        eligible_q_ids = {q.id for q in eligible_questions}
        final_map = dict(baseline_map)
        assisted_count = 0
        fallback_count = 0
        fallback_reasons: list[str] = []
        model_name = self.local_client.model if self.local_client else None

        # 3. Optional local Qwen assistance with full validation & deterministic fallback
        if not eligible_questions:
            fallback_reasons.append("no_eligible_questions")
        elif self.local_client is None:
            fallback_count = len(eligible_questions)
            fallback_reasons.append("local_client_not_configured")
        elif not await self.local_client.is_model_available():
            fallback_count = len(eligible_questions)
            fallback_reasons.append("model_unavailable")
        else:
            try:
                prompt = build_assisted_application_prompt(
                    evidence_entries=evidence_entries,
                    questions=prompt_questions,
                    job_title=job_ctx.title,
                    job_company=job_ctx.company,
                )
                proposal_batch = await self.local_client.propose_answers(prompt=prompt)
            except LocalApplicationClientError as exc:
                fallback_count = len(eligible_questions)
                fallback_reasons.append(exc.reason_code)
            else:
                if not proposal_batch.proposals:
                    fallback_count = len(eligible_questions)
                    fallback_reasons.append("empty_proposals")
                else:
                    seen_q_ids: set[str] = set()
                    duplicate_q_ids: set[str] = set()
                    for item in proposal_batch.proposals:
                        if item.question_id in seen_q_ids:
                            duplicate_q_ids.add(item.question_id)
                        seen_q_ids.add(item.question_id)

                    handled_eligible: set[str] = set()
                    for item in proposal_batch.proposals:
                        if item.question_id not in eligible_q_ids:
                            fallback_reasons.append("unknown_question_id")
                            continue
                        if item.question_id in duplicate_q_ids:
                            if item.question_id not in handled_eligible:
                                handled_eligible.add(item.question_id)
                                fallback_count += 1
                                fallback_reasons.append("duplicate_question_id")
                            continue

                        handled_eligible.add(item.question_id)
                        audit = validate_and_resolve_assisted_proposal(
                            proposal=item,
                            question=question_by_id[item.question_id],
                            baseline=baseline_map[item.question_id],
                            candidate=candidate,
                            job_context=job_ctx,
                            evidence_entries=evidence_entries,
                            evidence_map=evidence_map,
                            eligible_question_ids=eligible_q_ids,
                            baseline_evidence_ids=baseline_ev_ids_by_q.get(item.question_id, []),
                        )
                        if audit.accepted and audit.answer_request is not None:
                            final_map[item.question_id] = audit.answer_request
                            assisted_count += 1
                        else:
                            fallback_count += 1
                            if audit.reason_code:
                                fallback_reasons.append(audit.reason_code)

                    # Any eligible question omitted by Qwen keeps deterministic baseline
                    omitted = eligible_q_ids - handled_eligible
                    if omitted:
                        fallback_count += len(omitted)
                        fallback_reasons.append("omitted_question")

        # 4. Persist all final answers atomically in one SQLCipher transaction
        updates = [
            (q.id, final_map[q.id])
            for q in app.questions
            if q.id in final_map
        ]
        updated_app = (
            self.repository.bulk_upsert_answers(application_id, updates)
            if updates
            else app
        )

        needs_input_count = sum(
            1 for _, req in updates if req.status == AnswerStatus.needs_input
        )
        manual_only_count = sum(
            1 for _, req in updates if req.status == AnswerStatus.manual_only
        )
        suggested_count = sum(
            1 for _, req in updates if req.status == AnswerStatus.suggested
        )

        unique_reasons = list(dict.fromkeys(fallback_reasons))
        overall_mode = (
            AnswerGenerationMode.assisted
            if assisted_count > 0
            else AnswerGenerationMode.deterministic
        )
        assisted_status = (
            "assisted_success" if assisted_count > 0 else "deterministic_fallback"
        )

        return SuggestAnswersResult(
            application_id=application_id,
            generation_mode=overall_mode,
            requested_assisted=True,
            assisted_status=assisted_status,
            model_name=model_name,
            updated_count=len(updates),
            skipped_confirmed_count=skipped_confirmed,
            needs_input_count=needs_input_count,
            manual_only_count=manual_only_count,
            suggested_count=suggested_count,
            assisted_count=assisted_count,
            fallback_count=fallback_count,
            fallback_reasons=unique_reasons,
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
