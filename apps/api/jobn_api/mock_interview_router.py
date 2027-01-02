"""Routes for the local deterministic mock interview simulator."""

from collections.abc import Callable
from contextlib import contextmanager
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status

from .mock_interview_call import (
    MAX_CALL_REQUEST_BYTES,
    MockCallResult,
    MockCallStatus,
    MockInterviewCallService,
    parse_call_request,
)
from .mock_interview_service import (
    MockAnswerRequest,
    MockInterviewConflictError,
    MockInterviewCreate,
    MockInterviewService,
    MockSession,
    MockSessionSummary,
)
from .mock_interview_tts import (
    MockAudioRequest,
    MockInterviewTtsError,
    MockInterviewTtsService,
    MockTtsStatus,
)

ProfileScope = Annotated[str | None, Query(min_length=1, max_length=128)]


def _no_store(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store"


@contextmanager
def _tts_errors():
    try:
        yield
    except MockInterviewTtsError as exc:
        raise HTTPException(
            exc.status_code,
            detail={"error": {"code": exc.code, "message": str(exc)}},
            headers={"Cache-Control": "no-store"},
        ) from None


def create_mock_interview_router(
    get_service: Callable[[], MockInterviewService],
    require_storage: Callable[..., None],
    get_tts_service: Callable[[], MockInterviewTtsService] | None = None,
    get_call_service: Callable[[], MockInterviewCallService] | None = None,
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

    def tts() -> MockInterviewTtsService:
        return get_tts_service() if get_tts_service else MockInterviewTtsService(get_service())

    # Declared before the session route so it is not read as a session ID.
    @router.get("/mock-interviews/tts-status", response_model=MockTtsStatus)
    def get_mock_tts_status(profile_id: ProfileScope = None):
        return tts().status(profile_id)

    @router.post(
        "/mock-interviews/{session_id}/turns/{turn_index}/audio",
        response_class=Response,
        responses={200: {"content": {"audio/mpeg": {}}}},
    )
    async def synthesize_mock_turn_audio(
        session_id: str,
        turn_index: int,
        request: MockAudioRequest | None = None,
        profile_id: ProfileScope = None,
    ):
        with _tts_errors():
            audio = await tts().synthesize(
                session_id, turn_index, request or MockAudioRequest(), profile_id
            )
        return Response(
            content=audio, media_type="audio/mpeg", headers={"Cache-Control": "no-store"}
        )

    def calls() -> MockInterviewCallService:
        return get_call_service() if get_call_service else MockInterviewCallService(get_service())

    @router.get("/mock-interviews/call-status", response_model=MockCallStatus)
    def get_mock_call_status(profile_id: ProfileScope = None):
        return calls().status(profile_id)

    @router.post(
        "/mock-interviews/{session_id}/turns/{turn_index}/call", response_model=MockCallResult
    )
    async def call_mock_turn(
        session_id: str, turn_index: int, request: Request, profile_id: ProfileScope = None
    ):
        # Parsed by hand so validation errors can never echo the phone number.
        body = bytearray()
        async for chunk in request.stream():
            body.extend(chunk)
            if len(body) > MAX_CALL_REQUEST_BYTES:
                break
        with _tts_errors():
            return await calls().call(
                session_id, turn_index, parse_call_request(bytes(body)), profile_id
            )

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
