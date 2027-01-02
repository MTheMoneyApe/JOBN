"""Routes for the local deterministic mock interview simulator."""

from collections.abc import Callable
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status

from .mock_interview_service import (
    MockAnswerRequest,
    MockInterviewConflictError,
    MockInterviewCreate,
    MockInterviewService,
    MockSession,
    MockSessionSummary,
)

ProfileScope = Annotated[str | None, Query(min_length=1, max_length=128)]


def _no_store(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store"


def create_mock_interview_router(
    get_service: Callable[[], MockInterviewService],
    require_storage: Callable[..., None],
) -> APIRouter:
    router = APIRouter(
        prefix="/api/v1", dependencies=[Depends(require_storage), Depends(_no_store)]
    )

    @router.post(
        "/applications/{application_id}/mock-interviews",
        response_model=MockSession,
        status_code=status.HTTP_201_CREATED,
    )
    def create_mock_interview(application_id: str, request: MockInterviewCreate | None = None):
        return get_service().create(application_id, request or MockInterviewCreate())

    @router.get(
        "/applications/{application_id}/mock-interviews",
        response_model=list[MockSessionSummary],
    )
    def list_mock_interviews(application_id: str, profile_id: ProfileScope = None):
        return get_service().list_for_application(application_id, profile_id)

    @router.get("/mock-interviews/{session_id}", response_model=MockSession)
    def get_mock_interview(session_id: str, profile_id: ProfileScope = None):
        return get_service().get(session_id, profile_id)

    @router.post(
        "/mock-interviews/{session_id}/turns/{turn_index}/answer",
        response_model=MockSession,
    )
    def answer_mock_turn(session_id: str, turn_index: int, request: MockAnswerRequest):
        try:
            return get_service().answer(session_id, turn_index, request)
        except MockInterviewConflictError as exc:
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                detail={"error": {"code": "turn_not_current", "message": str(exc)}},
                headers={"Cache-Control": "no-store"},
            ) from exc

    return router
