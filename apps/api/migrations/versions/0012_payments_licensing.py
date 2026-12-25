"""Perpetual 1.x license records and dual-rail payment intents/receipts."""

from alembic import op

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "CREATE TABLE license_records("
        "id TEXT PRIMARY KEY,"
        "tier TEXT NOT NULL CHECK(tier IN ('free_local','personal_1x_perpetual')),"
        "payment_rail TEXT NOT NULL CHECK(payment_rail IN ("
        "'none','fiat_lemon_squeezy','fiat_paddle','solana_usdc','solana_sol')),"
        "license_token TEXT,"
        "license_key_masked TEXT,"
        "verification_status TEXT NOT NULL CHECK(verification_status IN ("
        "'unlicensed','valid','invalid','deactivated')),"
        "activated_at TEXT,"
        "cloud_services_note TEXT NOT NULL,"
        "created_at TEXT NOT NULL,"
        "updated_at TEXT NOT NULL)"
    )
    op.execute(
        "CREATE TABLE payment_intents("
        "id TEXT PRIMARY KEY,"
        "idempotency_key TEXT NOT NULL UNIQUE,"
        "rail TEXT NOT NULL CHECK(rail IN ("
        "'fiat_lemon_squeezy','fiat_paddle','solana_usdc','solana_sol')),"
        "status TEXT NOT NULL CHECK(status IN ("
        "'created','not_configured','pending','verified','failed','expired')),"
        "amount TEXT,"
        "currency TEXT,"
        "checkout_url TEXT,"
        "treasury_address TEXT,"
        "reference TEXT,"
        "mint TEXT,"
        "provider_intent_id TEXT,"
        "created_at TEXT NOT NULL,"
        "updated_at TEXT NOT NULL)"
    )
    op.execute(
        "CREATE TABLE payment_receipts("
        "id TEXT PRIMARY KEY,"
        "intent_id TEXT,"
        "idempotency_key TEXT NOT NULL UNIQUE,"
        "rail TEXT NOT NULL CHECK(rail IN ("
        "'fiat_lemon_squeezy','fiat_paddle','solana_usdc','solana_sol')),"
        "provider_event_id TEXT UNIQUE,"
        "payload_digest TEXT NOT NULL,"
        "verification_status TEXT NOT NULL CHECK(verification_status IN ("
        "'verified','rejected','replayed','not_configured')),"
        "license_activated INTEGER NOT NULL DEFAULT 0 CHECK(license_activated IN (0,1)),"
        "created_at TEXT NOT NULL,"
        "FOREIGN KEY(intent_id) REFERENCES payment_intents(id) ON DELETE SET NULL)"
    )
    op.execute(
        "CREATE INDEX ix_payment_intents_rail "
        "ON payment_intents(rail, created_at DESC)"
    )
    op.execute(
        "CREATE INDEX ix_payment_receipts_rail "
        "ON payment_receipts(rail, created_at DESC)"
    )
    op.execute("INSERT OR IGNORE INTO schema_migrations(version) VALUES(12)")


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_payment_receipts_rail")
    op.execute("DROP INDEX IF EXISTS ix_payment_intents_rail")
    op.execute("DROP TABLE IF EXISTS payment_receipts")
    op.execute("DROP TABLE IF EXISTS payment_intents")
    op.execute("DROP TABLE IF EXISTS license_records")
    op.execute("DELETE FROM schema_migrations WHERE version=12")
