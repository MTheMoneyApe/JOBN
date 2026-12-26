"""
Local, in-memory, single-column ATS PDF renderer.

Uses only the Python standard library so the Windows PyInstaller sidecar can
bundle it without native PDF toolkits or cloud conversion services.
Never writes files, never calls the network, and never rewrites document text
beyond layout wrapping required to fit a single letter-size column.
"""

from __future__ import annotations

from typing import Any

from .document_models import DocumentDraft, DocumentType

PAGE_WIDTH = 612.0
PAGE_HEIGHT = 792.0
MARGIN = 61.2  # 0.85 inch, matching the ATS DOCX exporter
BODY_SIZE = 11.0
HEADING_SIZE = 13.0
TITLE_SIZE = 16.0
BODY_LEADING = 14.0
HEADING_LEADING = 18.0
TITLE_LEADING = 20.0
MAX_LINE_CHARS = 88

PDF_MIME_TYPE = "application/pdf"


def _clean_text(value: Any) -> str:
    if value is None:
        return ""
    text = value if isinstance(value, str) else str(value)
    return "".join(ch for ch in text if ch == "\n" or ch == "\t" or ord(ch) >= 32).strip()


def _pdf_escape(text: str) -> str:
    encoded = text.encode("latin-1", "replace")
    parts: list[str] = []
    for byte in encoded:
        char = chr(byte)
        if char in ("\\", "(", ")"):
            parts.append("\\" + char)
        elif byte < 32 or byte > 126:
            parts.append(f"\\{byte:03o}")
        else:
            parts.append(char)
    return "".join(parts)


def _wrap_line(text: str, width: int = MAX_LINE_CHARS) -> list[str]:
    if not text:
        return [""]
    words = text.split()
    if not words:
        return [""]
    lines: list[str] = []
    current = words[0]
    for word in words[1:]:
        candidate = f"{current} {word}"
        if len(candidate) <= width:
            current = candidate
        else:
            lines.append(current)
            current = word
    lines.append(current)
    return lines


class _PdfCanvas:
    def __init__(self) -> None:
        self.pages: list[list[str]] = [[]]
        self.y = PAGE_HEIGHT - MARGIN

    def _ensure_space(self, needed: float) -> None:
        if self.y - needed < MARGIN:
            self.pages.append([])
            self.y = PAGE_HEIGHT - MARGIN

    def add_text(self, text: str, *, size: float, leading: float, bold: bool = False) -> None:
        font = "F2" if bold else "F1"
        for raw_line in text.splitlines() or [""]:
            for line in _wrap_line(raw_line):
                self._ensure_space(leading)
                escaped = _pdf_escape(line)
                self.pages[-1].append(
                    f"BT /{font} {size:.1f} Tf {MARGIN:.1f} {self.y:.1f} Td ({escaped}) Tj ET"
                )
                self.y -= leading

    def add_gap(self, amount: float = 8.0) -> None:
        self._ensure_space(amount)
        self.y -= amount


