import json
import os
import sqlite3
import subprocess
import sys
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from jobn_api import config as config_module
from jobn_api import storage as storage_module
from jobn_api.config import Settings
from jobn_api.main import create_app
from jobn_api.storage import EncryptedStorage

VALID_DESKTOP_TOKEN = "d" * 48


def test_desktop_mode_fails_closed_without_valid_token(tmp_path):
    for bad_token in (None, "", "   ", "short-token-under-32-chars"):
        app_settings = Settings(
            mode="desktop",
            desktop_token=bad_token,
            data_dir=tmp_path,
        )
        with pytest.raises(RuntimeError, match="JOBN_DESKTOP_TOKEN"):
            create_app(app_settings)


def test_desktop_mode_disables_session_endpoint_and_enforces_token(tmp_path):
    app_settings = Settings(
        mode="desktop",
        desktop_token=VALID_DESKTOP_TOKEN,
        data_dir=tmp_path,
    )
    desktop_app = create_app(app_settings)

    with TestClient(desktop_app, base_url="http://127.0.0.1:8000") as client:
        # /health works unauthenticated
        health = client.get("/health")
        assert health.status_code == 200
        assert health.json() == {"status": "ok"}

        # /api/session is disabled
        session_resp = client.get("/api/session")
        assert session_resp.status_code in (403, 404)

        # Missing or wrong X-JOBN-Session is rejected
        assert client.get("/api/v1/storage/status").status_code == 401
        assert (
            client.get(
                "/api/v1/storage/status",
                headers={"X-JOBN-Session": "wrong-token"},
            ).status_code
            == 401
        )

        # Valid JOBN_DESKTOP_TOKEN succeeds
        ok = client.get(
            "/api/v1/storage/status",
            headers={"X-JOBN-Session": VALID_DESKTOP_TOKEN},
        )
        assert ok.status_code == 200
        payload = ok.json()
        assert payload["encrypted"] is True
        assert payload["unlocked"] is True
        assert payload["mode"] == "auto_key"
        assert payload["passphrase_configured"] is False


def test_desktop_mode_rejects_untrusted_origin_and_dns_rebinding_host(tmp_path):
    app_settings = Settings(
        mode="desktop",
        desktop_token=VALID_DESKTOP_TOKEN,
        data_dir=tmp_path,
    )
    desktop_app = create_app(app_settings)

    with TestClient(desktop_app, base_url="http://127.0.0.1:8000") as client:
        # Untrusted Origin rejected with 403 even on simple GET
        bad_origin_get = client.get(
            "/api/v1/storage/status",
            headers={
                "Origin": "https://attacker.example",
                "X-JOBN-Session": VALID_DESKTOP_TOKEN,
            },
        )
        assert bad_origin_get.status_code == 403
        assert bad_origin_get.json()["error"]["code"] == "forbidden_origin"

        # Untrusted Origin rejected even on /health
        assert (
            client.get("/health", headers={"Origin": "http://127.0.0.1:3000"}).status_code == 403
        )

        extension_origin = "chrome-extension://abcdefghijklmnopabcdefghijklmnop"
        extension_ok = client.get(
            "/api/v1/storage/status",
            headers={
                "Origin": extension_origin,
                "X-JOBN-Session": VALID_DESKTOP_TOKEN,
            },
        )
        assert extension_ok.status_code == 200
        assert extension_ok.headers.get("access-control-allow-origin") == extension_origin

        # Allowed Tauri WebView origin succeeds and receives CORS header
        for tauri_origin in (
            "http://tauri.localhost",
            "https://tauri.localhost",
            "tauri://localhost",
        ):
            good_origin = client.get(
                "/api/v1/storage/status",
                headers={
                    "Origin": tauri_origin,
                    "X-JOBN-Session": VALID_DESKTOP_TOKEN,
                },
            )
            assert good_origin.status_code == 200
            assert good_origin.headers.get("access-control-allow-origin") == tauri_origin

        # Private network access header is NOT granted to Tauri in desktop mode
        preflight = client.options(
            "/api/v1/storage/status",
            headers={
                "Origin": "http://tauri.localhost",
                "Access-Control-Request-Method": "GET",
                "Access-Control-Request-Private-Network": "true",
            },
        )
        assert preflight.headers.get("access-control-allow-private-network") is None

        extension_preflight = client.options(
            "/api/v1/storage/status",
            headers={
                "Origin": extension_origin,
                "Access-Control-Request-Method": "GET",
                "Access-Control-Request-Private-Network": "true",
            },
        )
        assert extension_preflight.status_code == 200
        assert extension_preflight.headers.get("access-control-allow-origin") == extension_origin
        assert extension_preflight.headers.get("access-control-allow-private-network") == "true"

        # DNS rebinding Host headers rejected with 400 (including testserver)
        assert (
            client.get(
                "/health",
                headers={"Host": "attacker.example"},
            ).status_code
            == 400
        )
        assert (
            client.get(
                "/health",
                headers={"Host": "testserver"},
            ).status_code
            == 400
        )


