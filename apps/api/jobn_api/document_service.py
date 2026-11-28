from .document_evidence import (
    CandidateEvidenceSnapshot,
    JobRequirementsSnapshot,
    build_allowed_claims,
    collect_candidate_evidence,
    collect_job_requirements,
)
from .document_generator import (
    DeterministicCoverLetterGenerator,
    DeterministicResumeGenerator,
    GeneratedDocumentOutput,
)
from .document_models import (
    CreateDocumentDraftRequest,
    DocumentDraft,
    DocumentType,
    GenerationMode,
    StalenessCheckResult,
)
from .document_repository import DocumentRepository
from .document_validation import (
    DocumentValidationError,
    DocumentValidationResult,
    DocumentValidator,
)
from .storage import EncryptedStorage


class DocumentService:
    """
    Coordinates evidence collection, deterministic generation, strict validation,
    and transactional persistence for ATS resumes and cover letters.
    """

    def __init__(
        self,
        storage: EncryptedStorage,
        repository: DocumentRepository | None = None,
        validator: DocumentValidator | None = None,
    ):
        self.storage = storage
        self.repository = repository or DocumentRepository(storage)
        self.validator = validator or DocumentValidator()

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
            draft_id=draft_id,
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
        return self.repository.create_document_draft(request, draft_id=draft_id)

    def get_document(self, document_id: str) -> DocumentDraft:
        return self.repository.get_document(document_id)

    def list_documents_for_profile(self, profile_id: str) -> list[DocumentDraft]:
        return self.repository.list_documents_for_profile(profile_id)

    def approve_document(self, document_id: str) -> DocumentDraft:
        return self.repository.approve_document(document_id)

    def check_staleness(self, document_id: str) -> StalenessCheckResult:
        return self.repository.check_staleness(document_id)

    def delete_document(self, document_id: str) -> None:
        self.repository.delete_document(document_id)
