"""
Isolated FastAPI router for MISSION-17 Personal AI Career Agent.

Security boundaries:
- Requires the injected local session + unlocked SQLCipher gate on every route.
- Sets Cache-Control: no-store on all responses.
- Destructive deletes require explicit X-JOBN-Confirm values.
- Never auto-submits, never sends email, never auto-pulls models.
- Sanitized errors never leak SQL, paths, message bodies, or tokens.
"""

from collections.abc import Callable

from fastapi import APIRouter, Depends, Header, HTTPException, Response, status

from .career_agent_models import (
    CareerAgentMemory,
    CareerAgentMessage,
    CareerAgentStatus,
    CareerAgentThread,
    CreateMemoryRequest,
    CreateThreadRequest,
    SendMessageRequest,
    SendMessageResult,
    UpdateMemoryRequest,
    UpdateThreadRequest,
)
from .career_agent_repository import (
    CareerAgentConflictError,
    CareerAgentMemoryNotFoundError,
    CareerAgentThreadNotFoundError,
)
from .career_agent_sanitize import CareerAgentValidationError
from .career_agent_service import CareerAgentService
from .repository import NotFoundError
from .storage import StorageLockedError

_NO_STORE_HEADERS = {"Cache-Control": "no-store"}
DELETE_THREAD_CONFIRM = "delete-career-agent-thread"
DELETE_MEMORY_CONFIRM = "delete-career-agent-memory"
CLEAR_MEMORIES_CONFIRM = "clear-career-agent-memories"


def _http_error(status_code: int, code: str, message: str) -> HTTPException:
    return HTTPException(
        status_code=status_code,
        detail={"error": {"code": code, "message": message}},
        headers=_NO_STORE_HEADERS,
    )


def _safe_not_found_message(exc: NotFoundError) -> str:
    if isinstance(exc, CareerAgentMemoryNotFoundError):
        return "Career memory not found."
    if isinstance(exc, CareerAgentThreadNotFoundError):
        return "Career agent thread not found."
    lower = str(exc).lower()
    if "profile" in lower:
        return "Profile not found."
    if "memory" in lower:
        return "Career memory not found."
    if "thread" in lower:
        return "Career agent thread not found."
    return "Requested resource was not found."


def _map_domain_exception(exc: Exception) -> HTTPException:
    if isinstance(exc, HTTPException):
        return exc
    if isinstance(exc, StorageLockedError):
        return _http_error(
            status.HTTP_423_LOCKED,
            "storage_locked",
            "Encrypted storage is locked.",
        )
    if isinstance(exc, NotFoundError):
        return _http_error(
            status.HTTP_404_NOT_FOUND,
            "not_found",
            _safe_not_found_message(exc),
        )
    if isinstance(exc, CareerAgentConflictError):
        return _http_error(
            status.HTTP_409_CONFLICT,
            "memory_conflict",
            "A career memory with this category and key already exists.",
        )
    if isinstance(exc, CareerAgentValidationError):
        return _http_error(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "career_agent_validation_failed",
            "Career agent request failed validation.",
        )
    return _http_error(
        status.HTTP_500_INTERNAL_SERVER_ERROR,
        "internal_error",
        "Unable to process career agent request.",
    )


