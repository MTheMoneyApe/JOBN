"""Lemon Squeezy / Paddle fiat adapters with HMAC webhook verification."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Protocol

import httpx

from .licensing_crypto import constant_time_equals, hmac_sha256_hex, payload_digest
from .licensing_models import MAX_WEBHOOK_BYTES, PaidRail, RailConfigStatus

LEMON_SQUEEZY_API = "https://api.lemonsqueezy.com/v1/checkouts"
PADDLE_API = "https://api.paddle.com/transactions"
HTTP_TIMEOUT = 10.0


class FiatPaymentError(ValueError):
    def __init__(self, message: str, *, code: str = "fiat_payment_error") -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class FiatCheckoutConfig:
    rail: PaidRail
    api_key: str | None
    webhook_secret: str | None
    store_id: str | None
    variant_or_price_id: str | None
    amount: str | None
    currency: str | None

    @property
    def checkout_configured(self) -> bool:
        if not (self.api_key and self.variant_or_price_id and self.amount and self.currency):
            return False
        if self.rail is PaidRail.fiat_lemon_squeezy:
            return bool(self.store_id)
        return True

    @property
    def webhook_configured(self) -> bool:
        return bool(self.webhook_secret)

    @property
    def status(self) -> RailConfigStatus:
        if self.checkout_configured or self.webhook_configured:
            return RailConfigStatus.configured
        return RailConfigStatus.not_configured


@dataclass(frozen=True)
class FiatCheckoutSession:
    checkout_url: str | None
    provider_intent_id: str | None
    amount: str
    currency: str


@dataclass(frozen=True)
class FiatWebhookEvent:
    event_id: str
    event_name: str
    paid: bool
    license_token: str | None
    custom_intent_id: str | None
    digest: str


class FiatCheckoutClient(Protocol):
    def create_checkout(
        self,
        config: FiatCheckoutConfig,
        *,
        intent_id: str,
        idempotency_key: str,
    ) -> FiatCheckoutSession: ...


class HttpFiatCheckoutClient:
    def __init__(self, transport: httpx.BaseTransport | None = None) -> None:
        self._transport = transport

    def create_checkout(
        self,
        config: FiatCheckoutConfig,
        *,
        intent_id: str,
        idempotency_key: str,
    ) -> FiatCheckoutSession:
        if not config.checkout_configured:
            raise FiatPaymentError("Fiat checkout is not configured.", code="not_configured")
        if config.rail is PaidRail.fiat_lemon_squeezy:
            return self._lemon_checkout(config, intent_id=intent_id, idempotency_key=idempotency_key)
        if config.rail is PaidRail.fiat_paddle:
            return self._paddle_checkout(config, intent_id=intent_id, idempotency_key=idempotency_key)
        raise FiatPaymentError("Unsupported fiat rail.")

    def _client(self) -> httpx.Client:
        return httpx.Client(
            transport=self._transport,
            timeout=HTTP_TIMEOUT,
            follow_redirects=False,
        )

    def _lemon_checkout(
        self,
        config: FiatCheckoutConfig,
        *,
        intent_id: str,
        idempotency_key: str,
    ) -> FiatCheckoutSession:
        payload = {
            "data": {
                "type": "checkouts",
                "attributes": {
                    "checkout_data": {
                        "custom": {
                            "jobn_intent_id": intent_id,
                            "jobn_idempotency_key": idempotency_key,
                        }
                    }
                },
                "relationships": {
                    "store": {"data": {"type": "stores", "id": str(config.store_id)}},
                    "variant": {
                        "data": {"type": "variants", "id": str(config.variant_or_price_id)}
                    },
                },
            }
        }
        headers = {
            "Accept": "application/vnd.api+json",
            "Content-Type": "application/vnd.api+json",
            "Authorization": f"Bearer {config.api_key}",
        }
        with self._client() as client:
            response = client.post(LEMON_SQUEEZY_API, headers=headers, json=payload)
        if response.status_code >= 400:
            raise FiatPaymentError("Lemon Squeezy checkout failed.", code="checkout_failed")
        data = response.json().get("data") or {}
        attributes = data.get("attributes") or {}
        url = attributes.get("url")
        return FiatCheckoutSession(
            checkout_url=url if isinstance(url, str) else None,
            provider_intent_id=str(data.get("id")) if data.get("id") is not None else None,
            amount=str(config.amount),
            currency=str(config.currency),
        )

    def _paddle_checkout(
        self,
        config: FiatCheckoutConfig,
        *,
        intent_id: str,
        idempotency_key: str,
    ) -> FiatCheckoutSession:
        payload = {
            "items": [{"price_id": config.variant_or_price_id, "quantity": 1}],
            "custom_data": {
                "jobn_intent_id": intent_id,
                "jobn_idempotency_key": idempotency_key,
            },
        }
        headers = {
            "Authorization": f"Bearer {config.api_key}",
            "Content-Type": "application/json",
        }
        with self._client() as client:
            response = client.post(PADDLE_API, headers=headers, json=payload)
        if response.status_code >= 400:
            raise FiatPaymentError("Paddle checkout failed.", code="checkout_failed")
        data = response.json().get("data") or {}
        checkout = data.get("checkout") or {}
        url = checkout.get("url") if isinstance(checkout, dict) else None
        return FiatCheckoutSession(
            checkout_url=url if isinstance(url, str) else None,
            provider_intent_id=str(data.get("id")) if data.get("id") is not None else None,
            amount=str(config.amount),
            currency=str(config.currency),
        )


def verify_lemon_squeezy_signature(raw_body: bytes, signature: str, secret: str) -> None:
    if not secret:
        raise FiatPaymentError("Lemon Squeezy webhook is not configured.", code="not_configured")
    if len(raw_body) > MAX_WEBHOOK_BYTES:
        raise FiatPaymentError("Webhook payload is too large.", code="payload_too_large")
    expected = hmac_sha256_hex(secret, raw_body)
    provided = (signature or "").strip().lower()
    if not provided or not constant_time_equals(expected, provided):
        raise FiatPaymentError("Webhook signature is invalid.", code="invalid_signature")


def verify_paddle_signature(raw_body: bytes, signature_header: str, secret: str) -> None:
    if not secret:
        raise FiatPaymentError("Paddle webhook is not configured.", code="not_configured")
    if len(raw_body) > MAX_WEBHOOK_BYTES:
        raise FiatPaymentError("Webhook payload is too large.", code="payload_too_large")
    parts: dict[str, str] = {}
    for item in (signature_header or "").split(";"):
        if "=" not in item:
            continue
        key, value = item.split("=", 1)
        parts[key.strip()] = value.strip()
    timestamp = parts.get("ts", "")
    digest = parts.get("h1", "").lower()
    if not timestamp or not digest:
        raise FiatPaymentError("Webhook signature is invalid.", code="invalid_signature")
    signed = f"{timestamp}:".encode() + raw_body
    expected = hmac_sha256_hex(secret, signed)
    if not constant_time_equals(expected, digest):
        raise FiatPaymentError("Webhook signature is invalid.", code="invalid_signature")


def parse_lemon_squeezy_event(raw_body: bytes) -> FiatWebhookEvent:
    payload = _load_json(raw_body)
    meta = payload.get("meta") if isinstance(payload.get("meta"), dict) else {}
    data = payload.get("data") if isinstance(payload.get("data"), dict) else {}
    attributes = data.get("attributes") if isinstance(data.get("attributes"), dict) else {}
    custom = meta.get("custom_data") if isinstance(meta.get("custom_data"), dict) else {}
    event_name = str(meta.get("event_name") or "")
    event_id = str(data.get("id") or meta.get("webhook_id") or payload_digest(raw_body))
    status = str(attributes.get("status") or "").lower()
    paid = event_name in {"order_created", "subscription_payment_success"} or status in {
        "paid",
        "completed",
    }
    token = custom.get("license_token")
    intent_id = custom.get("jobn_intent_id")
    return FiatWebhookEvent(
        event_id=event_id,
        event_name=event_name or status or "unknown",
        paid=paid,
        license_token=token if isinstance(token, str) and token.strip() else None,
        custom_intent_id=intent_id if isinstance(intent_id, str) and intent_id.strip() else None,
        digest=payload_digest(raw_body),
    )


def parse_paddle_event(raw_body: bytes) -> FiatWebhookEvent:
    payload = _load_json(raw_body)
    data = payload.get("data") if isinstance(payload.get("data"), dict) else {}
    custom = data.get("custom_data") if isinstance(data.get("custom_data"), dict) else {}
    event_name = str(payload.get("event_type") or payload.get("event_name") or "")
    event_id = str(payload.get("event_id") or data.get("id") or payload_digest(raw_body))
    status = str(data.get("status") or "").lower()
    paid = event_name in {"transaction.completed", "transaction.paid"} or status in {
        "completed",
        "paid",
        "billed",
    }
    token = custom.get("license_token")
    intent_id = custom.get("jobn_intent_id")
    return FiatWebhookEvent(
        event_id=event_id,
        event_name=event_name or status or "unknown",
        paid=paid,
        license_token=token if isinstance(token, str) and token.strip() else None,
        custom_intent_id=intent_id if isinstance(intent_id, str) and intent_id.strip() else None,
        digest=payload_digest(raw_body),
    )


def _load_json(raw_body: bytes) -> dict[str, Any]:
    try:
        payload = json.loads(raw_body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise FiatPaymentError("Webhook payload is invalid.", code="invalid_payload") from exc
    if not isinstance(payload, dict):
        raise FiatPaymentError("Webhook payload is invalid.", code="invalid_payload")
    return payload
