from pathlib import Path

from fastapi.testclient import TestClient

from jobn_api.config import Settings
from jobn_api.main import create_app

VALID_DESKTOP_TOKEN = "d" * 48


def test_system_status_exposes_resolved_data_dir(tmp_path):
    app = create_app(Settings(data_dir=tmp_path))
    expected = str(Path(tmp_path).expanduser().resolve())

    with TestClient(app) as client:
        assert client.get("/api/status").status_code == 401
        token = client.get("/api/session").json()["token"]
        headers = {"X-JOBN-Session": token}

        status = client.get("/api/status", headers=headers)
        assert status.status_code == 200
        payload = status.json()
        assert payload["data_dir"] == expected
        assert payload["backend"] == "ok"
        assert "token" not in payload
        assert token not in status.text


def test_desktop_status_exposes_data_dir_without_session_endpoint(tmp_path):
    app = create_app(
        Settings(
            mode="desktop",
            desktop_token=VALID_DESKTOP_TOKEN,
            data_dir=tmp_path,
        )
    )
    expected = str(Path(tmp_path).expanduser().resolve())

    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        session_resp = client.get("/api/session")
        assert session_resp.status_code in (403, 404)

        status = client.get(
            "/api/status",
            headers={"X-JOBN-Session": VALID_DESKTOP_TOKEN},
        )
        assert status.status_code == 200
        payload = status.json()
        assert payload["mode"] == "desktop"
        assert payload["data_dir"] == expected
        assert VALID_DESKTOP_TOKEN not in status.text
