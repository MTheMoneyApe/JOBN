"""Offline Ed25519 license token issue/verify helpers for MISSION-19."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import re
from typing import Any

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from .licensing_models import (
    LICENSE_MAJOR_VERSION,
    LICENSE_PRODUCT,
    LICENSE_TOKEN_PREFIX,
    MAX_LICENSE_TOKEN_LENGTH,
    PaymentRail,
)

_TOKEN_RE = re.compile(
    r"\A"
    + re.escape(LICENSE_TOKEN_PREFIX)
    + r"\.([A-Za-z0-9_-]+)\.([A-Za-z0-9_-]+)\Z"
)
_HEX_KEY_RE = re.compile(r"\A[0-9a-fA-F]{64}\Z")


class LicenseCryptoError(ValueError):
    def __init__(self, message: str, *, code: str = "invalid_license") -> None:
        super().__init__(message)
        self.code = code


def mask_license_key(value: str | None) -> str | None:
    if value is None:
        return None
    stripped = value.strip()
    if not stripped:
        return None
    if len(stripped) <= 4:
        return "****"
    return f"****{stripped[-4:]}"


def payload_digest(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def canonical_payload_bytes(payload: dict[str, Any]) -> bytes:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode(
        "utf-8"
    )


def _b64url_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _b64url_decode(value: str) -> bytes:
    padding = "=" * ((4 - len(value) % 4) % 4)
    try:
        return base64.urlsafe_b64decode(value + padding)
    except (ValueError, TypeError) as exc:
        raise LicenseCryptoError("License token encoding is invalid.") from exc


def load_public_key(value: str | bytes | None) -> Ed25519PublicKey:
    if value is None:
        raise LicenseCryptoError("License verification key is missing.", code="key_missing")
    if isinstance(value, bytes):
        raw = value
    else:
        cleaned = value.strip()
        if _HEX_KEY_RE.fullmatch(cleaned):
            raw = bytes.fromhex(cleaned)
        else:
            raw = _b64url_decode(cleaned)
    if len(raw) != 32:
        raise LicenseCryptoError("License verification key is invalid.", code="key_invalid")
    return Ed25519PublicKey.from_public_bytes(raw)


def load_private_key(value: str | bytes) -> Ed25519PrivateKey:
    if isinstance(value, bytes):
        raw = value
    else:
        cleaned = value.strip()
        if _HEX_KEY_RE.fullmatch(cleaned):
            raw = bytes.fromhex(cleaned)
        else:
            raw = _b64url_decode(cleaned)
    if len(raw) != 32:
        raise LicenseCryptoError("License signing key is invalid.", code="key_invalid")
    return Ed25519PrivateKey.from_private_bytes(raw)


def public_key_hex(private_key: Ed25519PrivateKey) -> str:
    return private_key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw).hex()


def build_license_payload(
    *,
    license_id: str,
    issued_at: str,
    payment_rail: PaymentRail | str,
    product: str = LICENSE_PRODUCT,
    major_version: int = LICENSE_MAJOR_VERSION,
    tier: str = "personal_1x_perpetual",
) -> dict[str, Any]:
    rail = payment_rail.value if isinstance(payment_rail, PaymentRail) else str(payment_rail)
    return {
        "issued_at": issued_at,
        "license_id": license_id,
        "major_version": major_version,
        "payment_rail": rail,
        "product": product,
        "tier": tier,
    }


def sign_license_token(private_key: Ed25519PrivateKey, payload: dict[str, Any]) -> str:
    body = canonical_payload_bytes(payload)
    signature = private_key.sign(body)
    return f"{LICENSE_TOKEN_PREFIX}.{_b64url_encode(body)}.{_b64url_encode(signature)}"


def parse_license_token(token: str) -> tuple[dict[str, Any], bytes, bytes]:
    cleaned = (token or "").strip()
    if not cleaned or len(cleaned) > MAX_LICENSE_TOKEN_LENGTH:
        raise LicenseCryptoError("License token is invalid.")
    match = _TOKEN_RE.fullmatch(cleaned)
    if match is None:
        raise LicenseCryptoError("License token is invalid.")
    body = _b64url_decode(match.group(1))
    signature = _b64url_decode(match.group(2))
    if len(signature) != 64:
        raise LicenseCryptoError("License token is invalid.")
    try:
        payload = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise LicenseCryptoError("License token is invalid.") from exc
    if not isinstance(payload, dict):
        raise LicenseCryptoError("License token is invalid.")
    if canonical_payload_bytes(payload) != body:
        raise LicenseCryptoError("License token is invalid.")
    return payload, body, signature


def verify_license_token(
    token: str,
    public_key: Ed25519PublicKey,
    *,
    expected_product: str = LICENSE_PRODUCT,
    expected_major_version: int = LICENSE_MAJOR_VERSION,
) -> dict[str, Any]:
    payload, body, signature = parse_license_token(token)
    try:
        public_key.verify(signature, body)
    except InvalidSignature as exc:
        raise LicenseCryptoError("License signature is invalid.", code="tampered_license") from exc
    if payload.get("product") != expected_product:
        raise LicenseCryptoError("License product does not match JOBN.", code="wrong_product")
    if payload.get("major_version") != expected_major_version:
        raise LicenseCryptoError(
            "License major version is not 1.x.",
            code="wrong_major_version",
        )
    if payload.get("tier") != "personal_1x_perpetual":
        raise LicenseCryptoError("License tier is not supported.", code="wrong_tier")
    license_id = payload.get("license_id")
    if not isinstance(license_id, str) or not license_id.strip():
        raise LicenseCryptoError("License token is invalid.")
    rail = payload.get("payment_rail")
    allowed_rails = {
        PaymentRail.fiat_lemon_squeezy.value,
        PaymentRail.fiat_paddle.value,
        PaymentRail.solana_usdc.value,
        PaymentRail.solana_sol.value,
        PaymentRail.none.value,
    }
    if rail not in allowed_rails:
        raise LicenseCryptoError("License payment rail is invalid.")
    return payload


def hmac_sha256_hex(secret: str, message: bytes) -> str:
    return hmac.new(secret.encode("utf-8"), message, hashlib.sha256).hexdigest()


def constant_time_equals(left: str, right: str) -> bool:
    return hmac.compare_digest(left.encode("utf-8"), right.encode("utf-8"))
