"""
Safe, local, in-memory export for approved ATS documents (TXT, ATS-friendly DOCX, and PDF).

Export is strictly rendering of already-approved persisted content:
- Never generates, rewrites, summarizes, reorders, or infers text.
- Never calls Ollama or external APIs.
- Never writes user documents to the filesystem.
- Requires explicit document approval (`DocumentState.approved`), which represents
  document approval only and never authorizes job application submission.
"""

import hashlib
import io
import re
import unicodedata
from typing import Any

from docx import Document
from docx.shared import Inches, Pt
from pydantic import BaseModel, ConfigDict

from .document_models import (
    DocumentDraft,
    DocumentExportMetadata,
    DocumentState,
    DocumentType,
    ExportType,
)
from .document_pdf import PDF_MIME_TYPE, render_ats_pdf

__all__ = [
    "DOCX_MIME_TYPE",
    "PDF_MIME_TYPE",
    "TXT_MIME_TYPE",
]

TXT_MIME_TYPE = "text/plain; charset=utf-8"
DOCX_MIME_TYPE = (
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
)
SUPPORTED_EXPORT_FORMATS: frozenset[ExportType] = frozenset(
    {ExportType.txt, ExportType.docx, ExportType.pdf}
)
MAX_FILENAME_STEM_LENGTH = 80

_EXECUTABLE_EXT_RE = re.compile(
    r"\.(?:exe|bat|cmd|com|msi|ps1|sh|bash|zsh|vbs|vbe|scr|dll|pif|jar|"
    r"js|jse|wsf|wsh|hta|cpl|msc|reg|app|dmg|pkg|deb|rpm|elf|bin|out|run|"
    r"py|rb|pl|php|asp|aspx|jsp)\b",
    re.IGNORECASE,
)
_CONTROL_CHARS_RE = re.compile(r"[\x00-\x1f\x7f]")
_XML_ILLEGAL_CHARS_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


class DocumentExportError(Exception):
    """Base domain error for ATS document export operations."""


class DocumentNotApprovedError(DocumentExportError):
    """
    Raised when attempting to export a document that is not in an active,
    up-to-date `DocumentState.approved` state (e.g., draft, reviewed, stale,
    or superseded).
    """


class UnsupportedExportFormatError(DocumentExportError):
    """
    Raised when requesting an unsupported export format (such as JSON or HTML).
    Only TXT, ATS-friendly DOCX, and single-column ATS PDF exports are supported.
    """


class ExportResult(BaseModel):
    """In-memory export output with exact byte digest and safe filename."""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    document_id: str
    format: ExportType
    mime_type: str
    filename: str
    content: bytes
    content_hash: str
    export_metadata: DocumentExportMetadata | None = None


def validate_export_format(export_format: ExportType | str) -> ExportType:
    """Validate and normalize the requested export format to TXT, DOCX, or PDF."""
    raw = export_format.value if isinstance(export_format, ExportType) else str(export_format)
    normalized = raw.strip().lower()

    if normalized == ExportType.txt.value:
        return ExportType.txt
    if normalized == ExportType.docx.value:
        return ExportType.docx
    if normalized == ExportType.pdf.value:
        return ExportType.pdf
    if normalized == ExportType.json.value:
        raise UnsupportedExportFormatError(
            "JSON export is not supported by the document exporter. "
            "Supported export formats are: txt, docx, pdf."
        )
    raise UnsupportedExportFormatError(
        f"Unsupported export format '{export_format}'. "
        "Supported export formats are: txt, docx, pdf."
    )


def _clean_text(value: Any) -> str:
    """Normalize a stored text field for safe XML rendering without rewording."""
    if value is None:
        return ""
    text = value if isinstance(value, str) else str(value)
    return _XML_ILLEGAL_CHARS_RE.sub("", text).strip()


