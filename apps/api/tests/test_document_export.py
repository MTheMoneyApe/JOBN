import hashlib
import io
import json
import re
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

import pytest
from docx import Document

from jobn_api.document_export import (
    DOCX_MIME_TYPE,
    MAX_FILENAME_STEM_LENGTH,
    TXT_MIME_TYPE,
    DocumentExporter,
    DocumentNotApprovedError,
    UnsupportedExportFormatError,
    build_safe_filename,
)
from jobn_api.document_models import (
    DocumentDraft,
    DocumentState,
    DocumentType,
    ExportType,
    GenerationMode,
)
from jobn_api.document_service import DocumentService
from jobn_api.resume_parser import DOCX_MEDIA_TYPE, parse_resume
from jobn_api.storage import EncryptedStorage

SAFE_FILENAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]*\.(txt|docx)$")


@pytest.fixture
def export_env(tmp_path: Path):
    storage = EncryptedStorage(tmp_path)
    conn = storage.unlock()
    timestamp = "2026-11-28T00:00:00+00:00"
    profile_id = "test-prof-export"

    profile_data = {
        "name": "Alice Engineer",
        "email": "alice@example.local",
        "phone": "+1-555-0100",
        "location": "San Francisco, CA",
        "headline": "Systems Software Engineer",
        "summary": "Specialist in high-throughput distributed systems.",
        "technical_skills": ["Rust", "Python", "PostgreSQL", "Linux"],
        "nontechnical_skills": ["Technical Writing"],
        "work_experience": [
            {
                "employer": "TechCorp",
                "title": "Systems Engineer",
                "start_date": "2021-01-01",
                "end_date": "2024-01-01",
                "location": "San Francisco, CA",
                "description": "Architected distributed key-value storage engine in Rust.",
            },
            {
                "employer": "StartupLab",
                "title": "Software Developer",
                "start_date": "2019-01-01",
                "end_date": "2020-12-31",
                "location": "Remote",
                "description": "Developed backend APIs using Python and PostgreSQL.",
            },
        ],
        "education": [
            {
                "institution": "State University",
                "credential": "B.S.",
                "field_of_study": "Computer Science",
                "start_date": "2015-09-01",
                "end_date": "2019-05-30",
            }
        ],
        "certifications": [
            {
                "name": "AWS Certified Solutions Architect",
                "issuer": "Amazon Web Services",
                "issue_date": "2022-06-01",
            }
        ],
        "languages": [
            {"name": "English", "proficiency": "Native"},
            {"name": "Spanish", "proficiency": "Intermediate"},
        ],
        "projects": [
            {
                "name": "FastKV",
                "description": "Open source Raft-based distributed store in Rust.",
                "url": "https://example.invalid/fastkv",
            }
        ],
    }

    conn.execute(
        "INSERT INTO profiles(id,payload,profile_uuid,data_json,created_at,updated_at) "
        "VALUES(?,?,?,?,?,?)",
        (1, b"encrypted-profile", profile_id, json.dumps(profile_data), timestamp, timestamp),
    )

    conn.execute(
        "INSERT INTO master_resumes(id,profile_id,file_name,media_type,sha256,original,"
        "extracted_text,extractable,is_active,created_at,updated_at) "
        "VALUES(?,?,?,?,?,?,?,?,1,?,?)",
        (
            "resume-exp-1",
            profile_id,
            "master_alice.pdf",
            "application/pdf",
            "hash-alice-res",
            b"%PDF-alice",
            "Alice Engineer - Systems Software Engineer with Rust and Python background",
            1,
            timestamp,
            timestamp,
        ),
    )

    conn.execute(
        "INSERT INTO resume_facts(id,profile_id,fact_type,value_json,source_excerpt,"
        "extraction_method,review_state,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?)",
        (
            "fact-conf-1",
            profile_id,
            "skill",
            json.dumps({"name": "Docker"}),
            "Containerized services with Docker",
            "manual",
            "confirmed",
            timestamp,
            timestamp,
        ),
    )

    job_id = "job-exp-1"
    job_hash = hashlib.sha256(b"job-exp-1-content").hexdigest()
    conn.execute(
        "INSERT INTO jobs(id,title,company,description,location,workplace_type,"
        "employment_type,department,status,content_hash,provenance_state,"
        "first_seen,last_seen,last_verified,created_at,updated_at) "
        "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            job_id,
            "Senior Distributed Systems Engineer",
            "CloudScale Inc",
            "We need an engineer experienced in Rust, Python, PostgreSQL, Kubernetes, and Terraform.",
            "Remote",
            "remote",
            "full_time",
            "Infrastructure",
            "open",
            job_hash,
            "verified",
            timestamp,
            timestamp,
            timestamp,
            timestamp,
            timestamp,
        ),
    )

    match_id = "match-exp-1"
    conn.execute(
        "INSERT INTO job_matches(id,profile_id,job_id,score,evidence_coverage,eligibility_state,"
        "hard_constraints_json,matched_skills_json,skill_gaps_json,unknowns_json,explanation_json,"
        "profile_content_hash,job_content_hash,embedding_model_identity,algorithm_version,computed_at) "
        "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            match_id,
            profile_id,
            job_id,
            82.0,
            75.0,
            "eligible",
            "{}",
            json.dumps(["Rust", "Python", "PostgreSQL"]),
            json.dumps(["Kubernetes", "Terraform"]),
            "[]",
            json.dumps({"summary": "Strong systems match"}),
            "prof-hash",
            job_hash,
            "nomic-embed-text",
            "m04-v1",
            timestamp,
        ),
    )

    service = DocumentService(storage)
    yield storage, service, profile_id, job_id, match_id, tmp_path
    storage.lock()


