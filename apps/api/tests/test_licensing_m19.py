import json
import logging
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PrivateFormat, PublicFormat
from fastapi import Depends, FastAPI, Header, HTTPException, status
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.pool import StaticPool
from sqlcipher3 import dbapi2 as sqlcipher

from jobn_api.config import Settings
from jobn_api.fiat_payments import (
    FiatCheckoutSession,
    hmac_sha256_hex,
)
from jobn_api.licensing_crypto import (
    LicenseCryptoError,
    build_license_payload,
    load_public_key,
    mask_license_key,
    sign_license_token,
    verify_license_token,
)
from jobn_api.licensing_router import create_licensing_router
from jobn_api.licensing_service import LicensingService
from jobn_api.main import create_app
from jobn_api.solana_payments import SolanaReceipt
from jobn_api.storage import EncryptedStorage

ROOT = Path(__file__).resolve().parents[3]
TEST_SESSION_TOKEN = "test-isolated-m19-session-token"
WEBHOOK_SECRET = "ls-webhook-secret-value"
PADDLE_SECRET = "paddle-webhook-secret-value"
TREASURY = "9WzDXwBbmkg8ZTbNMqUxvQRAyrZzDsGYdLVL9zYtAWWM"
USDC_MINT = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"
TX_SIGNATURE = "5" * 64
LEMON_API_KEY = "lemon-live-api-key-never-return"


def _keypair() -> tuple[Ed25519PrivateKey, str, str]:
    private = Ed25519PrivateKey.generate()
    public_hex = private.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw).hex()
    from cryptography.hazmat.primitives.serialization import NoEncryption

    private_hex = private.private_bytes(Encoding.Raw, PrivateFormat.Raw, NoEncryption()).hex()
    return private, public_hex, private_hex


def _issue_token(
    private: Ed25519PrivateKey,
    *,
    product: str = "JOBN",
    major_version: int = 1,
    rail: str = "fiat_lemon_squeezy",
    license_id: str = "lic-m19-0001",
) -> str:
    payload = build_license_payload(
        license_id=license_id,
        issued_at="2026-12-25T00:00:00+00:00",
        payment_rail=rail,
        product=product,
        major_version=major_version,
    )
    return sign_license_token(private, payload)


class FakeFiatClient:
    def __init__(self) -> None:
        self.calls = 0

    def create_checkout(self, config, *, intent_id: str, idempotency_key: str) -> FiatCheckoutSession:
        self.calls += 1
        return FiatCheckoutSession(
            checkout_url="https://checkout.example.test/pay",
            provider_intent_id=f"prov-{intent_id[:8]}",
            amount=str(config.amount),
            currency=str(config.currency),
        )


class FakeSolanaVerifier:
    def __init__(self, *, ok: bool = True) -> None:
        self.ok = ok
        self.calls = 0

    def verify_receipt(self, **kwargs) -> SolanaReceipt:
        self.calls += 1
        if not self.ok:
            from jobn_api.solana_payments import SolanaPaymentError

            raise SolanaPaymentError("mismatch", code="receipt_mismatch")
        return SolanaReceipt(
            signature=kwargs["signature"],
            confirmed=True,
            treasury_address=kwargs["expected_treasury"],
            amount=kwargs["expected_amount"],
            mint=kwargs["expected_mint"],
            reference=kwargs["expected_reference"],
        )


def _settings(tmp_path: Path, public_hex: str, private_hex: str | None = None, **overrides) -> Settings:
    values = {
        "data_dir": tmp_path,
        "license_public_key": public_hex,
        "license_signing_key": private_hex,
    }
    values.update(overrides)
    return Settings(**values)


