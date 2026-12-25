"""
Isolated FastAPI router for MISSION-18 HITL email and optional BYOK voice/comms.

Security boundaries:
- Requires the injected local session + unlocked SQLCipher gate on every route.
- Sets Cache-Control: no-store on all responses.
- Destructive deletes require explicit X-JOBN-Confirm values.
- Never auto-sends email, SMS, or calls. Approve-and-send requires explicit confirmation.
- Secrets are masked; inbound email is untrusted data.
"""

from collections.abc import Callable

from fastapi import APIRouter, Depends, Header, HTTPException, Response, status

from .communications_models import (
    ApplicationLinkSuggestion,
    ApproveAndSendRequest,
    CommsProvider,
    CommsProviderPublic,
    CommunicationsStatus,
    CreateEmailAccountRequest,
    CreateEmailDraftRequest,
    CreateVoiceSessionRequest,
    EmailAccountPublic,
    EmailDraftPublic,
    EmailMessagePublic,
    LinkApplicationRequest,
    SyncEmailRequest,
    UpdateEmailAccountRequest,
    UpdateEmailDraftRequest,
    UpsertCommsProviderRequest,
    VoiceSessionPublic,
)
from .communications_repository import (
    EmailAccountNotFoundError,
    EmailDraftNotFoundError,
    EmailMessageNotFoundError,
    VoiceSessionNotFoundError,
)
from .communications_sanitize import (
    CommunicationsConflictError,
    CommunicationsTransportError,
    CommunicationsValidationError,
)
from .communications_service import CommunicationsService
from .repository import NotFoundError
from .storage import StorageLockedError

_NO_STORE_HEADERS = {"Cache-Control": "no-store"}
DELETE_ACCOUNT_CONFIRM = "delete-email-account"
DELETE_PROVIDER_CONFIRM = "delete-comms-provider"


def _http_error(status_code: int, code: str, message: str) -> HTTPException:
    return HTTPException(
        status_code=status_code,
        detail={"error": {"code": code, "message": message}},
        headers=_NO_STORE_HEADERS,
    )


def _safe_not_found_message(exc: NotFoundError) -> str:
    if isinstance(exc, EmailAccountNotFoundError):
        return "Email account not found."
    if isinstance(exc, EmailMessageNotFoundError):
        return "Email message not found."
    if isinstance(exc, EmailDraftNotFoundError):
        return "Email draft not found."
    if isinstance(exc, VoiceSessionNotFoundError):
        return "Voice session not found."
    lower = str(exc).lower()
    if "profile" in lower:
        return "Profile not found."
    if "application" in lower:
        return "Application not found."
    if "account" in lower:
        return "Email account not found."
    if "draft" in lower:
        return "Email draft not found."
    if "message" in lower:
        return "Email message not found."
    if "session" in lower:
        return "Voice session not found."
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
        return _http_error(status.HTTP_404_NOT_FOUND, "not_found", _safe_not_found_message(exc))
    if isinstance(exc, CommunicationsConflictError):
        return _http_error(
            status.HTTP_409_CONFLICT,
            "communications_conflict",
            str(exc) or "Communications request conflicted with current state.",
        )
    if isinstance(exc, CommunicationsValidationError):
        message = str(exc)
        code = "communications_validation_failed"
        http_status = status.HTTP_400_BAD_REQUEST
        if "explicit_confirmation" in message or "explicit_sync" in message:
            code = "explicit_confirmation_required"
            http_status = status.HTTP_400_BAD_REQUEST
        elif "TLS" in message or "host" in message or "HTTPS" in message:
            http_status = status.HTTP_422_UNPROCESSABLE_CONTENT
        return _http_error(http_status, code, "Communications request failed validation.")
    if isinstance(exc, CommunicationsTransportError):
        return _http_error(
            status.HTTP_502_BAD_GATEWAY,
            exc.code,
            "The mail or communications provider could not complete the request.",
        )
    return _http_error(
        status.HTTP_500_INTERNAL_SERVER_ERROR,
        "internal_error",
        "Unable to process communications request.",
    )


