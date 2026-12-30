"""FastAPI router for Fact Vault, checkbox traffic-light rules, and daily quests."""

from collections.abc import Callable

from fastapi import APIRouter, Depends, HTTPException, Response, status

from .fact_vault_service import (
    CheckboxRulePublic,
    CompleteQuestRequest,
    CompleteQuestResponse,
    DailyQuestPublic,
    FactVaultService,
    ProfileFactPublic,
    TodayQuestsResponse,
    UpsertCheckboxRuleRequest,
    UpsertFactRequest,
)
from .repository import NotFoundError
from .storage import StorageLockedError

_NO_STORE = {"Cache-Control": "no-store"}


def _http_error(status_code: int, code: str, message: str) -> HTTPException:
    return HTTPException(
        status_code=status_code,
        detail={"error": {"code": code, "message": message}},
        headers=_NO_STORE,
    )


def _map_exc(exc: Exception) -> HTTPException:
    if isinstance(exc, HTTPException):
        return exc
    if isinstance(exc, StorageLockedError):
        return _http_error(
            status.HTTP_423_LOCKED,
            "storage_locked",
            "Encrypted storage is locked.",
        )
    if isinstance(exc, NotFoundError):
        return _http_error(status.HTTP_404_NOT_FOUND, "not_found", str(exc))
    if isinstance(exc, ValueError):
        return _http_error(status.HTTP_422_UNPROCESSABLE_CONTENT, "validation_error", str(exc))
    return _http_error(
        status.HTTP_500_INTERNAL_SERVER_ERROR,
        "internal_error",
        "Unable to process fact vault request.",
    )


def create_fact_vault_router(
    get_service: Callable[[], FactVaultService],
    require_storage: Callable[..., None],
) -> APIRouter:
    router = APIRouter(
        prefix="/api/v1/profiles/{profile_id}",
        tags=["fact-vault"],
        dependencies=[Depends(require_storage)],
    )

    @router.get("/vault/facts", response_model=list[ProfileFactPublic])
    def list_vault_facts(profile_id: str, response: Response) -> list[ProfileFactPublic]:
        response.headers["Cache-Control"] = "no-store"
        try:
            return get_service().list_facts(profile_id)
        except Exception as exc:
            raise _map_exc(exc) from exc

    @router.put("/facts/{fact_key}", response_model=ProfileFactPublic)
    def upsert_fact(
        profile_id: str,
        fact_key: str,
        payload: UpsertFactRequest,
        response: Response,
    ) -> ProfileFactPublic:
        response.headers["Cache-Control"] = "no-store"
        try:
            return get_service().upsert_fact(profile_id, fact_key, payload)
        except Exception as exc:
            raise _map_exc(exc) from exc

    @router.get("/checkbox-rules", response_model=list[CheckboxRulePublic])
    def list_checkbox_rules(profile_id: str, response: Response) -> list[CheckboxRulePublic]:
        response.headers["Cache-Control"] = "no-store"
        try:
            return get_service().list_checkbox_rules(profile_id)
        except Exception as exc:
            raise _map_exc(exc) from exc

    @router.put("/checkbox-rules/{field_pattern}", response_model=CheckboxRulePublic)
    def upsert_checkbox_rule(
        profile_id: str,
        field_pattern: str,
        payload: UpsertCheckboxRuleRequest,
        response: Response,
    ) -> CheckboxRulePublic:
        response.headers["Cache-Control"] = "no-store"
        try:
            return get_service().upsert_checkbox_rule(profile_id, field_pattern, payload)
        except Exception as exc:
            raise _map_exc(exc) from exc

    @router.get("/quests/today", response_model=TodayQuestsResponse)
    def get_today_quests(profile_id: str, response: Response) -> TodayQuestsResponse:
        response.headers["Cache-Control"] = "no-store"
        try:
            return get_service().get_today_quests(profile_id)
        except Exception as exc:
            raise _map_exc(exc) from exc

    @router.post("/quests/{quest_id}/complete", response_model=CompleteQuestResponse)
    def complete_quest(
        profile_id: str,
        quest_id: str,
        payload: CompleteQuestRequest,
        response: Response,
    ) -> CompleteQuestResponse:
        response.headers["Cache-Control"] = "no-store"
        try:
            return get_service().complete_quest(profile_id, quest_id, payload)
        except Exception as exc:
            raise _map_exc(exc) from exc

    @router.post("/quests/{quest_id}/skip", response_model=DailyQuestPublic)
    def skip_quest(
        profile_id: str,
        quest_id: str,
        response: Response,
    ) -> DailyQuestPublic:
        response.headers["Cache-Control"] = "no-store"
        try:
            return get_service().skip_quest(profile_id, quest_id)
        except Exception as exc:
            raise _map_exc(exc) from exc

    return router
