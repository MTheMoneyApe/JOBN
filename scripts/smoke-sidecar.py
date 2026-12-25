#!/usr/bin/env python3
"""Cross-platform smoke verifier for the JOBN desktop sidecar."""

from __future__ import annotations

import argparse
import json
import os
import queue
import secrets
import shlex
import sqlite3
import subprocess
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any


def parse_command(bin_arg: str) -> list[str]:
    candidate = Path(bin_arg)
    if candidate.exists():
        return [str(candidate)]
    parts = shlex.split(bin_arg, posix=(os.name != "nt"))
    if not parts:
        raise ValueError("--bin must not be empty")
    return parts


def http_request(
    url: str,
    *,
    method: str = "GET",
    headers: dict[str, str] | None = None,
    json_body: dict[str, Any] | None = None,
    timeout: float = 5.0,
) -> tuple[int, dict[str, Any] | None]:
    body_bytes = None
    req_headers = dict(headers or {})
    if json_body is not None:
        body_bytes = json.dumps(json_body).encode("utf-8")
        req_headers["Content-Type"] = "application/json"

    req = urllib.request.Request(url, data=body_bytes, headers=req_headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8")
            return resp.status, json.loads(raw) if raw else None
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8") if exc.fp else ""
        try:
            parsed = json.loads(raw) if raw else None
        except json.JSONDecodeError:
            parsed = None
        return exc.code, parsed


def read_ready_port(proc: subprocess.Popen[str], timeout: float = 20.0) -> int:
    assert proc.stdout is not None
    lines: queue.Queue[str | None] = queue.Queue()

    def _reader() -> None:
        assert proc.stdout is not None
        try:
            line = proc.stdout.readline()
            lines.put(line)
        except (OSError, ValueError):
            lines.put(None)

    thread = threading.Thread(target=_reader, daemon=True)
    thread.start()
    try:
        line = lines.get(timeout=timeout)
    except queue.Empty as exc:
        raise RuntimeError(f"Sidecar did not emit ready event within {timeout}s") from exc

    if not line:
        stderr_text = proc.stderr.read() if proc.stderr else ""
        raise RuntimeError(f"Sidecar exited before ready event; stderr={stderr_text!r}")

    payload = json.loads(line)
    if payload.get("event") != "ready" or not isinstance(payload.get("port"), int):
        raise RuntimeError(f"Unexpected ready payload: {payload!r}")
    port = payload["port"]
    if not (1024 <= port <= 65535):
        raise RuntimeError(f"Invalid dynamic port: {port}")
    return port


def wait_for_health(base_url: str, timeout: float = 10.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            status_code, body = http_request(f"{base_url}/health", timeout=2.0)
            if status_code == 200 and body == {"status": "ok"}:
                return
        except (urllib.error.URLError, TimeoutError, ConnectionError):
            pass
        time.sleep(0.1)
    raise RuntimeError("Sidecar /health did not return 200 ok in time")


def verify_fail_closed_without_token(cmd: list[str], data_dir: Path) -> None:
    env = os.environ.copy()
    env["JOBN_MODE"] = "desktop"
    env["JOBN_DATA_DIR"] = str(data_dir)
    env.pop("JOBN_DESKTOP_TOKEN", None)

    proc = subprocess.Popen(
        cmd,
        env=env,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        exit_code = proc.wait(timeout=15)
        if exit_code == 0:
            raise RuntimeError("Sidecar exited 0 without JOBN_DESKTOP_TOKEN; expected fail-closed")
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=5)


def start_sidecar(cmd: list[str], data_dir: Path, token: str) -> tuple[subprocess.Popen[str], int]:
    env = os.environ.copy()
    env["JOBN_MODE"] = "desktop"
    env["JOBN_DESKTOP_TOKEN"] = token
    env["JOBN_DATA_DIR"] = str(data_dir)

    proc = subprocess.Popen(
        cmd,
        env=env,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        port = read_ready_port(proc)
        wait_for_health(f"http://127.0.0.1:{port}")
        return proc, port
    except Exception:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=5)
        raise


def stop_sidecar_cleanly(proc: subprocess.Popen[str], timeout: float = 10.0) -> None:
    if proc.stdin is not None and not proc.stdin.closed:
        proc.stdin.close()
    exit_code = proc.wait(timeout=timeout)
    if exit_code != 0:
        stderr_text = proc.stderr.read() if proc.stderr else ""
        raise RuntimeError(f"Sidecar exited with non-zero code {exit_code}; stderr={stderr_text!r}")


def verify_encrypted_db(db_path: Path) -> None:
    if not db_path.exists():
        raise RuntimeError(f"Expected SQLCipher database not found at {db_path}")
    conn = sqlite3.connect(str(db_path))
    try:
        try:
            conn.execute("SELECT count(*) FROM sqlite_master").fetchall()
        except sqlite3.DatabaseError:
            return
        raise RuntimeError("Database at career.db was readable as plaintext SQLite!")
    finally:
        conn.close()


def run_smoke(cmd: list[str]) -> None:
    with tempfile.TemporaryDirectory(prefix="jobn-sidecar-smoke-") as tmp_dir:
        data_dir = Path(tmp_dir)

        # 1. Verify fail-closed when JOBN_DESKTOP_TOKEN is omitted
        verify_fail_closed_without_token(cmd, data_dir)

        # 2. First launch with random 48-char token
        token_1 = secrets.token_hex(24)
        assert len(token_1) == 48

        proc1, port1 = start_sidecar(cmd, data_dir, token_1)
        try:
            base1 = f"http://127.0.0.1:{port1}"

            status_code, _ = http_request(f"{base1}/api/session")
            if status_code != 404:
                raise RuntimeError(f"Expected /api/session -> 404, got {status_code}")

            status_code, _ = http_request(f"{base1}/api/v1/storage/status")
            if status_code != 401:
                raise RuntimeError(f"Expected unauth storage/status -> 401, got {status_code}")

            status_code, _ = http_request(
                f"{base1}/api/v1/storage/status",
                headers={"X-JOBN-Session": "wrong-token"},
            )
            if status_code != 401:
                raise RuntimeError(f"Expected wrong-token storage/status -> 401, got {status_code}")

            status_code, body = http_request(
                f"{base1}/api/v1/storage/status",
                headers={"X-JOBN-Session": token_1},
            )
            if (
                status_code != 200
                or not isinstance(body, dict)
                or body.get("encrypted") is not True
                or body.get("unlocked") is not True
            ):
                raise RuntimeError(f"Unexpected authed storage/status: {status_code} {body}")

            status_code, created = http_request(
                f"{base1}/api/v1/profiles",
                method="POST",
                headers={"X-JOBN-Session": token_1},
                json_body={
                    "name": "Smoke Test User",
                    "email": "smoke@example.com",
                },
            )
            if status_code != 201 or not isinstance(created, dict) or "id" not in created:
                raise RuntimeError(f"Profile creation failed: {status_code} {created}")
            profile_id = created["id"]

            verify_encrypted_db(data_dir / "career.db")
            stop_sidecar_cleanly(proc1)
        finally:
            if proc1.poll() is None:
                proc1.kill()
                proc1.wait(timeout=5)

        # 3. Restart on same JOBN_DATA_DIR with a new token and verify persistence
        token_2 = secrets.token_hex(24)
        assert token_2 != token_1

        proc2, port2 = start_sidecar(cmd, data_dir, token_2)
        try:
            base2 = f"http://127.0.0.1:{port2}"
            status_code, fetched = http_request(
                f"{base2}/api/v1/profiles/{profile_id}",
                headers={"X-JOBN-Session": token_2},
            )
            if (
                status_code != 200
                or not isinstance(fetched, dict)
                or fetched.get("id") != profile_id
                or fetched.get("email") != "smoke@example.com"
            ):
                raise RuntimeError(f"Persisted profile check failed: {status_code} {fetched}")

            stop_sidecar_cleanly(proc2)
        finally:
            if proc2.poll() is None:
                proc2.kill()
                proc2.wait(timeout=5)

        print(
            json.dumps(
                {
                    "status": "PASS",
                    "port1": port1,
                    "port2": port2,
                    "profile_id": profile_id,
                    "db_encrypted": True,
                    "fail_closed": True,
                    "persisted": True,
                }
            )
        )


def main() -> int:
    parser = argparse.ArgumentParser(description="Smoke-test the JOBN desktop sidecar.")
    parser.add_argument(
        "--bin",
        required=True,
        help="Path to jobn-api executable or command string (e.g. 'uv run --project apps/api python -m jobn_api.sidecar')",
    )
    args = parser.parse_args()
    cmd = parse_command(args.bin)
    run_smoke(cmd)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
