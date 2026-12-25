import asyncio
import json
import os
from collections.abc import Callable
from typing import Any

import httpx
import pytest
from fastapi import FastAPI, Header, HTTPException, status
from fastapi.testclient import TestClient

from jobn_api import local_ai_runtime
from jobn_api.extraction import EXTRACTION_LOCK, extract_with_ollama
from jobn_api.local_ai_runtime import LOCAL_MODEL_LOCK, validate_loopback_ollama_url
from jobn_api.models import ProfileCreate
from jobn_api.ollama import OllamaClient
from jobn_api.ollama_runtime import (
    OllamaRuntimeService,
    PullRecord,
    hardware_recommendation,
    parse_pull_progress,
)
from jobn_api.ollama_runtime_router import create_ollama_runtime_router
from jobn_api.repository import Repository
from jobn_api.storage import EncryptedStorage

TEST_SESSION = "test-local-ai-session-token"
LOOPBACK = "http://127.0.0.1:11434"


@pytest.fixture(autouse=True)
def _reset_local_model_lock():
    if LOCAL_MODEL_LOCK.locked():
        LOCAL_MODEL_LOCK.release()
    LOCAL_MODEL_LOCK._loop = None
    yield
    if LOCAL_MODEL_LOCK.locked():
        LOCAL_MODEL_LOCK.release()
    LOCAL_MODEL_LOCK._loop = None


def _require_session(x_jobn_session: str = Header(default="")) -> None:
    if x_jobn_session != TEST_SESSION:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "invalid local session")


def _auth() -> dict[str, str]:
    return {"X-JOBN-Session": TEST_SESSION}


class RecordingTransport(httpx.AsyncBaseTransport):
    def __init__(self, handler: Callable[[httpx.Request], httpx.Response]):
        self.handler = handler
        self.requests: list[httpx.Request] = []

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return self.handler(request)


def _json_response(payload: dict[str, Any], status_code: int = 200) -> httpx.Response:
    return httpx.Response(status_code, json=payload)


def reachable_handler(
    *,
    models: list[str] | None = None,
    loaded: list[str] | None = None,
    version: str = "0.9.0",
    pull_lines: list[dict[str, Any]] | None = None,
    pull_status: int = 200,
) -> Callable[[httpx.Request], httpx.Response]:
    installed = models if models is not None else ["qwen3:1.7b"]
    running = loaded if loaded is not None else []
    lines = pull_lines or [
        {"status": "pulling manifest"},
        {"status": "downloading", "completed": 50, "total": 100},
        {"status": "success"},
    ]

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/api/version":
            return _json_response({"version": version})
        if path == "/api/tags":
            return _json_response({"models": [{"name": name} for name in installed]})
        if path == "/api/ps":
            return _json_response({"models": [{"name": name} for name in running]})
        if path == "/api/pull":
            body = "".join(json.dumps(item) + "\n" for item in lines).encode()
            return httpx.Response(pull_status, content=body)
        return httpx.Response(404, json={"error": "not found"})

    return handler


def unreachable_handler(request: httpx.Request) -> httpx.Response:
    raise httpx.ConnectError("connection refused", request=request)


def make_app(service: OllamaRuntimeService) -> FastAPI:
    app = FastAPI()
    app.include_router(create_ollama_runtime_router(service, _require_session))
    return app


def test_loopback_validator_accepts_localhost_and_rejects_remote():
    assert validate_loopback_ollama_url("http://127.0.0.1:11434") == LOOPBACK
    assert validate_loopback_ollama_url("http://localhost:11434/") == "http://localhost:11434"
    assert validate_loopback_ollama_url("http://[::1]:11434") == "http://[::1]:11434"
    for bad in (
        "https://127.0.0.1:11434",
        "http://192.168.1.10:11434",
        "http://example.com:11434",
        "http://user:pass@127.0.0.1:11434",
        "http://8.8.8.8:11434",
    ):
        with pytest.raises(ValueError):
            validate_loopback_ollama_url(bad)
        with pytest.raises(ValueError):
            OllamaClient(bad)
        with pytest.raises(ValueError):
            OllamaRuntimeService(bad)


def test_ollama_client_rejects_non_loopback_url():
    with pytest.raises(ValueError, match="loopback"):
        OllamaClient("http://10.0.0.8:11434")


