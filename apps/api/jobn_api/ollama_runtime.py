"""Local Ollama runtime management for MISSION-10.

Detects a loopback Ollama daemon, reports installed/loaded models and host RAM,
recommends the 8 GB sequential profile, and performs explicit user-triggered
model pulls. Status and guidance never call `/api/pull`. Pulls serialize on
``LOCAL_MODEL_LOCK`` with local inference and keep ``auto_pull`` disabled.
"""

from __future__ import annotations

import asyncio
import json
import uuid
from dataclasses import dataclass, field
from typing import Any, Literal

import httpx
import psutil

from .local_ai_runtime import (
    APPROVED_PULL_MODELS,
    LOCAL_MODEL_LOCK,
    MIN_AVAILABLE_RAM_GIB_FOR_LOCAL_MODELS,
    MIN_TOTAL_RAM_GIB_FOR_LOCAL_MODELS,
    OFFICIAL_OLLAMA_DOWNLOAD_URL,
    REQUIRED_MODEL_ROLES,
    validate_loopback_ollama_url,
)

PullState = Literal["queued", "pulling", "succeeded", "failed", "cancelled"]

VERSION_TIMEOUT_SECONDS = 5.0
TAGS_TIMEOUT_SECONDS = 5.0
PS_TIMEOUT_SECONDS = 5.0
PULL_TIMEOUT_SECONDS = 60.0 * 30


class OllamaRuntimeError(RuntimeError):
    def __init__(self, message: str, *, code: str, status_code: int):
        super().__init__(message)
        self.code = code
        self.status_code = status_code


class DisallowedModelError(OllamaRuntimeError):
    def __init__(self, model: str):
        super().__init__(
            f"Model is not on the JOBN allowlist: {model}",
            code="disallowed_model",
            status_code=422,
        )


class LocalModelBusyError(OllamaRuntimeError):
    def __init__(self):
        super().__init__(
            "Local AI is busy with another pull or inference request",
            code="local_model_busy",
            status_code=409,
        )


class OllamaUnreachableError(OllamaRuntimeError):
    def __init__(self):
        super().__init__(
            "Ollama is unreachable on the loopback interface",
            code="ollama_unreachable",
            status_code=503,
        )


class PullNotFoundError(OllamaRuntimeError):
    def __init__(self, pull_id: str):
        super().__init__(
            f"Unknown pull_id: {pull_id}",
            code="pull_not_found",
            status_code=404,
        )


@dataclass
class PullRecord:
    pull_id: str
    model: str
    state: PullState = "queued"
    status_text: str = "queued"
    completed_bytes: int = 0
    total_bytes: int = 0
    percent: float | None = None
    error: str | None = None
    cancel_requested: bool = False
    task: asyncio.Task[None] | None = field(default=None, repr=False)
    response: httpx.Response | None = field(default=None, repr=False)

    def snapshot(self) -> dict[str, Any]:
        return {
            "pull_id": self.pull_id,
            "model": self.model,
            "state": self.state,
            "status_text": self.status_text,
            "completed_bytes": self.completed_bytes,
            "total_bytes": self.total_bytes,
            "percent": self.percent,
            "error": self.error,
        }


def hardware_recommendation(ram_total_gib: float, ram_available_gib: float) -> dict[str, Any]:
    if (
        ram_total_gib < MIN_TOTAL_RAM_GIB_FOR_LOCAL_MODELS
        or ram_available_gib < MIN_AVAILABLE_RAM_GIB_FOR_LOCAL_MODELS
    ):
        return {
            "profile": "deterministic",
            "models": [],
            "reason": (
                "Available memory is too tight for local models. JOBN continues with "
                "deterministic extraction, matching, and document generation."
            ),
        }
    return {
        "profile": "sequential_8gb",
        "models": list(APPROVED_PULL_MODELS),
        "reason": (
            "Default sequential profile for 8 GB RAM: qwen3:1.7b and "
            "nomic-embed-text:latest, one local model at a time, keep_alive 0, "
            "and no automatic downloads."
        ),
    }


def parse_pull_progress(event: dict[str, Any], record: PullRecord) -> None:
    status_text = event.get("status")
    if isinstance(status_text, str) and status_text.strip():
        record.status_text = status_text.strip()[:300]
    completed = event.get("completed")
    total = event.get("total")
    if isinstance(completed, int) and completed >= 0:
        record.completed_bytes = completed
    if isinstance(total, int) and total >= 0:
        record.total_bytes = total
    if record.total_bytes > 0:
        record.percent = round(min(100.0, (record.completed_bytes / record.total_bytes) * 100), 1)
    error = event.get("error")
    if isinstance(error, str) and error.strip():
        record.error = error.strip()[:300]
        record.state = "failed"


