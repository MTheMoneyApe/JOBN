import hashlib
import io

import httpx
from docx import Document
from fastapi.testclient import TestClient

from jobn_api import main
from jobn_api.document_export import DOCX_MIME_TYPE, TXT_MIME_TYPE
from jobn_api.document_repository import DocumentRepository
from jobn_api.job_repository import JobRepository
from jobn_api.local_document_client import DEFAULT_DOCUMENT_MODEL, LocalDocumentClient
from jobn_api.matching_repository import MatchingRepository
from jobn_api.repository import Repository
from jobn_api.storage import EncryptedStorage


def test_document_routes_integrated_into_main_app_security_lifecycle_and_openapi(
    tmp_path, monkeypatch
):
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
    # Deterministic unavailable mock transport so use_ai=true tests truthful fallback
    unavailable_qwen = LocalDocumentClient(
        "http://127.0.0.1:11434",
        model=DEFAULT_DOCUMENT_MODEL,
        transport=httpx.MockTransport(
            lambda _req: httpx.Response(200, json={"models": []})
        ),
    )
    monkeypatch.setattr(main.document_service, "local_client", unavailable_qwen)

    with TestClient(main.app) as client:
        # 1. Existing M01–M04 routes intact
        assert client.get("/health").json() == {"status": "ok"}
        assert client.get("/api/v1/profiles/any/documents").status_code == 401
        assert client.get("/api/v1/documents/any").status_code == 401

        session = client.get("/api/session").json()["token"]
        headers = {"X-JOBN-Session": session}

        assert client.get("/api/v1/profiles", headers=headers).json() == []
        assert client.get("/api/v1/jobs", headers=headers).json() == []
        assert client.get("/api/v1/matching/status", headers=headers).status_code == 200

        # 2. Create real profile via M02 API
        prof_res = client.post(
            "/api/v1/profiles",
            json={
                "name": "Alice Engineer",
                "email": "alice@example.com",
                "location": "Remote",
                "headline": "Systems Software Engineer",
                "summary": "Systems engineer focused on reliable distributed storage.",
                "technical_skills": ["Rust", "Python", "PostgreSQL"],
                "work_experience": [
                    {
                        "employer": "TechCorp",
                        "title": "Systems Engineer",
                        "start_date": "2021-01-01",
                        "end_date": "2024-01-01",
                        "description": "Built distributed storage engine in Rust.",
                    }
                ],
            },
            headers=headers,
        )
        assert prof_res.status_code == 201
        profile_id = prof_res.json()["id"]

        # Seed a real normalized job in encrypted storage
        ts = "2026-11-28T00:00:00+00:00"
        job_id = "job-main-int-1"
        job_hash = hashlib.sha256(b"job-main-int-1").hexdigest()
        with encrypted_storage.transaction() as tx:
            tx.execute(
                "INSERT INTO jobs(id,title,company,description,location,workplace_type,"
                "employment_type,department,status,content_hash,provenance_state,"
                "first_seen,last_seen,last_verified,created_at,updated_at) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    job_id,
                    "Systems Software Engineer",
                    "CloudScale Inc",
                    "Seeking Systems Software Engineer with Rust, Python, PostgreSQL, and Kubernetes.",
                    "Remote",
                    "remote",
                    "full_time",
                    "Infrastructure",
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

        # 3. Generate deterministic resume via main.app
        gen_det = client.post(
            f"/api/v1/profiles/{profile_id}/jobs/{job_id}/documents/generate",
            json={"document_type": "resume", "use_ai": False},
            headers=headers,
        )
        assert gen_det.status_code == 201
        det_body = gen_det.json()
        assert det_body["generation_mode"] == "deterministic"
        assert det_body["assisted_status"] == "deterministic_only"
        doc_id = det_body["document"]["id"]

        # 4. Generate with use_ai=true when Qwen unavailable -> 201 deterministic fallback
        gen_fb = client.post(
            f"/api/v1/profiles/{profile_id}/jobs/{job_id}/documents/generate",
            json={"document_type": "cover_letter", "use_ai": True},
            headers=headers,
        )
        assert gen_fb.status_code == 201
        fb_body = gen_fb.json()
        assert fb_body["generation_mode"] == "deterministic"
        assert fb_body["assisted_status"] == "deterministic_fallback"
        assert fb_body["fallback_reason"] == "model_unavailable"

        # 5. List, get, diff, staleness, approval gate, TXT/DOCX streaming, unsupported PDF
        listed = client.get(f"/api/v1/profiles/{profile_id}/documents", headers=headers)
        assert listed.status_code == 200
        assert len(listed.json()) == 2

        detail = client.get(f"/api/v1/documents/{doc_id}", headers=headers)
        assert detail.status_code == 200
        assert detail.headers.get("cache-control") == "no-store"

        diff_res = client.get(f"/api/v1/documents/{doc_id}/diff", headers=headers)
        assert diff_res.status_code == 200
        assert len(diff_res.json()["diffs"]) > 0

        stale_res = client.post(
            f"/api/v1/documents/{doc_id}/check-staleness", headers=headers
        )
        assert stale_res.status_code == 200
        assert stale_res.json()["is_stale"] is False

        # Export blocked before approval
        assert client.get(f"/api/v1/documents/{doc_id}/export/docx", headers=headers).status_code == 409

        # Approve and export TXT + DOCX
        approve_res = client.post(f"/api/v1/documents/{doc_id}/approve", headers=headers)
        assert approve_res.status_code == 200
        assert approve_res.json()["is_document_approved"] is True

        txt_res = client.get(f"/api/v1/documents/{doc_id}/export/txt", headers=headers)
        assert txt_res.status_code == 200
        assert txt_res.headers["content-type"] == TXT_MIME_TYPE
        assert txt_res.headers["cache-control"] == "no-store"

        docx_res = client.get(f"/api/v1/documents/{doc_id}/export/docx", headers=headers)
        assert docx_res.status_code == 200
        assert docx_res.headers["content-type"] == DOCX_MIME_TYPE
        assert docx_res.headers["cache-control"] == "no-store"
        parsed = Document(io.BytesIO(docx_res.content))
        docx_text = "\n".join(p.text for p in parsed.paragraphs if p.text.strip())
        assert "Alice Engineer" in docx_text
        assert "TechCorp" in docx_text
        assert "Kubernetes" not in docx_text

        # Approved PDF export succeeds; DELETE without confirm is rejected
        pdf_res = client.get(f"/api/v1/documents/{doc_id}/export/pdf", headers=headers)
        assert pdf_res.status_code == 200
        assert pdf_res.content.startswith(b"%PDF")
        assert client.delete(f"/api/v1/documents/{doc_id}", headers=headers).status_code == 400

        # 6. Storage lock -> 423 on M05 routes
        assert client.post("/api/v1/storage/lock", headers=headers).status_code == 200
        assert client.get(f"/api/v1/profiles/{profile_id}/documents", headers=headers).status_code == 423
        assert client.get(f"/api/v1/documents/{doc_id}", headers=headers).status_code == 423
        assert client.get(f"/api/v1/documents/{doc_id}/export/txt", headers=headers).status_code == 423

    # 7. Real main.app OpenAPI schema contains M01–M05 routes without collision
    schema = main.app.openapi()
    paths = schema["paths"]
    for expected_path in (
        "/health",
        "/api/session",
        "/api/status",
        "/api/v1/profiles",
        "/api/v1/jobs",
        "/api/v1/matching/status",
        "/api/v1/profiles/{profile_id}/jobs/{job_id}/documents/generate",
        "/api/v1/profiles/{profile_id}/documents",
        "/api/v1/documents/{document_id}",
        "/api/v1/documents/{document_id}/check-staleness",
        "/api/v1/documents/{document_id}/approve",
        "/api/v1/documents/{document_id}/diff",
        "/api/v1/documents/{document_id}/export/{export_format}",
    ):
        assert expected_path in paths, f"Missing route in main.app OpenAPI: {expected_path}"