def _create_approved_doc(
    service: DocumentService,
    profile_id: str,
    job_id: str,
    doc_type: DocumentType,
) -> DocumentDraft:
    draft = service.generate_and_save_draft(profile_id, job_id, doc_type)
    return service.approve_document(draft.id)


def _snapshot_db_state(storage: EncryptedStorage) -> dict[str, list[tuple]]:
    conn = storage.connection
    tables = [
        "profiles",
        "master_resumes",
        "resume_facts",
        "jobs",
        "job_matches",
        "document_drafts",
        "document_claims",
        "document_diffs",
    ]
    return {
        table: [tuple(r) for r in conn.execute(f"SELECT * FROM {table}").fetchall()]
        for table in tables
    }


def _assert_ooxml_safe(docx_bytes: bytes) -> None:
    forbidden_substrings = (
        "vbaproject",
        "macro",
        "embeddings/",
        "activex/",
        ".bin",
        ".exe",
        ".dll",
        ".bat",
        ".cmd",
        ".sh",
        ".ps1",
        ".vbs",
        ".js",
    )

    with zipfile.ZipFile(io.BytesIO(docx_bytes), "r") as zf:
        names = zf.namelist()
        assert "[Content_Types].xml" in names
        assert "_rels/.rels" in names
        assert "word/document.xml" in names

        for entry_name in names:
            lowered = entry_name.lower()
            assert not entry_name.startswith("/")
            assert ".." not in entry_name.split("/")
            for forbidden in forbidden_substrings:
                assert forbidden not in lowered, f"Forbidden OOXML entry: {entry_name}"

            if lowered.endswith(".rels"):
                rels_xml = zf.read(entry_name)
                root = ET.fromstring(rels_xml)
                for rel in root:
                    target_mode = rel.attrib.get("TargetMode", "")
                    assert target_mode.lower() != "external", (
                        f"External relationship found in {entry_name}: {rel.attrib}"
                    )

        doc_xml = zf.read("word/document.xml").decode("utf-8")
        assert "txbxContent" not in doc_xml
        assert "w:tbl" not in doc_xml
        # Ensure no multi-column layout attribute (e.g., w:num="2")
        multi_col = re.search(r'<w:cols[^>]*w:num="([2-9]|\d{2,})"', doc_xml)
        assert multi_col is None, "Multi-column layout found in ATS DOCX"


