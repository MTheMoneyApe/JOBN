import hashlib
import io
import json
from datetime import date

import httpx
import pytest
from fastapi.testclient import TestClient
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from jobn_api import main
from jobn_api.document_evidence import (
    build_allowed_claims,
    collect_candidate_evidence,
)
from jobn_api.document_models import (
    ClaimValidationState,
    DiffOperation,
    DocumentClaim,
    DocumentType,
    EvidenceKind,
)
from jobn_api.document_repository import DocumentRepository
from jobn_api.document_service import DocumentService
from jobn_api.document_validation import DocumentValidator, ValidationErrorCode
from jobn_api.extraction import build_profile_draft
from jobn_api.job_repository import JobRepository
from jobn_api.local_document_client import DEFAULT_DOCUMENT_MODEL, LocalDocumentClient
from jobn_api.matching_models import CandidateSnapshot
from jobn_api.matching_repository import MatchingRepository
from jobn_api.matching_representation import experience_years
from jobn_api.repository import Repository
from jobn_api.resume_parser import parse_resume
from jobn_api.storage import EncryptedStorage

SYNTHETIC_CV_TEXT = """Elena Vance
elena.vance@example.com | Madrid, Spain

SUMMARY
Full-Stack Software Engineer with 6+ years of experience building scalable web applications,
REST APIs, and data-intensive backend services in Python and TypeScript.

PROFESSIONAL EXPERIENCE
Senior Full-Stack Engineer 2022 - Present
Northstar Cloud Systems (Madrid, Spain — Hybrid)
Designed and maintained high-throughput FastAPI microservices backed by PostgreSQL and Docker.
Built customer-facing analytics dashboards using React, Next.js, and TypeScript.

Software Engineer 2020 - 2022
Iberia Digital Labs (Madrid, Spain)
Implemented end-to-end TypeScript and React workflows for B2B SaaS onboarding and billing.
Developed Python ETL pipelines and automated integration test suites in Dockerized CI.

Junior Backend Developer 2018 - 2020
Solstice Tech Consulting (Madrid, Spain)
Built internal Python REST APIs and PostgreSQL schema migrations for client reporting tools.
Maintained containerized staging environments using Docker and automated smoke checks.

EDUCATION
B.S. Computer Science 2014 - 2018
Universidad Politecnica de Madrid (Synthetic Fixture)

TECHNICAL SKILLS
Python, TypeScript, FastAPI, React, Next.js, PostgreSQL, Docker

LANGUAGES
English (Fluent), Spanish (Native)
"""


def _pdf_escape(line: str) -> str:
    ascii_line = line.replace("—", "-")
    return ascii_line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def _make_text_pdf(text: str) -> bytes:
    """Create a self-contained, parseable PDF containing the provided lines of text."""
    writer = PdfWriter()
    page = writer.add_blank_page(width=612, height=792)

    font_dict = DictionaryObject(
        {
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Helvetica"),
        }
    )
    font_ref = writer._add_object(font_dict)
    resources = DictionaryObject(
        {
            NameObject("/Font"): DictionaryObject({NameObject("/F1"): font_ref}),
        }
    )
    page[NameObject("/Resources")] = resources

    ops = ["BT", "/F1 10 Tf", "50 750 Td", "14 TL"]
    for raw_line in text.splitlines():
        ops.append(f"({_pdf_escape(raw_line)}) Tj T*")
    ops.append("ET")

    stream = DecodedStreamObject()
    stream.set_data("\n".join(ops).encode("latin-1", errors="replace"))
    page[NameObject("/Contents")] = writer._add_object(stream)

    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


def _seed_job(storage: EncryptedStorage, job_id: str = "job-exp-1") -> str:
    ts = "2026-12-01T00:00:00+00:00"
    job_hash = hashlib.sha256(job_id.encode()).hexdigest()
    with storage.transaction() as tx:
        tx.execute(
            "INSERT INTO jobs(id,title,company,description,location,workplace_type,"
            "employment_type,department,status,content_hash,provenance_state,"
            "first_seen,last_seen,last_verified,created_at,updated_at) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                job_id,
                "Senior Full-Stack Engineer",
                "Acme Cloud",
                "Looking for a Senior Full-Stack Engineer with Python, TypeScript, FastAPI, React, and PostgreSQL.",
                "Madrid, Spain",
                "hybrid",
                "full_time",
                "Engineering",
                "open",
                job_hash,
                "verified",
                ts,
                ts,
                ts,
                ts,
                ts,
            ),
        )
    return job_id


