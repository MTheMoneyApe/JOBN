"""Authenticated MISSION-20 update-readiness and pre-upgrade backup routes."""

from collections.abc import Callable
from typing import Annotated

from fastapi import APIRouter, Depends, status
from fastapi.responses import JSONResponse

from .preupgrade_backup import PreupgradeBackupError, create_preupgrade_backup
from .storage import EncryptedStorage, StorageLockedError
from .system_status import update_readiness

_NO_STORE_HEADERS = {"Cache-Control": "no-store"}


def _error(status_code: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content={"error": {"code": code, "message": message}},
        headers=_NO_STORE_HEADERS,
    )


def create_system_router(
    get_storage: Callable[[], EncryptedStorage],
    require_session: Callable,
    require_storage: Callable,
) -> APIRouter:
    router = APIRouter(prefix="/api/v1/system", tags=["system-updates"])

    @router.get("/update-readiness")
    def get_update_readiness(
        _: Annotated[None, Depends(require_session)],
    ) -> JSONResponse:
        payload = update_readiness(get_storage())
        return JSONResponse(content=payload, headers=_NO_STORE_HEADERS)

    @router.post("/pre-upgrade-backup")
    def post_preupgrade_backup(
        _: Annotated[None, Depends(require_storage)],
    ) -> JSONResponse:
        try:
            snapshot = create_preupgrade_backup(get_storage(), reason="manual")
        except StorageLockedError:
            return _error(
                status.HTTP_423_LOCKED,
                "storage_locked",
                "Encrypted storage is locked.",
            )
        except PreupgradeBackupError as exc:
            return _error(
                status.HTTP_409_CONFLICT,
                "preupgrade_backup_failed",
                str(exc),
            )
        digest = str(snapshot.get("database_sha256", ""))
        return JSONResponse(
            content={
                "id": snapshot.get("id"),
                "created_at": snapshot.get("created_at"),
                "reason": snapshot.get("reason"),
                "schema_revision": snapshot.get("schema_revision"),
                "head_revision": snapshot.get("head_revision"),
                "database_sha256": digest,
                "database_sha256_prefix": digest[:12],
                "integrity": snapshot.get("integrity"),
                "app_version": snapshot.get("app_version"),
            },
            headers=_NO_STORE_HEADERS,
        )

    return router
