import io

from docx import Document
from fastapi.testclient import TestClient
from pypdf import PdfWriter

from jobn_api import main
from jobn_api.repository import Repository
from jobn_api.storage import EncryptedStorage


def make_docx(text: str = "Ada Example\nContact ada@example.com") -> bytes:
    buffer = io.BytesIO()
    document = Document()
    for line in text.splitlines():
        document.add_paragraph(line)
    document.save(buffer)
    return buffer.getvalue()


def make_pdf() -> bytes:
    buffer = io.BytesIO()
    writer = PdfWriter()
    writer.add_blank_page(width=612, height=792)
    writer.write(buffer)
    return buffer.getvalue()


def test_cv_first_profile_draft_is_in_memory_and_does_not_create_profile(tmp_path, monkeypatch):
    encrypted_storage = EncryptedStorage(tmp_path)
    monkeypatch.setattr(main, "storage", encrypted_storage)
    monkeypatch.setattr(main, "repository", Repository(encrypted_storage))

    with TestClient(main.app) as client:
        session = client.get("/api/session").json()["token"]
        headers = {"X-JOBN-Session": session}
        payload = make_docx(
            """Elena Vega - Senior Product Manager
Email: elena.vega@example.com | Phone: +34 611 222 333 | https://www.linkedin.com/in/elena-vega
Location: Madrid, Spain
Summary: 6 years leading B2B SaaS analytics products.
Experience: Senior Product Manager at DataFlow Inc (2021-01 to 2026-01)
Skills: Python, SQL, Product Strategy, Figma"""
        )

        response = client.post(
            "/api/v1/profile-drafts/from-resume",
            headers=headers,
            files={
                "document": (
                    "elena.docx",
                    payload,
                    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                )
            },
        )

        assert response.status_code == 200
        draft = response.json()
        assert draft["name"] == "Elena Vega"
        assert draft["email"] == "elena.vega@example.com"
        assert draft["headline"] == "Senior Product Manager"
        assert draft["location"] == "Madrid, Spain"
        assert draft["professional_links"] == ["https://www.linkedin.com/in/elena-vega"]
        assert draft["work_experience"][0]["employer"] == "DataFlow Inc"
        assert client.get("/api/v1/profiles", headers=headers).json() == []


