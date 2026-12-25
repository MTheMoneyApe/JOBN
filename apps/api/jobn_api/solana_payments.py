"""Optional Solana USDC/SOL payment intents and mockable receipt verification."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Protocol
from urllib.parse import urlsplit

import httpx

from .licensing_models import DEFAULT_SOLANA_USDC_MINT, PaidRail, RailConfigStatus

SOLANA_ADDRESS_RE = re.compile(r"\A[1-9A-HJ-NP-Za-km-z]{32,44}\Z")
TX_SIGNATURE_RE = re.compile(r"\A[1-9A-HJ-NP-Za-km-z]{64,88}\Z")
HTTP_TIMEOUT = 10.0


class SolanaPaymentError(ValueError):
    def __init__(self, message: str, *, code: str = "solana_payment_error") -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class SolanaRailConfig:
    rpc_url: str | None
    treasury_address: str | None
    usdc_mint: str
    usdc_amount: str | None
    sol_amount: str | None

    def configured_for(self, rail: PaidRail) -> bool:
        if not self.rpc_url or not self.treasury_address:
            return False
        if rail is PaidRail.solana_usdc:
            return bool(self.usdc_amount and self.usdc_mint)
        if rail is PaidRail.solana_sol:
            return bool(self.sol_amount)
        return False

    def status_for(self, rail: PaidRail) -> RailConfigStatus:
        return (
            RailConfigStatus.configured
            if self.configured_for(rail)
            else RailConfigStatus.not_configured
        )


@dataclass(frozen=True)
class SolanaPaymentIntentSpec:
    treasury_address: str
    reference: str
    amount: str
    currency: str
    mint: str | None


@dataclass(frozen=True)
class SolanaReceipt:
    signature: str
    confirmed: bool
    treasury_address: str
    amount: str
    mint: str | None
    reference: str | None


class SolanaReceiptVerifier(Protocol):
    def verify_receipt(
        self,
        *,
        rpc_url: str,
        signature: str,
        expected_treasury: str,
        expected_amount: str,
        expected_mint: str | None,
        expected_reference: str,
        rail: PaidRail,
    ) -> SolanaReceipt: ...


def validate_solana_rpc_url(url: str) -> str:
    parsed = urlsplit(url.strip())
    if parsed.scheme != "https" or not parsed.netloc or parsed.username or parsed.password:
        raise SolanaPaymentError("Solana RPC URL must be HTTPS.", code="invalid_rpc_url")
    return url.strip()


def validate_solana_address(value: str, *, field: str) -> str:
    cleaned = (value or "").strip()
    if not SOLANA_ADDRESS_RE.fullmatch(cleaned):
        raise SolanaPaymentError(f"{field} is invalid.", code="invalid_address")
    return cleaned


def validate_tx_signature(value: str) -> str:
    cleaned = (value or "").strip()
    if not TX_SIGNATURE_RE.fullmatch(cleaned):
        raise SolanaPaymentError("Transaction signature is invalid.", code="invalid_signature")
    return cleaned


class HttpSolanaReceiptVerifier:
    def __init__(self, transport: httpx.BaseTransport | None = None) -> None:
        self._transport = transport

    def verify_receipt(
        self,
        *,
        rpc_url: str,
        signature: str,
        expected_treasury: str,
        expected_amount: str,
        expected_mint: str | None,
        expected_reference: str,
        rail: PaidRail,
    ) -> SolanaReceipt:
        url = validate_solana_rpc_url(rpc_url)
        tx_signature = validate_tx_signature(signature)
        treasury = validate_solana_address(expected_treasury, field="treasury_address")
        payload = {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "getTransaction",
            "params": [
                tx_signature,
                {"encoding": "jsonParsed", "maxSupportedTransactionVersion": 0},
            ],
        }
        with httpx.Client(
            transport=self._transport,
            timeout=HTTP_TIMEOUT,
            follow_redirects=False,
        ) as client:
            response = client.post(url, json=payload)
        if response.status_code >= 400:
            raise SolanaPaymentError("Solana RPC request failed.", code="rpc_failed")
        body = response.json()
        result = body.get("result") if isinstance(body, dict) else None
        if not isinstance(result, dict):
            raise SolanaPaymentError("Solana transaction was not found.", code="tx_not_found")
        meta = result.get("meta") if isinstance(result.get("meta"), dict) else {}
        if meta.get("err") is not None:
            raise SolanaPaymentError("Solana transaction failed.", code="tx_failed")
        observed = _extract_transfer(result, rail=rail, treasury=treasury, mint=expected_mint)
        if observed is None:
            raise SolanaPaymentError(
                "Solana transaction does not match the payment intent.",
                code="receipt_mismatch",
            )
        amount, mint, reference = observed
        if amount != expected_amount:
            raise SolanaPaymentError(
                "Solana transaction amount does not match.",
                code="receipt_mismatch",
            )
        if expected_mint and mint != expected_mint:
            raise SolanaPaymentError("Solana token mint does not match.", code="receipt_mismatch")
        if reference and reference != expected_reference:
            raise SolanaPaymentError(
                "Solana payment reference does not match.",
                code="receipt_mismatch",
            )
        return SolanaReceipt(
            signature=tx_signature,
            confirmed=True,
            treasury_address=treasury,
            amount=amount,
            mint=mint,
            reference=reference or expected_reference,
        )


def _extract_transfer(
    result: dict[str, Any],
    *,
    rail: PaidRail,
    treasury: str,
    mint: str | None,
) -> tuple[str, str | None, str | None] | None:
    transaction = result.get("transaction") if isinstance(result.get("transaction"), dict) else {}
    message = transaction.get("message") if isinstance(transaction.get("message"), dict) else {}
    instructions = message.get("instructions") if isinstance(message.get("instructions"), list) else []
    memo = _extract_memo(instructions)
    if rail is PaidRail.solana_sol:
        for instruction in instructions:
            parsed = instruction.get("parsed") if isinstance(instruction, dict) else None
            if not isinstance(parsed, dict) or parsed.get("type") != "transfer":
                continue
            info = parsed.get("info") if isinstance(parsed.get("info"), dict) else {}
            if info.get("destination") == treasury and info.get("lamports") is not None:
                return str(info.get("lamports")), None, memo
        return None
    for instruction in instructions:
        parsed = instruction.get("parsed") if isinstance(instruction, dict) else None
        if not isinstance(parsed, dict):
            continue
        if parsed.get("type") not in {"transfer", "transferChecked"}:
            continue
        info = parsed.get("info") if isinstance(parsed.get("info"), dict) else {}
        destination = info.get("destination")
        token_amount = info.get("tokenAmount") if isinstance(info.get("tokenAmount"), dict) else {}
        amount = info.get("amount") or token_amount.get("amount")
        observed_mint = info.get("mint") or mint
        if destination == treasury and amount is not None:
            return str(amount), str(observed_mint) if observed_mint else mint, memo
    return None


def _extract_memo(instructions: list[Any]) -> str | None:
    for instruction in instructions:
        if not isinstance(instruction, dict):
            continue
        parsed = instruction.get("parsed")
        if isinstance(parsed, str) and parsed.strip():
            program = str(instruction.get("program") or "")
            if "memo" in program.lower() or instruction.get("programId") == (
                "MemoSq4gqABAXKb96qnH8TysNcWxMyWCqXgDLGmfcHr"
            ):
                return parsed.strip()
        if isinstance(parsed, dict) and parsed.get("type") == "memo":
            info = parsed.get("info")
            if isinstance(info, str) and info.strip():
                return info.strip()
    return None


def default_usdc_mint(override: str | None) -> str:
    if override and override.strip():
        return validate_solana_address(override, field="usdc_mint")
    return DEFAULT_SOLANA_USDC_MINT