@pytest.mark.asyncio
async def test_status_reports_reachable_ollama_models_and_guardrails(monkeypatch):
    transport = RecordingTransport(
        reachable_handler(models=["qwen3:1.7b"], loaded=["qwen3:1.7b"])
    )
    service = OllamaRuntimeService(LOOPBACK, transport=transport)
    monkeypatch.setattr(
        "jobn_api.ollama_runtime.psutil.virtual_memory",
        lambda: type("Mem", (), {"total": 8 * 2**30, "available": 4 * 2**30})(),
    )
    payload = await service.status()
    assert payload["ollama"]["reachable"] is True
    assert payload["ollama"]["version"] == "0.9.0"
    assert payload["required_models"] == [
        {"name": "qwen3:1.7b", "present": True, "role": "generation"},
        {"name": "nomic-embed-text:latest", "present": False, "role": "embedding"},
    ]
    assert payload["loaded_models"][0]["name"] == "qwen3:1.7b"
    assert payload["guardrails"] == {"sequential": True, "keep_alive": 0, "auto_pull": False}
    assert payload["deterministic_fallback_available"] is True
    assert payload["recommendation"]["profile"] == "sequential_8gb"
    assert all(request.url.path != "/api/pull" for request in transport.requests)


@pytest.mark.asyncio
async def test_status_reports_unreachable_ollama_without_pulling():
    transport = RecordingTransport(unreachable_handler)
    service = OllamaRuntimeService(LOOPBACK, transport=transport)
    payload = await service.status()
    assert payload["ollama"]["reachable"] is False
    assert payload["installed_models"] == []
    assert payload["required_models"][0]["present"] is False
    assert payload["deterministic_fallback_available"] is True
    assert all(request.url.path != "/api/pull" for request in transport.requests)


def test_ram_recommendation_defaults_to_sequential_8gb_and_falls_back_when_tight():
    sequential = hardware_recommendation(8.0, 3.5)
    assert sequential["profile"] == "sequential_8gb"
    assert sequential["models"] == ["qwen3:1.7b", "nomic-embed-text:latest"]
    tight = hardware_recommendation(8.0, 1.2)
    assert tight["profile"] == "deterministic"
    assert tight["models"] == []
    low_total = hardware_recommendation(4.0, 3.0)
    assert low_total["profile"] == "deterministic"


def test_install_guidance_is_text_only_and_never_auto_installs():
    service = OllamaRuntimeService(LOOPBACK, transport=RecordingTransport(unreachable_handler))
    guidance = service.install_guidance()
    assert guidance["auto_install"] is False
    assert guidance["auto_pull"] is False
    assert guidance["official_url"] == "https://ollama.com/download"
    assert guidance["approved_models"] == ["qwen3:1.7b", "nomic-embed-text:latest"]
    assert any("never pulls models automatically" in step for step in guidance["steps"])


def test_ndjson_progress_parser_updates_bytes_and_percent():
    record = PullRecord(pull_id="abc", model="qwen3:1.7b")
    parse_pull_progress({"status": "downloading", "completed": 25, "total": 100}, record)
    assert record.status_text == "downloading"
    assert record.completed_bytes == 25
    assert record.total_bytes == 100
    assert record.percent == 25.0
    parse_pull_progress({"status": "success"}, record)
    assert record.status_text == "success"


def test_read_endpoints_require_session_and_never_call_pull():
    transport = RecordingTransport(reachable_handler())
    service = OllamaRuntimeService(LOOPBACK, transport=transport)
    with TestClient(make_app(service)) as client:
        assert client.get("/api/v1/local-ai/status").status_code == 401
        assert client.get("/api/v1/local-ai/install-guidance").status_code == 401
        status_response = client.get("/api/v1/local-ai/status", headers=_auth())
        guidance_response = client.get("/api/v1/local-ai/install-guidance", headers=_auth())
        assert status_response.status_code == 200
        assert guidance_response.status_code == 200
        assert status_response.headers["Cache-Control"] == "no-store"
        assert all(request.url.path != "/api/pull" for request in transport.requests)


def test_disallowed_model_returns_422_and_does_not_pull():
    transport = RecordingTransport(reachable_handler())
    service = OllamaRuntimeService(LOOPBACK, transport=transport)
    with TestClient(make_app(service)) as client:
        response = client.post(
            "/api/v1/local-ai/pulls",
            headers=_auth(),
            json={"model": "llama3:70b"},
        )
        assert response.status_code == 422
        assert response.json()["error"]["code"] == "disallowed_model"
        assert all(request.url.path != "/api/pull" for request in transport.requests)