def test_authenticated_profile_resume_fact_privacy_flow(tmp_path, monkeypatch):
    encrypted_storage = EncryptedStorage(tmp_path)
    monkeypatch.setattr(main, "storage", encrypted_storage)
    monkeypatch.setattr(main, "repository", Repository(encrypted_storage))

    with TestClient(main.app) as client:
        session = client.get("/api/session").json()["token"]
        headers = {"X-JOBN-Session": session}
        assert client.get("/health").json() == {"status": "ok"}
        assert client.get("/api/v1/profiles").status_code == 401

        created = client.post(
            "/api/v1/profiles",
            headers=headers,
            json={
                "name": "Ada Example",
                "email": "ada@example.com",
                "technical_skills": ["Python", "Python"],
            },
        )
        assert created.status_code == 201
        profile = created.json()
        profile_id = profile["id"]
        assert profile["technical_skills"] == ["Python"]

        oversized = client.post(
            f"/api/v1/profiles/{profile_id}/resumes/import",
            headers=headers,
            files={
                "document": ("oversized.pdf", b"%PDF-" + b"0" * (10 * 1024 * 1024 + 128 * 1024))
            },
        )
        assert oversized.status_code == 413
        assert oversized.json()["error"]["code"] == "resume_too_large"

        updated = client.patch(
            f"/api/v1/profiles/{profile_id}",
            headers=headers,
            json={"headline": "Local-first engineer"},
        )
        assert updated.status_code == 200
        assert updated.json()["headline"] == "Local-first engineer"

        preferences = client.put(
            f"/api/v1/profiles/{profile_id}/preferences",
            headers=headers,
            json={
                "desired_roles": ["Engineer"],
                "workplace_modes": ["remote"],
                "currency": "EUR",
            },
        )
        assert preferences.status_code == 200
        assert preferences.json()["desired_roles"] == ["Engineer"]

        payload = make_docx()
        imported = client.post(
            f"/api/v1/profiles/{profile_id}/resumes/import",
            headers=headers,
            files={
                "document": (
                    "resume.docx",
                    payload,
                    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                )
            },
        )
        assert imported.status_code == 201
        resume = imported.json()
        assert resume["extractable"] is True
        assert resume["is_active"] is True

        duplicate = client.post(
            f"/api/v1/profiles/{profile_id}/resumes/import",
            headers=headers,
            files={"document": ("copy.docx", payload)},
        )
        assert duplicate.status_code == 409
        assert duplicate.json()["error"]["code"] == "duplicate_resume"

        pdf_import = client.post(
            f"/api/v1/profiles/{profile_id}/resumes/import",
            headers=headers,
            files={"document": ("scanned.pdf", make_pdf(), "application/pdf")},
        )
        assert pdf_import.status_code == 201
        assert pdf_import.json()["extractable"] is False
        pdf_resume = pdf_import.json()
        activated_pdf = client.post(
            f"/api/v1/resumes/{pdf_resume['id']}/activate", headers=headers
        )
        assert activated_pdf.json()["is_active"] is True
        activated_docx = client.post(f"/api/v1/resumes/{resume['id']}/activate", headers=headers)
        assert activated_docx.json()["is_active"] is True
        assert (
            client.delete(
                f"/api/v1/resumes/{pdf_resume['id']}",
                headers={**headers, "X-JOBN-Confirm": "delete-resume"},
            ).status_code
            == 204
        )

        extracted = client.post(
            f"/api/v1/resumes/{resume['id']}/extract",
            headers=headers,
            json={"use_ai": False},
        )
        assert extracted.status_code == 200
        fact = extracted.json()[0]
        assert fact["review_state"] == "pending"
        assert fact["source_resume_id"] == resume["id"]
        assert len(fact["source_content_hash"]) == 64

        manual = client.post(
            f"/api/v1/profiles/{profile_id}/facts",
            headers=headers,
            json={"fact_type": "skill", "value": {"name": "Python"}},
        )
        assert manual.json()["extraction_method"] == "manual"
        assert (
            client.delete(
                f"/api/v1/facts/{manual.json()['id']}",
                headers={**headers, "X-JOBN-Confirm": "delete-fact"},
            ).status_code
            == 204
        )

        confirmed = client.post(f"/api/v1/facts/{fact['id']}/confirm", headers=headers)
        assert confirmed.json()["review_state"] == "confirmed"
        edited = client.patch(
            f"/api/v1/facts/{fact['id']}",
            headers=headers,
            json={"value": {"email": "reviewed@example.com"}},
        )
        assert edited.json()["review_state"] == "pending"
        rejected = client.post(f"/api/v1/facts/{fact['id']}/reject", headers=headers)
        assert rejected.json()["review_state"] == "rejected"

        assert client.post("/api/v1/storage/lock", headers=headers).json()["unlocked"] is False
        assert client.get("/api/v1/profiles", headers=headers).status_code == 423
        assert client.post("/api/v1/storage/unlock", headers=headers).json()["unlocked"] is True
        persisted = client.get(f"/api/v1/profiles/{profile_id}", headers=headers)
        assert persisted.json()["headline"] == "Local-first engineer"
        persisted_preferences = client.get(
            f"/api/v1/profiles/{profile_id}/preferences", headers=headers
        )
        assert persisted_preferences.json()["desired_roles"] == ["Engineer"]

        exported = client.get(f"/api/v1/profiles/{profile_id}/export", headers=headers)
        assert exported.status_code == 200
        assert "plaintext personal data" in exported.json()["warning"]

        assert client.delete(f"/api/v1/profiles/{profile_id}", headers=headers).status_code == 400
        deleted = client.delete(
            f"/api/v1/profiles/{profile_id}",
            headers={**headers, "X-JOBN-Confirm": "delete-profile"},
        )
        assert deleted.status_code == 204
        assert client.get(f"/api/v1/resumes/{resume['id']}", headers=headers).status_code == 404
        assert client.get("/api/v1/profiles", headers=headers).json() == []
        for table in ("preferences", "master_resumes", "resume_facts", "profile_skills"):
            assert encrypted_storage.connection.execute(f"SELECT count(*) FROM {table}").fetchone()[0] == 0


def test_cors_rejects_untrusted_origin(tmp_path, monkeypatch):
    encrypted_storage = EncryptedStorage(tmp_path)
    monkeypatch.setattr(main, "storage", encrypted_storage)
    monkeypatch.setattr(main, "repository", Repository(encrypted_storage))
    with TestClient(main.app) as client:
        assert client.get("/health", headers={"Host": "attacker.example"}).status_code == 400
        response = client.options(
            "/api/v1/profiles",
            headers={
                "Origin": "https://attacker.example",
                "Access-Control-Request-Method": "GET",
            },
        )
        assert response.status_code == 400
        assert "access-control-allow-origin" not in response.headers


def test_cors_allows_private_network_for_loopback_origins(tmp_path, monkeypatch):
    encrypted_storage = EncryptedStorage(tmp_path)
    monkeypatch.setattr(main, "storage", encrypted_storage)
    monkeypatch.setattr(main, "repository", Repository(encrypted_storage))

    with TestClient(main.app) as client:
        for origin in main.CORS_WEB_ORIGINS:
            response = client.options(
                "/api/v1/matching/status",
                headers={
                    "Origin": origin,
                    "Access-Control-Request-Method": "GET",
                    "Access-Control-Request-Headers": "x-jobn-session",
                    "Access-Control-Request-Private-Network": "true",
                },
            )

            assert response.status_code == 200
            assert response.headers["access-control-allow-origin"] == origin
            assert response.headers["access-control-allow-private-network"] == "true"
