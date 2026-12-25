"""
Isolated FastAPI router for MISSION-19 licensing and dual-rail payments.

Security boundaries:
- Status/activate/deactivate/checkout/receipt routes require local session + unlocked SQLCipher.
- Fiat webhooks skip the local session (providers cannot send it) and require HMAC.
- Cache-Control: no-store on all responses.
- Full license tokens, webhook secrets, and signing keys are never returned.
- Deactivation requires explicit confirmation.
"""

from collections.abc import Callable

from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response, status
from pydantic import ValidationError

from .fiat_payments import FiatPaymentError
from .licensing_models import (
    MAX_ACTIVATE_BYTES,
    MAX_CHECKOUT_BYTES,
    MAX_WEBHOOK_BYTES,
    ActivateLicenseRequest,
    CheckoutResult,
    CreateCheckoutRequest,
    DeactivateLicenseRequest,
    LicenseStatusPublic,
    PaymentIntentPublic,
    PaymentReceiptPublic,
    ReceiptVerificationResult,
    VerifySolanaReceiptRequest,
)
from .licensing_repository import PaymentIntentNotFoundError
from .licensing_service import (
    LicensingConflictError,
    LicensingService,
    LicensingValidationError,
)
from .repository import NotFoundError
from .solana_payments import SolanaPaymentError
from .storage import StorageLockedError

_NO_STORE_HEADERS = {"Cache-Control": "no-store"}
DEACTIVATE_CONFIRM = "deactivate-license"


def _http_error(status_code: int, code: str, message: str) -> HTTPException:
    return HTTPException(
        status_code=status_code,
        detail={"error": {"code": code, "message": message}},
        headers=_NO_STORE_HEADERS,
    )


def _map_domain_exception(exc: Exception) -> HTTPException:
    if isinstance(exc, HTTPException):
        return exc
    if isinstance(exc, StorageLockedError):
        return _http_error(
            status.HTTP_423_LOCKED,
            "storage_locked",
            "Encrypted storage is locked.",
        )
    if isinstance(exc, PaymentIntentNotFoundError | NotFoundError):
        return _http_error(status.HTTP_404_NOT_FOUND, "not_found", "Payment intent not found.")
    if isinstance(exc, LicensingConflictError):
        return _http_error(status.HTTP_409_CONFLICT, exc.code, str(exc))
    if isinstance(exc, ValidationError):
        return _http_error(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "licensing_validation_failed",
            "License request failed validation.",
        )
    if isinstance(exc, LicensingValidationError):
        http_status = status.HTTP_400_BAD_REQUEST
        if exc.code in {"wrong_product", "wrong_major_version", "tampered_license", "invalid_license"}:
            http_status = status.HTTP_400_BAD_REQUEST
        return _http_error(http_status, exc.code, "License request failed validation.")
    if isinstance(exc, FiatPaymentError):
        if exc.code == "not_configured":
            return _http_error(
                status.HTTP_409_CONFLICT,
                "not_configured",
                "Fiat webhook is not configured.",
            )
        if exc.code == "invalid_signature":
            return _http_error(
                status.HTTP_401_UNAUTHORIZED,
                "invalid_signature",
                "Webhook signature is invalid.",
            )
        if exc.code == "payload_too_large":
            return _http_error(
                status.HTTP_413_CONTENT_TOO_LARGE,
                "payload_too_large",
                "Webhook payload is too large.",
            )
        return _http_error(
            status.HTTP_400_BAD_REQUEST,
            exc.code,
            "Fiat payment request failed validation.",
        )
    if isinstance(exc, SolanaPaymentError):
        return _http_error(
            status.HTTP_400_BAD_REQUEST,
            exc.code,
            "Solana payment request failed validation.",
        )
    return _http_error(
        status.HTTP_500_INTERNAL_SERVER_ERROR,
        "internal_error",
        "Unable to process licensing request.",
    )


async def _read_limited_body(request: Request, max_bytes: int) -> bytes:
    declared = request.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > max_bytes:
        raise _http_error(
            status.HTTP_413_CONTENT_TOO_LARGE,
            "payload_too_large",
            "Request payload is too large.",
        )
    body = await request.body()
    if len(body) > max_bytes:
        raise _http_error(
            status.HTTP_413_CONTENT_TOO_LARGE,
            "payload_too_large",
            "Request payload is too large.",
        )
    return body