def _insert_profile_and_resume(
    storage: EncryptedStorage,
    profile_id: str,
    profile_data: dict,
    *,
    resume_text: str = "Resume text",
) -> None:
    ts = "2026-12-01T00:00:00+00:00"
    with storage.transaction() as tx:
        tx.execute(
            "INSERT INTO profiles(id,payload,profile_uuid,data_json,created_at,updated_at) VALUES(?,?,?,?,?,?)",
            (1, b"encrypted-profile", profile_id, json.dumps(profile_data), ts, ts),
        )
        tx.execute(
            "INSERT INTO master_resumes(id,profile_id,file_name,media_type,sha256,original,"
            "extracted_text,extractable,is_active,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,1,?,?)",
            (
                f"resume-{profile_id}",
                profile_id,
                "cv.pdf",
                "application/pdf",
                hashlib.sha256(resume_text.encode()).hexdigest(),
                b"%PDF-1.4",
                resume_text,
                1,
                ts,
                ts,
            ),
        )


def _configure_main_app(tmp_path, monkeypatch) -> EncryptedStorage:
    encrypted_storage = EncryptedStorage(tmp_path)
    monkeypatch.setattr(main, "storage", encrypted_storage)
    monkeypatch.setattr(main, "repository", Repository(encrypted_storage))
    monkeypatch.setattr(main, "job_repository", JobRepository(encrypted_storage))
    monkeypatch.setattr(main.matching_service, "repository", MatchingRepository(encrypted_storage))
    monkeypatch.setattr(main.matching_service, "embedder", None)
    monkeypatch.setattr(main.document_service, "storage", encrypted_storage)
    monkeypatch.setattr(
        main.document_service, "repository", DocumentRepository(encrypted_storage)
    )
    unavailable_qwen = LocalDocumentClient(
        "http://127.0.0.1:11434",
        model=DEFAULT_DOCUMENT_MODEL,
        transport=httpx.MockTransport(
            lambda _req: httpx.Response(200, json={"models": []})
        ),
    )
    monkeypatch.setattr(main.document_service, "local_client", unavailable_qwen)
    return encrypted_storage


def test_1_cv_with_verifiable_structured_experience(tmp_path):
    generic_cv = """Alex Rivera
alex.rivera@example.com | Barcelona, Spain

SUMMARY
Backend engineer with 5 years of experience in Python and distributed APIs.

PROFESSIONAL EXPERIENCE
Senior Backend Engineer 2021 - Present
CloudForge Labs (Barcelona, Spain)
Designed FastAPI services and PostgreSQL schemas.

Backend Developer 2019 - 2021
MetricFlow Systems (Madrid, Spain)
Built Python ETL jobs and REST endpoints.

TECHNICAL SKILLS
Python, FastAPI, PostgreSQL, Docker
"""
    draft = build_profile_draft(
        generic_cv,
        file_name="alex_rivera.pdf",
        media_type="application/pdf",
        sha256="hash-alex",
    )

    assert draft.summary is not None
    assert "PROFESSIONAL EXPERIENCE" not in draft.summary
    assert len(draft.work_experience) == 2
    assert draft.work_experience[0].title == "Senior Backend Engineer"
    assert draft.work_experience[0].employer == "CloudForge Labs"
    assert draft.work_experience[0].location == "Barcelona, Spain"
    assert draft.work_experience[0].start_date == "2021"
    assert draft.work_experience[0].end_date == "Present"
    assert draft.work_experience[1].title == "Backend Developer"
    assert draft.work_experience[1].employer == "MetricFlow Systems"
    assert draft.work_experience[1].start_date == "2019"
    assert draft.work_experience[1].end_date == "2021"

    storage = EncryptedStorage(tmp_path)
    storage.unlock()
    profile_id = "prof-structured-1"
    _insert_profile_and_resume(
        storage,
        profile_id,
        {
            "name": draft.name or "Alex Rivera",
            "email": draft.email or "alex.rivera@example.com",
            "location": draft.location,
            "headline": draft.headline,
            "summary": draft.summary,
            "technical_skills": draft.technical_skills,
            "nontechnical_skills": draft.nontechnical_skills,
            "work_experience": [w.model_dump() for w in draft.work_experience],
            "education": [e.model_dump() for e in draft.education],
            "languages": [l.model_dump() for l in draft.languages],
        },
        resume_text=generic_cv,
    )
    job_id = _seed_job(storage, "job-structured-1")

    service = DocumentService(storage)
    resume = service.generate_and_save_draft(profile_id, job_id, DocumentType.resume)
    cover = service.generate_and_save_draft(profile_id, job_id, DocumentType.cover_letter)

    assert "5 years of experience" in resume.plain_text
    assert "CloudForge Labs" in resume.plain_text
    assert "CloudForge Labs" in cover.plain_text