def create_communications_router(
    communications_service: CommunicationsService,
    require_storage: Callable,
) -> APIRouter:
    router = APIRouter(
        prefix="/api/v1",
        tags=["communications"],
        dependencies=[Depends(require_storage)],
    )

    @router.get(
        "/profiles/{profile_id}/communications/status",
        response_model=CommunicationsStatus,
    )
    def communications_status(profile_id: str, response: Response) -> CommunicationsStatus:
        response.headers["Cache-Control"] = "no-store"
        try:
            return communications_service.get_status(profile_id)
        except Exception as exc:
            raise _map_domain_exception(exc) from exc

    @router.get(
        "/profiles/{profile_id}/email-accounts",
        response_model=list[EmailAccountPublic],
    )
    def list_email_accounts(profile_id: str, response: Response) -> list[EmailAccountPublic]:
        response.headers["Cache-Control"] = "no-store"
        try:
            return communications_service.list_accounts(profile_id)
        except Exception as exc:
            raise _map_domain_exception(exc) from exc

    @router.post(
        "/profiles/{profile_id}/email-accounts",
        status_code=status.HTTP_201_CREATED,
        response_model=EmailAccountPublic,
    )
    def create_email_account(
        profile_id: str,
        request: CreateEmailAccountRequest,
        response: Response,
    ) -> EmailAccountPublic:
        response.headers["Cache-Control"] = "no-store"
        try:
            return communications_service.create_account(profile_id, request)
        except Exception as exc:
            raise _map_domain_exception(exc) from exc

    @router.get("/email-accounts/{account_id}", response_model=EmailAccountPublic)
    def get_email_account(account_id: str, response: Response) -> EmailAccountPublic:
        response.headers["Cache-Control"] = "no-store"
        try:
            return communications_service.get_account(account_id)
        except Exception as exc:
            raise _map_domain_exception(exc) from exc

    @router.patch("/email-accounts/{account_id}", response_model=EmailAccountPublic)
    def update_email_account(
        account_id: str,
        request: UpdateEmailAccountRequest,
        response: Response,
    ) -> EmailAccountPublic:
        response.headers["Cache-Control"] = "no-store"
        try:
            return communications_service.update_account(account_id, request)
        except Exception as exc:
            raise _map_domain_exception(exc) from exc

    @router.delete("/email-accounts/{account_id}", status_code=status.HTTP_204_NO_CONTENT)
    def delete_email_account(
        account_id: str,
        response: Response,
        x_jobn_confirm: str = Header(default=""),
    ) -> Response:
        response.headers["Cache-Control"] = "no-store"
        if x_jobn_confirm != DELETE_ACCOUNT_CONFIRM:
            raise _http_error(
                status.HTTP_400_BAD_REQUEST,
                "confirmation_required",
                "Explicit confirmation is required.",
            )
        try:
            communications_service.delete_account(account_id)
        except Exception as exc:
            raise _map_domain_exception(exc) from exc
        return Response(status_code=status.HTTP_204_NO_CONTENT, headers=_NO_STORE_HEADERS)

    @router.post(
        "/email-accounts/{account_id}/sync",
        response_model=list[EmailMessagePublic],
    )
    def sync_email_account(
        account_id: str,
        request: SyncEmailRequest,
        response: Response,
    ) -> list[EmailMessagePublic]:
        response.headers["Cache-Control"] = "no-store"
        try:
            return communications_service.sync_account(account_id, request)
        except Exception as exc:
            raise _map_domain_exception(exc) from exc

    @router.get(
        "/profiles/{profile_id}/email-messages",
        response_model=list[EmailMessagePublic],
    )
    def list_email_messages(profile_id: str, response: Response) -> list[EmailMessagePublic]:
        response.headers["Cache-Control"] = "no-store"
        try:
            return communications_service.list_messages(profile_id)
        except Exception as exc:
            raise _map_domain_exception(exc) from exc

    @router.get("/email-messages/{message_id}", response_model=EmailMessagePublic)
    def get_email_message(message_id: str, response: Response) -> EmailMessagePublic:
        response.headers["Cache-Control"] = "no-store"
        try:
            return communications_service.get_message(message_id)
        except Exception as exc:
            raise _map_domain_exception(exc) from exc

    @router.get(
        "/email-messages/{message_id}/application-suggestions",
        response_model=list[ApplicationLinkSuggestion],
    )
    def suggest_email_applications(
        message_id: str, response: Response
    ) -> list[ApplicationLinkSuggestion]:
        response.headers["Cache-Control"] = "no-store"
        try:
            return communications_service.suggest_applications(message_id)
        except Exception as exc:
            raise _map_domain_exception(exc) from exc

    @router.post(
        "/email-messages/{message_id}/link-application",
        response_model=EmailMessagePublic,
    )
    def link_email_application(
        message_id: str,
        request: LinkApplicationRequest,
        response: Response,
    ) -> EmailMessagePublic:
        response.headers["Cache-Control"] = "no-store"
        try:
            return communications_service.link_application(message_id, request)
        except Exception as exc:
            raise _map_domain_exception(exc) from exc

    @router.get(
        "/profiles/{profile_id}/email-drafts",
        response_model=list[EmailDraftPublic],
    )
    def list_email_drafts(profile_id: str, response: Response) -> list[EmailDraftPublic]:
        response.headers["Cache-Control"] = "no-store"
        try:
            return communications_service.list_drafts(profile_id)
        except Exception as exc:
            raise _map_domain_exception(exc) from exc

    @router.post(
        "/profiles/{profile_id}/email-drafts",
        status_code=status.HTTP_201_CREATED,
        response_model=EmailDraftPublic,
    )
    def create_email_draft(
        profile_id: str,
        request: CreateEmailDraftRequest,
        response: Response,
    ) -> EmailDraftPublic:
        response.headers["Cache-Control"] = "no-store"
        try:
            return communications_service.create_draft(profile_id, request)
        except Exception as exc:
            raise _map_domain_exception(exc) from exc

    @router.get("/email-drafts/{draft_id}", response_model=EmailDraftPublic)
    def get_email_draft(draft_id: str, response: Response) -> EmailDraftPublic:
        response.headers["Cache-Control"] = "no-store"
        try:
            return communications_service.get_draft(draft_id)
        except Exception as exc:
            raise _map_domain_exception(exc) from exc

    @router.patch("/email-drafts/{draft_id}", response_model=EmailDraftPublic)
    def update_email_draft(
        draft_id: str,
        request: UpdateEmailDraftRequest,
        response: Response,
    ) -> EmailDraftPublic:
        response.headers["Cache-Control"] = "no-store"
        try:
            return communications_service.update_draft(draft_id, request)
        except Exception as exc:
            raise _map_domain_exception(exc) from exc

    @router.post("/email-drafts/{draft_id}/cancel", response_model=EmailDraftPublic)
    def cancel_email_draft(draft_id: str, response: Response) -> EmailDraftPublic:
        response.headers["Cache-Control"] = "no-store"
        try:
            return communications_service.cancel_draft(draft_id)
        except Exception as exc:
            raise _map_domain_exception(exc) from exc

    @router.post("/email-drafts/{draft_id}/approve-and-send", response_model=EmailDraftPublic)
    def approve_and_send_email_draft(
        draft_id: str,
        request: ApproveAndSendRequest,
        response: Response,
    ) -> EmailDraftPublic:
        response.headers["Cache-Control"] = "no-store"
        try:
            return communications_service.approve_and_send(draft_id, request)
        except Exception as exc:
            raise _map_domain_exception(exc) from exc

    @router.get(
        "/profiles/{profile_id}/comms-providers",
        response_model=list[CommsProviderPublic],
    )
    def list_comms_providers(profile_id: str, response: Response) -> list[CommsProviderPublic]:
        response.headers["Cache-Control"] = "no-store"
        try:
            return communications_service.list_providers(profile_id)
        except Exception as exc:
            raise _map_domain_exception(exc) from exc

    @router.put(
        "/profiles/{profile_id}/comms-providers/{provider}",
        response_model=CommsProviderPublic,
    )
    def upsert_comms_provider(
        profile_id: str,
        provider: CommsProvider,
        request: UpsertCommsProviderRequest,
        response: Response,
    ) -> CommsProviderPublic:
        response.headers["Cache-Control"] = "no-store"
        try:
            return communications_service.upsert_provider(profile_id, provider, request)
        except Exception as exc:
            raise _map_domain_exception(exc) from exc

    @router.delete(
        "/profiles/{profile_id}/comms-providers/{provider}",
        status_code=status.HTTP_204_NO_CONTENT,
    )
    def delete_comms_provider(
        profile_id: str,
        provider: CommsProvider,
        response: Response,
        x_jobn_confirm: str = Header(default=""),
    ) -> Response:
        response.headers["Cache-Control"] = "no-store"
        if x_jobn_confirm != DELETE_PROVIDER_CONFIRM:
            raise _http_error(
                status.HTTP_400_BAD_REQUEST,
                "confirmation_required",
                "Explicit confirmation is required.",
            )
        try:
            communications_service.delete_provider(profile_id, provider)
        except Exception as exc:
            raise _map_domain_exception(exc) from exc
        return Response(status_code=status.HTTP_204_NO_CONTENT, headers=_NO_STORE_HEADERS)

    @router.post(
        "/profiles/{profile_id}/comms-providers/{provider}/status-check",
        response_model=CommsProviderPublic,
    )
    def check_comms_provider(
        profile_id: str,
        provider: CommsProvider,
        response: Response,
    ) -> CommsProviderPublic:
        response.headers["Cache-Control"] = "no-store"
        try:
            return communications_service.check_provider(profile_id, provider)
        except Exception as exc:
            raise _map_domain_exception(exc) from exc

    @router.get(
        "/profiles/{profile_id}/voice-sessions",
        response_model=list[VoiceSessionPublic],
    )
    def list_voice_sessions(profile_id: str, response: Response) -> list[VoiceSessionPublic]:
        response.headers["Cache-Control"] = "no-store"
        try:
            return communications_service.list_voice_sessions(profile_id)
        except Exception as exc:
            raise _map_domain_exception(exc) from exc

    @router.post(
        "/profiles/{profile_id}/voice-sessions",
        status_code=status.HTTP_201_CREATED,
        response_model=VoiceSessionPublic,
    )
    def create_voice_session(
        profile_id: str,
        request: CreateVoiceSessionRequest,
        response: Response,
    ) -> VoiceSessionPublic:
        response.headers["Cache-Control"] = "no-store"
        try:
            return communications_service.create_voice_session(profile_id, request)
        except Exception as exc:
            raise _map_domain_exception(exc) from exc

    @router.get("/voice-sessions/{session_id}", response_model=VoiceSessionPublic)
    def get_voice_session(session_id: str, response: Response) -> VoiceSessionPublic:
        response.headers["Cache-Control"] = "no-store"
        try:
            return communications_service.get_voice_session(session_id)
        except Exception as exc:
            raise _map_domain_exception(exc) from exc

    return router
