# MISSION-19 — Payments & Licensing Report

- **Mission:** `M19` — Payments & Licensing (Perpetual 1.x One-Time License)
- **Date:** `2026-12-25`
- **Branch:** `cursor/m19-payments-licensing-79ae` (branched from `develop`)
- **Implementation commit:** `bc4e139b4e0730fc7d3975c24fc1331f0156590c`
- **Base Integration Branch:** `develop`
- **Protected `main`:** Untouched
- **Verdict:** `IMPLEMENTATION_COMPLETE` · `CLOUD_PASS` · `WINDOWS_LOCAL_PENDING`

> **Truthfulness Notice:** Cloud verification used automated unit/integration tests, mocked fiat checkout/HMAC webhooks, mocked Solana receipt verification, and production Next.js builds. Live Lemon Squeezy/Paddle sandbox checkout, Solana devnet/mainnet receipt checks, and physical Windows 11 `/licensing` checks remain `PENDING_LOCAL_VERIFICATION`. JOBN does not claim live merchant settlement or Mainnet licensing.

---

## 1. Executive Summary

MISSION-19 adds a local-first `/licensing` workspace. Basic JOBN use stays **Free Local**: no wallet, no forced cloud login, and no mandatory phone-home. The commercial tier is **JOBN Personal 1.x Perpetual**, a one-time license verified 100% offline with an Ed25519 signed token stored encrypted in SQLCipher. Optional fiat rails (Lemon Squeezy / Paddle) and optional Solana USDC/SOL rails report `not_configured` when merchant or RPC/treasury settings are absent. Optional cloud services remain BYOK / prepaid and are not included as unlimited cloud APIs.

The protected MISSION-01 Anchor `programs/license-registry` scaffold is unchanged. Career data remains off-chain.

---

## 2. Delivered Scope

### Encrypted persistence (`0012`)

- Alembic `0012` adds `license_records`, `payment_intents`, and `payment_receipts`.
- License rows store tier (`free_local`, `personal_1x_perpetual`), payment rail, signed offline token, masked key display, verification status, activation timestamp, and a separate optional prepaid/BYOK cloud note.
- Payment intents and receipts are idempotent for fiat and Solana rails.
- `upgrade()` and `downgrade()` are reversible for this additive revision.

### Offline license engine

- `GET /api/v1/licensing/status`, `POST /api/v1/licensing/activate`, and `POST /api/v1/licensing/deactivate`.
- Tokens use format `JOBN1.<payload>.<signature>` and are verified with Ed25519.
- Tampered tokens, wrong product, and non-1.x major versions are rejected.
- API responses return a masked key only. Full tokens, webhook secrets, and signing keys are never returned.
- Deactivation requires explicit confirmation and `X-JOBN-Confirm: deactivate-license`.

### Dual-rail payments

- Fiat adapters verify Lemon Squeezy `X-Signature` and Paddle `Paddle-Signature` HMAC, activate licenses idempotently, and reject replayed event IDs.
- Checkout intent creation reports `not_configured` when merchant env vars or prices are absent.
- Optional Solana adapter generates treasury address, reference, amount, and SOL/USDC mint. Receipt verification is mockable. Missing RPC/treasury reports `not_configured`. Wallet connection is never required.

### `/licensing` workspace

- Navigation entry **Licencia**, plus a `/settings` link.
- Status card for `Free Local` vs `JOBN Personal 1.x Perpetual`.
- Offline activation and confirmed deactivation.
- Dual-rail checkout and verification panel with honest configuration state.
- Text is rendered as React text nodes. No `dangerouslySetInnerHTML`.

---

## 3. Security Guardrails

- Licensing status/activate/deactivate/checkout/receipt routes require `X-JOBN-Session` and unlocked SQLCipher (`401` / `423`).
- Fiat webhooks skip the local session because providers cannot send it, and require HMAC.
- Core local features remain available in `free_local` without a wallet.
- Pytest uses generated Ed25519 keys, fake fiat clients, and fake Solana verifiers. It does not make live paid or Mainnet calls.
- `submission_mode` remains `manual_only`.

---

## 4. Cloud Verification (Linux VM)

| Check | Result |
|---|---|
| `ruff check apps/api` | PASS |
| `pytest -c apps/api/pyproject.toml -rs` | PASS (`611 passed, 7 skipped, 2 warnings`) |
| `pnpm typecheck` / `pnpm lint` | PASS |
| XSS tests `job-description.test.mjs` | PASS (`12/12`) |
| `next build` standalone | PASS (`12/12`, includes `/licensing`) |
| `JOBN_DESKTOP_EXPORT=1` static export + secret/storage audit | PASS (`12/12`, `licensing/index.html` present) |

Covered automated cases include Alembic `0011` → `0012` upgrade and reversible downgrade, offline cryptographic verification (valid, tampered, wrong product, wrong major version), idempotent fiat webhook HMAC verification (valid/invalid/replay), mocked Solana USDC/SOL receipt verification, wallet-free local operation, and secret masking.

---

## 5. Pending Local Verification

- On Windows 11, open `/licensing`, confirm Free Local without a wallet, activate a signed test token, confirm masked display, and deactivate with confirmation.
- With authorized Lemon Squeezy/Paddle sandbox credentials, create a checkout and deliver a signed webhook.
- With Solana devnet RPC and a treasury address, create a USDC/SOL intent and verify a real receipt.
- Lock/unlock SQLCipher and confirm the license record persists.

These items are recorded in `docs/VERIFICATION_DEBT.md`.