def _resume_blocks(document: DocumentDraft) -> list[tuple[str, str]]:
    content = document.content_json if isinstance(document.content_json, dict) else {}
    blocks: list[tuple[str, str]] = []
    if not content:
        cleaned = _clean_text(document.plain_text)
        if cleaned:
            blocks.append(("body", cleaned))
        return blocks

    header = content.get("header")
    if isinstance(header, dict):
        name = _clean_text(header.get("name"))
        if name:
            blocks.append(("title", name))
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
            blocks.append(("body", " | ".join(contact_parts)))

    headline = _clean_text(content.get("headline"))
    if headline:
        blocks.append(("body", headline))

    summary = _clean_text(content.get("summary"))
    if summary:
        blocks.append(("heading", "Professional Summary"))
        blocks.append(("body", summary))

    raw_skills = content.get("skills")
    if isinstance(raw_skills, list):
        skills = [_clean_text(item) for item in raw_skills if _clean_text(item)]
        if skills:
            blocks.append(("heading", "Skills"))
            blocks.append(("body", ", ".join(skills)))

    raw_experience = content.get("experience")
    if isinstance(raw_experience, list):
        valid_experiences = [
            exp
            for exp in raw_experience
            if isinstance(exp, dict)
            and any(
                _clean_text(exp.get(key))
                for key in (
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
            blocks.append(("heading", "Work Experience"))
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
                role_parts = [part for part in (title, distinct_employer, date_range, location) if part]
                if role_parts:
                    blocks.append(("subhead", " | ".join(role_parts)))
                desc = _clean_text(exp.get("description"))
                if desc:
                    for line in desc.splitlines():
                        line_clean = line.strip()
                        if line_clean:
                            blocks.append(("body", f"- {line_clean}"))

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
            blocks.append(("heading", "Projects"))
            for line in project_lines:
                blocks.append(("body", f"- {line}"))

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
            parts = [part for part in (degree, inst, date_range) if part]
            if parts:
                edu_lines.append(" | ".join(parts))
        if edu_lines:
            blocks.append(("heading", "Education"))
            for line in edu_lines:
                blocks.append(("body", line))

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
                parts = [part for part in (c_name, c_issuer, c_date) if part]
                if parts:
                    cert_lines.append(" - ".join(parts))
            else:
                line = _clean_text(cert)
                if line:
                    cert_lines.append(line)
        if cert_lines:
            blocks.append(("heading", "Certifications"))
            for line in cert_lines:
                blocks.append(("body", f"- {line}"))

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
            blocks.append(("heading", "Languages"))
            blocks.append(("body", ", ".join(lang_entries)))

    if not blocks:
        cleaned = _clean_text(document.plain_text)
        if cleaned:
            blocks.append(("body", cleaned))
    return blocks


def _cover_letter_blocks(document: DocumentDraft) -> list[tuple[str, str]]:
    content = document.content_json if isinstance(document.content_json, dict) else {}
    blocks: list[tuple[str, str]] = []
    if not content:
        cleaned = _clean_text(document.plain_text)
        if cleaned:
            blocks.append(("body", cleaned))
        return blocks

    contact_header = _clean_text(content.get("contact_header"))
    if contact_header:
        for line in contact_header.splitlines():
            line_clean = line.strip()
            if line_clean:
                blocks.append(("body", line_clean))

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
            blocks.append(("body", paragraph_text))

    if not blocks:
        cleaned = _clean_text(document.plain_text)
        if cleaned:
            blocks.append(("body", cleaned))
    return blocks


def _assemble_pdf(pages: list[list[str]]) -> bytes:
    objects: list[bytes] = []

    def add_object(payload: bytes) -> int:
        objects.append(payload)
        return len(objects)

    add_object(b"<< /Type /Catalog /Pages 2 0 R >>")
    # Placeholder for pages object; filled after page objects exist.
    add_object(b"<< /Type /Pages /Kids [] /Count 0 >>")
    font_regular = add_object(
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>"
    )
    font_bold = add_object(
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>"
    )

    page_ids: list[int] = []
    for commands in pages:
        stream = "\n".join(commands).encode("latin-1", "replace")
        content_id = add_object(
            b"<< /Length "
            + str(len(stream)).encode("ascii")
            + b" >>\nstream\n"
            + stream
            + b"\nendstream"
        )
        page_id = add_object(
            (
                f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {PAGE_WIDTH:.0f} {PAGE_HEIGHT:.0f}] "
                f"/Contents {content_id} 0 R /Resources << /Font << /F1 {font_regular} 0 R "
                f"/F2 {font_bold} 0 R >> >> >>"
            ).encode("ascii")
        )
        page_ids.append(page_id)

    kids = " ".join(f"{page_id} 0 R" for page_id in page_ids)
    objects[1] = f"<< /Type /Pages /Kids [{kids}] /Count {len(page_ids)} >>".encode("ascii")

    buffer = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = [0]
    for index, payload in enumerate(objects, start=1):
        offsets.append(len(buffer))
        buffer.extend(f"{index} 0 obj\n".encode("ascii"))
        buffer.extend(payload)
        buffer.extend(b"\nendobj\n")

    xref_start = len(buffer)
    buffer.extend(f"xref\n0 {len(objects) + 1}\n".encode("ascii"))
    buffer.extend(b"0000000000 65535 f \n")
    for offset in offsets[1:]:
        buffer.extend(f"{offset:010d} 00000 n \n".encode("ascii"))
    buffer.extend(
        (
            f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\n"
            f"startxref\n{xref_start}\n%%EOF\n"
        ).encode("ascii")
    )
    return bytes(buffer)


def render_ats_pdf(document: DocumentDraft) -> bytes:
    """Render an ATS document to single-column PDF bytes entirely in memory."""
    if document.document_type == DocumentType.resume:
        blocks = _resume_blocks(document)
    elif document.document_type == DocumentType.cover_letter:
        blocks = _cover_letter_blocks(document)
    else:
        raise ValueError(f"Unsupported document type for PDF export: {document.document_type}")

    canvas = _PdfCanvas()
    for kind, text in blocks:
        if kind == "title":
            canvas.add_text(text, size=TITLE_SIZE, leading=TITLE_LEADING, bold=True)
            canvas.add_gap(6)
        elif kind == "heading":
            canvas.add_gap(8)
            canvas.add_text(text, size=HEADING_SIZE, leading=HEADING_LEADING, bold=True)
        elif kind == "subhead":
            canvas.add_gap(4)
            canvas.add_text(text, size=BODY_SIZE, leading=BODY_LEADING, bold=True)
        else:
            canvas.add_text(text, size=BODY_SIZE, leading=BODY_LEADING, bold=False)
            canvas.add_gap(4)

    if not canvas.pages[0]:
        canvas.add_text(document.plain_text or " ", size=BODY_SIZE, leading=BODY_LEADING)

    return _assemble_pdf(canvas.pages)