def test_pull_returns_503_when_ollama_is_unreachable():
    transport = RecordingTransport(unreachable_handler)
    service = OllamaRuntimeService(LOOPBACK, transport=transport)
    with TestClient(make_app(service)) as client:
        response = client.post(
            "/api/v1/local-ai/pulls",
            headers=_auth(),
            json={"model": "qwen3:1.7b"},
        )
        assert response.status_code == 503
        assert response.json()["error"]["code"] == "ollama_unreachable"


@pytest.mark.asyncio
async def test_explicit_pull_parses_ndjson_progress_and_releases_lock():
    transport = RecordingTransport(reachable_handler())
    service = OllamaRuntimeService(LOOPBACK, transport=transport)
    started = await service.start_pull("nomic-embed-text:latest")
    assert started["model"] == "nomic-embed-text:latest"
    assert started["state"] in {"queued", "pulling"}
    record_task = service._pulls[started["pull_id"]].task
    assert record_task is not None
    await record_task
    snapshot = service.get_pull(started["pull_id"])
    assert snapshot["state"] == "succeeded"
    assert snapshot["percent"] == 100.0
    assert snapshot["completed_bytes"] == 50
    assert snapshot["total_bytes"] == 100
    assert LOCAL_MODEL_LOCK.locked() is False
    assert any(request.url.path == "/api/pull" for request in transport.requests)


@pytest.mark.asyncio
async def test_second_pull_returns_409_while_lock_is_held():
    gate = asyncio.Event()

    async def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/pull":
            await gate.wait()
            body = b'{"status":"success"}\n'
            return httpx.Response(200, content=body)
        return reachable_handler()(request)

    transport = httpx.MockTransport(handler)
    service = OllamaRuntimeService(LOOPBACK, transport=transport)
    first = await service.start_pull("qwen3:1.7b")
    with pytest.raises(Exception) as exc_info:
        await service.start_pull("nomic-embed-text:latest")
    assert getattr(exc_info.value, "status_code", None) == 409
    gate.set()
    task = service._pulls[first["pull_id"]].task
    assert task is not None
    await task


@pytest.mark.asyncio
async def test_pull_returns_409_when_inference_holds_local_model_lock():
    transport = RecordingTransport(reachable_handler())
    service = OllamaRuntimeService(LOOPBACK, transport=transport)
    await LOCAL_MODEL_LOCK.acquire()
    try:
        with pytest.raises(Exception) as exc_info:
            await service.start_pull("qwen3:1.7b")
        assert getattr(exc_info.value, "status_code", None) == 409
        assert all(request.url.path != "/api/pull" for request in transport.requests)
    finally:
        LOCAL_MODEL_LOCK.release()


@pytest.mark.asyncio
async def test_cancel_stops_in_flight_pull_and_closes_upstream():
    started = asyncio.Event()
    release = asyncio.Event()

    async def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path != "/api/pull":
            return reachable_handler()(request)

        async def stream():
            yield b'{"status":"pulling manifest"}\n'
            started.set()
            await release.wait()
            yield b'{"status":"success"}\n'

        return httpx.Response(200, content=stream())

    service = OllamaRuntimeService(LOOPBACK, transport=httpx.MockTransport(handler))
    pull = await service.start_pull("qwen3:1.7b")
    await started.wait()
    cancelled = await service.cancel_pull(pull["pull_id"])
    assert cancelled["state"] == "cancelled"
    release.set()
    assert LOCAL_MODEL_LOCK.locked() is False


def test_http_pull_progress_and_cancel_endpoints():
    transport = RecordingTransport(reachable_handler())
    service = OllamaRuntimeService(LOOPBACK, transport=transport)
    with TestClient(make_app(service)) as client:
        started = client.post(
            "/api/v1/local-ai/pulls",
            headers=_auth(),
            json={"model": "qwen3:1.7b"},
        )
        assert started.status_code == 202
        pull_id = started.json()["pull_id"]
        snapshot = None
        for _ in range(20):
            snapshot = client.get(f"/api/v1/local-ai/pulls/{pull_id}", headers=_auth())
            assert snapshot.status_code == 200
            if snapshot.json()["state"] in {"succeeded", "failed", "cancelled"}:
                break
        assert snapshot is not None
        assert snapshot.json()["state"] == "succeeded"
        missing = client.get("/api/v1/local-ai/pulls/does-not-exist", headers=_auth())
        assert missing.status_code in {404, 422}