def _build_app(
    storage: EncryptedStorage,
    settings: Settings,
    *,
    public_hex: str,
    private_hex: str | None = None,
    fiat=None,
    solana=None,
) -> tuple[FastAPI, LicensingService]:
    service = LicensingService(
        storage,
        settings,
        fiat_client=fiat or FakeFiatClient(),
        solana_verifier=solana or FakeSolanaVerifier(),
        public_key=public_hex,
        signing_key=private_hex,
    )
    app = FastAPI(title="JOBN Isolated Licensing Test App")

    def require_session(x_jobn_session: str = Header(default="")) -> None:
        if x_jobn_session != TEST_SESSION_TOKEN:
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "invalid local session")

    def require_storage(_: None = Depends(require_session)) -> None:
        if not storage.unlocked:
            raise HTTPException(status.HTTP_423_LOCKED, "encrypted storage is locked")

    app.include_router(create_licensing_router(service, require_storage, require_session))
    return app, service


def _env(tmp_path: Path, **settings_overrides):
    private, public_hex, private_hex = _keypair()
    settings = _settings(tmp_path, public_hex, private_hex, **settings_overrides)
    storage = EncryptedStorage(tmp_path)
    storage.unlock()
    app, service = _build_app(
        storage,
        settings,
        public_hex=public_hex,
        private_hex=private_hex,
        fiat=settings_overrides.get("_fiat"),
        solana=settings_overrides.get("_solana"),
    )
    headers = {"X-JOBN-Session": TEST_SESSION_TOKEN}
    return storage, app, service, headers, private, public_hex


def test_sqlcipher_0011_to_0012_upgrade_and_reversible_downgrade(tmp_path: Path):
    raw = sqlcipher.connect(str(tmp_path / "migration_12.db"))
    raw.row_factory = sqlcipher.Row
    raw.execute("PRAGMA key='migration-key-m19'")
    raw.execute("PRAGMA foreign_keys=ON")
    engine = create_engine(
        "sqlite://",
        module=sqlcipher,
        creator=lambda: raw,
        poolclass=StaticPool,
    )
    conn = engine.connect()
    config = Config(str(ROOT / "apps/api/alembic.ini"))
    config.attributes["connection"] = conn

    command.upgrade(config, "0011")
    ts = "2026-12-01T00:00:00+00:00"
    raw.execute(
        "INSERT INTO profiles(id,payload,profile_uuid,data_json,created_at,updated_at) "
        "VALUES(?,?,?,?,?,?)",
        (19, b"m19-profile", "m19-prof", '{"name":"Legacy"}', ts, ts),
    )
    raw.commit()

    command.upgrade(config, "0012")
    assert raw.execute("SELECT version_num FROM alembic_version").fetchone()[0] == "0012"
    assert raw.execute("SELECT 1 FROM schema_migrations WHERE version=12").fetchone()
    for table in ("license_records", "payment_intents", "payment_receipts"):
        assert raw.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)
        ).fetchone()
    raw.execute(
        "INSERT INTO license_records("
        "id, tier, payment_rail, license_token, license_key_masked, verification_status, "
        "activated_at, cloud_services_note, created_at, updated_at) "
        "VALUES(?,?,?,?,?,?,?,?,?,?)",
        (
            "workspace",
            "free_local",
            "none",
            None,
            None,
            "unlicensed",
            None,
            "cloud note",
            ts,
            ts,
        ),
    )
    raw.commit()

    command.downgrade(config, "0011")
    assert raw.execute("SELECT version_num FROM alembic_version").fetchone()[0] == "0011"
    assert raw.execute("SELECT profile_uuid FROM profiles WHERE profile_uuid='m19-prof'").fetchone()
    for table in ("license_records", "payment_intents", "payment_receipts"):
        assert (
            raw.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)
            ).fetchone()
            is None
        )
    assert raw.execute("SELECT 1 FROM schema_migrations WHERE version=12").fetchone() is None

    command.upgrade(config, "0012")
    assert raw.execute("SELECT version_num FROM alembic_version").fetchone()[0] == "0012"
    conn.close()
    engine.dispose(close=False)
    raw.close()