def _assert_ats_structure(docx_bytes: bytes) -> Document:
    parsed = Document(io.BytesIO(docx_bytes))
    assert len(parsed.tables) == 0, "Core ATS DOCX must not use tables"
    assert len(parsed.inline_shapes) == 0, "Core ATS DOCX must not embed images/shapes"

    for section in parsed.sections:
        header_text = "".join(p.text.strip() for p in section.header.paragraphs)
        footer_text = "".join(p.text.strip() for p in section.footer.paragraphs)
        assert header_text == "", "Candidate-critical data must not be placed in header"
        assert footer_text == "", "Candidate-critical data must not be placed in footer"

    return parsed


# ---------------------------------------------------------------------------
# 1. TXT Export Tests
# ---------------------------------------------------------------------------


def test_txt_export_approved_resume_exact_utf8_hash_and_filename(export_env):
    _, service, profile_id, job_id, _, _ = export_env
    approved = _create_approved_doc(service, profile_id, job_id, DocumentType.resume)

    result = service.export_txt(approved.id)

    assert result.document_id == approved.id
    assert result.format == ExportType.txt
    assert result.mime_type == TXT_MIME_TYPE
    assert SAFE_FILENAME_RE.match(result.filename)
    assert result.filename.endswith(".txt")

    # Exact UTF-8 bytes matching canonical plain_text without extra timestamps/metadata
    expected_bytes = approved.plain_text.encode("utf-8")
    assert result.content == expected_bytes
    assert result.content.decode("utf-8") == approved.plain_text

    expected_hash = hashlib.sha256(result.content).hexdigest()
    assert result.content_hash == expected_hash
    assert result.export_metadata is not None
    assert result.export_metadata.export_type == ExportType.txt
    assert result.export_metadata.content_hash == expected_hash

    reloaded = service.get_document(approved.id)
    assert len(reloaded.exports) == 1
    assert reloaded.exports[0].content_hash == expected_hash


def test_txt_export_approved_cover_letter(export_env):
    _, service, profile_id, job_id, _, _ = export_env
    approved = _create_approved_doc(service, profile_id, job_id, DocumentType.cover_letter)

    result = service.export_txt(approved.id)

    assert result.format == ExportType.txt
    assert result.mime_type == TXT_MIME_TYPE
    assert result.filename.startswith("cover-letter-")
    assert result.filename.endswith(".txt")
    assert result.content == approved.plain_text.encode("utf-8")
    assert result.content_hash == hashlib.sha256(result.content).hexdigest()


# ---------------------------------------------------------------------------
# 2. DOCX Resume Structural & Content Verification
# ---------------------------------------------------------------------------


def test_docx_resume_export_reopens_with_exact_verified_content_and_no_gaps(export_env):
    _, service, profile_id, job_id, _, _ = export_env
    approved = _create_approved_doc(service, profile_id, job_id, DocumentType.resume)

    result = service.export_docx(approved.id)

    assert result.document_id == approved.id
    assert result.format == ExportType.docx
    assert result.mime_type == DOCX_MIME_TYPE
    assert SAFE_FILENAME_RE.match(result.filename)
    assert result.filename.endswith(".docx")

    _assert_ooxml_safe(result.content)
    parsed_doc = _assert_ats_structure(result.content)

    # Also verify compatibility with JOBN's own strict DOCX parser
    ingested = parse_resume(result.content, result.filename)
    assert ingested.media_type == DOCX_MEDIA_TYPE
    assert ingested.extractable is True

    paragraphs = [p.text for p in parsed_doc.paragraphs if p.text.strip()]
    full_text = "\n".join(paragraphs)

    # Identity & headline
    assert "Alice Engineer" in paragraphs[0]
    assert "alice@example.local" in full_text
    assert "+1-555-0100" in full_text
    assert "San Francisco, CA" in full_text
    assert "Systems Software Engineer" in full_text

    # Summary & verified skills
    assert "Specialist in high-throughput distributed systems." in full_text
    for verified_skill in ("Rust", "Python", "PostgreSQL", "Linux", "Technical Writing"):
        assert verified_skill in full_text

    # Skill gaps MUST NOT be inserted as candidate skills
    assert "Kubernetes" not in full_text
    assert "Terraform" not in full_text

    # Exact employers, titles, dates, descriptions
    assert "Systems Engineer | TechCorp | 2021-01-01 - 2024-01-01 | San Francisco, CA" in full_text
    assert "Architected distributed key-value storage engine in Rust." in full_text
    assert "Software Developer | StartupLab | 2019-01-01 - 2020-12-31 | Remote" in full_text
    assert "Developed backend APIs using Python and PostgreSQL." in full_text

    # Education, certifications, projects, languages
    assert "B.S. in Computer Science | State University | 2015-09-01 - 2019-05-30" in full_text
    assert "AWS Certified Solutions Architect - Amazon Web Services - 2022-06-01" in full_text
    assert "FastKV: Open source Raft-based distributed store in Rust. (https://example.invalid/fastkv)" in full_text
    assert "English (Native), Spanish (Intermediate)" in full_text

    # Predictable top-to-bottom section reading order
    section_headings = [
        p.text
        for p in parsed_doc.paragraphs
        if p.style and p.style.name == "Heading 1"
    ]
    assert section_headings == [
        "Professional Summary",
        "Skills",
        "Work Experience",
        "Projects",
        "Education",
        "Certifications",
        "Languages",
    ]


