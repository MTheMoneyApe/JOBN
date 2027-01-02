"""Profile-scoped checkbox rules and daily quest routes."""

from collections.abc import Callable

from fastapi import APIRouter, Depends, HTTPException, status

from .quest_service import (
    CheckboxRuleResponse,
    CheckboxRuleUpdate,
    QuestCompleteRequest,
    QuestConflictError,
    QuestError,
    QuestService,
    QuestsTodayResponse,
)
from .repository import NotFoundError

_NO_STORE = {"Cache-Control": "no-store"}


def _http_error(status_code: int, code: str, message: str) -> HTTPException:
    return HTTPException(
        status_code=status_code,
        detail={"error": {"code": code, "message": message}},
        headers=_NO_STORE,
    )


def create_quest_router(
    get_quest_service: Callable[[], QuestService],
    require_storage: Callable[..., None],
) -> APIRouter:
    router = APIRouter(prefix="/api/v1", dependencies=[Depends(require_storage)])

    @router.get(
        "/profiles/{profile_id}/checkbox-rules",
        response_model=list[CheckboxRuleResponse],
    )
    def list_checkbox_rules(profile_id: str):
        try:
            return get_quest_service().list_checkbox_rules(profile_id)
        except NotFoundError as exc:
            raise _http_error(status.HTTP_404_NOT_FOUND, "not_found", str(exc)) from exc

    @router.put(
        "/profiles/{profile_id}/checkbox-rules/{field_pattern}",
        response_model=CheckboxRuleResponse,
    )
    def put_checkbox_rule(profile_id: str, field_pattern: str, update: CheckboxRuleUpdate):
        try:
            return get_quest_service().put_checkbox_rule(profile_id, field_pattern, update)
        except NotFoundError as exc:
            raise _http_error(status.HTTP_404_NOT_FOUND, "not_found", str(exc)) from exc
        except QuestError as exc:
            raise _http_error(
                status.HTTP_422_UNPROCESSABLE_CONTENT, "invalid_rule", str(exc)
            ) from exc

    @router.get(
        "/profiles/{profile_id}/quests/today",
        response_model=QuestsTodayResponse,
    )
    def quests_today(profile_id: str):
        try:
            return get_quest_service().quests_today(profile_id)
        except NotFoundError as exc:
            raise _http_error(status.HTTP_404_NOT_FOUND, "not_found", str(exc)) from exc

    @router.post(
        "/profiles/{profile_id}/quests/{quest_id}/complete",
        response_model=QuestsTodayResponse,
    )
    def complete_quest(profile_id: str, quest_id: str, request: QuestCompleteRequest):
        try:
            return get_quest_service().complete_quest(profile_id, quest_id, request)
        except NotFoundError as exc:
            raise _http_error(status.HTTP_404_NOT_FOUND, "not_found", str(exc)) from exc
        except QuestConflictError as exc:
            raise _http_error(status.HTTP_409_CONFLICT, "quest_conflict", str(exc)) from exc
        except QuestError as exc:
            raise _http_error(
                status.HTTP_422_UNPROCESSABLE_CONTENT, "invalid_quest", str(exc)
            ) from exc

    @router.post(
        "/profiles/{profile_id}/quests/{quest_id}/skip",
        response_model=QuestsTodayResponse,
    )
    def skip_quest(profile_id: str, quest_id: str):
        try:
            return get_quest_service().skip_quest(profile_id, quest_id)
        except NotFoundError as exc:
            raise _http_error(status.HTTP_404_NOT_FOUND, "not_found", str(exc)) from exc
        except QuestConflictError as exc:
            raise _http_error(status.HTTP_409_CONFLICT, "quest_conflict", str(exc)) from exc

    return router