def test_offline_license_verification_valid_tampered_wrong_product_and_version():
    private, public_hex, _private_hex = _keypair()
    public = load_public_key(public_hex)
    token = _issue_token(private)
    payload = verify_license_token(token, public)
    assert payload["product"] == "JOBN"
    assert payload["major_version"] == 1

    tampered = token[:-2] + ("A" if token[-2] != "A" else "B") + token[-1]
    with pytest.raises(LicenseCryptoError):
        verify_license_token(tampered, public)

    wrong_product = _issue_token(private, product="OTHER")
    with pytest.raises(Exception) as product_exc:
        verify_license_token(wrong_product, public)
    assert "product" in str(product_exc.value).lower() or getattr(product_exc.value, "code", "") == (
        "wrong_product"
    )

    wrong_version = _issue_token(private, major_version=2)
    with pytest.raises(Exception) as version_exc:
        verify_license_token(wrong_version, public)
    assert getattr(version_exc.value, "code", "") == "wrong_major_version"

    assert mask_license_key("lic-m19-0001") == "****0001"


def test_status_activate_deactivate_and_secret_masking(tmp_path: Path, caplog: pytest.LogCaptureFixture):
    storage, app, _service, headers, private, _public = _env(tmp_path)
    token = _issue_token(private)
    with TestClient(app) as client:
        unauthorized = client.get("/api/v1/licensing/status")
        assert unauthorized.status_code == 401

        status_response = client.get("/api/v1/licensing/status", headers=headers)
        assert status_response.status_code == 200
        body = status_response.json()
        assert body["tier"] == "free_local"
        assert body["tier_label"] == "Free Local"
        assert body["basic_use_free"] is True
        assert body["wallet_required"] is False
        assert body["cloud_login_required"] is False
        assert "BYOK" in body["cloud_services_note"]
        assert body["fiat_lemon_squeezy"] == "not_configured"
        assert body["solana_usdc"] == "not_configured"
        dumped = json.dumps(body)
        assert token not in dumped

        with caplog.at_level(logging.INFO):
            activated = client.post(
                "/api/v1/licensing/activate",
                headers=headers,
                json={"license_token": token},
            )
        assert activated.status_code == 200
        activated_body = activated.json()
        assert activated_body["tier"] == "personal_1x_perpetual"
        assert activated_body["tier_label"] == "JOBN Personal 1.x Perpetual"
        assert activated_body["verification_status"] == "valid"
        assert activated_body["license_key_masked"] == "****0001"
        assert token not in json.dumps(activated_body)
        assert token not in caplog.text
        assert WEBHOOK_SECRET not in json.dumps(activated_body)

        stored = storage.unlock().execute(
            "SELECT license_token FROM license_records WHERE id='workspace'"
        ).fetchone()[0]
        assert stored == token

        missing_confirm = client.post(
            "/api/v1/licensing/deactivate",
            headers=headers,
            json={"explicit_confirmation": False},
        )
        assert missing_confirm.status_code == 400

        deactivated = client.post(
            "/api/v1/licensing/deactivate",
            headers={**headers, "X-JOBN-Confirm": "deactivate-license"},
            json={"explicit_confirmation": True},
        )
        assert deactivated.status_code == 200
        assert deactivated.json()["tier"] == "free_local"
        assert deactivated.json()["license_key_masked"] is None

        storage.lock()
        locked = client.get("/api/v1/licensing/status", headers=headers)
        assert locked.status_code == 423


def test_activate_rejects_tampered_and_wrong_product(tmp_path: Path):
    _storage, app, _service, headers, private, _public = _env(tmp_path)
    token = _issue_token(private)
    tampered = token[:-4] + "AAAA"
    with TestClient(app) as client:
        bad = client.post(
            "/api/v1/licensing/activate",
            headers=headers,
            json={"license_token": tampered},
        )
        assert bad.status_code == 400
        assert token not in json.dumps(bad.json())
        wrong = client.post(
            "/api/v1/licensing/activate",
            headers=headers,
            json={"license_token": _issue_token(private, product="OTHER")},
        )
        assert wrong.status_code == 400
        version = client.post(
            "/api/v1/licensing/activate",
            headers=headers,
            json={"license_token": _issue_token(private, major_version=2)},
        )
        assert version.status_code == 400
        status_body = client.get("/api/v1/licensing/status", headers=headers).json()
        assert status_body["tier"] == "free_local"


