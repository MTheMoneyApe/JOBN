"""Domain models for MISSION-19 perpetual 1.x licensing and dual-rail payments."""

from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field, SecretStr


class LicenseTier(StrEnum):
    free_local = "free_local"
    personal_1x_perpetual = "personal_1x_perpetual"


class PaymentRail(StrEnum):
    none = "none"
    fiat_lemon_squeezy = "fiat_lemon_squeezy"
    fiat_paddle = "fiat_paddle"
    solana_usdc = "solana_usdc"
    solana_sol = "solana_sol"


class PaidRail(StrEnum):
    fiat_lemon_squeezy = "fiat_lemon_squeezy"
    fiat_paddle = "fiat_paddle"
    solana_usdc = "solana_usdc"
    solana_sol = "solana_sol"


class VerificationStatus(StrEnum):
    unlicensed = "unlicensed"
    valid = "valid"
    invalid = "invalid"
    deactivated = "deactivated"


class IntentStatus(StrEnum):
    created = "created"
    not_configured = "not_configured"
    pending = "pending"
    verified = "verified"
    failed = "failed"
    expired = "expired"


class ReceiptStatus(StrEnum):
    verified = "verified"
    rejected = "rejected"
    replayed = "replayed"
    not_configured = "not_configured"


class RailConfigStatus(StrEnum):
    not_configured = "not_configured"
    configured = "configured"


LICENSE_PRODUCT = "JOBN"
LICENSE_MAJOR_VERSION = 1
LICENSE_TOKEN_PREFIX = "JOBN1"
WORKSPACE_LICENSE_ID = "workspace"
MAX_LICENSE_TOKEN_LENGTH = 4096
MAX_IDEMPOTENCY_KEY_LENGTH = 128
MAX_CHECKOUT_URL_LENGTH = 2000
MAX_TX_SIGNATURE_LENGTH = 128
MAX_WEBHOOK_BYTES = 65536
MAX_ACTIVATE_BYTES = 8192
MAX_CHECKOUT_BYTES = 4096

DEFAULT_SOLANA_USDC_MINT = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"
# JOBN 1.x offline verification public key (Ed25519, raw 32 bytes, hex).
# The matching signing key is never stored in this repository.
DEFAULT_LICENSE_PUBLIC_KEY_HEX = (
    "d936d94ca0ac3c0146f3aefe1e3b54ba1c862f26de35316f258fdabb9f270737"
)

CLOUD_SERVICES_NOTE = (
    "Los servicios cloud opcionales (BYOK / créditos prepago) son independientes "
    "de la licencia perpetua 1.x y no están incluidos como APIs cloud ilimitadas."
)
FREE_LOCAL_NOTICE = (
    "El uso básico de JOBN es gratuito en modo Free Local: no requiere wallet, "
    "pago, inicio de sesión cloud ni conocimientos de blockchain."
)
PERPETUAL_NOTICE = (
    "JOBN Personal 1.x Perpetual es una licencia de pago único para la línea 1.x. "
    "No es una suscripción recurrente. Tras la activación, la licencia se verifica "
    "100% offline con una firma criptográfica Ed25519 almacenada cifrada en SQLCipher."
)
WALLET_OPTIONAL_NOTICE = (
    "El riel Solana USDC/SOL es opcional. JOBN no exige conectar una wallet para "
    "el uso local ni para activar una licencia emitida por otro riel."
)
STORAGE_BADGE = "SQLCipher local · 127.0.0.1"


class LicenseStatusPublic(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    tier: LicenseTier
    tier_label: str
    payment_rail: PaymentRail
    license_key_masked: str | None = None
    verification_status: VerificationStatus
    activated_at: str | None = None
    basic_use_free: bool = True
    wallet_required: bool = False
    cloud_login_required: bool = False
    offline_verification: bool = True
    perpetual_major_version: int = LICENSE_MAJOR_VERSION
    cloud_services_note: str = CLOUD_SERVICES_NOTE
    free_local_notice: str = FREE_LOCAL_NOTICE
    perpetual_notice: str = PERPETUAL_NOTICE
    wallet_optional_notice: str = WALLET_OPTIONAL_NOTICE
    fiat_lemon_squeezy: RailConfigStatus
    fiat_paddle: RailConfigStatus
    solana_usdc: RailConfigStatus
    solana_sol: RailConfigStatus
    storage_badge: str = STORAGE_BADGE


class ActivateLicenseRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    license_token: SecretStr = Field(min_length=16, max_length=MAX_LICENSE_TOKEN_LENGTH)


class DeactivateLicenseRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    explicit_confirmation: bool = False


class CreateCheckoutRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    rail: PaidRail
    idempotency_key: str | None = Field(default=None, max_length=MAX_IDEMPOTENCY_KEY_LENGTH)


class VerifySolanaReceiptRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    intent_id: str = Field(min_length=8, max_length=64)
    transaction_signature: str = Field(min_length=32, max_length=MAX_TX_SIGNATURE_LENGTH)
    license_token: SecretStr | None = Field(default=None, max_length=MAX_LICENSE_TOKEN_LENGTH)


class PaymentIntentPublic(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    id: str
    idempotency_key: str
    rail: PaidRail
    status: IntentStatus
    amount: str | None = None
    currency: str | None = None
    checkout_url: str | None = None
    treasury_address: str | None = None
    reference: str | None = None
    mint: str | None = None
    wallet_required: bool = False
    configuration_status: RailConfigStatus
    created_at: str
    updated_at: str


class PaymentReceiptPublic(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    id: str
    intent_id: str | None = None
    idempotency_key: str
    rail: PaidRail
    provider_event_id: str | None = None
    payload_digest: str
    verification_status: ReceiptStatus
    license_activated: bool
    created_at: str


class CheckoutResult(BaseModel):
    intent: PaymentIntentPublic
    notice: str


class ReceiptVerificationResult(BaseModel):
    receipt: PaymentReceiptPublic
    license: LicenseStatusPublic
    pending_signed_token: bool = False
