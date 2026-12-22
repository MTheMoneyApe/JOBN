"""
Isolated, dependency-injected FastAPI router for MISSION-05 ATS documents.

Security & architectural boundaries:
- Never imports global `app`, `token`, or `main.py` state.
- Enforces JOBN's local session and unlocked-storage gate on every route via the
  injected `require_storage` dependency.
- Delegates all generation, staleness, approval, and export logic to `DocumentService`.
- Returns raw bytes in memory for TXT and ATS-friendly DOCX exports with
  `Cache-Control: no-store` and strictly sanitized `Content-Disposition: attachment`.
- Never exposes SQL, filesystem paths, encryption material, prompts, raw model output,
  or cross-profile identifiers in API error responses.
- Deletion is intentionally omitted here (handled in later integration with `main.py`'s
  explicit destructive-confirmation guard).
"""

import re
from collections.abc import Callable
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from pydantic import BaseModel, ConfigDict, Field

from .document_export import (
    DOCX_MIME_TYPE,
    TXT_MIME_TYPE,
    DocumentNotApprovedError,
    UnsupportedExportFormatError,
)
from .document_models import (
    DiffOperation,
    DocumentClaim,
    DocumentDiff,
    DocumentDraft,
    DocumentExportMetadata,
    DocumentState,
    DocumentType,
    GenerationMode,
    StalenessCheckResult,
)
from .document_repository import DocumentNotFoundError
from .document_service import DocumentService, DocumentStateTransitionError
from .document_validation import DocumentValidationError
from .repository import NotFoundError
from .storage import StorageLockedError

_SAFE_HEADER_FILENAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]*\.(txt|docx)$")


class GenerateDocumentRequest(BaseModel):
    """
    Request payload for generating an ATS resume or cover letter draft.

    Callers may only toggle `use_ai`; the service truthfully determines the actual
    persisted `generation_mode` (`deterministic` vs `assisted`).
    """

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    document_type: DocumentType
    use_ai: bool = False
    match_id: str | None = Field(default=None, min_length=1, max_length=128)
    supersedes_document_id: str | None = Field(default=None, min_length=1, max_length=128)


class DocumentApiResponse(BaseModel):
    """Serialized ATS document payload including explicit document-only approval flag."""

    id: str
    profile_id: str
    job_id: str
    match_id: str | None = None
    document_type: DocumentType
    state: DocumentState
    generation_mode: GenerationMode
    source_profile_hash: str
    source_job_hash: str
    algorithm_version: str
    title: str
    content_json: dict = Field(default_factory=dict)
    plain_text: str
    supersedes_document_id: str | None = None
    created_at: str
    updated_at: str
    approved_at: str | None = None
    is_document_approved: bool
    claims: list[DocumentClaim] = Field(default_factory=list)
    diffs: list[DocumentDiff] = Field(default_factory=list)
    exports: list[DocumentExportMetadata] = Field(default_factory=list)


class GenerateDocumentResponse(BaseModel):
    """Truthful response contract distinguishing deterministic, assisted, and fallback outputs."""

    document: DocumentApiResponse
    generation_mode: GenerationMode
    assisted_status: Literal[
        "deterministic_only",
        "assisted_success",
        "deterministic_fallback",
    ]
    fallback_reason: str | None = None
    warnings: list[str] = Field(default_factory=list)


class DocumentDiffListResponse(BaseModel):
    """Persisted structured diffs for an ATS document draft."""

    document_id: str
    diffs: list[DocumentDiff]


def _extract_generation_warnings(draft: DocumentDraft) -> list[str]:
    warnings: list[str] = []
    for diff in draft.diffs:
        if diff.operation == DiffOperation.OMIT and diff.reason and diff.reason not in warnings:
            warnings.append(diff.reason)
    return warnings


def _to_api_document(draft: DocumentDraft) -> DocumentApiResponse:
    return DocumentApiResponse(
        **draft.model_dump(),
        is_document_approved=draft.is_document_approved,
    )


def _http_error(status_code: int, code: str, message: str) -> HTTPException:
    return HTTPException(
        status_code=status_code,
        detail={"error": {"code": code, "message": message}},
    )