def build_safe_filename(document: DocumentDraft, export_format: ExportType) -> str:
    """
    Deterministically build an aggressively sanitized filename ending strictly
    in `.txt`, `.docx`, or `.pdf` (matching `^[a-z0-9][a-z0-9-]*\\.(txt|docx|pdf)$`).

    Prevents path traversal (`../`, `..\\`), path separators, control/NUL bytes,
    executable extensions, shell metacharacters, reserved device names, and
    overly long filenames.
    """
    validated_format = validate_export_format(export_format)
    if validated_format == ExportType.txt:
        extension = ".txt"
    elif validated_format == ExportType.docx:
        extension = ".docx"
    else:
        extension = ".pdf"
    prefix = (
        "resume"
        if document.document_type == DocumentType.resume
        else "cover-letter"
    )

    raw_title = document.title or ""
    ascii_title = (
        unicodedata.normalize("NFKD", raw_title)
        .encode("ascii", "ignore")
        .decode("ascii")
    )
    cleaned = _CONTROL_CHARS_RE.sub(" ", ascii_title)
    cleaned = _EXECUTABLE_EXT_RE.sub("", cleaned)

    slug = re.sub(r"[^a-z0-9]+", "-", cleaned.lower()).strip("-")

    short_id = re.sub(r"[^a-z0-9]+", "", (document.id or "").lower())[:8] or "document"

    if not slug or slug == prefix:
        stem = f"{prefix}-{short_id}"
    elif slug.startswith(f"{prefix}-"):
        stem = slug
    else:
        stem = f"{prefix}-{slug}"

    if len(stem) > MAX_FILENAME_STEM_LENGTH:
        stem = stem[:MAX_FILENAME_STEM_LENGTH].rstrip("-")
        if not stem:
            stem = f"{prefix}-{short_id}"

    return f"{stem}{extension}"