class OllamaRuntimeService:
    def __init__(
        self,
        base_url: str,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ):
        self.base_url = validate_loopback_ollama_url(base_url)
        self.transport = transport
        self._pulls: dict[str, PullRecord] = {}
        self._active_pull_id: str | None = None
        self._start_lock = asyncio.Lock()
        self._holds_runtime_lock = False

    def _client(self, timeout: float) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            timeout=timeout,
            transport=self.transport,
            follow_redirects=False,
        )

    async def _get_json(self, path: str, timeout: float) -> dict[str, Any] | None:
        try:
            async with self._client(timeout) as client:
                response = await client.get(f"{self.base_url}{path}")
                response.raise_for_status()
                payload = response.json()
        except (httpx.HTTPError, OSError, ValueError, json.JSONDecodeError):
            return None
        return payload if isinstance(payload, dict) else None

    async def reachable(self) -> bool:
        payload = await self._get_json("/api/version", VERSION_TIMEOUT_SECONDS)
        if payload is not None:
            return True
        tags = await self._get_json("/api/tags", TAGS_TIMEOUT_SECONDS)
        return tags is not None

    def install_guidance(self) -> dict[str, Any]:
        return {
            "auto_install": False,
            "auto_pull": False,
            "official_url": OFFICIAL_OLLAMA_DOWNLOAD_URL,
            "listen_address": "127.0.0.1:11434",
            "approved_models": list(APPROVED_PULL_MODELS),
            "steps": [
                f"Open {OFFICIAL_OLLAMA_DOWNLOAD_URL} and install Ollama on this computer.",
                "Start Ollama and confirm it listens only on 127.0.0.1:11434.",
                "Return to JOBN and use Download on each approved model. JOBN never pulls models automatically.",
                "If you skip Ollama, JOBN keeps working with deterministic local fallbacks.",
            ],
            "notes": (
                "JOBN never runs an installer and never downloads models on startup or status checks. "
                "Model pulls happen only after an explicit Download click."
            ),
        }

    async def status(self) -> dict[str, Any]:
        memory = psutil.virtual_memory()
        ram_total_gib = round(memory.total / 2**30, 1)
        ram_available_gib = round(memory.available / 2**30, 1)

        version_payload = await self._get_json("/api/version", VERSION_TIMEOUT_SECONDS)
        tags_payload = await self._get_json("/api/tags", TAGS_TIMEOUT_SECONDS)
        ps_payload = await self._get_json("/api/ps", PS_TIMEOUT_SECONDS)
        reachable = version_payload is not None or tags_payload is not None

        installed: list[str] = []
        if tags_payload is not None:
            for item in tags_payload.get("models", []):
                if isinstance(item, dict) and isinstance(item.get("name"), str):
                    installed.append(item["name"])

        loaded: list[dict[str, Any]] = []
        if ps_payload is not None:
            for item in ps_payload.get("models", []):
                if not isinstance(item, dict):
                    continue
                name = item.get("name") or item.get("model")
                if isinstance(name, str):
                    loaded.append(
                        {
                            "name": name,
                            "size": item.get("size"),
                            "digest": item.get("digest"),
                        }
                    )

        required_models = [
            {
                "name": name,
                "present": name in installed,
                "role": REQUIRED_MODEL_ROLES[name],
            }
            for name in APPROVED_PULL_MODELS
        ]
        active_pull = None
        if self._active_pull_id and self._active_pull_id in self._pulls:
            active_pull = self._pulls[self._active_pull_id].snapshot()

        return {
            "ollama": {
                "reachable": reachable,
                "version": (
                    version_payload.get("version")
                    if isinstance(version_payload, dict)
                    and isinstance(version_payload.get("version"), str)
                    else None
                ),
                "base_url": self.base_url,
            },
            "installed_models": installed,
            "required_models": required_models,
            "loaded_models": loaded,
            "hardware": {
                "ram_total_gib": ram_total_gib,
                "ram_available_gib": ram_available_gib,
            },
            "recommendation": hardware_recommendation(ram_total_gib, ram_available_gib),
            "guardrails": {
                "sequential": True,
                "keep_alive": 0,
                "auto_pull": False,
            },
            "deterministic_fallback_available": True,
            "active_pull": active_pull,
        }

    def get_pull(self, pull_id: str) -> dict[str, Any]:
        record = self._pulls.get(pull_id)
        if record is None:
            raise PullNotFoundError(pull_id)
        return record.snapshot()

    async def start_pull(self, model: str) -> dict[str, Any]:
        if model not in APPROVED_PULL_MODELS:
            raise DisallowedModelError(model)
        async with self._start_lock:
            if self._active_pull_id is not None:
                active = self._pulls.get(self._active_pull_id)
                if active is not None and active.state in {"queued", "pulling"}:
                    raise LocalModelBusyError()
            if LOCAL_MODEL_LOCK.locked() or self._holds_runtime_lock:
                raise LocalModelBusyError()
            await LOCAL_MODEL_LOCK.acquire()
            self._holds_runtime_lock = True
            if not await self.reachable():
                self._release_runtime_lock()
                raise OllamaUnreachableError()
            pull_id = uuid.uuid4().hex
            record = PullRecord(pull_id=pull_id, model=model, state="queued", status_text="queued")
            self._pulls[pull_id] = record
            self._active_pull_id = pull_id
            record.task = asyncio.create_task(self._run_pull(record), name=f"ollama-pull-{pull_id}")
            return {"pull_id": pull_id, "model": model, "state": record.state}

    async def cancel_pull(self, pull_id: str) -> dict[str, Any]:
        record = self._pulls.get(pull_id)
        if record is None:
            raise PullNotFoundError(pull_id)
        if record.state in {"succeeded", "failed", "cancelled"}:
            return record.snapshot()
        record.cancel_requested = True
        record.status_text = "cancelling"
        response = record.response
        if response is not None:
            await response.aclose()
        task = record.task
        if task is not None and not task.done():
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
        if record.state not in {"succeeded", "failed"}:
            record.state = "cancelled"
            record.status_text = "cancelled"
        return record.snapshot()

    def _release_runtime_lock(self) -> None:
        if self._holds_runtime_lock and LOCAL_MODEL_LOCK.locked():
            LOCAL_MODEL_LOCK.release()
        self._holds_runtime_lock = False

    async def _run_pull(self, record: PullRecord) -> None:
        record.state = "pulling"
        record.status_text = "starting pull"
        try:
            timeout = httpx.Timeout(PULL_TIMEOUT_SECONDS, connect=VERSION_TIMEOUT_SECONDS)
            async with (
                httpx.AsyncClient(
                    timeout=timeout,
                    transport=self.transport,
                    follow_redirects=False,
                ) as client,
                client.stream(
                    "POST",
                    f"{self.base_url}/api/pull",
                    json={"model": record.model, "name": record.model, "stream": True},
                ) as response,
            ):
                record.response = response
                if response.status_code >= 400:
                    record.state = "failed"
                    record.error = f"Ollama pull failed with HTTP {response.status_code}"
                    record.status_text = "failed"
                    return
                async for line in response.aiter_lines():
                    if record.cancel_requested:
                        record.state = "cancelled"
                        record.status_text = "cancelled"
                        return
                    if not line.strip():
                        continue
                    try:
                        event = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    if isinstance(event, dict):
                        parse_pull_progress(event, record)
                        if record.state == "failed":
                            return
                        if record.status_text == "success":
                            record.state = "succeeded"
                            record.percent = 100.0
                            return
                if record.cancel_requested:
                    record.state = "cancelled"
                    record.status_text = "cancelled"
                elif record.state == "pulling":
                    if record.error:
                        record.state = "failed"
                    else:
                        record.state = "succeeded"
                        record.status_text = record.status_text or "success"
                        record.percent = 100.0 if record.percent is None else record.percent
        except asyncio.CancelledError:
            record.state = "cancelled"
            record.status_text = "cancelled"
            raise
        except (httpx.HTTPError, OSError) as exc:
            if record.cancel_requested:
                record.state = "cancelled"
                record.status_text = "cancelled"
            else:
                record.state = "failed"
                record.status_text = "failed"
                record.error = "Ollama pull failed"
                _ = exc
        finally:
            record.response = None
            if self._active_pull_id == record.pull_id:
                self._active_pull_id = None
            self._release_runtime_lock()
