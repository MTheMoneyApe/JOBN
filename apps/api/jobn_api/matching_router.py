from collections.abc import Callable
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status

from .matching_service import MatchingService

MatchSort = Literal["score_desc", "coverage_desc", "newest"]
RefreshScope = Literal["all", "stale_or_new"]


def create_matching_router(
    service: MatchingService, secured_dependency: Callable
) -> APIRouter:
    router = APIRouter(prefix="/api/v1", dependencies=[Depends(secured_dependency)])

    @router.get("/matching/status")
    async def matching_status():
        return await service.status()

    @router.post("/profiles/{profile_id}/matches/refresh")
    async def refresh_matches(
        profile_id: str,
        limit: Annotated[int, Query(ge=1, le=100)] = 100,
        scope: RefreshScope = "all",
    ):
        return await service.refresh(profile_id, limit, scope=scope)

    @router.post("/profiles/{profile_id}/matches/recalculate")
    async def recalculate_matches(
        profile_id: str, limit: Annotated[int, Query(ge=1, le=100)] = 100
    ):
        return await service.refresh(profile_id, limit, scope="stale_or_new")

    @router.get("/profiles/{profile_id}/matches/overview")
    def matches_overview(profile_id: str):
        return service.overview(profile_id)

    @router.get("/profiles/{profile_id}/matches")
    def list_matches(
        profile_id: str,
        minimum_score: Annotated[float, Query(ge=0, le=100)] = 0,
        min_score: Annotated[float | None, Query(ge=0, le=100)] = None,
        eligibility: Annotated[str | None, Query()] = None,
        minimum_evidence_coverage: Annotated[float, Query(ge=0, le=100)] = 0,
        open_only: bool = True,
        source: Annotated[str | None, Query(max_length=30)] = None,
        remote: bool | None = None,
        location: Annotated[str | None, Query(max_length=200)] = None,
        stale_only: bool = False,
        q: Annotated[str | None, Query(max_length=300)] = None,
        sort: MatchSort = "score_desc",
        limit: Annotated[int | None, Query(ge=1, le=100)] = None,
        offset: Annotated[int | None, Query(ge=0)] = None,
    ):
        score_floor = minimum_score if min_score is None else min_score
        items = service.list_matches(
            profile_id,
            minimum_score=score_floor,
            eligibility=eligibility,
            minimum_coverage=minimum_evidence_coverage,
            open_only=open_only,
            source=source,
            remote=remote,
            location=location,
            stale_only=stale_only,
            q=q,
            sort=sort,
        )
        if limit is None and offset is None:
            return items
        page_limit = 20 if limit is None else limit
        page_offset = 0 if offset is None else offset
        page = items[page_offset : page_offset + page_limit]
        return {
            "items": page,
            "total": len(items),
            "limit": page_limit,
            "offset": page_offset,
            "has_more": page_offset + len(page) < len(items),
        }

    @router.get("/profiles/{profile_id}/matches/{job_id}")
    def get_match(profile_id: str, job_id: str):
        if job_id in {"overview", "refresh", "recalculate"}:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Job match not found")
        return service.get_match(profile_id, job_id)

    return router
