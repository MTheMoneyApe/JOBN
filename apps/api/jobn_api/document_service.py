import uuid

from .document_assisted import (
    AssistedDraftSaveResult,
    AssistedGenerationResult,
    AssistedProposalRejectedError,
    apply_assisted_cover_letter_proposal,
    apply_assisted_resume_proposal,
    extract_baseline_professional_content,
)
from .document_edit import (
    findings_from_claims,
    merge_edited_content,
    render_plain_text_from_content,
    validate_edited_document,
)
from .document_evidence import (
    CandidateEvidenceSnapshot,
    JobRequirementsSnapshot,
    build_allowed_claims,
    collect_candidate_evidence,
    collect_job_requirements,
)
from .document_export import (
    DocumentExporter,
    DocumentNotApprovedError,
    ExportResult,
)
from .document_generator import (
    DeterministicCoverLetterGenerator,
    DeterministicResumeGenerator,
    GeneratedDocumentOutput,
    deterministic_id,
)
from .document_models import (
    CreateDocumentDraftRequest,
    DocumentDraft,
    DocumentState,
    DocumentType,
    ExportType,
    GenerationMode,
    StalenessCheckResult,
)
from .document_repository import DocumentNotFoundError, DocumentRepository
from .document_validation import (
    DocumentValidationError,
    DocumentValidationResult,
    DocumentValidator,
)
from .local_document_client import (
    AssistedCoverLetterProposal,
    AssistedResumeProposal,
    LocalDocumentClient,
    LocalDocumentClientError,
    build_assisted_document_prompt,
    build_minimized_evidence_payload,
)
from .storage import EncryptedStorage


class DocumentStateTransitionError(RuntimeError):
    """Raised when an invalid document lifecycle state transition is requested."""