def test_2_quantitative_summary_with_empty_work_experience_omits_claim_and_warns(
    tmp_path, monkeypatch
):
    text_without_structured_exp = """Jordan Lee
jordan.lee@example.com

SUMMARY
Full-Stack Software Engineer with 6+ years of experience building scalable web applications and Python APIs.

TECHNICAL SKILLS
Python, TypeScript, React, PostgreSQL
"""
    draft = build_profile_draft(
        text_without_structured_exp,
        file_name="jordan.pdf",
        media_type="application/pdf",
        sha256="hash-jordan",
    )
    assert draft.work_experience == []
    assert any("experiencia" in w.lower() or "experience" in w.lower() for w in draft.warnings)

    storage = _configure_main_app(tmp_path, monkeypatch)

    with TestClient(main.app) as client:
        job_id = _seed_job(storage, "job-empty-exp-1")
        session = client.get("/api/session").json()["token"]
        headers = {"X-JOBN-Session": session}

        prof_res = client.post(
            "/api/v1/profiles",
            json={
                "name": "Jordan Lee",
                "email": "jordan.lee@example.com",
                "summary": draft.summary,
                "technical_skills": ["Python", "TypeScript", "React", "PostgreSQL"],
                "work_experience": [],
            },
            headers=headers,
        )
        assert prof_res.status_code == 201
        profile_id = prof_res.json()["id"]

        for doc_type in ("resume", "cover_letter"):
            gen_res = client.post(
                f"/api/v1/profiles/{profile_id}/jobs/{job_id}/documents/generate",
                json={"document_type": doc_type, "use_ai": False},
                headers=headers,
            )
            assert gen_res.status_code == 201, gen_res.text
            body = gen_res.json()
            assert "6+ years of experience" not in body["document"]["plain_text"]
            assert any(
                d["operation"] == DiffOperation.OMIT.value
                for d in body["document"]["diffs"]
            )
            assert body["warnings"], "Expected missing-date warning when unverified claim is omitted"

        # Master profile summary must be preserved intact
        saved_prof = client.get(f"/api/v1/profiles/{profile_id}", headers=headers).json()
        assert "6+ years of experience" in saved_prof["summary"]


def test_3_incomplete_dates_yield_none_and_omit_unverified_claim_without_inventing_dates(
    tmp_path,
):
    storage = EncryptedStorage(tmp_path)
    storage.unlock()
    profile_id = "prof-incomplete-dates"
    _insert_profile_and_resume(
        storage,
        profile_id,
        {
            "name": "Sam Taylor",
            "email": "sam@example.com",
            "summary": "Backend Engineer with 6+ years of experience in Python and FastAPI.",
            "technical_skills": ["Python", "FastAPI"],
            "work_experience": [
                {
                    "employer": "MysteryCorp",
                    "title": "Backend Engineer",
                    "start_date": None,
                    "end_date": None,
                    "description": "Built APIs.",
                },
                {
                    "employer": "OtherCorp",
                    "title": "Developer",
                    "start_date": "unknown-date",
                    "end_date": "2023",
                    "description": "Maintained services.",
                },
            ],
        },
    )
    job_id = _seed_job(storage, "job-incomplete-1")

    snapshot = collect_candidate_evidence(storage, profile_id)
    assert snapshot.total_experience_years is None

    service = DocumentService(storage)
    resume = service.generate_and_save_draft(profile_id, job_id, DocumentType.resume)
    assert "6+ years of experience" not in resume.plain_text
    assert any(d.operation == DiffOperation.OMIT for d in resume.diffs)
    for exp in resume.content_json.get("experience", []):
        if exp["employer"] == "MysteryCorp":
            assert not exp.get("start_date")


