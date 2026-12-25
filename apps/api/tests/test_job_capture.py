from fastapi.testclient import TestClient

from jobn_api import main
from jobn_api.job_capture import (
    JobCaptureError,
    JobCaptureRequest,
    build_captured_job,
    sanitize_untrusted_text,
    validate_capture_url,
)
from jobn_api.job_repository import JobRepository
from jobn_api.repository import Repository
from jobn_api.storage import EncryptedStorage


def configure(tmp_path, monkeypatch):
    storage = EncryptedStorage(tmp_path)
    jobs = JobRepository(storage)
    monkeypatch.setattr(main, "storage", storage)
    monkeypatch.setattr(main, "repository", Repository(storage))
    monkeypatch.setattr(main, "job_repository", jobs)
    return storage, jobs


def test_sanitize_untrusted_text_strips_html_script_and_controls():
    raw = "<script>alert(1)</script><p>Build <b>local</b> tools</p>\x00"
    cleaned = sanitize_untrusted_text(raw, max_length=500)
    assert cleaned is not None
    assert "<" not in cleaned
    assert "script" not in cleaned.casefold()
    assert "alert" not in cleaned
    assert "Build" in cleaned
    assert "local" in cleaned
    assert "\x00" not in cleaned


def test_validate_capture_url_rejects_unsafe_schemes_and_credentials():
    assert validate_capture_url("https://jobs.example/role") == "https://jobs.example/role"
    for bad in (
        "javascript:alert(1)",
        "file:///etc/passwd",
        "https://user:pass@jobs.example/role",
        "https://jobs.example/role\nX",
        "not-a-url",
    ):
        try:
            validate_capture_url(bad)
        except JobCaptureError:
            continue
        raise AssertionError(f"expected rejection for {bad!r}")


def test_build_captured_job_requires_sanitized_title_and_company():
    job = build_captured_job(
        JobCaptureRequest(
            title="<b>Staff Engineer</b>",
            company="Acme",
            location="Remote",
            url="https://boards.greenhouse.io/acme/jobs/1",
            description="<img src=x onerror=alert(1)><p>Ship encrypted software.</p>",
        )
    )
    assert job.title == "Staff Engineer"
    assert job.company == "Acme"
    assert job.description is not None
    assert "<" not in job.description
    assert "onerror" not in job.description
    assert job.provenance_state == "browser_user_captured"
    assert job.workplace_type == "remote"


def test_capture_endpoint_requires_session_and_unlocked_storage(tmp_path, monkeypatch):
    storage, _jobs = configure(tmp_path, monkeypatch)
    payload = {
        "title": "Python Engineer",
        "company": "Acme",
        "url": "https://jobs.example/python",
        "description": "Build APIs",
        "location": "Madrid",
    }
    with TestClient(main.app) as client:
        assert client.post("/api/v1/jobs/capture", json=payload).status_code == 401
        token = client.get("/api/session").json()["token"]
        headers = {"X-JOBN-Session": token}
        storage.lock()
        locked = client.post("/api/v1/jobs/capture", headers=headers, json=payload)
        assert locked.status_code == 423


def test_capture_endpoint_validates_persists_and_deduplicates(tmp_path, monkeypatch):
    _storage, jobs = configure(tmp_path, monkeypatch)
    with TestClient(main.app) as client:
        token = client.get("/api/session").json()["token"]
        headers = {"X-JOBN-Session": token}

        invalid = client.post(
            "/api/v1/jobs/capture",
            headers=headers,
            json={
                "title": "Role",
                "company": "Acme",
                "url": "javascript:alert(1)",
            },
        )
        assert invalid.status_code == 422

        created = client.post(
            "/api/v1/jobs/capture",
            headers=headers,
            json={
                "title": "<i>Python Engineer</i>",
                "company": "Acme",
                "location": "Remote EU",
                "url": "https://jobs.example/python",
                "description": "<script>steal()</script><p>Design local-first systems.</p>",
            },
        )
        assert created.status_code == 201
        body = created.json()
        assert body["created"] is True
        assert body["deduplicated"] is False
        job = body["job"]
        assert job["title"] == "Python Engineer"
        assert job["company"] == "Acme"
        assert "<" not in (job["description"] or "")
        assert "steal" not in (job["description"] or "")
        assert job["provenance_state"] == "browser_user_captured"
        stored = jobs.get_job(job["id"])
        assert stored.public_job_url == "https://jobs.example/python"

        again = client.post(
            "/api/v1/jobs/capture",
            headers=headers,
            json={
                "title": "Python Engineer",
                "company": "Acme",
                "location": "Remote EU",
                "url": "https://jobs.example/python",
                "description": "Design local-first systems.",
            },
        )
        assert again.status_code == 200
        assert again.json()["deduplicated"] is True
        assert again.json()["job"]["id"] == job["id"]
        listed = client.get("/api/v1/jobs", headers=headers).json()
        assert len(listed) == 1


def test_capture_rejects_extra_fields(tmp_path, monkeypatch):
    configure(tmp_path, monkeypatch)
    with TestClient(main.app) as client:
        token = client.get("/api/session").json()["token"]
        response = client.post(
            "/api/v1/jobs/capture",
            headers={"X-JOBN-Session": token},
            json={
                "title": "Role",
                "company": "Acme",
                "url": "https://jobs.example/role",
                "auto_submit": True,
            },
        )
        assert response.status_code == 422