def test_docx_resume_omits_empty_headings_and_renders_from_structured_content_json():
    exporter = DocumentExporter()
    sparse_doc = DocumentDraft(
        id="doc-sparse-1",
        profile_id="prof-1",
        job_id="job-1",
        document_type=DocumentType.resume,
        state=DocumentState.approved,
        generation_mode=GenerationMode.deterministic,
        source_profile_hash="phash",
        source_job_hash="jhash",
        title="Resume for Backend Engineer",
        content_json={
            "header": {"name": None, "email": "dev@example.local", "phone": None, "location": None},
            "headline": None,
            "summary": "Backend engineer focused on Python APIs.",
            "skills": ["Python", "SQL"],
            "skill_gaps": ["Kubernetes", "Go"],
            "experience": [],
            "education": [],
            "certifications": [],
            "projects": [],
            "languages": [],
        },
        plain_text="PLAIN_TEXT_MARKER_SHOULD_NOT_BE_REPARSED",
        created_at="2026-11-28T00:00:00Z",
        updated_at="2026-11-28T00:00:00Z",
        approved_at="2026-11-28T00:00:00Z",
    )

    result = exporter.export_docx(sparse_doc)
    _assert_ooxml_safe(result.content)
    parsed = _assert_ats_structure(result.content)

    paragraphs = [p.text for p in parsed.paragraphs if p.text.strip()]
    full_text = "\n".join(paragraphs)

    # Built from structured content_json, NOT by reparsing plain_text
    assert "PLAIN_TEXT_MARKER_SHOULD_NOT_BE_REPARSED" not in full_text
    assert "dev@example.local" in full_text
    assert "Backend engineer focused on Python APIs." in full_text
    assert "Python, SQL" in full_text
    assert "Kubernetes" not in full_text
    assert "Candidate" not in full_text

    # No empty headings created for empty sections
    headings = [p.text for p in parsed.paragraphs if p.style and p.style.name == "Heading 1"]
    assert headings == ["Professional Summary", "Skills"]


# ---------------------------------------------------------------------------
# 3. DOCX Cover Letter Structural Verification
# ---------------------------------------------------------------------------