def test_fiat_checkout_not_configured_and_idempotent_when_configured(tmp_path: Path):
    storage, app, _service, headers, _private, _public = _env(tmp_path)
    with TestClient(app) as client:
        first = client.post(
            "/api/v1/licensing/checkout",
            headers=headers,
            json={"rail": "fiat_lemon_squeezy", "idempotency_key": "checkout-1"},
        )
        assert first.status_code == 200
        assert first.json()["intent"]["status"] == "not_configured"
        assert first.json()["intent"]["wallet_required"] is False
        replay = client.post(
            "/api/v1/licensing/checkout",
            headers=headers,
            json={"rail": "fiat_lemon_squeezy", "idempotency_key": "checkout-1"},
        )
        assert replay.json()["intent"]["id"] == first.json()["intent"]["id"]

    configured_dir = tmp_path / "configured"
    configured_dir.mkdir()
    _private, public_hex, private_hex = _keypair()
    settings = _settings(
        configured_dir,
        public_hex,
        private_hex,
        lemon_squeezy_api_key=LEMON_API_KEY,
        lemon_squeezy_store_id="1",
        lemon_squeezy_variant_id="2",
        license_price_usd="49.00",
        lemon_squeezy_webhook_secret=WEBHOOK_SECRET,
    )
    storage = EncryptedStorage(configured_dir)
    storage.unlock()
    fiat = FakeFiatClient()
    app, _service = _build_app(
        storage,
        settings,
        public_hex=public_hex,
        private_hex=private_hex,
        fiat=fiat,
    )
    headers = {"X-JOBN-Session": TEST_SESSION_TOKEN}
    with TestClient(app) as client:
        created = client.post(
            "/api/v1/licensing/checkout",
            headers=headers,
            json={"rail": "fiat_lemon_squeezy", "idempotency_key": "checkout-live"},
        )
        assert created.status_code == 200
        payload = created.json()
        assert payload["intent"]["status"] == "created"
        assert payload["intent"]["checkout_url"] == "https://checkout.example.test/pay"
        assert LEMON_API_KEY not in json.dumps(payload)
        again = client.post(
            "/api/v1/licensing/checkout",
            headers=headers,
            json={"rail": "fiat_lemon_squeezy", "idempotency_key": "checkout-live"},
        )
        assert again.json()["intent"]["id"] == payload["intent"]["id"]
        assert fiat.calls == 1