def test_4_overlapping_work_experiences_merged_not_double_counted():
    candidate = CandidateSnapshot(
        profile_id="prof-overlap",
        work_experience=[
            {
                "employer": "Company A",
                "title": "Engineer",
                "start_date": "2020-01-01",
                "end_date": "2024-01-01",
            },
            {
                "employer": "Company B",
                "title": "Consultant",
                "start_date": "2021-01-01",
                "end_date": "2023-01-01",
            },
        ],
    )
    years = experience_years(candidate, today=date(2026, 1, 1))
    assert years is not None
    assert 3.99 <= years <= 4.01, f"Expected ~4.0 merged years, got {years}"

    # Verify DocumentValidator rejects claiming 6 years against 4.0 merged years
    validator = DocumentValidator()
    from jobn_api.document_evidence import (
        CandidateEvidenceSnapshot,
        CandidateIdentity,
        EvidenceItem,
    )

    ev_item = EvidenceItem(
        id="profile:summary",
        kind=EvidenceKind.profile_field,
        field_name="summary",
        canonical_value="Engineer with 6 years of experience.",
        raw_value="Engineer with 6 years of experience.",
        excerpt="Engineer with 6 years of experience.",
    )
    ev_snapshot = CandidateEvidenceSnapshot(
        profile_id="prof-overlap",
        identity=CandidateIdentity(name="Overlap User", email="overlap@example.com"),
        summary="Engineer with 6 years of experience.",
        work_experience=candidate.work_experience,
        evidence_items={"profile:summary": ev_item},
        source_profile_hash="hash-overlap",
    )
    allowed = build_allowed_claims(ev_snapshot)
    claim = DocumentClaim(
        id="claim-overlap",
        document_id="doc-overlap",
        generated_text="Engineer with 6 years of experience.",
        transformation_type="direct_copy",
        evidence=[ev_item.to_reference()],
        validation_state=ClaimValidationState.verified,
        created_at="2026-01-01T00:00:00Z",
    )
    result = validator.validate_claim(claim, allowed, ev_snapshot)
    assert not result.is_valid
    assert result.error_code == ValidationErrorCode.EXPERIENCE_INFLATION


def test_5_unconfirmed_experience_facts_excluded_from_years_and_allowed_claims(tmp_path):
    storage = EncryptedStorage(tmp_path)
    conn = storage.unlock()
    profile_id = "prof-unconfirmed-exp"
    _insert_profile_and_resume(
        storage,
        profile_id,
        {
            "name": "Casey Morgan",
            "email": "casey@example.com",
            "technical_skills": ["Python"],
            "work_experience": [],
        },
    )
    ts = "2026-12-01T00:00:00+00:00"
    conn.execute(
        "INSERT INTO resume_facts(id,profile_id,fact_type,value_json,source_excerpt,extraction_method,review_state,created_at,updated_at) "
        "VALUES(?,?,?,?,?,?,?,?,?)",
        (
            "fact-pending-exp",
            profile_id,
            "experience",
            json.dumps(
                {
                    "employer": "PendingCorp",
                    "title": "Lead Engineer",
                    "start_date": "2018-01-01",
                    "end_date": "2025-01-01",
                }
            ),
            "Lead Engineer at PendingCorp",
            "deterministic",
            "pending",
            ts,
            ts,
        ),
    )
    conn.execute(
        "INSERT INTO resume_facts(id,profile_id,fact_type,value_json,source_excerpt,extraction_method,review_state,created_at,updated_at) "
        "VALUES(?,?,?,?,?,?,?,?,?)",
        (
            "fact-rejected-exp",
            profile_id,
            "experience",
            json.dumps(
                {
                    "employer": "RejectedCorp",
                    "title": "Principal Architect",
                    "start_date": "2015-01-01",
                    "end_date": "2025-01-01",
                }
            ),
            "Principal Architect at RejectedCorp",
            "deterministic",
            "rejected",
            ts,
            ts,
        ),
    )
    conn.commit()

    snapshot = collect_candidate_evidence(storage, profile_id)
    assert snapshot.total_experience_years is None
    allowed = build_allowed_claims(snapshot)
    assert "pendingcorp" not in allowed.employers
    assert "rejectedcorp" not in allowed.employers
    assert "lead engineer" not in allowed.titles

    # Now add a confirmed experience fact and verify it IS counted
    conn.execute(
        "INSERT INTO resume_facts(id,profile_id,fact_type,value_json,source_excerpt,extraction_method,review_state,created_at,updated_at) "
        "VALUES(?,?,?,?,?,?,?,?,?)",
        (
            "fact-confirmed-exp",
            profile_id,
            "experience",
            json.dumps(
                {
                    "employer": "ConfirmedCorp",
                    "title": "Senior Engineer",
                    "start_date": "2020-01-01",
                    "end_date": "2023-01-01",
                }
            ),
            "Senior Engineer at ConfirmedCorp",
            "deterministic",
            "confirmed",
            ts,
            ts,
        ),
    )
    conn.commit()

    snapshot_with_confirmed = collect_candidate_evidence(storage, profile_id)
    assert snapshot_with_confirmed.total_experience_years is not None
    assert 2.99 <= snapshot_with_confirmed.total_experience_years <= 3.01