def test_docx_cover_letter_export_reopens_with_exact_paragraphs_and_no_added_claims(export_env):
    _, service, profile_id, job_id, _, _ = export_env
    approved = _create_approved_doc(service, profile_id, job_id, DocumentType.cover_letter)

    result = service.export_docx(approved.id)

    assert result.format == ExportType.docx
    assert result.mime_type == DOCX_MIME_TYPE
    assert result.filename.startswith("cover-letter-")
    assert result.filename.endswith(".docx")

    _assert_ooxml_safe(result.content)
    parsed = _assert_ats_structure(result.content)

    paragraphs = [p.text for p in parsed.paragraphs if p.text.strip()]
    full_text = "\n".join(paragraphs)

    content = approved.content_json
    assert "Alice Engineer" in paragraphs[0]
    assert content["salutation"] in paragraphs
    assert content["opening"] in paragraphs
    assert content["experience"] in paragraphs
    assert content["skills_alignment"] in paragraphs
    assert content["closing"] in paragraphs
    assert content["signoff"] in paragraphs

    # Skill gaps must never leak into cover letter body
    assert "Kubernetes" not in full_text
    assert "Terraform" not in full_text

    # Exact paragraph count: 2 contact header lines + 6 structured sections = 8 paragraphs
    expected_paragraphs = [
        line.strip()
        for line in content["contact_header"].splitlines()
        if line.strip()
    ] + [
        content[k]
        for k in (
            "salutation",
            "opening",
            "experience",
            "skills_alignment",
            "closing",
            "signoff",
        )
        if content.get(k)
    ]
    assert paragraphs == expected_paragraphs


# ---------------------------------------------------------------------------
# 4. State Gate: Every Non-Approved State Rejected
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "blocked_state",
    [
        DocumentState.draft,
        DocumentState.reviewed,
        DocumentState.stale,
        DocumentState.superseded,
    ],
)
@pytest.mark.parametrize("export_format", [ExportType.txt, ExportType.docx])
def test_approval_gate_rejects_every_non_approved_state(
    export_env, blocked_state: DocumentState, export_format: ExportType
):
    storage, service, profile_id, job_id, _, _ = export_env
    draft = service.generate_and_save_draft(profile_id, job_id, DocumentType.resume)

    if blocked_state != DocumentState.draft:
        with storage.transaction() as tx:
            tx.execute(
                "UPDATE document_drafts SET state=? WHERE id=?",
                (blocked_state.value, draft.id),
            )

    # Service-level rejection
    with pytest.raises(DocumentNotApprovedError):
        service.export_document(draft.id, export_format)

    # Exporter-level rejection directly
    loaded = service.get_document(draft.id)
    assert loaded.state == blocked_state
    with pytest.raises(DocumentNotApprovedError):
        DocumentExporter().export(loaded, export_format)

    # No export metadata recorded
    assert loaded.exports == []


# ---------------------------------------------------------------------------
# 5. Approved Content Consistency (Stale After Approval) & Superseded Rejection
# ---------------------------------------------------------------------------


def test_approved_document_rejected_when_profile_changes_after_approval(export_env):
    storage, service, profile_id, job_id, _, _ = export_env
    approved = _create_approved_doc(service, profile_id, job_id, DocumentType.resume)

    # Mutate profile in SQLCipher after approval
    with storage.transaction() as tx:
        row = tx.execute(
            "SELECT data_json FROM profiles WHERE profile_uuid=?", (profile_id,)
        ).fetchone()
        updated_profile = json.loads(row["data_json"])
        updated_profile["summary"] = "Updated summary after approval."
        tx.execute(
            "UPDATE profiles SET data_json=? WHERE profile_uuid=?",
            (json.dumps(updated_profile), profile_id),
        )

    # Even before explicit check_staleness(), direct export must reject stale source
    # without silently regenerating or recording export metadata.
    with pytest.raises(DocumentNotApprovedError, match="stale"):
        service.export_docx(approved.id)
    with pytest.raises(DocumentNotApprovedError, match="stale"):
        service.export_txt(approved.id)

    before_check = service.get_document(approved.id)
    assert before_check.exports == []
    assert before_check.content_json["summary"] == "Specialist in high-throughput distributed systems."

    # Explicit staleness check transitions approved -> stale
    staleness = service.check_staleness(approved.id)
    assert staleness.is_stale is True
    assert staleness.profile_stale is True

    stale_doc = service.get_document(approved.id)
    assert stale_doc.state == DocumentState.stale

    # Subsequent export remains strictly rejected
    with pytest.raises(DocumentNotApprovedError):
        service.export_docx(approved.id)
    assert service.get_document(approved.id).exports == []