def test_lemon_squeezy_and_paddle_webhook_hmac_valid_invalid_and_replay(tmp_path: Path):
    private, public_hex, _private_hex = _keypair()
    token = _issue_token(private, rail="fiat_lemon_squeezy")
    settings = _settings(
        tmp_path,
        public_hex,
        None,
        lemon_squeezy_webhook_secret=WEBHOOK_SECRET,
        paddle_webhook_secret=PADDLE_SECRET,
    )
    storage = EncryptedStorage(tmp_path)
    storage.unlock()
    app, _service = _build_app(
        storage,
        settings,
        public_hex=public_hex,
        private_hex=None,
    )
    lemon_payload = {
        "meta": {
            "event_name": "order_created",
            "custom_data": {"license_token": token, "jobn_intent_id": "missing"},
        },
        "data": {"id": "order-1", "attributes": {"status": "paid"}},
    }
    raw = json.dumps(lemon_payload, separators=(",", ":")).encode("utf-8")
    signature = hmac_sha256_hex(WEBHOOK_SECRET, raw)
    with TestClient(app) as client:
        invalid = client.post(
            "/api/v1/licensing/webhooks/lemon-squeezy",
            content=raw,
            headers={"X-Signature": "00" * 32, "Content-Type": "application/json"},
        )
        assert invalid.status_code == 401
        assert WEBHOOK_SECRET not in json.dumps(invalid.json())
        assert token not in json.dumps(invalid.json())

        valid = client.post(
            "/api/v1/licensing/webhooks/lemon-squeezy",
            content=raw,
            headers={"X-Signature": signature, "Content-Type": "application/json"},
        )
        assert valid.status_code == 200
        body = valid.json()
        assert body["receipt"]["verification_status"] == "verified"
        assert body["license"]["tier"] == "personal_1x_perpetual"
        assert token not in json.dumps(body)
        assert WEBHOOK_SECRET not in json.dumps(body)

        replay = client.post(
            "/api/v1/licensing/webhooks/lemon-squeezy",
            content=raw,
            headers={"X-Signature": signature, "Content-Type": "application/json"},
        )
        assert replay.status_code == 200
        assert replay.json()["receipt"]["verification_status"] == "replayed"
        receipts = storage.unlock().execute("SELECT COUNT(*) FROM payment_receipts").fetchone()[0]
        assert receipts == 1

        paddle_token = _issue_token(private, rail="fiat_paddle", license_id="lic-m19-paddle")
        paddle_payload = {
            "event_id": "evt_paddle_1",
            "event_type": "transaction.completed",
            "data": {
                "id": "txn_1",
                "status": "completed",
                "custom_data": {"license_token": paddle_token},
            },
        }
        paddle_raw = json.dumps(paddle_payload, separators=(",", ":")).encode("utf-8")
        ts = "1710000000"
        paddle_sig = hmac_sha256_hex(PADDLE_SECRET, f"{ts}:".encode() + paddle_raw)
        bad_paddle = client.post(
            "/api/v1/licensing/webhooks/paddle",
            content=paddle_raw,
            headers={"Paddle-Signature": f"ts={ts};h1=deadbeef", "Content-Type": "application/json"},
        )
        assert bad_paddle.status_code == 401
        good_paddle = client.post(
            "/api/v1/licensing/webhooks/paddle",
            content=paddle_raw,
            headers={
                "Paddle-Signature": f"ts={ts};h1={paddle_sig}",
                "Content-Type": "application/json",
            },
        )
        assert good_paddle.status_code == 200
        assert good_paddle.json()["license"]["payment_rail"] == "fiat_paddle"


def test_webhook_not_configured_without_secrets(tmp_path: Path):
    _storage, app, _service, _headers, _private, _public = _env(tmp_path)
    with TestClient(app) as client:
        response = client.post(
            "/api/v1/licensing/webhooks/lemon-squeezy",
            content=b"{}",
            headers={"X-Signature": "abcd"},
        )
        assert response.status_code == 409
        assert response.json()["detail"]["error"]["code"] == "not_configured"


def test_mocked_solana_usdc_and_sol_receipts(tmp_path: Path):
    private, public_hex, private_hex = _keypair()
    settings = _settings(
        tmp_path,
        public_hex,
        private_hex,
        solana_rpc_url="https://solana.example.test",
        solana_treasury_address=TREASURY,
        solana_usdc_mint=USDC_MINT,
        license_price_usdc="49000000",
        license_price_sol_lamports="250000000",
    )
    storage = EncryptedStorage(tmp_path)
    storage.unlock()
    verifier = FakeSolanaVerifier()
    app, _service = _build_app(
        storage,
        settings,
        public_hex=public_hex,
        private_hex=private_hex,
        solana=verifier,
    )
    headers = {"X-JOBN-Session": TEST_SESSION_TOKEN}
    token = _issue_token(private, rail="solana_usdc", license_id="lic-sol-usdc")
    with TestClient(app) as client:
        checkout = client.post(
            "/api/v1/licensing/checkout",
            headers=headers,
            json={"rail": "solana_usdc", "idempotency_key": "sol-usdc-1"},
        )
        assert checkout.status_code == 200
        intent = checkout.json()["intent"]
        assert intent["status"] == "created"
        assert intent["treasury_address"] == TREASURY
        assert intent["mint"] == USDC_MINT
        assert intent["wallet_required"] is False
        assert intent["reference"]
        verified = client.post(
            "/api/v1/licensing/receipts/verify",
            headers=headers,
            json={
                "intent_id": intent["id"],
                "transaction_signature": TX_SIGNATURE,
                "license_token": token,
            },
        )
        assert verified.status_code == 200
        body = verified.json()
        assert body["receipt"]["verification_status"] == "verified"
        assert body["license"]["tier"] == "personal_1x_perpetual"
        assert token not in json.dumps(body)
        replay = client.post(
            "/api/v1/licensing/receipts/verify",
            headers=headers,
            json={
                "intent_id": intent["id"],
                "transaction_signature": TX_SIGNATURE,
                "license_token": token,
            },
        )
        assert replay.status_code == 200
        assert verifier.calls == 1

        sol_checkout = client.post(
            "/api/v1/licensing/checkout",
            headers=headers,
            json={"rail": "solana_sol", "idempotency_key": "sol-sol-1"},
        )
        assert sol_checkout.json()["intent"]["currency"] == "SOL"
        assert sol_checkout.json()["intent"]["mint"] is None


