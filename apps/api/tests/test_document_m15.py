import hashlib
import io
import json
from pathlib import Path

from fastapi.testclient import TestClient
from pypdf import PdfReader
from test_document_router import TEST_SESSION_TOKEN, _build_isolated_app, _seed_storage

from jobn_api.document_export import PDF_MIME_TYPE
from jobn_api.storage import EncryptedStorage


def _env(tmp_path: Path):
    storage = EncryptedStorage(tmp_path)
    ids = _seed_storage(storage)
    app, service = _build_isolated_app(storage)
    headers = {"X-JOBN-Session": TEST_SESSION_TOKEN}
    return storage, ids, app, service, headers


def _generate_resume(client: TestClient, headers: dict[str, str], profile_id: str, job_id: str) -> dict:
    created = client.post(
        f"/api/v1/profiles/{profile_id}/jobs/{job_id}/documents/generate",
        json={"document_type": "resume", "use_ai": False},
        headers=headers,
    )
    assert created.status_code == 201
    return created.json()["document"]


def test_approved_pdf_export_has_pdf_magic_and_extractable_text(tmp_path: Path):
    storage, ids, app, _service, headers = _env(tmp_path)
    with TestClient(app) as client:
        draft = _generate_resume(client, headers, ids["profile_a"], ids["job_1"])
        blocked = client.get(f"/api/v1/documents/{draft['id']}/export/pdf", headers=headers)
        assert blocked.status_code == 409

        approved = client.post(f"/api/v1/documents/{draft['id']}/approve", headers=headers)
        assert approved.status_code == 200

        pdf_res = client.get(f"/api/v1/documents/{draft['id']}/export/pdf", headers=headers)
        assert pdf_res.status_code == 200
        assert pdf_res.headers["content-type"] == PDF_MIME_TYPE
        assert pdf_res.headers["cache-control"] == "no-store"
        assert pdf_res.content.startswith(b"%PDF")
        text = "\n".join(
            page.extract_text() or "" for page in PdfReader(io.BytesIO(pdf_res.content)).pages
        )
        assert "Alice Engineer" in text
        assert "TechCorp" in text
        assert "Kubernetes" not in text

        reloaded = client.get(f"/api/v1/documents/{draft['id']}", headers=headers).json()
        assert reloaded["exports"][-1]["export_type"] == "pdf"
        assert reloaded["exports"][-1]["content_hash"] == hashlib.sha256(pdf_res.content).hexdigest()
    storage.lock()


def test_unapproved_txt_docx_pdf_exports_are_rejected(tmp_path: Path):
    storage, ids, app, _service, headers = _env(tmp_path)
    with TestClient(app) as client:
        draft = _generate_resume(client, headers, ids["profile_a"], ids["job_1"])
        for fmt in ("txt", "docx", "pdf"):
            res = client.get(f"/api/v1/documents/{draft['id']}/export/{fmt}", headers=headers)
            assert res.status_code == 409
            assert res.json()["detail"]["error"]["code"] == "document_not_approved"
    storage.lock()


def test_edit_resets_approval_revalidates_inflation_and_isolates_master_profile(tmp_path: Path):
    storage, ids, app, _service, headers = _env(tmp_path)
    with TestClient(app) as client:
        profile_before = storage.connection.execute(
            "SELECT data_json FROM profiles WHERE profile_uuid=?",
            (ids["profile_a"],),
        ).fetchone()["data_json"]
        facts_before = [
            tuple(row)
            for row in storage.connection.execute(
                "SELECT id, fact_type, value_json, review_state FROM resume_facts WHERE profile_id=?",
                (ids["profile_a"],),
            ).fetchall()
        ]

        draft = _generate_resume(client, headers, ids["profile_a"], ids["job_1"])
        assert client.post(f"/api/v1/documents/{draft['id']}/approve", headers=headers).status_code == 200

        honest_summary = "Systems engineer focused on reliable distributed storage."
        edited = client.patch(
            f"/api/v1/documents/{draft['id']}",
            json={"content_json": {"summary": honest_summary}},
            headers=headers,
        )
        assert edited.status_code == 200
        body = edited.json()
        assert body["document"]["state"] == "draft"
        assert body["document"]["is_document_approved"] is False
        assert body["document"]["approved_at"] is None
        assert body["document"]["generation_mode"] == "manual"
        assert honest_summary in body["document"]["plain_text"]
        assert body["is_valid"] is True
        assert client.get(f"/api/v1/documents/{draft['id']}/export/pdf", headers=headers).status_code == 409

        inflated = client.patch(
            f"/api/v1/documents/{draft['id']}",
            json={
                "plain_text": draft["plain_text"]
                + "\nPrincipal architect with 20 years of experience leading Kubernetes platforms."
            },
            headers=headers,
        )
        assert inflated.status_code == 200
        inflated_body = inflated.json()
        assert inflated_body["is_valid"] is False
        findings = " ".join(inflated_body["validation_findings"])
        assert "EXPERIENCE_INFLATION" in findings or "20 years" in findings
        persisted = client.get(f"/api/v1/documents/{draft['id']}", headers=headers).json()
        assert persisted["validation_findings"]
        approve_blocked = client.post(f"/api/v1/documents/{draft['id']}/approve", headers=headers)
        assert approve_blocked.status_code == 422

        profile_after = storage.connection.execute(
            "SELECT data_json FROM profiles WHERE profile_uuid=?",
            (ids["profile_a"],),
        ).fetchone()["data_json"]
        facts_after = [
            tuple(row)
            for row in storage.connection.execute(
                "SELECT id, fact_type, value_json, review_state FROM resume_facts WHERE profile_id=?",
                (ids["profile_a"],),
            ).fetchall()
        ]
        assert profile_after == profile_before
        assert facts_after == facts_before
        assert json.loads(profile_after)["summary"] == "Systems engineer focused on reliable distributed storage."
    storage.lock()


