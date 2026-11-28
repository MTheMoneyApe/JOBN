from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator


class DocumentState(StrEnum):
    draft = "draft"
    reviewed = "reviewed"
    approved = "approved"
    stale = "stale"
    superseded = "superseded"


class DocumentType(StrEnum):
    resume = "resume"
    cover_letter = "cover_letter"


class GenerationMode(StrEnum):
    deterministic = "deterministic"
    assisted = "assisted"
    manual = "manual"


class DiffOperation(StrEnum):
    KEEP = "KEEP"
    REORDER = "REORDER"
    REPHRASE = "REPHRASE"
    SHORTEN = "SHORTEN"
    OMIT = "OMIT"
    ADD_FROM_VERIFIED_SOURCE = "ADD_FROM_VERIFIED_SOURCE"


class ClaimValidationState(StrEnum):
    verified = "verified"
    unverified = "unverified"
    unsupported = "unsupported"
    rejected = "rejected"


class ExportType(StrEnum):
    pdf = "pdf"
    docx = "docx"
    txt = "txt"
    json = "json"


class EvidenceKind(StrEnum):
    profile_field = "profile_field"
    confirmed_fact = "confirmed_fact"
    master_resume = "master_resume"


class EvidenceReference(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    kind: EvidenceKind
    source_id: str | None = None
    field_name: str | None = None
    excerpt: str | None = None
    content_hash: str | None = None
    locator: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)

    def is_authoritative(self) -> bool:
        """
        Validates whether this evidence reference is authoritative.
        Pending or rejected facts are never authoritative.
        """
        if self.kind == EvidenceKind.confirmed_fact:
            review_state = self.metadata.get("review_state", "confirmed")
            return review_state == "confirmed"
        return True


class DocumentClaim(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    id: str
    document_id: str
    generated_text: str
    transformation_type: str
    evidence: list[EvidenceReference] = Field(default_factory=list)
    validation_state: ClaimValidationState = ClaimValidationState.unverified
    created_at: str
    metadata: dict[str, Any] = Field(default_factory=dict)


class DocumentDiff(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    id: str
    document_id: str
    section: str
    operation: DiffOperation
    before_text: str | None = None
    after_text: str | None = None
    reason: str
    evidence: list[EvidenceReference] = Field(default_factory=list)
    created_at: str

    @field_validator("operation")
    @classmethod
    def validate_no_invent(cls, v: DiffOperation) -> DiffOperation:
        if v not in DiffOperation:
            raise ValueError(
                f"Unauthorized diff operation: {v}. INVENT operations are strictly forbidden."
            )
        return v


class DocumentExportMetadata(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    id: str
    document_id: str
    export_type: ExportType
    content_hash: str
    generated_at: str


class DocumentDraft(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    id: str
    profile_id: str
    job_id: str
    match_id: str | None = None
    document_type: DocumentType
    state: DocumentState = DocumentState.draft
    generation_mode: GenerationMode
    source_profile_hash: str
    source_job_hash: str
    algorithm_version: str = "m05-v1"
    title: str
    content_json: dict[str, Any] = Field(default_factory=dict)
    plain_text: str
    supersedes_document_id: str | None = None
    created_at: str
    updated_at: str
    approved_at: str | None = None
    claims: list[DocumentClaim] = Field(default_factory=list)
    diffs: list[DocumentDiff] = Field(default_factory=list)
    exports: list[DocumentExportMetadata] = Field(default_factory=list)

    @property
    def is_document_approved(self) -> bool:
        """
        Document approval is strictly candidate approval of the generated ATS draft content.
        It does NOT represent an application submission or approval.
        """
        return self.state == DocumentState.approved


class CreateDocumentDraftRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    profile_id: str
    job_id: str
    document_type: DocumentType
    generation_mode: GenerationMode
    source_profile_hash: str
    source_job_hash: str
    title: str
    content_json: dict[str, Any] = Field(default_factory=dict)
    plain_text: str
    match_id: str | None = None
    algorithm_version: str = "m05-v1"
    supersedes_document_id: str | None = None
    claims: list[dict[str, Any]] = Field(default_factory=list)
    diffs: list[dict[str, Any]] = Field(default_factory=list)


class StalenessCheckResult(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    document_id: str
    is_stale: bool
    profile_stale: bool
    job_stale: bool
    source_profile_hash: str
    current_profile_hash: str | None
    source_job_hash: str
    current_job_hash: str | None