def _safe_not_found_message(exc: NotFoundError) -> str:
    if isinstance(exc, DocumentNotFoundError):
        return "Document not found."
    text = str(exc).lower()
    if "profile" in text:
        return "Profile not found."
    if "job" in text:
        return "Job not found."
    if "match" in text:
        return "Match not found."
    if "supersede" in text or "document" in text:
        return "Document not found."
    return "Requested resource was not found."


def _safe_content_disposition(filename: str) -> str:
    if not _SAFE_HEADER_FILENAME_RE.match(filename):
        raise _http_error(
            status.HTTP_500_INTERNAL_SERVER_ERROR,
            "export_failed",
            "Unable to prepare safe export headers.",
        )
    return f'attachment; filename="{filename}"'


def create_document_router(
    document_service: DocumentService,
    require_storage: Callable,
) -> APIRouter:
    """Create the isolated M05 ATS documents router with injected storage/session security."""
    router = APIRouter(
        prefix="/api/v1",
        tags=["documents"],
        dependencies=[Depends(require_storage)],
    )

    @router.post(
        "/profiles/{profile_id}/jobs/{job_id}/documents/generate",
        status_code=status.HTTP_201_CREATED,
        response_model=GenerateDocumentResponse,
    )
    async def generate_document(
        profile_id: str,
        job_id: str,
        request: GenerateDocumentRequest,
        response: Response,
    ) -> GenerateDocumentResponse:
        response.headers["Cache-Control"] = "no-store"
        try:
            if request.use_ai:
                assisted = await document_service.generate_and_save_assisted_draft(
                    profile_id=profile_id,
                    job_id=job_id,
                    document_type=request.document_type,
                    match_id=request.match_id,
                    supersedes_document_id=request.supersedes_document_id,
                )
                return GenerateDocumentResponse(
                    document=_to_api_document(assisted.draft),
                    generation_mode=assisted.generation_mode,
                    assisted_status=assisted.status,
                    fallback_reason=assisted.fallback_reason,
                    warnings=_extract_generation_warnings(assisted.draft),
                )

            draft = document_service.generate_and_save_draft(
                profile_id=profile_id,
                job_id=job_id,
                document_type=request.document_type,
                match_id=request.match_id,
                supersedes_document_id=request.supersedes_document_id,
            )
            return GenerateDocumentResponse(
                document=_to_api_document(draft),
                generation_mode=draft.generation_mode,
                assisted_status="deterministic_only",
                fallback_reason=None,
                warnings=_extract_generation_warnings(draft),
            )
        except StorageLockedError as exc:
            raise _http_error(
                status.HTTP_423_LOCKED,
                "storage_locked",
                "Encrypted storage is locked.",
            ) from exc
        except NotFoundError as exc:
            raise _http_error(
                status.HTTP_404_NOT_FOUND,
                "not_found",
                _safe_not_found_message(exc),
            ) from exc
        except DocumentValidationError as exc:
            raise _http_error(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "document_validation_failed",
                "Generated document did not satisfy evidence validation requirements.",
            ) from exc
        except ValueError as exc:
            raise _http_error(
                status.HTTP_409_CONFLICT,
                "document_association_conflict",
                "Requested match or superseded document does not match this profile, job, or document type.",
            ) from exc

    @router.get(
        "/profiles/{profile_id}/documents",
        response_model=list[DocumentApiResponse],
    )
    def list_profile_documents(
        profile_id: str,
        response: Response,
        job_id: Annotated[str | None, Query()] = None,
        document_type: Annotated[DocumentType | None, Query()] = None,
        state: Annotated[DocumentState | None, Query()] = None,
    ) -> list[DocumentApiResponse]:
        response.headers["Cache-Control"] = "no-store"
        try:
            docs = document_service.list_documents_for_profile(
                profile_id,
                job_id=job_id,
                document_type=document_type,
                state=state,
            )
            return [_to_api_document(d) for d in docs]
        except StorageLockedError as exc:
            raise _http_error(
                status.HTTP_423_LOCKED,
                "storage_locked",
                "Encrypted storage is locked.",
            ) from exc
        except NotFoundError as exc:
            raise _http_error(
                status.HTTP_404_NOT_FOUND,
                "not_found",
                _safe_not_found_message(exc),
            ) from exc

    @router.get(
        "/documents/{document_id}",
        response_model=DocumentApiResponse,
    )
    def get_document(document_id: str, response: Response) -> DocumentApiResponse:
        response.headers["Cache-Control"] = "no-store"
        try:
            return _to_api_document(document_service.get_document(document_id))
        except StorageLockedError as exc:
            raise _http_error(
                status.HTTP_423_LOCKED,
                "storage_locked",
                "Encrypted storage is locked.",
            ) from exc
        except NotFoundError as exc:
            raise _http_error(
                status.HTTP_404_NOT_FOUND,
                "not_found",
                _safe_not_found_message(exc),
            ) from exc

    @router.post(
        "/documents/{document_id}/check-staleness",
        response_model=StalenessCheckResult,
    )
    def check_document_staleness(
        document_id: str, response: Response
    ) -> StalenessCheckResult:
        response.headers["Cache-Control"] = "no-store"
        try:
            return document_service.check_staleness(document_id)
        except StorageLockedError as exc:
            raise _http_error(
                status.HTTP_423_LOCKED,
                "storage_locked",
                "Encrypted storage is locked.",
            ) from exc
        except NotFoundError as exc:
            raise _http_error(
                status.HTTP_404_NOT_FOUND,
                "not_found",
                _safe_not_found_message(exc),
            ) from exc

    @router.post(
        "/documents/{document_id}/approve",
        response_model=DocumentApiResponse,
    )
    def approve_document(document_id: str, response: Response) -> DocumentApiResponse:
        response.headers["Cache-Control"] = "no-store"
        try:
            return _to_api_document(document_service.approve_document(document_id))
        except StorageLockedError as exc:
            raise _http_error(
                status.HTTP_423_LOCKED,
                "storage_locked",
                "Encrypted storage is locked.",
            ) from exc
        except NotFoundError as exc:
            raise _http_error(
                status.HTTP_404_NOT_FOUND,
                "not_found",
                _safe_not_found_message(exc),
            ) from exc
        except DocumentStateTransitionError as exc:
            raise _http_error(
                status.HTTP_409_CONFLICT,
                "invalid_document_state",
                "Stale or superseded documents cannot be approved; generate a fresh draft instead.",
            ) from exc

    @router.get(
        "/documents/{document_id}/diff",
        response_model=DocumentDiffListResponse,
    )
    def get_document_diff(
        document_id: str, response: Response
    ) -> DocumentDiffListResponse:
        response.headers["Cache-Control"] = "no-store"
        try:
            doc = document_service.get_document(document_id)
            return DocumentDiffListResponse(document_id=doc.id, diffs=doc.diffs)
        except StorageLockedError as exc:
            raise _http_error(
                status.HTTP_423_LOCKED,
                "storage_locked",
                "Encrypted storage is locked.",
            ) from exc
        except NotFoundError as exc:
            raise _http_error(
                status.HTTP_404_NOT_FOUND,
                "not_found",
                _safe_not_found_message(exc),
            ) from exc

    @router.get(
        "/documents/{document_id}/export/{export_format}",
        responses={
            200: {
                "description": "Approved ATS document exported in memory as TXT or ATS-friendly DOCX",
                "content": {
                    TXT_MIME_TYPE: {},
                    DOCX_MIME_TYPE: {},
                },
            },
            404: {"description": "Document not found"},
            409: {"description": "Document is not approved or is stale"},
            422: {"description": "Unsupported export format"},
        },
    )
    def export_document(document_id: str, export_format: str) -> Response:
        try:
            result = document_service.export_document(document_id, export_format)
        except StorageLockedError as exc:
            raise _http_error(
                status.HTTP_423_LOCKED,
                "storage_locked",
                "Encrypted storage is locked.",
            ) from exc
        except UnsupportedExportFormatError as exc:
            raise _http_error(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "unsupported_export_format",
                "Unsupported export format. Supported export formats are: txt, docx.",
            ) from exc
        except NotFoundError as exc:
            raise _http_error(
                status.HTTP_404_NOT_FOUND,
                "not_found",
                _safe_not_found_message(exc),
            ) from exc
        except DocumentNotApprovedError as exc:
            raise _http_error(
                status.HTTP_409_CONFLICT,
                "document_not_approved",
                "Document must be in an approved, up-to-date state before export.",
            ) from exc

        return Response(
            content=result.content,
            media_type=result.mime_type,
            headers={
                "Content-Disposition": _safe_content_disposition(result.filename),
                "Cache-Control": "no-store",
                "X-Content-Type-Options": "nosniff",
            },
        )

    return router
