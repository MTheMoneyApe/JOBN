import hashlib
import io
import zipfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from docx import Document
from docx.opc.exceptions import PackageNotFoundError
from lxml.etree import XMLSyntaxError
from pypdf import PdfReader

MAX_UPLOAD_BYTES = 10 * 1024 * 1024
MAX_UNCOMPRESSED_BYTES = 50 * 1024 * 1024
MAX_COMPRESSION_RATIO = 100
MAX_ARCHIVE_ENTRIES = 1_000
MAX_DOCUMENT_TEXT = 2 * 1024 * 1024
MAX_PDF_PAGES = 200
DOCX_MEDIA_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
PDF_MEDIA_TYPE = "application/pdf"


class ResumeValidationError(ValueError):
    pass


@dataclass(frozen=True)
class ParsedResume:
    file_name: str
    media_type: str
    sha256: str
    text: str
    extractable: bool


def sanitize_file_name(value: str | None) -> str:
    name = Path((value or "resume").replace("\\", "/")).name
    return name[:255] or "resume"


def parse_resume(
    content: bytes, file_name: str | None, max_upload_bytes: int = MAX_UPLOAD_BYTES
) -> ParsedResume:
    if not content:
        raise ResumeValidationError("The document is empty")
    if len(content) > max_upload_bytes:
        size_mb = max_upload_bytes / 1024**2
        raise ResumeValidationError(f"The document exceeds the {size_mb:g} MB limit")
    safe_name = sanitize_file_name(file_name)
    if content.startswith(b"%PDF-"):
        text = _extract_pdf(content)
        media_type = PDF_MEDIA_TYPE
    elif content.startswith(b"PK\x03\x04"):
        text = _extract_docx(content)
        media_type = DOCX_MEDIA_TYPE
    else:
        raise ResumeValidationError("Only genuine PDF and DOCX documents are supported")
    return ParsedResume(
        file_name=safe_name,
        media_type=media_type,
        sha256=hashlib.sha256(content).hexdigest(),
        text=text,
        extractable=bool(text.strip()),
    )


def _extract_pdf(content: bytes) -> str:
    try:
        reader = PdfReader(io.BytesIO(content), strict=True)
        if reader.is_encrypted:
            raise ResumeValidationError("Password-protected PDFs are not supported")
        if len(reader.pages) > MAX_PDF_PAGES:
            raise ResumeValidationError("The PDF contains too many pages")
        sections = []
        total = 0
        for index, page in enumerate(reader.pages, 1):
            text = page.extract_text() or ""
            total += len(text.encode("utf-8"))
            if total > MAX_DOCUMENT_TEXT:
                raise ResumeValidationError("The extracted PDF text is too large")
            if text.strip():
                sections.append(f"[Page {index}]\n{text.strip()}")
        return "\n\n".join(sections)
    except ResumeValidationError:
        raise
    except Exception as exc:
        raise ResumeValidationError("The PDF is corrupted or cannot be read") from exc


def _extract_docx(content: bytes) -> str:
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            entries = archive.infolist()
            if len(entries) > MAX_ARCHIVE_ENTRIES:
                raise ResumeValidationError("The DOCX archive contains too many entries")
            names = {entry.filename for entry in entries}
            if "[Content_Types].xml" not in names or "word/document.xml" not in names:
                raise ResumeValidationError("The file is not a valid DOCX document")
            total_uncompressed = sum(entry.file_size for entry in entries)
            if total_uncompressed > MAX_UNCOMPRESSED_BYTES:
                raise ResumeValidationError("The DOCX expands beyond the safe limit")
            for entry in entries:
                path = PurePosixPath(entry.filename)
                if path.is_absolute() or ".." in path.parts:
                    raise ResumeValidationError("The DOCX contains an unsafe path")
                if entry.flag_bits & 0x1:
                    raise ResumeValidationError("Encrypted DOCX archives are not supported")
                if entry.filename.lower().endswith("vbaproject.bin"):
                    raise ResumeValidationError("Macro-enabled documents are not supported")
                if entry.file_size and entry.compress_size == 0:
                    raise ResumeValidationError("The DOCX has an unsafe compression ratio")
                if (
                    entry.file_size
                    and entry.file_size / max(entry.compress_size, 1) > MAX_COMPRESSION_RATIO
                ):
                    raise ResumeValidationError("The DOCX has an unsafe compression ratio")
        document = Document(io.BytesIO(content))
        paragraphs = [
            paragraph.text.strip() for paragraph in document.paragraphs if paragraph.text.strip()
        ]
        for table in document.tables:
            for row in table.rows:
                cells = [cell.text.strip() for cell in row.cells if cell.text.strip()]
                if cells:
                    paragraphs.append(" | ".join(cells))
        text = "\n".join(paragraphs)
        if len(text.encode("utf-8")) > MAX_DOCUMENT_TEXT:
            raise ResumeValidationError("The extracted DOCX text is too large")
        return text
    except ResumeValidationError:
        raise
    except (
        zipfile.BadZipFile,
        zipfile.LargeZipFile,
        PackageNotFoundError,
        XMLSyntaxError,
        KeyError,
        ValueError,
        OSError,
    ) as exc:
        raise ResumeValidationError("The DOCX is corrupted or cannot be read") from exc
