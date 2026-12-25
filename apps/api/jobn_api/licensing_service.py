"""MISSION-19 offline license activation and dual-rail payment orchestration."""

from __future__ import annotations

import logging
import secrets
import uuid
from datetime import UTC, datetime

from .config import Settings
from .fiat_payments import (
    FiatCheckoutClient,
    FiatCheckoutConfig,
    FiatPaymentError,
    HttpFiatCheckoutClient,
    parse_lemon_squeezy_event,
    parse_paddle_event,
    verify_lemon_squeezy_signature,
    verify_paddle_signature,
)
from .licensing_crypto import (
    LicenseCryptoError,
    build_license_payload,
    load_private_key,
    load_public_key,
    mask_license_key,
    payload_digest,
    sign_license_token,
    verify_license_token,
)
from .licensing_models import (
    CLOUD_SERVICES_NOTE,
    FREE_LOCAL_NOTICE,
    CheckoutResult,
    CreateCheckoutRequest,
    IntentStatus,
    LicenseStatusPublic,
    LicenseTier,
    PaidRail,
    PaymentIntentPublic,
    PaymentRail,
    PaymentReceiptPublic,
    RailConfigStatus,
    ReceiptStatus,
    ReceiptVerificationResult,
    VerificationStatus,
    VerifySolanaReceiptRequest,
)
from .licensing_repository import LicensingRepository, PaymentIntentNotFoundError
from .solana_payments import (
    HttpSolanaReceiptVerifier,
    SolanaPaymentError,
    SolanaRailConfig,
    SolanaReceiptVerifier,
    default_usdc_mint,
    validate_solana_address,
)
from .storage import EncryptedStorage

logger = logging.getLogger(__name__)


class LicensingValidationError(ValueError):
    def __init__(self, message: str, *, code: str = "licensing_validation_failed") -> None:
        super().__init__(message)
        self.code = code


class LicensingConflictError(LicensingValidationError):
    pass


def _secret_text(value: object | None) -> str | None:
    if value is None:
        return None
    getter = getattr(value, "get_secret_value", None)
    raw = getter() if callable(getter) else str(value)
    cleaned = raw.strip()
    return cleaned or None


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