class DocumentExporter:
    """
    Pure in-memory renderer for approved ATS documents.

    Produces UTF-8 TXT, single-column ATS-friendly DOCX, and single-column ATS
    PDF bytes from persisted approved document content without modifying source
    data or touching disk.
    """

    def validate_format(self, export_format: ExportType | str) -> ExportType:
        return validate_export_format(export_format)

    def _require_approved(self, document: DocumentDraft) -> None:
        """
        Enforce the document approval gate before rendering any final export.

        Approval represents candidate approval of the generated document only;
        it does NOT authorize job application submission.
        """
        if document.state != DocumentState.approved or not document.is_document_approved:
            raise DocumentNotApprovedError(
                f"Cannot export document '{document.id}' in state "
                f"'{document.state.value}'. Only approved documents may be exported."
            )

    def export(
        self, document: DocumentDraft, export_format: ExportType | str
    ) -> ExportResult:
        validated_format = self.validate_format(export_format)
        if validated_format == ExportType.txt:
            return self.export_txt(document)
        if validated_format == ExportType.pdf:
            return self.export_pdf(document)
        return self.export_docx(document)

    def export_txt(self, document: DocumentDraft) -> ExportResult:
        """
        Render an approved document to UTF-8 TXT containing strictly its
        canonical `plain_text` with no added content or timestamps.
        """
        self._require_approved(document)
        raw_bytes = document.plain_text.encode("utf-8")
        content_hash = hashlib.sha256(raw_bytes).hexdigest()
        filename = build_safe_filename(document, ExportType.txt)

        return ExportResult(
            document_id=document.id,
            format=ExportType.txt,
            mime_type=TXT_MIME_TYPE,
            filename=filename,
            content=raw_bytes,
            content_hash=content_hash,
        )

    def export_docx(self, document: DocumentDraft) -> ExportResult:
        """
        Render an approved document to a single-column, ATS-friendly DOCX
        entirely in memory using `python-docx`.
        """
        self._require_approved(document)
        raw_bytes = self._render_docx_bytes(document)
        content_hash = hashlib.sha256(raw_bytes).hexdigest()
        filename = build_safe_filename(document, ExportType.docx)

        return ExportResult(
            document_id=document.id,
            format=ExportType.docx,
            mime_type=DOCX_MIME_TYPE,
            filename=filename,
            content=raw_bytes,
            content_hash=content_hash,
        )

    def export_pdf(self, document: DocumentDraft) -> ExportResult:
        """
        Render an approved document to a single-column, ATS-safe PDF entirely
        in memory using JOBN's local stdlib PDF writer.
        """
        self._require_approved(document)
        raw_bytes = render_ats_pdf(document)
        if not raw_bytes.startswith(b"%PDF"):
            raise DocumentExportError("Local PDF renderer produced invalid PDF bytes.")
        content_hash = hashlib.sha256(raw_bytes).hexdigest()
        filename = build_safe_filename(document, ExportType.pdf)

        return ExportResult(
            document_id=document.id,
            format=ExportType.pdf,
            mime_type=PDF_MIME_TYPE,
            filename=filename,
            content=raw_bytes,
            content_hash=content_hash,
        )

    def _render_docx_bytes(self, document: DocumentDraft) -> bytes:
        docx_doc = Document()

        # Configure single-column standard margins and clean readable Normal font.
        # Headers and footers are intentionally left empty so no candidate-critical
        # data is placed outside main body paragraphs.
        for section in docx_doc.sections:
            section.top_margin = Inches(0.85)
            section.bottom_margin = Inches(0.85)
            section.left_margin = Inches(0.85)
            section.right_margin = Inches(0.85)

        normal_style = docx_doc.styles["Normal"]
        normal_style.font.name = "Calibri"
        normal_style.font.size = Pt(11)

        if document.document_type == DocumentType.resume:
            self._populate_resume_docx(docx_doc, document)
        elif document.document_type == DocumentType.cover_letter:
            self._populate_cover_letter_docx(docx_doc, document)
        else:
            raise DocumentExportError(
                f"Unsupported document type for DOCX export: {document.document_type}"
            )

        buffer = io.BytesIO()
        docx_doc.save(buffer)
        return buffer.getvalue()

    def _populate_resume_docx(self, docx_doc: Any, document: DocumentDraft) -> None:
        content = document.content_json if isinstance(document.content_json, dict) else {}
        if not content:
            self._populate_plain_text_fallback(docx_doc, document.plain_text)
            return

        # 1. Identity / Header (only populated fields, never synthetic defaults)
        header = content.get("header")
        if isinstance(header, dict):
            name = _clean_text(header.get("name"))
            if name:
                docx_doc.add_heading(name, level=0)
            contact_parts = [
                part
                for part in (
                    _clean_text(header.get("email")),
                    _clean_text(header.get("phone")),
                    _clean_text(header.get("location")),
                )
                if part
            ]
            if contact_parts:
                docx_doc.add_paragraph(" | ".join(contact_parts))

        # 2. Candidate Headline (only if present)
        headline = _clean_text(content.get("headline"))
        if headline:
            docx_doc.add_paragraph(headline)

        # 3. Professional Summary
        summary = _clean_text(content.get("summary"))
        if summary:
            docx_doc.add_heading("Professional Summary", level=1)
            docx_doc.add_paragraph(summary)

        # 4. Skills (verified skills only; never render `skill_gaps`)
        raw_skills = content.get("skills")
        if isinstance(raw_skills, list):
            skills = [_clean_text(s) for s in raw_skills if _clean_text(s)]
            if skills:
                docx_doc.add_heading("Skills", level=1)
                docx_doc.add_paragraph(", ".join(skills))

        # 5. Work Experience
        raw_experience = content.get("experience")
        if isinstance(raw_experience, list):
            valid_experiences = [
                exp
                for exp in raw_experience
                if isinstance(exp, dict)
                and any(
                    _clean_text(exp.get(k))
                    for k in (
                        "title",
                        "employer",
                        "start_date",
                        "end_date",
                        "location",
                        "description",
                    )
                )
            ]
            if valid_experiences:
                docx_doc.add_heading("Work Experience", level=1)
                for exp in valid_experiences:
                    title = _clean_text(exp.get("title"))
                    employer = _clean_text(exp.get("employer"))
                    start_date = _clean_text(exp.get("start_date"))
                    end_date = _clean_text(exp.get("end_date"))
                    location = _clean_text(exp.get("location"))

                    if start_date and end_date:
                        date_range = f"{start_date} - {end_date}"
                    else:
                        date_range = start_date or end_date

                    distinct_employer = (
                        employer
                        if employer and employer.casefold() != title.casefold()
                        else ""
                    )
                    role_parts = [
                        p for p in (title, distinct_employer, date_range, location) if p
                    ]
                    if role_parts:
                        docx_doc.add_heading(" | ".join(role_parts), level=2)

                    desc = _clean_text(exp.get("description"))
                    if desc:
                        for line in desc.splitlines():
                            line_clean = line.strip()
                            if line_clean:
                                docx_doc.add_paragraph(line_clean, style="List Bullet")

        # 6. Projects
        raw_projects = content.get("projects")
        if isinstance(raw_projects, list):
            project_lines: list[str] = []
            for proj in raw_projects:
                if isinstance(proj, dict):
                    p_name = _clean_text(proj.get("name"))
                    p_desc = _clean_text(proj.get("description"))
                    p_url = _clean_text(proj.get("url"))
                    if p_name and p_desc:
                        line = f"{p_name}: {p_desc}"
                    else:
                        line = p_name or p_desc
                    if p_url:
                        line = f"{line} ({p_url})" if line else p_url
                    if line:
                        project_lines.append(line)
                else:
                    line = _clean_text(proj)
                    if line:
                        project_lines.append(line)

            if project_lines:
                docx_doc.add_heading("Projects", level=1)
                for line in project_lines:
                    docx_doc.add_paragraph(line, style="List Bullet")

        # 7. Education
        raw_education = content.get("education")
        if isinstance(raw_education, list):
            edu_lines: list[str] = []
            for edu in raw_education:
                if not isinstance(edu, dict):
                    continue
                cred = _clean_text(edu.get("credential"))
                field = _clean_text(edu.get("field_of_study"))
                inst = _clean_text(edu.get("institution"))
                start_date = _clean_text(edu.get("start_date"))
                end_date = _clean_text(edu.get("end_date"))

                if cred and field:
                    degree = f"{cred} in {field}"
                else:
                    degree = cred or field

                if start_date and end_date:
                    date_range = f"{start_date} - {end_date}"
                else:
                    date_range = start_date or end_date

                parts = [p for p in (degree, inst, date_range) if p]
                if parts:
                    edu_lines.append(" | ".join(parts))

            if edu_lines:
                docx_doc.add_heading("Education", level=1)
                for line in edu_lines:
                    docx_doc.add_paragraph(line)

        # 8. Certifications
        raw_certs = content.get("certifications")
        if isinstance(raw_certs, list):
            cert_lines: list[str] = []
            for cert in raw_certs:
                if isinstance(cert, dict):
                    c_name = _clean_text(cert.get("name"))
                    c_issuer = _clean_text(cert.get("issuer"))
                    c_date = _clean_text(
                        cert.get("issue_date") or cert.get("date") or cert.get("issued_at")
                    )
                    parts = [p for p in (c_name, c_issuer, c_date) if p]
                    if parts:
                        cert_lines.append(" - ".join(parts))
                else:
                    line = _clean_text(cert)
                    if line:
                        cert_lines.append(line)

            if cert_lines:
                docx_doc.add_heading("Certifications", level=1)
                for line in cert_lines:
                    docx_doc.add_paragraph(line, style="List Bullet")

        # 9. Languages
        raw_languages = content.get("languages")
        if isinstance(raw_languages, list):
            lang_entries: list[str] = []
            for lang in raw_languages:
                if isinstance(lang, dict):
                    l_name = _clean_text(lang.get("name"))
                    l_prof = _clean_text(lang.get("proficiency"))
                    if l_name and l_prof:
                        lang_entries.append(f"{l_name} ({l_prof})")
                    elif l_name:
                        lang_entries.append(l_name)
                else:
                    l_str = _clean_text(lang)
                    if l_str:
                        lang_entries.append(l_str)

            if lang_entries:
                docx_doc.add_heading("Languages", level=1)
                docx_doc.add_paragraph(", ".join(lang_entries))

    def _populate_cover_letter_docx(
        self, docx_doc: Any, document: DocumentDraft
    ) -> None:
        content = document.content_json if isinstance(document.content_json, dict) else {}
        if not content:
            self._populate_plain_text_fallback(docx_doc, document.plain_text)
            return

        # Render only stored approved structured cover letter fields in order;
        # never render `matched_skills` or `skill_gaps` metadata lists.
        contact_header = _clean_text(content.get("contact_header"))
        if contact_header:
            for line in contact_header.splitlines():
                line_clean = line.strip()
                if line_clean:
                    docx_doc.add_paragraph(line_clean)

        for field_key in (
            "salutation",
            "opening",
            "experience",
            "skills_alignment",
            "closing",
            "signoff",
        ):
            paragraph_text = _clean_text(content.get(field_key))
            if paragraph_text:
                docx_doc.add_paragraph(paragraph_text)

    def _populate_plain_text_fallback(self, docx_doc: Any, plain_text: str) -> None:
        cleaned = _clean_text(plain_text)
        if not cleaned:
            return
        for block in cleaned.split("\n\n"):
            block_clean = block.strip()
            if block_clean:
                docx_doc.add_paragraph(block_clean)