@pytest.mark.asyncio
async def test_6_deterministic_generation_without_ollama(tmp_path):
    draft = build_profile_draft(
        SYNTHETIC_CV_TEXT,
        file_name="synthetic_cv.pdf",
        media_type="application/pdf",
        sha256="hash-synth",
    )
    storage = EncryptedStorage(tmp_path)
    storage.unlock()
    profile_id = "prof-no-ollama"
    _insert_profile_and_resume(
        storage,
        profile_id,
        {
            "name": draft.name or "Elena Vance",
            "email": draft.email or "elena.vance@example.com",
            "location": draft.location,
            "headline": draft.headline,
            "summary": draft.summary,
            "technical_skills": draft.technical_skills,
            "work_experience": [w.model_dump() for w in draft.work_experience],
            "education": [e.model_dump() for e in draft.education],
            "languages": [l.model_dump() for l in draft.languages],
        },
        resume_text=SYNTHETIC_CV_TEXT,
    )
    job_id = _seed_job(storage, "job-no-ollama")

    offline_client = LocalDocumentClient(
        "http://127.0.0.1:11434",
        model=DEFAULT_DOCUMENT_MODEL,
        transport=httpx.MockTransport(
            lambda _req: (_ for _ in ()).throw(httpx.ConnectError("Ollama offline"))
        ),
    )
    service = DocumentService(storage, local_client=offline_client)

    det_resume = service.generate_and_save_draft(profile_id, job_id, DocumentType.resume)
    assert det_resume.generation_mode.value == "deterministic"

    assisted_fallback = await service.generate_and_save_assisted_draft(
        profile_id, job_id, DocumentType.cover_letter
    )
    assert assisted_fallback.status == "deterministic_fallback"
    assert assisted_fallback.generation_mode.value == "deterministic"
    assert assisted_fallback.draft.plain_text


def test_7_invented_experience_still_rejected_with_experience_inflation():
    from jobn_api.document_evidence import (
        CandidateEvidenceSnapshot,
        CandidateIdentity,
        EvidenceItem,
    )

    ev_item = EvidenceItem(
        id="profile:summary",
        kind=EvidenceKind.profile_field,
        field_name="summary",
        canonical_value="Software engineer with 10 years of experience.",
        raw_value="Software engineer with 10 years of experience.",
        excerpt="Software engineer with 10 years of experience.",
    )
    snapshot = CandidateEvidenceSnapshot(
        profile_id="prof-invented",
        identity=CandidateIdentity(name="Test User", email="test@example.com"),
        summary="Software engineer with 10 years of experience.",
        work_experience=[
            {
                "employer": "SmallCorp",
                "title": "Developer",
                "start_date": "2022-01-01",
                "end_date": "2024-01-01",
            }
        ],
        evidence_items={"profile:summary": ev_item},
        source_profile_hash="hash-invented",
    )
    allowed = build_allowed_claims(snapshot)
    validator = DocumentValidator()

    claim = DocumentClaim(
        id="claim-invented",
        document_id="doc-invented",
        generated_text="Software engineer with 10 years of experience.",
        transformation_type="direct_copy",
        evidence=[ev_item.to_reference()],
        validation_state=ClaimValidationState.verified,
        created_at="2026-01-01T00:00:00Z",
    )
    res = validator.validate_claim(claim, allowed, snapshot)
    assert not res.is_valid
    assert res.error_code == ValidationErrorCode.EXPERIENCE_INFLATION

    prose_snapshot = CandidateEvidenceSnapshot(
        profile_id="prof-invented-prose",
        identity=CandidateIdentity(name="Test User", email="test@example.com"),
        summary="Software engineer building Python APIs.",
        work_experience=snapshot.work_experience,
        evidence_items={"profile:summary": ev_item},
        source_profile_hash="hash-invented-prose",
    )
    prose_errors = validator.validate_assisted_prose(
        text="Experienced developer with 10 years of experience at SmallCorp.",
        section="summary",
        allowed_claims=build_allowed_claims(prose_snapshot),
        snapshot=prose_snapshot,
    )
    assert any("EXPERIENCE_INFLATION" in err for err in prose_errors)