def test_approved_document_rejected_when_job_changes_after_approval(export_env):
    storage, service, profile_id, job_id, _, _ = export_env
    approved = _create_approved_doc(service, profile_id, job_id, DocumentType.cover_letter)

    # Mutate job description in SQLCipher after approval
    with storage.transaction() as tx:
        tx.execute(
            "UPDATE jobs SET description=? WHERE id=?",
            ("Completely revised job description requiring Go and C++.", job_id),
        )

    with pytest.raises(DocumentNotApprovedError, match="stale"):
        service.export_docx(approved.id)

    staleness = service.check_staleness(approved.id)
    assert staleness.is_stale is True
    assert staleness.job_stale is True
    assert service.get_document(approved.id).state == DocumentState.stale

    with pytest.raises(DocumentNotApprovedError):
        service.export_txt(approved.id)
    assert service.get_document(approved.id).exports == []


def test_superseded_document_cannot_be_exported_while_new_approved_version_can(export_env):
    _, service, profile_id, job_id, _, _ = export_env
    v1 = _create_approved_doc(service, profile_id, job_id, DocumentType.resume)

    # Create v2 superseding v1 -> v1 transitions to superseded
    v2 = service.generate_and_save_draft(
        profile_id, job_id, DocumentType.resume, supersedes_document_id=v1.id
    )
    assert service.get_document(v1.id).state == DocumentState.superseded

    with pytest.raises(DocumentNotApprovedError):
        service.export_docx(v1.id)
    with pytest.raises(DocumentNotApprovedError):
        service.export_txt(v1.id)
    assert service.get_document(v1.id).exports == []

    # Approve v2 and verify v2 exports cleanly
    service.approve_document(v2.id)
    res_v2 = service.export_docx(v2.id)
    assert res_v2.document_id == v2.id
    assert res_v2.export_metadata is not None


# ---------------------------------------------------------------------------
# 6. Filename Attack Matrix
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "malicious_title",
    [
        "../../resume.exe",
        "..\\..\\Windows\\System32\\cmd.exe",
        "/etc/passwd",
        "C:\\Users\\Alice\\payload.bat",
        "Resume\x00\r\n\x1f; rm -rf / && $(whoami)",
        "   ...   ",
        "",
        "resume.sh",
        "evil.ps1",
        "macro.vbs",
        "CON",
        "NUL.txt.exe",
        "A" * 500,
        "Resume — Alice (Engineer) <script>alert(1)</script> | $(id)",
    ],
)
@pytest.mark.parametrize("export_format", [ExportType.txt, ExportType.docx])
def test_safe_filename_neutralizes_traversal_executables_and_control_chars(
    malicious_title: str, export_format: ExportType
):
    doc = DocumentDraft(
        id="doc-98765432-abcd",
        profile_id="prof-1",
        job_id="job-1",
        document_type=DocumentType.resume,
        state=DocumentState.approved,
        generation_mode=GenerationMode.deterministic,
        source_profile_hash="ph",
        source_job_hash="jh",
        title=malicious_title,
        plain_text="Safe text",
        created_at="2026-11-28T00:00:00Z",
        updated_at="2026-11-28T00:00:00Z",
        approved_at="2026-11-28T00:00:00Z",
    )

    filename = build_safe_filename(doc, export_format)
    expected_ext = ".txt" if export_format == ExportType.txt else ".docx"

    assert SAFE_FILENAME_RE.match(filename), f"Unsafe filename produced: {filename!r}"
    assert filename.endswith(expected_ext)
    assert ".." not in filename
    assert "/" not in filename
    assert "\\" not in filename
    assert "\x00" not in filename
    assert len(filename) <= MAX_FILENAME_STEM_LENGTH + len(expected_ext)
    # No dangerous executable extension anywhere
    assert not any(
        ext in filename for ext in (".exe", ".bat", ".cmd", ".sh", ".ps1", ".vbs", ".dll")
    )
    # Deterministic on repeated calls
    assert build_safe_filename(doc, export_format) == filename


# ---------------------------------------------------------------------------
# 7. Exact Hash Verification, Immutability, Failure Atomicity & No Disk Writes
# ---------------------------------------------------------------------------


