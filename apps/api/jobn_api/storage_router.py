"""Authenticated MISSION-11 storage security, passphrase, backup, and wipe routes."""

from collections.abc import Callable
from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, Header, HTTPException, UploadFile, status
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, ConfigDict, Field, SecretStr

from .backup import (
    MAX_BACKUP_BYTES,
    BackupError,
    export_backup,
    inspect_backup_requires_workspace_passphrase,
    restore_backup,
)
from .storage import (
    EncryptedStorage,
    InvalidPassphraseError,
    PassphraseRequiredError,
    StorageLockedError,
    StorageSecurityError,
)

_NO_STORE_HEADERS = {"Cache-Control": "no-store"}


class PassphraseSetupRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    passphrase: SecretStr = Field(min_length=1, max_length=256)
    confirm_passphrase: SecretStr = Field(min_length=1, max_length=256)


class PassphraseRotateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    current_passphrase: SecretStr = Field(min_length=1, max_length=256)
    new_passphrase: SecretStr = Field(min_length=1, max_length=256)
    confirm_passphrase: SecretStr = Field(min_length=1, max_length=256)


class BackupExportRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    passphrase: SecretStr = Field(min_length=1, max_length=256)
    confirm_passphrase: SecretStr = Field(min_length=1, max_length=256)


def _error(status_code: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content={"error": {"code": code, "message": message}},
        headers=_NO_STORE_HEADERS,
    )


def _require_matching_passphrases(left: SecretStr, right: SecretStr) -> str:
    first = left.get_secret_value()
    second = right.get_secret_value()
    if first != second:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "passphrase confirmation does not match",
        )
    return first


def require_confirmation(value: str, expected: str) -> None:
    import secrets

    if not secrets.compare_digest(value, expected):
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            f"explicit confirmation required: X-JOBN-Confirm: {expected}",
        )


def create_storage_router(
    get_storage: Callable[[], EncryptedStorage],
    require_session: Callable,
    require_storage: Callable,
) -> APIRouter:
    router = APIRouter(prefix="/api/v1/storage", tags=["storage-security"])

    @router.post("/passphrase/setup")
    def setup_passphrase(
        payload: PassphraseSetupRequest,
        _: Annotated[None, Depends(require_storage)],
        x_jobn_confirm: str = Header(default=""),
    ) -> JSONResponse:
        require_confirmation(x_jobn_confirm, "setup-passphrase")
        passphrase = _require_matching_passphrases(payload.passphrase, payload.confirm_passphrase)
        try:
            status_payload = get_storage().setup_passphrase(passphrase)
        except InvalidPassphraseError as exc:
            return _error(status.HTTP_422_UNPROCESSABLE_ENTITY, "invalid_passphrase", str(exc))
        except StorageSecurityError as exc:
            return _error(status.HTTP_409_CONFLICT, "passphrase_setup_rejected", str(exc))
        return JSONResponse(content=status_payload, headers=_NO_STORE_HEADERS)

    @router.post("/passphrase/rotate")
    def rotate_passphrase(
        payload: PassphraseRotateRequest,
        _: Annotated[None, Depends(require_storage)],
        x_jobn_confirm: str = Header(default=""),
    ) -> JSONResponse:
        require_confirmation(x_jobn_confirm, "rotate-passphrase")
        current = payload.current_passphrase.get_secret_value()
        new_passphrase = _require_matching_passphrases(
            payload.new_passphrase, payload.confirm_passphrase
        )
        try:
            status_payload = get_storage().rotate_passphrase(current, new_passphrase)
        except InvalidPassphraseError as exc:
            return _error(status.HTTP_401_UNAUTHORIZED, "invalid_passphrase", str(exc))
        except StorageLockedError as exc:
            return _error(status.HTTP_423_LOCKED, "storage_locked", str(exc))
        except StorageSecurityError as exc:
            return _error(status.HTTP_409_CONFLICT, "passphrase_rotate_rejected", str(exc))
        return JSONResponse(content=status_payload, headers=_NO_STORE_HEADERS)

    @router.post("/backup/export")
    def backup_export(
        payload: BackupExportRequest,
        _: Annotated[None, Depends(require_storage)],
    ) -> Response:
        passphrase = _require_matching_passphrases(payload.passphrase, payload.confirm_passphrase)
        try:
            blob = export_backup(get_storage(), passphrase)
        except InvalidPassphraseError as exc:
            return _error(status.HTTP_422_UNPROCESSABLE_ENTITY, "invalid_passphrase", str(exc))
        except (BackupError, StorageLockedError) as exc:
            return _error(status.HTTP_409_CONFLICT, "backup_export_failed", str(exc))
        return Response(
            content=blob,
            media_type="application/octet-stream",
            headers={
                **_NO_STORE_HEADERS,
                "Content-Disposition": 'attachment; filename="jobn-workspace.jobnbackup"',
            },
        )

    @router.post("/backup/restore")
    async def backup_restore(
        _: Annotated[None, Depends(require_session)],
        backup: Annotated[UploadFile, File()],
        backup_passphrase: Annotated[str, Form()],
        workspace_passphrase: Annotated[str | None, Form()] = None,
        x_jobn_confirm: str = Header(default=""),
    ) -> JSONResponse:
        require_confirmation(x_jobn_confirm, "restore-backup")
        blob = await backup.read(MAX_BACKUP_BYTES + 1)
        if len(blob) > MAX_BACKUP_BYTES:
            return _error(
                status.HTTP_413_CONTENT_TOO_LARGE,
                "backup_too_large",
                "backup exceeds the configured size limit",
            )
        try:
            needs_workspace_passphrase = inspect_backup_requires_workspace_passphrase(
                blob, backup_passphrase
            )
            if needs_workspace_passphrase and not workspace_passphrase:
                return _error(
                    status.HTTP_422_UNPROCESSABLE_ENTITY,
                    "workspace_passphrase_required",
                    "workspace passphrase is required to restore this backup",
                )
            status_payload = restore_backup(
                get_storage(),
                blob,
                backup_passphrase,
                workspace_passphrase=workspace_passphrase,
            )
        except InvalidPassphraseError as exc:
            return _error(status.HTTP_401_UNAUTHORIZED, "invalid_passphrase", str(exc))
        except BackupError as exc:
            return _error(status.HTTP_422_UNPROCESSABLE_ENTITY, "backup_restore_rejected", str(exc))
        except StorageSecurityError as exc:
            return _error(status.HTTP_409_CONFLICT, "backup_restore_failed", str(exc))
        return JSONResponse(content=status_payload, headers=_NO_STORE_HEADERS)

    @router.post("/wipe")
    def wipe_storage(
        _: Annotated[None, Depends(require_session)],
        x_jobn_confirm: str = Header(default=""),
    ) -> JSONResponse:
        require_confirmation(x_jobn_confirm, "wipe-local-data")
        status_payload = get_storage().wipe_local_data()
        return JSONResponse(content=status_payload, headers=_NO_STORE_HEADERS)

    return router


def map_unlock_error(exc: Exception) -> tuple[int, str, str] | None:
    if isinstance(exc, PassphraseRequiredError):
        return status.HTTP_401_UNAUTHORIZED, "passphrase_required", str(exc)
    if isinstance(exc, InvalidPassphraseError):
        return status.HTTP_401_UNAUTHORIZED, "invalid_passphrase", "invalid passphrase"
    if isinstance(exc, StorageSecurityError):
        return status.HTTP_409_CONFLICT, "storage_unlock_rejected", str(exc)
    return None
