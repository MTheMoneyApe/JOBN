from collections.abc import Callable
from typing import Annotated

from fastapi import APIRouter, Depends, Query

from .matching_service import MatchingService


def create_matching_router(
    service: MatchingService, secured_dependency: Callable
) -> APIRouter:
    router = APIRouter(prefix="/api/v1", dependencies=[Depends(secured_dependency)])

    @router.get("/matching/status")
    async def matching_status():
        return await service.status()

    @router.post("/profiles/{profile_id}/matches/refresh")
    async def refresh_matches(
        profile_id: str, limit: Annotated[int, Query(ge=1, le=100)] = 100
    ):
        return await service.refresh(profile_id, limit)

    @router.get("/profiles/{profile_id}/matches")
    def list_matches(
        profile_id: str,
        minimum_score: Annotated[float, Query(ge=0, le=100)] = 0,
        eligibility: Annotated[str | None, Query()] = None,
        minimum_evidence_coverage: Annotated[float, Query(ge=0, le=100)] = 0,
        open_only: bool = True,
    ):
        return service.repository.list_matches(
            profile_id,
            minimum_score=minimum_score,
            eligibility=eligibility,
            minimum_coverage=minimum_evidence_coverage,
            open_only=open_only,
        )

    @router.get("/profiles/{profile_id}/matches/{job_id}")
    def get_match(profile_id: str, job_id: str):
        return service.repository.get_match(profile_id, job_id)

    return router