def create_licensing_router(
    licensing_service: LicensingService,
    require_storage: Callable,
    require_session: Callable | None = None,
) -> APIRouter:
    router = APIRouter(prefix="/api/v1/licensing", tags=["licensing"])
    secured = APIRouter(dependencies=[Depends(require_storage)])

    @secured.get("/status", response_model=LicenseStatusPublic)
    def licensing_status(response: Response) -> LicenseStatusPublic:
        response.headers["Cache-Control"] = "no-store"
        try:
            return licensing_service.get_status()
        except Exception as exc:
            raise _map_domain_exception(exc) from exc

    @secured.post("/activate", response_model=LicenseStatusPublic)
    async def activate_license(request: Request, response: Response) -> LicenseStatusPublic:
        response.headers["Cache-Control"] = "no-store"
        raw = await _read_limited_body(request, MAX_ACTIVATE_BYTES)
        try:
            payload = ActivateLicenseRequest.model_validate_json(raw)
            return licensing_service.activate(payload.license_token.get_secret_value())
        except Exception as exc:
            raise _map_domain_exception(exc) from exc

    @secured.post("/deactivate", response_model=LicenseStatusPublic)
    def deactivate_license(
        payload: DeactivateLicenseRequest,
        response: Response,
        x_jobn_confirm: str = Header(default=""),
    ) -> LicenseStatusPublic:
        response.headers["Cache-Control"] = "no-store"
        try:
            confirmed = payload.explicit_confirmation or x_jobn_confirm == DEACTIVATE_CONFIRM
            return licensing_service.deactivate(explicit_confirmation=confirmed)
        except Exception as exc:
            raise _map_domain_exception(exc) from exc

    @secured.post("/checkout", response_model=CheckoutResult)
    async def create_checkout(request: Request, response: Response) -> CheckoutResult:
        response.headers["Cache-Control"] = "no-store"
        raw = await _read_limited_body(request, MAX_CHECKOUT_BYTES)
        try:
            payload = CreateCheckoutRequest.model_validate_json(raw)
            return licensing_service.create_checkout(payload)
        except Exception as exc:
            raise _map_domain_exception(exc) from exc

    @secured.post("/receipts/verify", response_model=ReceiptVerificationResult)
    def verify_solana_receipt(
        payload: VerifySolanaReceiptRequest,
        response: Response,
    ) -> ReceiptVerificationResult:
        response.headers["Cache-Control"] = "no-store"
        try:
            return licensing_service.verify_solana_receipt(payload)
        except Exception as exc:
            raise _map_domain_exception(exc) from exc

    @secured.get("/intents", response_model=list[PaymentIntentPublic])
    def list_intents(response: Response) -> list[PaymentIntentPublic]:
        response.headers["Cache-Control"] = "no-store"
        try:
            return licensing_service.list_intents()
        except Exception as exc:
            raise _map_domain_exception(exc) from exc

    @secured.get("/receipts", response_model=list[PaymentReceiptPublic])
    def list_receipts(response: Response) -> list[PaymentReceiptPublic]:
        response.headers["Cache-Control"] = "no-store"
        try:
            return licensing_service.list_receipts()
        except Exception as exc:
            raise _map_domain_exception(exc) from exc

    @router.post("/webhooks/lemon-squeezy", response_model=ReceiptVerificationResult)
    async def lemon_squeezy_webhook(
        request: Request,
        response: Response,
        x_signature: str = Header(default="", alias="X-Signature"),
    ) -> ReceiptVerificationResult:
        response.headers["Cache-Control"] = "no-store"
        raw = await _read_limited_body(request, MAX_WEBHOOK_BYTES)
        try:
            if not licensing_service.storage.unlocked:
                raise StorageLockedError
            return licensing_service.handle_lemon_squeezy_webhook(raw, x_signature)
        except Exception as exc:
            raise _map_domain_exception(exc) from exc

    @router.post("/webhooks/paddle", response_model=ReceiptVerificationResult)
    async def paddle_webhook(
        request: Request,
        response: Response,
        paddle_signature: str = Header(default="", alias="Paddle-Signature"),
    ) -> ReceiptVerificationResult:
        response.headers["Cache-Control"] = "no-store"
        raw = await _read_limited_body(request, MAX_WEBHOOK_BYTES)
        try:
            if not licensing_service.storage.unlocked:
                raise StorageLockedError
            return licensing_service.handle_paddle_webhook(raw, paddle_signature)
        except Exception as exc:
            raise _map_domain_exception(exc) from exc

    router.include_router(secured)
    return router