class FakeOllama:
    def __init__(self):
        self.started = asyncio.Event()
        self.release = asyncio.Event()
        self.unloaded = False

    async def available(self):
        return True

    async def models(self):
        return ["qwen3:1.7b"]

    async def infer(self, _model, _prompt, *, json_mode=False):
        assert json_mode is True
        self.started.set()
        await self.release.wait()
        return {
            "response": (
                '{"facts":[{"fact_type":"employment","value":{"employer":"Example Labs"},'
                '"source_excerpt":"worked at Example Labs","source_locator":"line:1"}]}'
            )
        }

    async def unload(self, _model):
        self.unloaded = True


def _repository(tmp_path):
    storage = EncryptedStorage(tmp_path)
    storage.unlock()
    repository = Repository(storage)
    profile = repository.create_profile(ProfileCreate(name="Ada", email="ada@example.com"))
    resume = repository.create_resume(
        profile.id,
        "resume.docx",
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        "hash",
        b"encrypted-at-rest",
        "Ada Example worked at Example Labs.",
        True,
    )
    return repository, profile, resume


@pytest.mark.asyncio
async def test_extraction_uses_shared_local_model_lock(tmp_path):
    assert EXTRACTION_LOCK is LOCAL_MODEL_LOCK
    assert local_ai_runtime.LOCAL_MODEL_LOCK is LOCAL_MODEL_LOCK
    repository, profile, resume = _repository(tmp_path)
    client = FakeOllama()
    task = asyncio.create_task(
        extract_with_ollama(
            repository,
            client,
            profile.id,
            resume.id,
            resume.extracted_text,
            "qwen3:1.7b",
        )
    )
    await client.started.wait()
    assert LOCAL_MODEL_LOCK.locked() is True
    service = OllamaRuntimeService(LOOPBACK, transport=RecordingTransport(reachable_handler()))
    with pytest.raises(Exception) as exc_info:
        await service.start_pull("qwen3:1.7b")
    assert getattr(exc_info.value, "status_code", None) == 409
    client.release.set()
    created = await task
    assert created
    assert client.unloaded is True
    assert LOCAL_MODEL_LOCK.locked() is False


def test_main_app_local_ai_routes_require_session_and_work_when_storage_locked(tmp_path, monkeypatch):
    from jobn_api import main

    encrypted_storage = EncryptedStorage(tmp_path)
    monkeypatch.setattr(main, "storage", encrypted_storage)
    transport = RecordingTransport(unreachable_handler)
    monkeypatch.setattr(main.ollama_runtime, "transport", transport)
    with TestClient(main.app) as client:
        assert client.get("/api/v1/local-ai/status").status_code == 401
        session = client.get("/api/session").json()["token"]
        headers = {"X-JOBN-Session": session}
        client.post("/api/v1/storage/lock", headers=headers)
        locked_status = client.get("/api/v1/local-ai/status", headers=headers)
        assert locked_status.status_code == 200
        assert locked_status.json()["deterministic_fallback_available"] is True
        guidance = client.get("/api/v1/local-ai/install-guidance", headers=headers)
        assert guidance.status_code == 200
        assert all(request.url.path != "/api/pull" for request in transport.requests)
        paths = main.app.openapi()["paths"]
        for path in (
            "/api/v1/local-ai/status",
            "/api/v1/local-ai/install-guidance",
            "/api/v1/local-ai/pulls",
            "/api/v1/local-ai/pulls/{pull_id}",
            "/api/v1/local-ai/pulls/{pull_id}/cancel",
        ):
            assert path in paths


@pytest.mark.integration
@pytest.mark.skipif(os.getenv("RUN_OLLAMA_INTEGRATION") != "1", reason="live Ollama opt-in")
@pytest.mark.asyncio
async def test_live_local_ai_status_opt_in():
    service = OllamaRuntimeService(os.getenv("OLLAMA_URL", LOOPBACK))
    payload = await service.status()
    assert payload["guardrails"]["auto_pull"] is False
    assert payload["deterministic_fallback_available"] is True
    if payload["ollama"]["reachable"]:
        assert isinstance(payload["installed_models"], list)
        assert payload["ollama"]["base_url"].startswith("http://")
