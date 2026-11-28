import io
import zipfile

import pytest
from docx import Document
from pypdf import PdfWriter

from jobn_api.resume_parser import (
    DOCX_MEDIA_TYPE,
    PDF_MEDIA_TYPE,
    ResumeValidationError,
    parse_resume,
)


def make_docx(text: str = "Ada Example\nada@example.com") -> bytes:
    buffer = io.BytesIO()
    document = Document()
    document.add_paragraph(text)
    document.save(buffer)
    return buffer.getvalue()


def make_pdf() -> bytes:
    buffer = io.BytesIO()
    writer = PdfWriter()
    writer.add_blank_page(width=612, height=792)
    writer.write(buffer)
    return buffer.getvalue()


def rewrite_docx(source: bytes, extra_name: str, extra_content: bytes) -> bytes:
    target = io.BytesIO()
    with (
        zipfile.ZipFile(io.BytesIO(source)) as original,
        zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as updated,
    ):
        for entry in original.infolist():
            updated.writestr(entry.filename, original.read(entry.filename))
        updated.writestr(extra_name, extra_content)
    return target.getvalue()


def test_imports_genuine_pdf_and_docx_by_content():
    pdf = parse_resume(make_pdf(), "resume.docx")
    assert pdf.media_type == PDF_MEDIA_TYPE
    assert pdf.extractable is False

    docx = parse_resume(make_docx(), "resume.pdf")
    assert docx.media_type == DOCX_MEDIA_TYPE
    assert "ada@example.com" in docx.text
    assert docx.extractable is True


@pytest.mark.parametrize("content", [b"not a document", b"%PDF-corrupted", b"PK\x03\x04broken"])
def test_rejects_misleading_or_corrupt_documents(content):
    with pytest.raises(ResumeValidationError):
        parse_resume(content, "resume.pdf")


def test_rejects_oversized_document():
    with pytest.raises(ResumeValidationError, match="10 MB"):
        parse_resume(b"%PDF-" + b"0" * (10 * 1024 * 1024), "large.pdf")


@pytest.mark.parametrize("entry", ["../escape.xml", "word/vbaProject.bin"])
def test_rejects_unsafe_docx_entries(entry):
    unsafe = rewrite_docx(make_docx(), entry, b"unsafe")
    with pytest.raises(ResumeValidationError):
        parse_resume(unsafe, "unsafe.docx")


def test_rejects_docx_compression_bomb_ratio():
    unsafe = rewrite_docx(make_docx(), "word/large.txt", b"0" * 1_000_000)
    with pytest.raises(ResumeValidationError, match="compression ratio"):
        parse_resume(unsafe, "bomb.docx")