def test_export_preserves_all_document_and_master_data_and_records_exact_byte_hashes(
    export_env,
):
    storage, service, profile_id, job_id, _, tmp_path = export_env
    approved = _create_approved_doc(service, profile_id, job_id, DocumentType.resume)

    files_before = sorted(p.relative_to(tmp_path).as_posix() for p in tmp_path.rglob("*"))
    db_before = _snapshot_db_state(storage)

    txt_res = service.export_txt(approved.id)
    docx_res = service.export_docx(approved.id)
    docx_res_2 = service.export_docx(approved.id)

    db_after = _snapshot_db_state(storage)
    files_after = sorted(p.relative_to(tmp_path).as_posix() for p in tmp_path.rglob("*"))

    # No mutation to document_drafts, claims, diffs, or any master records
    assert db_after == db_before

    # No files created on disk by normal in-memory export
    assert files_after == files_before

    # Exact byte hash checks
    txt_sha = hashlib.sha256(txt_res.content).hexdigest()
    docx_sha = hashlib.sha256(docx_res.content).hexdigest()
    docx_sha_2 = hashlib.sha256(docx_res_2.content).hexdigest()

    assert txt_res.content_hash == txt_sha
    assert docx_res.content_hash == docx_sha
    assert docx_res_2.content_hash == docx_sha_2

    # DOCX hash must be over exact DOCX bytes, NOT over plain_text, title, or content_json
    assert docx_sha != hashlib.sha256(approved.plain_text.encode("utf-8")).hexdigest()
    assert docx_sha != hashlib.sha256(approved.title.encode("utf-8")).hexdigest()
    assert docx_sha != hashlib.sha256(
        json.dumps(approved.content_json, sort_keys=True).encode("utf-8")
    ).hexdigest()

    # Export metadata rows recorded accurately (multiple exports allowed)
    reloaded = service.get_document(approved.id)
    assert len(reloaded.exports) == 3
    assert reloaded.exports[0].export_type == ExportType.txt
    assert reloaded.exports[0].content_hash == txt_sha
    assert reloaded.exports[1].export_type == ExportType.docx
    assert reloaded.exports[1].content_hash == docx_sha
    assert reloaded.exports[2].export_type == ExportType.docx
    assert reloaded.exports[2].content_hash == docx_sha_2


def test_renderer_failure_leaves_no_export_metadata_and_no_mutations(export_env, monkeypatch):
    storage, service, profile_id, job_id, _, tmp_path = export_env
    approved = _create_approved_doc(service, profile_id, job_id, DocumentType.resume)

    db_before = _snapshot_db_state(storage)
    files_before = sorted(p.relative_to(tmp_path).as_posix() for p in tmp_path.rglob("*"))

    def failing_render(_self, _doc):
        raise RuntimeError("Simulated DOCX renderer failure")

    monkeypatch.setattr(DocumentExporter, "_render_docx_bytes", failing_render)

    with pytest.raises(RuntimeError, match="Simulated DOCX renderer failure"):
        service.export_docx(approved.id)

    # Zero export metadata rows recorded
    reloaded = service.get_document(approved.id)
    assert reloaded.exports == []

    # Zero mutations to document or master tables
    assert _snapshot_db_state(storage) == db_before

    # Zero filesystem side effects
    files_after = sorted(p.relative_to(tmp_path).as_posix() for p in tmp_path.rglob("*"))
    assert files_after == files_before


# ---------------------------------------------------------------------------
# 8. Unsupported Formats Explicitly Rejected
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "unsupported_format",
    [
        ExportType.pdf,
        "pdf",
        "PDF",
        ExportType.json,
        "json",
        "html",
        "rtf",
        "exe",
    ],
)
def test_unsupported_formats_explicitly_rejected(export_env, unsupported_format):
    _, service, profile_id, job_id, _, _ = export_env
    approved = _create_approved_doc(service, profile_id, job_id, DocumentType.resume)

    with pytest.raises(UnsupportedExportFormatError):
        service.export_document(approved.id, unsupported_format)

    with pytest.raises(UnsupportedExportFormatError):
        DocumentExporter().export(approved, unsupported_format)

    assert service.get_document(approved.id).exports == []