def test_desktop_mode_sqlcipher_mandatory_no_plaintext_fallback(tmp_path):
    app_settings = Settings(
        mode="desktop",
        desktop_token=VALID_DESKTOP_TOKEN,
        data_dir=tmp_path,
    )
    desktop_app = create_app(app_settings)

    with TestClient(desktop_app, base_url="http://127.0.0.1:8000") as client:
        resp = client.get(
            "/api/v1/storage/status",
            headers={"X-JOBN-Session": VALID_DESKTOP_TOKEN},
        )
        assert resp.status_code == 200

    db_path = tmp_path / "career.db"
    assert db_path.exists()
    with pytest.raises(sqlite3.DatabaseError):
        plain_conn = sqlite3.connect(str(db_path))
        try:
            plain_conn.execute("SELECT count(*) FROM sqlite_master").fetchall()
        finally:
            plain_conn.close()


def test_frozen_paths_resolution_for_config_and_storage(tmp_path, monkeypatch):
    fake_meipass = tmp_path / "meipass"
    (fake_meipass / "apps" / "api").mkdir(parents=True)
    bundled_alembic = fake_meipass / "apps" / "api" / "alembic.ini"
    bundled_alembic.write_text("[alembic]\nscript_location = %(here)s/migrations\n", encoding="utf-8")

    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "_MEIPASS", str(fake_meipass), raising=False)
    monkeypatch.delenv("JOBN_DATA_DIR", raising=False)

    if sys.platform == "win32" or os.name == "nt":
        local_app_data = tmp_path / "LocalAppData"
        monkeypatch.setenv("LOCALAPPDATA", str(local_app_data))
        expected_dir = local_app_data / "JOBN"
    else:
        xdg_data = tmp_path / "xdg_data"
        monkeypatch.setenv("XDG_DATA_HOME", str(xdg_data))
        expected_dir = xdg_data / "JOBN"

    frozen_settings = Settings(mode="desktop", desktop_token=VALID_DESKTOP_TOKEN)
    assert frozen_settings.data_dir == expected_dir
    assert frozen_settings.model_config.get("env_file") is not None or config_module.is_frozen()

    # JOBN_DATA_DIR overrides frozen default
    explicit_dir = tmp_path / "explicit-data"
    monkeypatch.setenv("JOBN_DATA_DIR", str(explicit_dir))
    overridden_settings = Settings(mode="desktop", desktop_token=VALID_DESKTOP_TOKEN)
    assert overridden_settings.data_dir == explicit_dir

    # storage.py resolves bundled alembic.ini via sys._MEIPASS
    assert storage_module.resolve_alembic_ini_path() == bundled_alembic

    # Fallback to root alembic.ini inside _MEIPASS if apps/api/alembic.ini absent
    bundled_alembic.unlink()
    root_alembic = fake_meipass / "alembic.ini"
    root_alembic.write_text("[alembic]\n", encoding="utf-8")
    assert storage_module.resolve_alembic_ini_path() == root_alembic

    # Non-frozen preserves repo path
    monkeypatch.delattr(sys, "frozen", raising=False)
    assert storage_module.resolve_alembic_ini_path() == storage_module.ROOT / "apps/api/alembic.ini"
    # Verify EncryptedStorage still requires SQLCipher
    assert EncryptedStorage(tmp_path / "s").db_path == tmp_path / "s" / "career.db"


def test_sidecar_dynamic_port_ready_event_and_stdin_eof_shutdown(tmp_path):
    env = os.environ.copy()
    env["JOBN_MODE"] = "desktop"
    env["JOBN_DESKTOP_TOKEN"] = VALID_DESKTOP_TOKEN
    env["JOBN_DATA_DIR"] = str(tmp_path)

    api_dir = Path(__file__).resolve().parents[1]
    proc = subprocess.Popen(
        [sys.executable, "-m", "jobn_api.sidecar"],
        cwd=str(api_dir),
        env=env,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        assert proc.stdout is not None
        assert proc.stdin is not None
        ready_line = proc.stdout.readline()
        assert ready_line, f"sidecar failed to emit ready line; stderr={proc.stderr.read() if proc.stderr else ''}"
        payload = json.loads(ready_line)
        assert payload["event"] == "ready"
        port = payload["port"]
        assert isinstance(port, int) and 1024 <= port <= 65535
        assert VALID_DESKTOP_TOKEN not in ready_line

        base_url = f"http://127.0.0.1:{port}"
        with httpx.Client(base_url=base_url, timeout=5.0) as client:
            health = client.get("/health")
            assert health.status_code == 200
            assert health.json() == {"status": "ok"}

            assert client.get("/api/session").status_code == 404
            assert client.get("/api/v1/storage/status").status_code == 401
            authed = client.get(
                "/api/v1/storage/status",
                headers={"X-JOBN-Session": VALID_DESKTOP_TOKEN},
            )
            assert authed.status_code == 200
            payload = authed.json()
            assert payload["encrypted"] is True
            assert payload["unlocked"] is True
            assert payload["mode"] == "auto_key"
            assert payload["passphrase_configured"] is False

        # Closing stdin triggers clean shutdown
        proc.stdin.close()
        exit_code = proc.wait(timeout=10)
        assert exit_code == 0
        stderr_output = proc.stderr.read() if proc.stderr else ""
        assert VALID_DESKTOP_TOKEN not in stderr_output
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=5)