def create_career_agent_router(
    career_agent_service: CareerAgentService,
    require_storage: Callable,
) -> APIRouter:
    router = APIRouter(
        prefix="/api/v1",
        tags=["career-agent"],
        dependencies=[Depends(require_storage)],
    )

    @router.get(
        "/profiles/{profile_id}/career-agent/status",
        response_model=CareerAgentStatus,
    )
    async def career_agent_status(profile_id: str, response: Response) -> CareerAgentStatus:
        response.headers["Cache-Control"] = "no-store"
        try:
            return await career_agent_service.get_status(profile_id)
        except Exception as exc:
            raise _map_domain_exception(exc) from exc

    @router.get(
        "/profiles/{profile_id}/career-agent/threads",
        response_model=list[CareerAgentThread],
    )
    def list_threads(profile_id: str, response: Response) -> list[CareerAgentThread]:
        response.headers["Cache-Control"] = "no-store"
        try:
            return career_agent_service.list_threads(profile_id)
        except Exception as exc:
            raise _map_domain_exception(exc) from exc

    @router.post(
        "/profiles/{profile_id}/career-agent/threads",
        status_code=status.HTTP_201_CREATED,
        response_model=CareerAgentThread,
    )
    def create_thread(
        profile_id: str,
        request: CreateThreadRequest,
        response: Response,
    ) -> CareerAgentThread:
        response.headers["Cache-Control"] = "no-store"
        try:
            return career_agent_service.create_thread(profile_id, request)
        except Exception as exc:
            raise _map_domain_exception(exc) from exc

    @router.get(
        "/career-agent/threads/{thread_id}",
        response_model=CareerAgentThread,
    )
    def get_thread(thread_id: str, response: Response) -> CareerAgentThread:
        response.headers["Cache-Control"] = "no-store"
        try:
            return career_agent_service.get_thread(thread_id)
        except Exception as exc:
            raise _map_domain_exception(exc) from exc

    @router.patch(
        "/career-agent/threads/{thread_id}",
        response_model=CareerAgentThread,
    )
    def update_thread(
        thread_id: str,
        request: UpdateThreadRequest,
        response: Response,
    ) -> CareerAgentThread:
        response.headers["Cache-Control"] = "no-store"
        try:
            return career_agent_service.update_thread(thread_id, request)
        except Exception as exc:
            raise _map_domain_exception(exc) from exc

    @router.delete(
        "/career-agent/threads/{thread_id}",
        status_code=status.HTTP_204_NO_CONTENT,
    )
    def delete_thread(
        thread_id: str,
        x_jobn_confirm: str = Header(default=""),
    ) -> Response:
        if x_jobn_confirm != DELETE_THREAD_CONFIRM:
            raise _http_error(
                status.HTTP_400_BAD_REQUEST,
                "confirmation_required",
                f"explicit confirmation required: X-JOBN-Confirm: {DELETE_THREAD_CONFIRM}",
            )
        try:
            career_agent_service.delete_thread(thread_id)
        except Exception as exc:
            raise _map_domain_exception(exc) from exc
        return Response(
            status_code=status.HTTP_204_NO_CONTENT,
            headers={"Cache-Control": "no-store"},
        )

    @router.get(
        "/career-agent/threads/{thread_id}/messages",
        response_model=list[CareerAgentMessage],
    )
    def list_messages(thread_id: str, response: Response) -> list[CareerAgentMessage]:
        response.headers["Cache-Control"] = "no-store"
        try:
            return career_agent_service.list_messages(thread_id)
        except Exception as exc:
            raise _map_domain_exception(exc) from exc

    @router.post(
        "/career-agent/threads/{thread_id}/messages",
        status_code=status.HTTP_201_CREATED,
        response_model=SendMessageResult,
    )
    async def send_message(
        thread_id: str,
        request: SendMessageRequest,
        response: Response,
    ) -> SendMessageResult:
        response.headers["Cache-Control"] = "no-store"
        try:
            return await career_agent_service.send_message(thread_id, request)
        except Exception as exc:
            raise _map_domain_exception(exc) from exc

    @router.get(
        "/profiles/{profile_id}/career-agent/memories",
        response_model=list[CareerAgentMemory],
    )
    def list_memories(profile_id: str, response: Response) -> list[CareerAgentMemory]:
        response.headers["Cache-Control"] = "no-store"
        try:
            return career_agent_service.list_memories(profile_id)
        except Exception as exc:
            raise _map_domain_exception(exc) from exc

    @router.post(
        "/profiles/{profile_id}/career-agent/memories",
        status_code=status.HTTP_201_CREATED,
        response_model=CareerAgentMemory,
    )
    def create_memory(
        profile_id: str,
        request: CreateMemoryRequest,
        response: Response,
    ) -> CareerAgentMemory:
        response.headers["Cache-Control"] = "no-store"
        try:
            return career_agent_service.create_memory(profile_id, request)
        except Exception as exc:
            raise _map_domain_exception(exc) from exc

    @router.patch(
        "/career-agent/memories/{memory_id}",
        response_model=CareerAgentMemory,
    )
    def update_memory(
        memory_id: str,
        request: UpdateMemoryRequest,
        response: Response,
    ) -> CareerAgentMemory:
        response.headers["Cache-Control"] = "no-store"
        try:
            return career_agent_service.update_memory(memory_id, request)
        except Exception as exc:
            raise _map_domain_exception(exc) from exc

    @router.delete(
        "/career-agent/memories/{memory_id}",
        status_code=status.HTTP_204_NO_CONTENT,
    )
    def delete_memory(
        memory_id: str,
        x_jobn_confirm: str = Header(default=""),
    ) -> Response:
        if x_jobn_confirm != DELETE_MEMORY_CONFIRM:
            raise _http_error(
                status.HTTP_400_BAD_REQUEST,
                "confirmation_required",
                f"explicit confirmation required: X-JOBN-Confirm: {DELETE_MEMORY_CONFIRM}",
            )
        try:
            career_agent_service.delete_memory(memory_id)
        except Exception as exc:
            raise _map_domain_exception(exc) from exc
        return Response(
            status_code=status.HTTP_204_NO_CONTENT,
            headers={"Cache-Control": "no-store"},
        )

    @router.delete(
        "/profiles/{profile_id}/career-agent/memories",
        status_code=status.HTTP_204_NO_CONTENT,
    )
    def clear_memories(
        profile_id: str,
        x_jobn_confirm: str = Header(default=""),
    ) -> Response:
        if x_jobn_confirm != CLEAR_MEMORIES_CONFIRM:
            raise _http_error(
                status.HTTP_400_BAD_REQUEST,
                "confirmation_required",
                f"explicit confirmation required: X-JOBN-Confirm: {CLEAR_MEMORIES_CONFIRM}",
            )
        try:
            career_agent_service.clear_memories(profile_id)
        except Exception as exc:
            raise _map_domain_exception(exc) from exc
        return Response(
            status_code=status.HTTP_204_NO_CONTENT,
            headers={"Cache-Control": "no-store"},
        )

    return router