def test_solana_not_configured_and_rejected_receipt(tmp_path: Path):
    _storage, app, _service, headers, _private, _public = _env(tmp_path)
    with TestClient(app) as client:
        checkout = client.post(
            "/api/v1/licensing/checkout",
            headers=headers,
            json={"rail": "solana_sol"},
        )
        assert checkout.json()["intent"]["status"] == "not_configured"
        assert checkout.json()["intent"]["wallet_required"] is False

    configured = tmp_path / "sol-reject"
    configured.mkdir()
    _private, public_hex, private_hex = _keypair()
    settings = _settings(
        configured,
        public_hex,
        private_hex,
        solana_rpc_url="https://solana.example.test",
        solana_treasury_address=TREASURY,
        license_price_sol_lamports="1",
    )
    storage = EncryptedStorage(configured)
    storage.unlock()
    app, _service = _build_app(
        storage,
        settings,
        public_hex=public_hex,
        private_hex=private_hex,
        solana=FakeSolanaVerifier(ok=False),
    )
    headers = {"X-JOBN-Session": TEST_SESSION_TOKEN}
    with TestClient(app) as client:
        intent = client.post(
            "/api/v1/licensing/checkout",
            headers=headers,
            json={"rail": "solana_sol", "idempotency_key": "sol-bad"},
        ).json()["intent"]
        rejected = client.post(
            "/api/v1/licensing/receipts/verify",
            headers=headers,
            json={"intent_id": intent["id"], "transaction_signature": TX_SIGNATURE},
        )
        assert rejected.status_code == 200
        assert rejected.json()["receipt"]["verification_status"] == "rejected"
        assert rejected.json()["license"]["tier"] == "free_local"


def test_wallet_free_local_core_operation(tmp_path: Path):
    settings = Settings(data_dir=tmp_path)
    app = create_app(settings)
    with TestClient(app) as client:
        token = client.get("/api/session").json()["token"]
        headers = {"X-JOBN-Session": token}
        health = client.get("/health")
        assert health.status_code == 200
        created = client.post(
            "/api/v1/profiles",
            headers=headers,
            json={"name": "Ada Local", "email": "ada@example.com"},
        )
        assert created.status_code in {200, 201}
        listed = client.get("/api/v1/profiles", headers=headers)
        assert listed.status_code == 200
        assert listed.json()
        license_status = client.get("/api/v1/licensing/status", headers=headers)
        assert license_status.status_code == 200
        body = license_status.json()
        assert body["tier"] == "free_local"
        assert body["wallet_required"] is False
        assert body["basic_use_free"] is True
        assert created.json()["name"] == "Ada Local"


def test_main_app_registers_licensing_routes_and_openapi_head():
    from jobn_api import main

    paths = main.app.openapi()["paths"]
    for path in (
        "/api/v1/licensing/status",
        "/api/v1/licensing/activate",
        "/api/v1/licensing/deactivate",
        "/api/v1/licensing/checkout",
        "/api/v1/licensing/receipts/verify",
        "/api/v1/licensing/webhooks/lemon-squeezy",
        "/api/v1/licensing/webhooks/paddle",
    ):
        assert path in paths
    assert len(paths) == 117