def test_8_master_profile_and_resume_preserved_after_generation(tmp_path):
    storage = EncryptedStorage(tmp_path)
    storage.unlock()
    profile_id = "prof-preserve"
    _insert_profile_and_resume(
        storage,
        profile_id,
        {
            "name": "Morgan Preserved",
            "email": "morgan@example.com",
            "summary": "Engineer with 6+ years of experience in Python and FastAPI.",
            "technical_skills": ["Python", "FastAPI"],
            "work_experience": [],
        },
        resume_text="Original Resume Text 6+ years of experience",
    )
    job_id = _seed_job(storage, "job-preserve-1")

    with storage.transaction() as tx:
        before_profile = tx.execute(
            "SELECT data_json FROM profiles WHERE profile_uuid=?", (profile_id,)
        ).fetchone()["data_json"]
        before_resume = dict(
            tx.execute(
                "SELECT file_name, sha256, original, extracted_text FROM master_resumes WHERE profile_id=?",
                (profile_id,),
            ).fetchone()
        )

    service = DocumentService(storage)
    service.generate_and_save_draft(profile_id, job_id, DocumentType.resume)
    service.generate_and_save_draft(profile_id, job_id, DocumentType.cover_letter)

    with storage.transaction() as tx:
        after_profile = tx.execute(
            "SELECT data_json FROM profiles WHERE profile_uuid=?", (profile_id,)
        ).fetchone()["data_json"]
        after_resume = dict(
            tx.execute(
                "SELECT file_name, sha256, original, extracted_text FROM master_resumes WHERE profile_id=?",
                (profile_id,),
            ).fetchone()
        )

    assert after_profile == before_profile
    assert after_resume == before_resume


def test_9_synthetic_cv_pdf_end_to_end_http_201_without_manual_summary_edit(
    tmp_path, monkeypatch
):
    pdf_bytes = _make_text_pdf(SYNTHETIC_CV_TEXT)
    parsed = parse_resume(pdf_bytes, "synthetic_cv.pdf")
    assert parsed.extractable is True

    draft = build_profile_draft(
        parsed.text,
        file_name="synthetic_cv.pdf",
        media_type=parsed.media_type,
        sha256=parsed.sha256,
    )
    # No manual edit to summary
    assert draft.summary is not None
    assert "6+ years of experience" in draft.summary

    storage = _configure_main_app(tmp_path, monkeypatch)

    with TestClient(main.app) as client:
        job_id = _seed_job(storage, "job-e2e-synth")
        session = client.get("/api/session").json()["token"]
        headers = {"X-JOBN-Session": session}

        prof_res = client.post(
            "/api/v1/profiles",
            json={
                "name": draft.name or "Elena Vance",
                "email": draft.email or "elena.vance@example.com",
                "phone": draft.phone,
                "location": draft.location,
                "headline": draft.headline,
                "summary": draft.summary,
                "technical_skills": draft.technical_skills,
                "nontechnical_skills": draft.nontechnical_skills,
                "work_experience": [w.model_dump() for w in draft.work_experience],
                "education": [e.model_dump() for e in draft.education],
                "languages": [l.model_dump() for l in draft.languages],
            },
            headers=headers,
        )
        assert prof_res.status_code == 201, prof_res.text
        profile_id = prof_res.json()["id"]

        res_resume = client.post(
            f"/api/v1/profiles/{profile_id}/jobs/{job_id}/documents/generate",
            json={"document_type": "resume", "use_ai": False},
            headers=headers,
        )
        assert res_resume.status_code == 201, res_resume.text

        res_cover = client.post(
            f"/api/v1/profiles/{profile_id}/jobs/{job_id}/documents/generate",
            json={"document_type": "cover_letter", "use_ai": False},
            headers=headers,
        )
        assert res_cover.status_code == 201, res_cover.text
