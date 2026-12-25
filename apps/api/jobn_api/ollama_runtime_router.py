"""Authenticated MISSION-10 local AI runtime routes.

These endpoints require the local session header and remain usable when
encrypted storage is locked. They never auto-pull models.
"""

from collections.abc import Callable
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Path, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from .ollama_runtime import OllamaRuntimeError, OllamaRuntimeService

_NO_STORE_HEADERS = {"Cache-Control": "no-store"}


class PullModelRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    model: str = Field(min_length=1, max_length=120)


def _error_response(exc: OllamaRuntimeError) -> JSONResponse:
    return JSONResponse(
        status_code=exc.status_code,
        content={"error": {"code": exc.code, "message": str(exc)}},
        headers=_NO_STORE_HEADERS,
    )


def create_ollama_runtime_router(
    runtime: OllamaRuntimeService,
    require_session: Callable,
) -> APIRouter:
    router = APIRouter(
        prefix="/api/v1/local-ai",
        tags=["local-ai-runtime"],
        dependencies=[Depends(require_session)],
    )

    @router.get("/status")
    async def local_ai_status() -> JSONResponse:
        payload = await runtime.status()
        return JSONResponse(content=payload, headers=_NO_STORE_HEADERS)

    @router.get("/install-guidance")
    def local_ai_install_guidance() -> JSONResponse:
        return JSONResponse(content=runtime.install_guidance(), headers=_NO_STORE_HEADERS)

    @router.post("/pulls", status_code=status.HTTP_202_ACCEPTED)
    async def start_local_ai_pull(request: PullModelRequest) -> JSONResponse:
        try:
            payload = await runtime.start_pull(request.model)
        except OllamaRuntimeError as exc:
            return _error_response(exc)
        return JSONResponse(
            status_code=status.HTTP_202_ACCEPTED,
            content=payload,
            headers=_NO_STORE_HEADERS,
        )

    @router.get("/pulls/{pull_id}")
    def local_ai_pull_status(
        pull_id: Annotated[str, Path(min_length=8, max_length=64)],
    ) -> JSONResponse:
        try:
            payload = runtime.get_pull(pull_id)
        except OllamaRuntimeError as exc:
            return _error_response(exc)
        return JSONResponse(content=payload, headers=_NO_STORE_HEADERS)

    @router.post("/pulls/{pull_id}/cancel")
    async def cancel_local_ai_pull(
        pull_id: Annotated[str, Path(min_length=8, max_length=64)],
    ) -> JSONResponse:
        try:
            payload = await runtime.cancel_pull(pull_id)
        except OllamaRuntimeError as exc:
            return _error_response(exc)
        return JSONResponse(content=payload, headers=_NO_STORE_HEADERS)

    return router


# Keep a typed alias for OpenAPI/readability in tests.
LocalAiStatusPayload = dict[str, Any]