def test_valid_edit_can_be_reapproved_and_exported(tmp_path: Path):
    storage, ids, app, _service, headers = _env(tmp_path)
    with TestClient(app) as client:
        draft = _generate_resume(client, headers, ids["profile_a"], ids["job_1"])
        edited = client.patch(
            f"/api/v1/documents/{draft['id']}",
            json={"content_json": {"summary": "Systems engineer focused on reliable distributed storage."}},
            headers=headers,
        )
        assert edited.status_code == 200
        assert edited.json()["is_valid"] is True
        approved = client.post(f"/api/v1/documents/{draft['id']}/approve", headers=headers)
        assert approved.status_code == 200
        pdf_res = client.get(f"/api/v1/documents/{draft['id']}/export/pdf", headers=headers)
        assert pdf_res.status_code == 200
        assert pdf_res.content.startswith(b"%PDF")
    storage.lock()


def test_delete_requires_confirm_session_and_unlocked_storage(tmp_path: Path):
    storage, ids, app, _service, headers = _env(tmp_path)
    with TestClient(app) as client:
        draft = _generate_resume(client, headers, ids["profile_a"], ids["job_1"])
        doc_id = draft["id"]

        missing_session = client.delete(f"/api/v1/documents/{doc_id}")
        assert missing_session.status_code == 401

        missing_confirm = client.delete(f"/api/v1/documents/{doc_id}", headers=headers)
        assert missing_confirm.status_code == 400
        assert client.get(f"/api/v1/documents/{doc_id}", headers=headers).status_code == 200

        storage.lock()
        locked = client.delete(
            f"/api/v1/documents/{doc_id}",
            headers={**headers, "X-JOBN-Confirm": "delete-document"},
        )
        assert locked.status_code == 423
        storage.unlock()

        deleted = client.delete(
            f"/api/v1/documents/{doc_id}",
            headers={**headers, "X-JOBN-Confirm": "delete-document"},
        )
        assert deleted.status_code == 204
        assert client.get(f"/api/v1/documents/{doc_id}", headers=headers).status_code == 404

        patch_unauth = client.patch(
            f"/api/v1/documents/{doc_id}",
            json={"plain_text": "Nope"},
        )
        assert patch_unauth.status_code == 401
    storage.lock()


def test_edit_and_pdf_routes_require_session_and_unlocked_storage(tmp_path: Path):
    storage, ids, app, _service, headers = _env(tmp_path)
    with TestClient(app) as client:
        draft = _generate_resume(client, headers, ids["profile_a"], ids["job_1"])
        doc_id = draft["id"]
        assert client.patch(f"/api/v1/documents/{doc_id}", json={"plain_text": "Edited"}).status_code == 401
        assert client.get(f"/api/v1/documents/{doc_id}/export/pdf").status_code == 401

        storage.lock()
        try:
            assert (
                client.patch(
                    f"/api/v1/documents/{doc_id}",
                    json={"plain_text": "Edited"},
                    headers=headers,
                ).status_code
                == 423
            )
            assert client.get(f"/api/v1/documents/{doc_id}/export/pdf", headers=headers).status_code == 423
            assert (
                client.delete(
                    f"/api/v1/documents/{doc_id}",
                    headers={**headers, "X-JOBN-Confirm": "delete-document"},
                ).status_code
                == 423
            )
        finally:
            storage.unlock()
    storage.lock()
