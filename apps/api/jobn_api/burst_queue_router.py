"""Profile-scoped burst queue settings and read-only queue routes."""

from collections.abc import Callable

from fastapi import APIRouter, Depends, Response

from .burst_queue_service import BurstQueue, BurstQueueService, BurstSettings, BurstSettingsUpdate


def _no_store(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store"


def create_burst_queue_router(
    get_service: Callable[[], BurstQueueService],
    require_storage: Callable[..., None],
) -> APIRouter:
    router = APIRouter(
        prefix="/api/v1/profiles/{profile_id}",
        dependencies=[Depends(require_storage), Depends(_no_store)],
    )

    @router.get("/burst-settings", response_model=BurstSettings)
    def get_burst_settings(profile_id: str):
        return get_service().get_settings(profile_id)

    @router.put("/burst-settings", response_model=BurstSettings)
    def put_burst_settings(profile_id: str, update: BurstSettingsUpdate):
        return get_service().put_settings(profile_id, update)

    @router.get("/burst-queue", response_model=BurstQueue)
    def get_burst_queue(profile_id: str):
        return get_service().get_queue(profile_id)

    return router