class DocumentService:
    """
    Coordinates evidence collection, deterministic generation, optional local Qwen
    wording assistance, strict validation, transactional persistence, and safe
    in-memory export for ATS resumes and cover letters.
    """

    def __init__(
        self,
        storage: EncryptedStorage,
        repository: DocumentRepository | None = None,
        validator: DocumentValidator | None = None,
        exporter: DocumentExporter | None = None,
        local_client: LocalDocumentClient | None = None,
    ):
        self.storage = storage
        self.repository = repository or DocumentRepository(storage)
        self.validator = validator or DocumentValidator()
        self.exporter = exporter or DocumentExporter()
        self.local_client = local_client

    def generate_draft_proposal(
        self,
        profile_id: str,
        job_id: str,
        document_type: DocumentType | str,
        draft_id: str | None = None,
    ) -> tuple[
        GeneratedDocumentOutput,
        CandidateEvidenceSnapshot,
        JobRequirementsSnapshot,
        DocumentValidationResult,
    ]:
        if isinstance(document_type, str):
            document_type = DocumentType(document_type)

        # 1. Collect candidate evidence and job requirements
        candidate_snapshot = collect_candidate_evidence(self.storage, profile_id)
        job_snapshot = collect_job_requirements(
            self.storage, job_id, candidate_snapshot
        )
        allowed_claims = build_allowed_claims(candidate_snapshot)

        # 2. Select generator
        if document_type == DocumentType.resume:
            generator = DeterministicResumeGenerator()
        elif document_type == DocumentType.cover_letter:
            generator = DeterministicCoverLetterGenerator()
        else:
            raise ValueError(f"Unsupported document type: {document_type}")

        # 3. Generate proposal
        generated = generator.generate(
            candidate=candidate_snapshot,
            job=job_snapshot,
            allowed_claims=allowed_claims,
            document_id=draft_id,
        )

        # 4. Validate proposal
        val_result = self.validator.validate_document(
            claims=generated.claims,
            diffs=generated.diffs,
            allowed_claims=allowed_claims,
            snapshot=candidate_snapshot,
            plain_text=generated.plain_text,
        )

        return generated, candidate_snapshot, job_snapshot, val_result

    def generate_and_save_draft(
        self,
        profile_id: str,
        job_id: str,
        document_type: DocumentType | str,
        match_id: str | None = None,
        supersedes_document_id: str | None = None,
        draft_id: str | None = None,
    ) -> DocumentDraft:
        if isinstance(document_type, str):
            document_type = DocumentType(document_type)

        resolved_draft_id = draft_id or str(uuid.uuid4())

        # Generate and validate proposal
        (
            generated,
            cand_snapshot,
            job_snapshot,
            val_result,
        ) = self.generate_draft_proposal(
            profile_id=profile_id,
            job_id=job_id,
            document_type=document_type,
            draft_id=resolved_draft_id,
        )

        # If validation fails, abort without persisting anything
        if not val_result.is_valid:
            err_summary = "; ".join(val_result.errors)
            raise DocumentValidationError(
                f"Generated document failed strict validation: {err_summary}",
                result=val_result,
            )

        # Build request for repository persistence
        request = CreateDocumentDraftRequest(
            profile_id=profile_id,
            job_id=job_id,
            match_id=match_id or job_snapshot.match_id,
            document_type=document_type,
            generation_mode=GenerationMode.deterministic,
            source_profile_hash=cand_snapshot.source_profile_hash,
            source_job_hash=job_snapshot.source_job_hash,
            algorithm_version="m05-v1",
            title=generated.title,
            content_json=generated.content_json,
            plain_text=generated.plain_text,
            supersedes_document_id=supersedes_document_id,
            claims=[c.model_dump(mode="json") for c in generated.claims],
            diffs=[d.model_dump(mode="json") for d in generated.diffs],
        )

        # Persist through repository transaction
        return self.repository.create_document_draft(request, draft_id=resolved_draft_id)

    async def generate_assisted_proposal(
        self,
        profile_id: str,
        job_id: str,
        document_type: DocumentType | str,
        draft_id: str | None = None,
        local_client: LocalDocumentClient | None = None,
    ) -> AssistedGenerationResult:
        """
        Optional local Qwen wording assistance layered on top of the deterministic baseline.

        Always produces a validated deterministic baseline first. If local Qwen is
        unavailable, times out, returns malformed JSON/schema, cites unknown evidence IDs,
        or fails anti-hallucination / DocumentValidator checks, falls back cleanly to the
        deterministic baseline with `generation_mode = deterministic`.
        """
        if isinstance(document_type, str):
            document_type = DocumentType(document_type)

        doc_id = draft_id or deterministic_id(
            f"{profile_id}:{job_id}", document_type.value
        )

        # 1. Deterministic baseline is always generated and validated first
        (
            baseline,
            cand_snapshot,
            job_snapshot,
            baseline_val,
        ) = self.generate_draft_proposal(
            profile_id=profile_id,
            job_id=job_id,
            document_type=document_type,
            draft_id=doc_id,
        )
        allowed_claims = build_allowed_claims(cand_snapshot)

        client = local_client or self.local_client or LocalDocumentClient()

        # 2. Check model availability via /api/tags (never auto-pulls models)
        if not await client.is_model_available():
            return AssistedGenerationResult(
                output=baseline,
                candidate_snapshot=cand_snapshot,
                job_snapshot=job_snapshot,
                validation_result=baseline_val,
                generation_mode=GenerationMode.deterministic,
                status="deterministic_fallback",
                fallback_reason="model_unavailable",
                model_name=client.model,
            )

        # 3. Build minimized professional evidence set (no PII) & untrusted-job prompt
        evidence_entries = build_minimized_evidence_payload(cand_snapshot)
        supplied_evidence_ids = {entry.evidence_id for entry in evidence_entries}
        baseline_professional = extract_baseline_professional_content(
            document_type, baseline
        )
        prompt = build_assisted_document_prompt(
            document_type=document_type,
            evidence_entries=evidence_entries,
            baseline_professional_content=baseline_professional,
            job_title=job_snapshot.title,
            job_company=job_snapshot.company,
            job_description=job_snapshot.description,
            matched_skills=job_snapshot.matched_skills,
            skill_gaps=job_snapshot.skill_gaps,
        )

        # 4. Run bounded sequential inference inside shared LOCAL_MODEL_LOCK
        try:
            proposal = await client.propose_wording(
                document_type=document_type,
                prompt=prompt,
            )
        except LocalDocumentClientError as exc:
            return AssistedGenerationResult(
                output=baseline,
                candidate_snapshot=cand_snapshot,
                job_snapshot=job_snapshot,
                validation_result=baseline_val,
                generation_mode=GenerationMode.deterministic,
                status="deterministic_fallback",
                fallback_reason=exc.reason_code,
                model_name=client.model,
                validation_errors=[str(exc)],
            )

        # 5. Resolve evidence IDs, merge onto baseline, audit prose, and run DocumentValidator
        try:
            if document_type == DocumentType.resume:
                if not isinstance(proposal, AssistedResumeProposal):
                    raise AssistedProposalRejectedError(
                        "Expected AssistedResumeProposal for resume document",
                        reason_code="invalid_schema",
                    )
                assisted_output, assisted_val = apply_assisted_resume_proposal(
                    proposal=proposal,
                    baseline=baseline,
                    snapshot=cand_snapshot,
                    job=job_snapshot,
                    allowed_claims=allowed_claims,
                    supplied_evidence_ids=supplied_evidence_ids,
                    validator=self.validator,
                    doc_id=doc_id,
                )
            elif document_type == DocumentType.cover_letter:
                if not isinstance(proposal, AssistedCoverLetterProposal):
                    raise AssistedProposalRejectedError(
                        "Expected AssistedCoverLetterProposal for cover letter document",
                        reason_code="invalid_schema",
                    )
                assisted_output, assisted_val = apply_assisted_cover_letter_proposal(
                    proposal=proposal,
                    baseline=baseline,
                    snapshot=cand_snapshot,
                    job=job_snapshot,
                    allowed_claims=allowed_claims,
                    supplied_evidence_ids=supplied_evidence_ids,
                    validator=self.validator,
                    doc_id=doc_id,
                )
            else:
                raise AssistedProposalRejectedError(
                    f"Unsupported document type: {document_type}",
                    reason_code="invalid_schema",
                )
        except AssistedProposalRejectedError as exc:
            return AssistedGenerationResult(
                output=baseline,
                candidate_snapshot=cand_snapshot,
                job_snapshot=job_snapshot,
                validation_result=baseline_val,
                generation_mode=GenerationMode.deterministic,
                status="deterministic_fallback",
                fallback_reason=exc.reason_code,
                model_name=client.model,
                validation_errors=exc.errors,
            )

        return AssistedGenerationResult(
            output=assisted_output,
            candidate_snapshot=cand_snapshot,
            job_snapshot=job_snapshot,
            validation_result=assisted_val,
            generation_mode=GenerationMode.assisted,
            status="assisted_success",
            fallback_reason=None,
            model_name=client.model,
        )

    async def generate_and_save_assisted_draft(
        self,
        profile_id: str,
        job_id: str,
        document_type: DocumentType | str,
        match_id: str | None = None,
        supersedes_document_id: str | None = None,
        draft_id: str | None = None,
        local_client: LocalDocumentClient | None = None,
    ) -> AssistedDraftSaveResult:
        """
        Generate an optionally assisted draft (falling back cleanly to deterministic
        when Qwen is unavailable or invalid) and persist it in `DocumentState.draft`.

        Human approval is ALWAYS required before export; never auto-approves.
        """
        if isinstance(document_type, str):
            document_type = DocumentType(document_type)

        resolved_draft_id = draft_id or str(uuid.uuid4())
        assisted_res = await self.generate_assisted_proposal(
            profile_id=profile_id,
            job_id=job_id,
            document_type=document_type,
            draft_id=resolved_draft_id,
            local_client=local_client,
        )

        if not assisted_res.validation_result.is_valid:
            err_summary = "; ".join(assisted_res.validation_result.errors)
            raise DocumentValidationError(
                f"Generated document failed strict validation: {err_summary}",
                result=assisted_res.validation_result,
            )

        request = CreateDocumentDraftRequest(
            profile_id=profile_id,
            job_id=job_id,
            match_id=match_id or assisted_res.job_snapshot.match_id,
            document_type=document_type,
            generation_mode=assisted_res.generation_mode,
            source_profile_hash=assisted_res.candidate_snapshot.source_profile_hash,
            source_job_hash=assisted_res.job_snapshot.source_job_hash,
            algorithm_version="m05-v1",
            title=assisted_res.output.title,
            content_json=assisted_res.output.content_json,
            plain_text=assisted_res.output.plain_text,
            supersedes_document_id=supersedes_document_id,
            claims=[c.model_dump(mode="json") for c in assisted_res.output.claims],
            diffs=[d.model_dump(mode="json") for d in assisted_res.output.diffs],
        )

        saved_draft = self.repository.create_document_draft(
            request, draft_id=resolved_draft_id
        )
        return AssistedDraftSaveResult(
            draft=saved_draft,
            generation_mode=assisted_res.generation_mode,
            status=assisted_res.status,
            fallback_reason=assisted_res.fallback_reason,
            model_name=assisted_res.model_name,
            validation_errors=assisted_res.validation_errors,
        )

    def get_document(self, document_id: str) -> DocumentDraft:
        return self.repository.get_document(document_id)

    def list_documents_for_profile(
        self,
        profile_id: str,
        *,
        job_id: str | None = None,
        document_type: str | DocumentType | None = None,
        state: str | DocumentState | None = None,
    ) -> list[DocumentDraft]:
        return self.repository.list_documents_for_profile(
            profile_id,
            job_id=job_id,
            document_type=document_type,
            state=state,
        )

    def approve_document(self, document_id: str) -> DocumentDraft:
        """
        Approve document wording only (never authorizes application submission or M06).

        Performs staleness verification before approval and rejects stale or
        superseded documents.
        """
        document = self.repository.get_document(document_id)
        if document.state == DocumentState.superseded:
            raise DocumentStateTransitionError(
                "Superseded documents cannot be approved."
            )
        if document.state == DocumentState.stale:
            raise DocumentStateTransitionError(
                "Stale documents cannot be approved; generate a fresh draft instead."
            )

        staleness = self.check_staleness(document_id)
        if staleness.is_stale:
            raise DocumentStateTransitionError(
                "Document is stale because source profile or job changed; approval rejected."
            )

        validation = self.revalidate_document(document_id)
        if not validation.is_valid:
            raise DocumentValidationError(
                "Document failed evidence revalidation and cannot be approved.",
                result=validation,
            )
        findings = findings_from_claims(self.repository.get_document(document_id).claims)
        if findings:
            raise DocumentValidationError(
                "Document still has unresolved validation findings and cannot be approved.",
                result=validation,
            )

        return self.repository.approve_document(document_id)

    def revalidate_document(self, document_id: str) -> DocumentValidationResult:
        document = self.repository.get_document(document_id)
        cand_snapshot = collect_candidate_evidence(self.storage, document.profile_id)
        job_snapshot = collect_job_requirements(
            self.storage, document.job_id, cand_snapshot
        )
        result, _claims, _errors = validate_edited_document(
            document=document,
            content=document.content_json if isinstance(document.content_json, dict) else {},
            plain_text=document.plain_text,
            snapshot=cand_snapshot,
            job=job_snapshot,
            validator=self.validator,
            timestamp=document.updated_at,
        )
        return result

    def edit_document(
        self,
        document_id: str,
        *,
        title: str | None = None,
        plain_text: str | None = None,
        content_json: dict | None = None,
    ) -> tuple[DocumentDraft, DocumentValidationResult]:
        """
        Persist a human edit of tailored document text/sections.

        Re-runs evidence and EXPERIENCE_INFLATION validators, stores findings as
        claims, resets approval to draft, and never mutates the master profile.
        """
        document = self.repository.get_document(document_id)
        if document.state == DocumentState.superseded:
            raise DocumentStateTransitionError(
                "Superseded documents cannot be edited; generate a fresh draft instead."
            )
        if document.state == DocumentState.stale:
            raise DocumentStateTransitionError(
                "Stale documents cannot be edited; generate a fresh draft instead."
            )

        if title is None and plain_text is None and content_json is None:
            raise ValueError("At least one of title, plain_text, or content_json is required.")

        merged_content = merge_edited_content(document, content_json)
        next_title = title.strip() if isinstance(title, str) and title.strip() else document.title
        if content_json is not None and plain_text is None:
            next_plain = render_plain_text_from_content(document.document_type, merged_content)
        elif plain_text is not None:
            next_plain = plain_text.strip()
        else:
            next_plain = document.plain_text

        if not next_plain:
            raise ValueError("Edited document text cannot be empty.")

        cand_snapshot = collect_candidate_evidence(self.storage, document.profile_id)
        job_snapshot = collect_job_requirements(
            self.storage, document.job_id, cand_snapshot
        )
        working = document.model_copy(
            update={
                "title": next_title,
                "content_json": merged_content,
                "plain_text": next_plain,
            }
        )
        validation, claims, errors = validate_edited_document(
            document=working,
            content=merged_content,
            plain_text=next_plain,
            snapshot=cand_snapshot,
            job=job_snapshot,
            validator=self.validator,
            timestamp=document.updated_at,
        )
        edit_diff = {
            "section": "manual_edit",
            "operation": "REPHRASE",
            "before_text": document.plain_text,
            "after_text": next_plain,
            "reason": (
                "Candidate refined tailored document wording; evidence and "
                "EXPERIENCE_INFLATION validators were re-run."
            ),
            "evidence": [
                ref.model_dump(mode="json")
                for claim in claims
                for ref in claim.evidence
            ][:8],
        }
        if not edit_diff["evidence"]:
            # Diff REPHRASE requires evidence; skip persisting an unevidenced diff.
            diffs: list[dict] = []
        else:
            diffs = [edit_diff]

        saved = self.repository.replace_document_after_edit(
            document_id,
            title=next_title,
            content_json=merged_content,
            plain_text=next_plain,
            claims=[claim.model_dump(mode="json") for claim in claims],
            diffs=diffs,
        )
        if errors:
            validation = validation.model_copy(update={"is_valid": False, "errors": errors})
        return saved, validation

    def check_staleness(self, document_id: str) -> StalenessCheckResult:
        document = self.repository.get_document(document_id)
        cand_snapshot = collect_candidate_evidence(self.storage, document.profile_id)
        job_snapshot = collect_job_requirements(
            self.storage, document.job_id, cand_snapshot
        )
        return self.repository.detect_stale_source_hashes(
            document_id,
            current_profile_hash=cand_snapshot.source_profile_hash,
            current_job_hash=job_snapshot.source_job_hash,
        )

    def export_document(
        self, document_id: str, export_format: ExportType | str
    ) -> ExportResult:
        """
        Export an approved, non-stale document in memory to TXT, ATS-friendly DOCX,
        or single-column ATS PDF and record export metadata (SHA-256 of exact
        returned bytes) in SQLCipher.

        Does not write files to disk, does not mutate document/master records, and
        records no metadata if rendering fails.
        """
        validated_format = self.exporter.validate_format(export_format)
        document = self.repository.get_document(document_id)

        if document.state != DocumentState.approved or not document.is_document_approved:
            raise DocumentNotApprovedError(
                f"Cannot export document '{document_id}' in state "
                f"'{document.state.value}'. Only approved documents may be exported."
            )

        # Read-only consistency verification against current persisted sources:
        # if profile or job changed after approval, reject export without silently
        # regenerating or mutating the database on failure.
        cand_snapshot = collect_candidate_evidence(self.storage, document.profile_id)
        job_snapshot = collect_job_requirements(
            self.storage, document.job_id, cand_snapshot
        )
        if (
            cand_snapshot.source_profile_hash != document.source_profile_hash
            or job_snapshot.source_job_hash != document.source_job_hash
        ):
            raise DocumentNotApprovedError(
                f"Cannot export document '{document_id}': source profile or job "
                "changed after approval, making this document stale."
            )

        result = self.exporter.export(document, validated_format)

        metadata = self.repository.record_export_metadata(
            document_id=document.id,
            export_type=result.format,
            content_hash=result.content_hash,
        )
        return result.model_copy(update={"export_metadata": metadata})

    def export_txt(self, document_id: str) -> ExportResult:
        return self.export_document(document_id, ExportType.txt)

    def export_docx(self, document_id: str) -> ExportResult:
        return self.export_document(document_id, ExportType.docx)

    def export_pdf(self, document_id: str) -> ExportResult:
        return self.export_document(document_id, ExportType.pdf)

    def delete_document(self, document_id: str) -> None:
        deleted = self.repository.delete_document(document_id)
        if not deleted:
            raise DocumentNotFoundError(f"Document {document_id} not found")
