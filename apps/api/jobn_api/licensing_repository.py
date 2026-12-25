"""Encrypted SQLCipher repository for MISSION-19 licenses and payments."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from .licensing_models import (
    CLOUD_SERVICES_NOTE,
    WORKSPACE_LICENSE_ID,
    IntentStatus,
    LicenseTier,
    PaidRail,
    PaymentIntentPublic,
    PaymentRail,
    PaymentReceiptPublic,
    RailConfigStatus,
    ReceiptStatus,
    VerificationStatus,
)
from .repository import NotFoundError
from .storage import EncryptedStorage


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


class PaymentIntentNotFoundError(NotFoundError):
    pass


class LicensingRepository:
    def __init__(self, storage: EncryptedStorage):
        self.storage = storage

    def _conn(self):
        return self.storage.unlock()

    def get_license_row(self) -> Any | None:
        return self._conn().execute(
            "SELECT * FROM license_records WHERE id=?",
            (WORKSPACE_LICENSE_ID,),
        ).fetchone()

    def ensure_free_local(self) -> Any:
        existing = self.get_license_row()
        if existing is not None:
            return existing
        now = _now_iso()
        conn = self._conn()
        conn.execute(
            "INSERT INTO license_records("
            "id, tier, payment_rail, license_token, license_key_masked, "
            "verification_status, activated_at, cloud_services_note, created_at, updated_at) "
            "VALUES(?,?,?,?,?,?,?,?,?,?)",
            (
                WORKSPACE_LICENSE_ID,
                LicenseTier.free_local.value,
                PaymentRail.none.value,
                None,
                None,
                VerificationStatus.unlicensed.value,
                None,
                CLOUD_SERVICES_NOTE,
                now,
                now,
            ),
        )
        conn.commit()
        row = self.get_license_row()
        assert row is not None
        return row

    def store_activated_license(
        self,
        *,
        payment_rail: PaymentRail,
        license_token: str,
        license_key_masked: str,
        activated_at: str,
    ) -> Any:
        self.ensure_free_local()
        now = _now_iso()
        conn = self._conn()
        conn.execute(
            "UPDATE license_records SET tier=?, payment_rail=?, license_token=?, "
            "license_key_masked=?, verification_status=?, activated_at=?, "
            "cloud_services_note=?, updated_at=? WHERE id=?",
            (
                LicenseTier.personal_1x_perpetual.value,
                payment_rail.value,
                license_token,
                license_key_masked,
                VerificationStatus.valid.value,
                activated_at,
                CLOUD_SERVICES_NOTE,
                now,
                WORKSPACE_LICENSE_ID,
            ),
        )
        conn.commit()
        row = self.get_license_row()
        assert row is not None
        return row

    def deactivate_license(self) -> Any:
        self.ensure_free_local()
        now = _now_iso()
        conn = self._conn()
        conn.execute(
            "UPDATE license_records SET tier=?, payment_rail=?, license_token=NULL, "
            "license_key_masked=NULL, verification_status=?, activated_at=NULL, "
            "cloud_services_note=?, updated_at=? WHERE id=?",
            (
                LicenseTier.free_local.value,
                PaymentRail.none.value,
                VerificationStatus.deactivated.value,
                CLOUD_SERVICES_NOTE,
                now,
                WORKSPACE_LICENSE_ID,
            ),
        )
        conn.commit()
        row = self.get_license_row()
        assert row is not None
        return row

    def get_intent_by_id(self, intent_id: str) -> Any:
        row = self._conn().execute(
            "SELECT * FROM payment_intents WHERE id=?",
            (intent_id,),
        ).fetchone()
        if row is None:
            raise PaymentIntentNotFoundError("Payment intent not found.")
        return row

    def get_intent_by_idempotency(self, idempotency_key: str) -> Any | None:
        return self._conn().execute(
            "SELECT * FROM payment_intents WHERE idempotency_key=?",
            (idempotency_key,),
        ).fetchone()

    def insert_intent(
        self,
        *,
        idempotency_key: str,
        rail: PaidRail,
        status: IntentStatus,
        amount: str | None,
        currency: str | None,
        checkout_url: str | None,
        treasury_address: str | None,
        reference: str | None,
        mint: str | None,
        provider_intent_id: str | None,
    ) -> Any:
        now = _now_iso()
        intent_id = str(uuid.uuid4())
        conn = self._conn()
        conn.execute(
            "INSERT INTO payment_intents("
            "id, idempotency_key, rail, status, amount, currency, checkout_url, "
            "treasury_address, reference, mint, provider_intent_id, created_at, updated_at) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                intent_id,
                idempotency_key,
                rail.value,
                status.value,
                amount,
                currency,
                checkout_url,
                treasury_address,
                reference,
                mint,
                provider_intent_id,
                now,
                now,
            ),
        )
        conn.commit()
        return self.get_intent_by_id(intent_id)

    def update_intent_status(self, intent_id: str, status: IntentStatus) -> Any:
        now = _now_iso()
        conn = self._conn()
        conn.execute(
            "UPDATE payment_intents SET status=?, updated_at=? WHERE id=?",
            (status.value, now, intent_id),
        )
        conn.commit()
        return self.get_intent_by_id(intent_id)

    def list_intents(self) -> list[Any]:
        return list(
            self._conn().execute(
                "SELECT * FROM payment_intents ORDER BY created_at DESC"
            ).fetchall()
        )

    def get_receipt_by_event(self, provider_event_id: str) -> Any | None:
        return self._conn().execute(
            "SELECT * FROM payment_receipts WHERE provider_event_id=?",
            (provider_event_id,),
        ).fetchone()

    def get_receipt_by_idempotency(self, idempotency_key: str) -> Any | None:
        return self._conn().execute(
            "SELECT * FROM payment_receipts WHERE idempotency_key=?",
            (idempotency_key,),
        ).fetchone()

    def insert_receipt(
        self,
        *,
        intent_id: str | None,
        idempotency_key: str,
        rail: PaidRail,
        provider_event_id: str | None,
        payload_digest: str,
        verification_status: ReceiptStatus,
        license_activated: bool,
    ) -> Any:
        now = _now_iso()
        receipt_id = str(uuid.uuid4())
        conn = self._conn()
        conn.execute(
            "INSERT INTO payment_receipts("
            "id, intent_id, idempotency_key, rail, provider_event_id, payload_digest, "
            "verification_status, license_activated, created_at) "
            "VALUES(?,?,?,?,?,?,?,?,?)",
            (
                receipt_id,
                intent_id,
                idempotency_key,
                rail.value,
                provider_event_id,
                payload_digest,
                verification_status.value,
                1 if license_activated else 0,
                now,
            ),
        )
        conn.commit()
        row = conn.execute(
            "SELECT * FROM payment_receipts WHERE id=?",
            (receipt_id,),
        ).fetchone()
        assert row is not None
        return row

    def list_receipts(self) -> list[Any]:
        return list(
            self._conn().execute(
                "SELECT * FROM payment_receipts ORDER BY created_at DESC"
            ).fetchall()
        )

    def intent_public(
        self,
        row: Any,
        *,
        configuration_status: RailConfigStatus,
    ) -> PaymentIntentPublic:
        return PaymentIntentPublic(
            id=row["id"],
            idempotency_key=row["idempotency_key"],
            rail=PaidRail(row["rail"]),
            status=IntentStatus(row["status"]),
            amount=row["amount"],
            currency=row["currency"],
            checkout_url=row["checkout_url"],
            treasury_address=row["treasury_address"],
            reference=row["reference"],
            mint=row["mint"],
            wallet_required=False,
            configuration_status=configuration_status,
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    def receipt_public(self, row: Any) -> PaymentReceiptPublic:
        return PaymentReceiptPublic(
            id=row["id"],
            intent_id=row["intent_id"],
            idempotency_key=row["idempotency_key"],
            rail=PaidRail(row["rail"]),
            provider_event_id=row["provider_event_id"],
            payload_digest=row["payload_digest"],
            verification_status=ReceiptStatus(row["verification_status"]),
            license_activated=bool(row["license_activated"]),
            created_at=row["created_at"],
        )