class LicensingService:
    def __init__(
        self,
        storage: EncryptedStorage,
        settings: Settings,
        *,
        fiat_client: FiatCheckoutClient | None = None,
        solana_verifier: SolanaReceiptVerifier | None = None,
        public_key: str | None = None,
        signing_key: str | None = None,
    ) -> None:
        self.storage = storage
        self.settings = settings
        self.repository = LicensingRepository(storage)
        self.fiat_client = fiat_client or HttpFiatCheckoutClient()
        self.solana_verifier = solana_verifier or HttpSolanaReceiptVerifier()
        self._public_key_override = public_key
        self._signing_key_override = signing_key

    def _public_key(self):
        material = self._public_key_override or _secret_text(self.settings.license_public_key)
        if not material:
            from .licensing_models import DEFAULT_LICENSE_PUBLIC_KEY_HEX

            material = DEFAULT_LICENSE_PUBLIC_KEY_HEX
        return load_public_key(material)

    def _signing_key(self):
        material = self._signing_key_override or _secret_text(self.settings.license_signing_key)
        if not material:
            return None
        return load_private_key(material)

    def _lemon_config(self) -> FiatCheckoutConfig:
        return FiatCheckoutConfig(
            rail=PaidRail.fiat_lemon_squeezy,
            api_key=_secret_text(self.settings.lemon_squeezy_api_key),
            webhook_secret=_secret_text(self.settings.lemon_squeezy_webhook_secret),
            store_id=self.settings.lemon_squeezy_store_id,
            variant_or_price_id=self.settings.lemon_squeezy_variant_id,
            amount=self.settings.license_price_usd,
            currency="USD" if self.settings.license_price_usd else None,
        )

    def _paddle_config(self) -> FiatCheckoutConfig:
        return FiatCheckoutConfig(
            rail=PaidRail.fiat_paddle,
            api_key=_secret_text(self.settings.paddle_api_key),
            webhook_secret=_secret_text(self.settings.paddle_webhook_secret),
            store_id=None,
            variant_or_price_id=self.settings.paddle_price_id,
            amount=self.settings.license_price_usd,
            currency="USD" if self.settings.license_price_usd else None,
        )

    def _solana_config(self) -> SolanaRailConfig:
        mint = default_usdc_mint(self.settings.solana_usdc_mint)
        treasury = self.settings.solana_treasury_address
        if treasury:
            treasury = validate_solana_address(treasury, field="treasury_address")
        return SolanaRailConfig(
            rpc_url=self.settings.solana_rpc_url,
            treasury_address=treasury,
            usdc_mint=mint,
            usdc_amount=self.settings.license_price_usdc,
            sol_amount=self.settings.license_price_sol_lamports,
        )

    def _rail_status(self, rail: PaidRail) -> RailConfigStatus:
        if rail is PaidRail.fiat_lemon_squeezy:
            return self._lemon_config().status
        if rail is PaidRail.fiat_paddle:
            return self._paddle_config().status
        return self._solana_config().status_for(rail)

    def get_status(self) -> LicenseStatusPublic:
        row = self.repository.ensure_free_local()
        token = row["license_token"]
        verification = VerificationStatus(row["verification_status"])
        tier = LicenseTier(row["tier"])
        payment_rail = PaymentRail(row["payment_rail"])
        if token:
            try:
                payload = verify_license_token(token, self._public_key())
                verification = VerificationStatus.valid
                tier = LicenseTier.personal_1x_perpetual
                payment_rail = PaymentRail(payload.get("payment_rail") or payment_rail.value)
            except LicenseCryptoError:
                verification = VerificationStatus.invalid
                tier = LicenseTier.free_local
        elif verification is VerificationStatus.valid:
            verification = VerificationStatus.unlicensed
            tier = LicenseTier.free_local
        lemon = self._lemon_config()
        paddle = self._paddle_config()
        solana = self._solana_config()
        return LicenseStatusPublic(
            tier=tier,
            tier_label=(
                "JOBN Personal 1.x Perpetual"
                if tier is LicenseTier.personal_1x_perpetual
                else "Free Local"
            ),
            payment_rail=payment_rail if tier is LicenseTier.personal_1x_perpetual else PaymentRail.none,
            license_key_masked=row["license_key_masked"] if token else None,
            verification_status=verification,
            activated_at=row["activated_at"] if verification is VerificationStatus.valid else None,
            basic_use_free=True,
            wallet_required=False,
            cloud_login_required=False,
            offline_verification=True,
            cloud_services_note=row["cloud_services_note"] or CLOUD_SERVICES_NOTE,
            free_local_notice=FREE_LOCAL_NOTICE,
            fiat_lemon_squeezy=lemon.status,
            fiat_paddle=paddle.status,
            solana_usdc=solana.status_for(PaidRail.solana_usdc),
            solana_sol=solana.status_for(PaidRail.solana_sol),
        )

    def activate(self, license_token: str) -> LicenseStatusPublic:
        try:
            payload = verify_license_token(license_token, self._public_key())
        except LicenseCryptoError as exc:
            logger.info("license activation rejected code=%s", exc.code)
            raise LicensingValidationError(
                "License token failed offline verification.",
                code=exc.code,
            ) from exc
        rail_value = payload.get("payment_rail") or PaymentRail.none.value
        try:
            rail = PaymentRail(rail_value)
        except ValueError:
            rail = PaymentRail.none
        license_id = str(payload["license_id"])
        self.repository.store_activated_license(
            payment_rail=rail,
            license_token=license_token.strip(),
            license_key_masked=mask_license_key(license_id) or "****",
            activated_at=_now_iso(),
        )
        logger.info("license activated rail=%s", rail.value)
        return self.get_status()

    def deactivate(self, *, explicit_confirmation: bool) -> LicenseStatusPublic:
        if not explicit_confirmation:
            raise LicensingValidationError(
                "explicit_confirmation is required.",
                code="explicit_confirmation_required",
            )
        self.repository.deactivate_license()
        logger.info("license deactivated")
        return self.get_status()

    def create_checkout(self, request: CreateCheckoutRequest) -> CheckoutResult:
        idempotency_key = (request.idempotency_key or "").strip() or str(uuid.uuid4())
        existing = self.repository.get_intent_by_idempotency(idempotency_key)
        if existing is not None:
            return CheckoutResult(
                intent=self.repository.intent_public(
                    existing,
                    configuration_status=self._rail_status(PaidRail(existing["rail"])),
                ),
                notice=self._checkout_notice(PaidRail(existing["rail"]), IntentStatus(existing["status"])),
            )
        rail = request.rail
        config_status = self._rail_status(rail)
        if config_status is RailConfigStatus.not_configured:
            row = self.repository.insert_intent(
                idempotency_key=idempotency_key,
                rail=rail,
                status=IntentStatus.not_configured,
                amount=None,
                currency=None,
                checkout_url=None,
                treasury_address=None,
                reference=None,
                mint=None,
                provider_intent_id=None,
            )
            return CheckoutResult(
                intent=self.repository.intent_public(row, configuration_status=config_status),
                notice=self._checkout_notice(rail, IntentStatus.not_configured),
            )
        if rail in {PaidRail.fiat_lemon_squeezy, PaidRail.fiat_paddle}:
            return self._create_fiat_checkout(rail, idempotency_key)
        return self._create_solana_checkout(rail, idempotency_key)

    def _create_fiat_checkout(self, rail: PaidRail, idempotency_key: str) -> CheckoutResult:
        config = (
            self._lemon_config() if rail is PaidRail.fiat_lemon_squeezy else self._paddle_config()
        )
        pending = self.repository.insert_intent(
            idempotency_key=idempotency_key,
            rail=rail,
            status=IntentStatus.pending,
            amount=config.amount,
            currency=config.currency,
            checkout_url=None,
            treasury_address=None,
            reference=None,
            mint=None,
            provider_intent_id=None,
        )
        try:
            session = self.fiat_client.create_checkout(
                config,
                intent_id=pending["id"],
                idempotency_key=idempotency_key,
            )
        except FiatPaymentError as exc:
            self.repository.update_intent_status(pending["id"], IntentStatus.failed)
            raise LicensingValidationError(
                "Fiat checkout could not be created.",
                code=exc.code,
            ) from exc
        conn = self.repository._conn()
        conn.execute(
            "UPDATE payment_intents SET checkout_url=?, provider_intent_id=?, status=?, "
            "updated_at=? WHERE id=?",
            (
                session.checkout_url,
                session.provider_intent_id,
                IntentStatus.created.value,
                _now_iso(),
                pending["id"],
            ),
        )
        conn.commit()
        row = self.repository.get_intent_by_id(pending["id"])
        return CheckoutResult(
            intent=self.repository.intent_public(row, configuration_status=RailConfigStatus.configured),
            notice=self._checkout_notice(rail, IntentStatus.created),
        )

    def _create_solana_checkout(self, rail: PaidRail, idempotency_key: str) -> CheckoutResult:
        config = self._solana_config()
        amount = config.usdc_amount if rail is PaidRail.solana_usdc else config.sol_amount
        mint = config.usdc_mint if rail is PaidRail.solana_usdc else None
        currency = "USDC" if rail is PaidRail.solana_usdc else "SOL"
        reference = f"JOBN-{secrets.token_hex(8)}"
        row = self.repository.insert_intent(
            idempotency_key=idempotency_key,
            rail=rail,
            status=IntentStatus.created,
            amount=amount,
            currency=currency,
            checkout_url=None,
            treasury_address=config.treasury_address,
            reference=reference,
            mint=mint,
            provider_intent_id=None,
        )
        return CheckoutResult(
            intent=self.repository.intent_public(row, configuration_status=RailConfigStatus.configured),
            notice=self._checkout_notice(rail, IntentStatus.created),
        )

    def verify_solana_receipt(self, request: VerifySolanaReceiptRequest) -> ReceiptVerificationResult:
        intent = self.repository.get_intent_by_id(request.intent_id)
        rail = PaidRail(intent["rail"])
        if rail not in {PaidRail.solana_usdc, PaidRail.solana_sol}:
            raise LicensingValidationError("Payment intent is not a Solana rail.")
        existing = self.repository.get_receipt_by_event(request.transaction_signature)
        if existing is not None:
            return ReceiptVerificationResult(
                receipt=self.repository.receipt_public(existing),
                license=self.get_status(),
                pending_signed_token=not bool(existing["license_activated"]),
            )
        config = self._solana_config()
        if not config.configured_for(rail) or not config.rpc_url:
            receipt = self.repository.insert_receipt(
                intent_id=intent["id"],
                idempotency_key=f"solana:{request.transaction_signature}",
                rail=rail,
                provider_event_id=request.transaction_signature,
                payload_digest=payload_digest(request.transaction_signature.encode("utf-8")),
                verification_status=ReceiptStatus.not_configured,
                license_activated=False,
            )
            return ReceiptVerificationResult(
                receipt=self.repository.receipt_public(receipt),
                license=self.get_status(),
                pending_signed_token=False,
            )
        try:
            verified = self.solana_verifier.verify_receipt(
                rpc_url=config.rpc_url,
                signature=request.transaction_signature,
                expected_treasury=str(intent["treasury_address"]),
                expected_amount=str(intent["amount"]),
                expected_mint=intent["mint"],
                expected_reference=str(intent["reference"]),
                rail=rail,
            )
        except SolanaPaymentError as exc:
            receipt = self.repository.insert_receipt(
                intent_id=intent["id"],
                idempotency_key=f"solana:{request.transaction_signature}",
                rail=rail,
                provider_event_id=request.transaction_signature,
                payload_digest=payload_digest(request.transaction_signature.encode("utf-8")),
                verification_status=ReceiptStatus.rejected,
                license_activated=False,
            )
            logger.info("solana receipt rejected code=%s", exc.code)
            return ReceiptVerificationResult(
                receipt=self.repository.receipt_public(receipt),
                license=self.get_status(),
                pending_signed_token=False,
            )
        token = None
        if request.license_token is not None:
            token = request.license_token.get_secret_value()
        activated = self._activate_from_payment(
            rail=PaymentRail(rail.value),
            license_token=token,
        )
        receipt = self.repository.insert_receipt(
            intent_id=intent["id"],
            idempotency_key=f"solana:{verified.signature}",
            rail=rail,
            provider_event_id=verified.signature,
            payload_digest=payload_digest(verified.signature.encode("utf-8")),
            verification_status=ReceiptStatus.verified,
            license_activated=activated,
        )
        self.repository.update_intent_status(intent["id"], IntentStatus.verified)
        return ReceiptVerificationResult(
            receipt=self.repository.receipt_public(receipt),
            license=self.get_status(),
            pending_signed_token=not activated,
        )

    def handle_lemon_squeezy_webhook(self, raw_body: bytes, signature: str) -> ReceiptVerificationResult:
        config = self._lemon_config()
        if not config.webhook_configured or not config.webhook_secret:
            raise FiatPaymentError("Lemon Squeezy webhook is not configured.", code="not_configured")
        verify_lemon_squeezy_signature(raw_body, signature, config.webhook_secret)
        event = parse_lemon_squeezy_event(raw_body)
        return self._apply_fiat_event(PaidRail.fiat_lemon_squeezy, event)

    def handle_paddle_webhook(self, raw_body: bytes, signature: str) -> ReceiptVerificationResult:
        config = self._paddle_config()
        if not config.webhook_configured or not config.webhook_secret:
            raise FiatPaymentError("Paddle webhook is not configured.", code="not_configured")
        verify_paddle_signature(raw_body, signature, config.webhook_secret)
        event = parse_paddle_event(raw_body)
        return self._apply_fiat_event(PaidRail.fiat_paddle, event)

    def _apply_fiat_event(self, rail: PaidRail, event) -> ReceiptVerificationResult:
        existing = self.repository.get_receipt_by_event(event.event_id)
        if existing is not None:
            replayed = self.repository.receipt_public(existing)
            return ReceiptVerificationResult(
                receipt=replayed.model_copy(update={"verification_status": ReceiptStatus.replayed}),
                license=self.get_status(),
                pending_signed_token=not bool(existing["license_activated"]),
            )
        if not event.paid:
            receipt = self.repository.insert_receipt(
                intent_id=event.custom_intent_id,
                idempotency_key=f"{rail.value}:{event.event_id}",
                rail=rail,
                provider_event_id=event.event_id,
                payload_digest=event.digest,
                verification_status=ReceiptStatus.rejected,
                license_activated=False,
            )
            return ReceiptVerificationResult(
                receipt=self.repository.receipt_public(receipt),
                license=self.get_status(),
                pending_signed_token=False,
            )
        activated = self._activate_from_payment(
            rail=PaymentRail(rail.value),
            license_token=event.license_token,
        )
        intent_id = event.custom_intent_id
        if intent_id:
            try:
                self.repository.update_intent_status(intent_id, IntentStatus.verified)
            except PaymentIntentNotFoundError:
                intent_id = None
        receipt = self.repository.insert_receipt(
            intent_id=intent_id,
            idempotency_key=f"{rail.value}:{event.event_id}",
            rail=rail,
            provider_event_id=event.event_id,
            payload_digest=event.digest,
            verification_status=ReceiptStatus.verified,
            license_activated=activated,
        )
        logger.info("fiat webhook verified rail=%s activated=%s", rail.value, activated)
        return ReceiptVerificationResult(
            receipt=self.repository.receipt_public(receipt),
            license=self.get_status(),
            pending_signed_token=not activated,
        )

    def _activate_from_payment(self, *, rail: PaymentRail, license_token: str | None) -> bool:
        token = (license_token or "").strip() or None
        if token is None:
            minted = self._mint_license_token(rail)
            token = minted
        if not token:
            return False
        self.activate(token)
        return True

    def _mint_license_token(self, rail: PaymentRail) -> str | None:
        signing_key = self._signing_key()
        if signing_key is None:
            return None
        payload = build_license_payload(
            license_id=str(uuid.uuid4()),
            issued_at=_now_iso(),
            payment_rail=rail,
        )
        return sign_license_token(signing_key, payload)

    def list_intents(self) -> list[PaymentIntentPublic]:
        return [
            self.repository.intent_public(
                row,
                configuration_status=self._rail_status(PaidRail(row["rail"])),
            )
            for row in self.repository.list_intents()
        ]

    def list_receipts(self) -> list[PaymentReceiptPublic]:
        return [self.repository.receipt_public(row) for row in self.repository.list_receipts()]

    def _checkout_notice(self, rail: PaidRail, status: IntentStatus) -> str:
        if status is IntentStatus.not_configured:
            return (
                f"El riel {rail.value} no está configurado. JOBN sigue usable en Free Local "
                "sin wallet ni pago."
            )
        if rail in {PaidRail.solana_usdc, PaidRail.solana_sol}:
            return (
                "Envía el importe exacto a la tesorería indicada e incluye la referencia. "
                "JOBN no conecta una wallet; pega después la firma de la transacción."
            )
        return (
            "Completa el pago único en el checkout del proveedor. La licencia 1.x no incluye "
            "servicios cloud ilimitados."
        )
