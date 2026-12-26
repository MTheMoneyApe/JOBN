"use client";

import Link from "next/link";
import { FormEvent, useEffect, useState } from "react";

import { useI18n, type TranslateFn } from "../_components/app-preferences-provider";
import {
  StorageUnlockPanel,
  type StorageSecurityStatus,
} from "../_components/storage-unlock-panel";
import { bootstrapLocalSession, localFetch } from "../_lib/local-api";
import { fetchStorageStatus, unlockStorage } from "../_lib/storage-security";

type RailStatus = "not_configured" | "configured";
type PaymentRailId = "fiat_lemon_squeezy" | "fiat_paddle" | "solana_usdc" | "solana_sol";
type LicenseStatus = {
  tier: "free_local" | "personal_1x_perpetual";
  tier_label: string;
  payment_rail: string;
  license_key_masked?: string | null;
  verification_status: string;
  activated_at?: string | null;
  basic_use_free: boolean;
  wallet_required: boolean;
  cloud_login_required: boolean;
  offline_verification: boolean;
  cloud_services_note: string;
  free_local_notice: string;
  perpetual_notice: string;
  wallet_optional_notice: string;
  fiat_lemon_squeezy: RailStatus;
  fiat_paddle: RailStatus;
  solana_usdc: RailStatus;
  solana_sol: RailStatus;
  storage_badge: string;
};
type PaymentIntent = {
  id: string;
  rail: string;
  status: string;
  amount?: string | null;
  currency?: string | null;
  checkout_url?: string | null;
  treasury_address?: string | null;
  reference?: string | null;
  mint?: string | null;
  wallet_required: boolean;
  configuration_status: RailStatus;
};
type CheckoutResult = {
  intent: PaymentIntent;
  notice: string;
};
type ReceiptResult = {
  receipt: {
    verification_status: string;
    license_activated: boolean;
  };
  license: LicenseStatus;
  pending_signed_token: boolean;
};

const RAIL_IDS: PaymentRailId[] = [
  "fiat_lemon_squeezy",
  "fiat_paddle",
  "solana_usdc",
  "solana_sol",
];

function messageFrom(value: unknown, fallback: string): string {
  if (typeof value === "object" && value) {
    const payload = value as {
      detail?: unknown;
      error?: { message?: unknown };
    };
    if (typeof payload.error?.message === "string") return payload.error.message;
    if (typeof payload.detail === "string") return payload.detail;
    if (typeof payload.detail === "object" && payload.detail) {
      const detail = payload.detail as { error?: { message?: unknown } };
      if (typeof detail.error?.message === "string") return detail.error.message;
    }
  }
  return fallback;
}

function railLabel(value: string, t: TranslateFn): string {
  switch (value) {
    case "fiat_lemon_squeezy":
      return t("licensing.railLemonSqueezy");
    case "fiat_paddle":
      return t("licensing.railPaddle");
    case "solana_usdc":
      return t("licensing.railSolanaUsdc");
    case "solana_sol":
      return t("licensing.railSolanaSol");
    default:
      return value.replaceAll("_", " ");
  }
}

function configLabel(value: RailStatus, t: TranslateFn): string {
  return value === "configured" ? t("licensing.configured") : t("licensing.notConfigured");
}

function planLabel(tier: LicenseStatus["tier"], t: TranslateFn): string {
  return tier === "personal_1x_perpetual"
    ? t("licensing.planPersonal1x")
    : t("licensing.planFreeLocal");
}

function verificationStatusLabel(status: string, t: TranslateFn): string {
  switch (status.toLowerCase()) {
    case "unlicensed":
    case "none":
      return t("licensing.verifUnlicensed");
    case "verified":
    case "valid":
    case "active":
      return t("licensing.verifVerified");
    case "pending":
      return t("licensing.verifPending");
    case "failed":
    case "invalid":
      return t("licensing.verifFailed");
    default:
      return status.replaceAll("_", " ");
  }
}

function intentStatusLabel(status: string, t: TranslateFn): string {
  switch (status.toLowerCase()) {
    case "created":
      return t("licensing.intentStatusCreated");
    case "pending":
      return t("licensing.intentStatusPending");
    case "not_configured":
      return t("licensing.intentStatusNotConfigured");
    case "verified":
      return t("licensing.intentStatusVerified");
    case "completed":
    case "paid":
      return t("licensing.intentStatusCompleted");
    case "failed":
    case "rejected":
      return t("licensing.intentStatusFailed");
    default:
      return status.replaceAll("_", " ");
  }
}

export default function LicensingPage() {
  const { t } = useI18n();
  const [token, setToken] = useState("");
  const [status, setStatus] = useState<StorageSecurityStatus | null>(null);
  const [license, setLicense] = useState<LicenseStatus | null>(null);
  const [intents, setIntents] = useState<PaymentIntent[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [unlockError, setUnlockError] = useState("");
  const [licenseToken, setLicenseToken] = useState("");
  const [deactivateConfirmed, setDeactivateConfirmed] = useState(false);
  const [rail, setRail] = useState<PaymentRailId>("fiat_lemon_squeezy");
  const [lastCheckout, setLastCheckout] = useState<CheckoutResult | null>(null);
  const [intentId, setIntentId] = useState("");
  const [txSignature, setTxSignature] = useState("");
  const [receiptToken, setReceiptToken] = useState("");

  const locked = Boolean(status && !status.unlocked);

  function formatCheckoutNotice(result: CheckoutResult): string {
    const method = railLabel(result.intent.rail, t);
    if (result.intent.configuration_status === "not_configured") {
      return t("licensing.noticeCheckoutNotConfigured", { method });
    }
    return t("licensing.noticeCheckoutCreated", { method });
  }

  async function request<T>(path: string, init: RequestInit = {}, session = token): Promise<T> {
    const headers = new Headers(init.headers);
    if (session) headers.set("X-JOBN-Session", session);
    if (init.body && !(init.body instanceof FormData)) {
      headers.set("Content-Type", "application/json");
    }
    const response = await localFetch(path, { ...init, headers });
    if (!response.ok) {
      let payload: unknown = null;
      try {
        payload = await response.json();
      } catch {
        /* HTTP status remains explicit. */
      }
      throw new Error(
        `${messageFrom(payload, t("licensing.errorOperation"))} (HTTP ${response.status})`,
      );
    }
    if (response.status === 204) return undefined as T;
    return response.json() as Promise<T>;
  }

  async function loadLicensing(session = token) {
    const [nextLicense, nextIntents] = await Promise.all([
      request<LicenseStatus>("/api/v1/licensing/status", {}, session),
      request<PaymentIntent[]>("/api/v1/licensing/intents", {}, session),
    ]);
    setLicense(nextLicense);
    setIntents(nextIntents);
    const latestSolana = nextIntents.find(
      (item) => item.rail === "solana_usdc" || item.rail === "solana_sol",
    );
    if (latestSolana) setIntentId((current) => current || latestSolana.id);
  }

  useEffect(() => {
    void (async () => {
      try {
        const sessionToken = await bootstrapLocalSession();
        setToken(sessionToken);
        const storageStatus = await fetchStorageStatus(sessionToken);
        setStatus(storageStatus);
        if (!storageStatus.unlocked) return;
        await loadLicensing(sessionToken);
      } catch (reason) {
        setError(reason instanceof Error ? reason.message : t("licensing.errorService"));
      }
    })();
    // Initial bootstrap only.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  async function handleUnlock(passphrase?: string) {
    setBusy(true);
    setUnlockError("");
    try {
      await unlockStorage(token, passphrase);
      const next = await fetchStorageStatus(token);
      setStatus(next);
      if (!next.unlocked) return;
      await loadLicensing(token);
    } catch (reason) {
      setUnlockError(reason instanceof Error ? reason.message : t("licensing.errorUnlock"));
    } finally {
      setBusy(false);
    }
  }

  async function handleActivate(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const submitted = licenseToken;
    setLicenseToken("");
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const next = await request<LicenseStatus>("/api/v1/licensing/activate", {
        method: "POST",
        body: JSON.stringify({ license_token: submitted }),
      });
      setLicense(next);
      setNotice(t("licensing.noticeActivated"));
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : t("licensing.errorActivate"));
    } finally {
      setBusy(false);
    }
  }

  async function handleDeactivate() {
    if (!deactivateConfirmed) return;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const next = await request<LicenseStatus>("/api/v1/licensing/deactivate", {
        method: "POST",
        headers: { "X-JOBN-Confirm": "deactivate-license" },
        body: JSON.stringify({ explicit_confirmation: true }),
      });
      setLicense(next);
      setDeactivateConfirmed(false);
      setNotice(t("licensing.noticeDeactivated"));
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : t("licensing.errorDeactivate"));
    } finally {
      setBusy(false);
    }
  }

  async function handleCheckout(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const result = await request<CheckoutResult>("/api/v1/licensing/checkout", {
        method: "POST",
        body: JSON.stringify({ rail }),
      });
      setLastCheckout(result);
      if (result.intent.rail.startsWith("solana_")) setIntentId(result.intent.id);
      await loadLicensing();
      setNotice(formatCheckoutNotice(result));
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : t("licensing.errorCheckout"));
    } finally {
      setBusy(false);
    }
  }

  async function handleVerifyReceipt(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const submittedToken = receiptToken;
    setReceiptToken("");
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const result = await request<ReceiptResult>("/api/v1/licensing/receipts/verify", {
        method: "POST",
        body: JSON.stringify({
          intent_id: intentId,
          transaction_signature: txSignature,
          license_token: submittedToken || undefined,
        }),
      });
      setLicense(result.license);
      setTxSignature("");
      await loadLicensing();
      setNotice(
        result.receipt.verification_status === "verified"
          ? result.pending_signed_token
            ? t("licensing.noticeReceiptPendingToken")
            : t("licensing.noticeReceiptActivated")
          : t("licensing.noticeReceiptStatus", {
              status: verificationStatusLabel(result.receipt.verification_status, t),
            }),
      );
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : t("licensing.errorVerify"));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="jobs-shell">
      <header className="jobs-intro">
        <p className="eyebrow">{t("licensing.kicker")}</p>
        <h1 id="licensing-heading" tabIndex={-1}>
          {t("licensing.title")}
        </h1>
        <p className="lede">{t("licensing.subtitle")}</p>
      </header>

      <div className="announcer" role="status" aria-live="polite">
        {notice}
      </div>
      {error ? (
        <div className="error-banner" role="alert">
          <strong>{t("licensing.errorTitle")}</strong> {error}
        </div>
      ) : null}
      {busy ? <progress aria-label={t("licensing.busyLabel")} /> : null}

      {locked ? (
        <StorageUnlockPanel
          status={status}
          busy={busy}
          error={unlockError}
          onUnlock={handleUnlock}
        />
      ) : null}

      {!locked && license ? (
        <>
          <section className="panel" aria-labelledby="license-status-title">
            <h2 id="license-status-title">{t("licensing.statusHeading")}</h2>
            <p className="privacy-note">{t("licensing.privacyNote")}</p>
            <dl className="status-list">
              <div>
                <dt>{t("licensing.planLabel")}</dt>
                <dd data-state={license.tier === "personal_1x_perpetual" ? "ok" : "warn"}>
                  {planLabel(license.tier, t)}
                </dd>
              </div>
              <div>
                <dt>{t("licensing.verificationLabel")}</dt>
                <dd>{verificationStatusLabel(license.verification_status, t)}</dd>
              </div>
              <div>
                <dt>{t("licensing.keyLabel")}</dt>
                <dd className="min-w-0 max-w-full">
                  {license.license_key_masked ? (
                    <code className="diag-code path-code">{license.license_key_masked}</code>
                  ) : (
                    t("licensing.keyNone")
                  )}
                </dd>
              </div>
              <div>
                <dt>{t("licensing.paymentMethodLabel")}</dt>
                <dd>
                  {license.payment_rail === "none"
                    ? t("licensing.paymentNone")
                    : railLabel(license.payment_rail, t)}
                </dd>
              </div>
              <div>
                <dt>{t("licensing.walletLabel")}</dt>
                <dd>
                  {license.wallet_required
                    ? t("licensing.walletRequired")
                    : t("licensing.walletNotRequired")}
                </dd>
              </div>
              <div>
                <dt>{t("licensing.activatedLabel")}</dt>
                <dd>{license.activated_at ?? t("licensing.notActivated")}</dd>
              </div>
            </dl>
            <p>{t("licensing.freeLocalNote")}</p>
            <p>{t("licensing.perpetualNote")}</p>
            <p>{t("licensing.cloudServicesNote")}</p>
            <p>{t("licensing.walletOptionalNote")}</p>
            <p>
              {t("licensing.settingsLinkPrefix")}{" "}
              <Link href="/settings">{t("shell.settings")}</Link>.
            </p>
          </section>

          <section className="panel" aria-labelledby="activate-title">
            <h2 id="activate-title">{t("licensing.activateHeading")}</h2>
            <p>{t("licensing.activateBody")}</p>
            <form onSubmit={handleActivate}>
              <div className="field">
                <label htmlFor="license-token">{t("licensing.tokenLabel")}</label>
                <input
                  id="license-token"
                  type="password"
                  autoComplete="off"
                  required
                  minLength={16}
                  value={licenseToken}
                  onChange={(event) => setLicenseToken(event.target.value)}
                />
              </div>
              <button type="submit" disabled={busy}>
                {t("licensing.activateCta")}
              </button>
            </form>
          </section>

          <section className="panel" aria-labelledby="deactivate-title">
            <h2 id="deactivate-title">{t("licensing.deactivateHeading")}</h2>
            <p>{t("licensing.deactivateBody")}</p>
            <label className="checks">
              <input
                type="checkbox"
                checked={deactivateConfirmed}
                onChange={(event) => setDeactivateConfirmed(event.target.checked)}
              />
              {t("licensing.deactivateConfirm")}
            </label>
            <button
              className="danger"
              type="button"
              disabled={busy || !deactivateConfirmed}
              onClick={() => void handleDeactivate()}
            >
              {t("licensing.deactivateCta")}
            </button>
          </section>

          <section className="panel" aria-labelledby="checkout-title">
            <h2 id="checkout-title">{t("licensing.checkoutHeading")}</h2>
            <p>{t("licensing.checkoutBody")}</p>
            <dl className="status-list">
              <div>
                <dt>Lemon Squeezy</dt>
                <dd>{configLabel(license.fiat_lemon_squeezy, t)}</dd>
              </div>
              <div>
                <dt>Paddle</dt>
                <dd>{configLabel(license.fiat_paddle, t)}</dd>
              </div>
              <div>
                <dt>Solana USDC</dt>
                <dd>{configLabel(license.solana_usdc, t)}</dd>
              </div>
              <div>
                <dt>Solana SOL</dt>
                <dd>{configLabel(license.solana_sol, t)}</dd>
              </div>
            </dl>
            <form onSubmit={handleCheckout}>
              <div className="field">
                <label htmlFor="payment-rail">{t("licensing.paymentMethodLabel")}</label>
                <select
                  id="payment-rail"
                  value={rail}
                  onChange={(event) => setRail(event.target.value as PaymentRailId)}
                >
                  {RAIL_IDS.map((id) => (
                    <option key={id} value={id}>
                      {railLabel(id, t)}
                    </option>
                  ))}
                </select>
              </div>
              <button type="submit" disabled={busy}>
                {t("licensing.createIntentCta")}
              </button>
            </form>
            {lastCheckout ? (
              <div>
                <p>{formatCheckoutNotice(lastCheckout)}</p>
                <dl className="status-list">
                  <div>
                    <dt>{t("licensing.intentStatusLabel")}</dt>
                    <dd>{intentStatusLabel(lastCheckout.intent.status, t)}</dd>
                  </div>
                  <div>
                    <dt>{t("licensing.intentAmountLabel")}</dt>
                    <dd>
                      {lastCheckout.intent.amount ?? "—"} {lastCheckout.intent.currency ?? ""}
                    </dd>
                  </div>
                  {lastCheckout.intent.checkout_url ? (
                    <div>
                      <dt>{t("licensing.intentCheckoutLabel")}</dt>
                      <dd className="min-w-0 max-w-full">
                        <a href={lastCheckout.intent.checkout_url} rel="noreferrer">
                          {t("licensing.intentOpenCheckout")}
                        </a>
                      </dd>
                    </div>
                  ) : null}
                  {lastCheckout.intent.treasury_address ? (
                    <div>
                      <dt>{t("licensing.intentTreasuryLabel")}</dt>
                      <dd className="min-w-0 max-w-full">
                        <code className="diag-code path-code">
                          {lastCheckout.intent.treasury_address}
                        </code>
                      </dd>
                    </div>
                  ) : null}
                  {lastCheckout.intent.reference ? (
                    <div>
                      <dt>{t("licensing.intentReferenceLabel")}</dt>
                      <dd className="min-w-0 max-w-full">
                        <code className="diag-code path-code">{lastCheckout.intent.reference}</code>
                      </dd>
                    </div>
                  ) : null}
                  {lastCheckout.intent.mint ? (
                    <div>
                      <dt>{t("licensing.intentMintLabel")}</dt>
                      <dd className="min-w-0 max-w-full">
                        <code className="diag-code path-code">{lastCheckout.intent.mint}</code>
                      </dd>
                    </div>
                  ) : null}
                </dl>
              </div>
            ) : null}
          </section>

          <section className="panel" aria-labelledby="solana-verify-title">
            <h2 id="solana-verify-title">{t("licensing.solanaVerifyHeading")}</h2>
            <p>{t("licensing.solanaVerifyBody")}</p>
            <form onSubmit={handleVerifyReceipt}>
              <div className="field">
                <label htmlFor="intent-id">{t("licensing.intentIdLabel")}</label>
                <input
                  id="intent-id"
                  required
                  value={intentId}
                  onChange={(event) => setIntentId(event.target.value)}
                />
              </div>
              <div className="field">
                <label htmlFor="tx-signature">{t("licensing.txSignatureLabel")}</label>
                <input
                  id="tx-signature"
                  required
                  minLength={32}
                  value={txSignature}
                  onChange={(event) => setTxSignature(event.target.value)}
                />
              </div>
              <div className="field">
                <label htmlFor="receipt-license-token">{t("licensing.receiptTokenLabel")}</label>
                <input
                  id="receipt-license-token"
                  type="password"
                  autoComplete="off"
                  value={receiptToken}
                  onChange={(event) => setReceiptToken(event.target.value)}
                />
              </div>
              <button type="submit" disabled={busy}>
                {t("licensing.verifyReceiptCta")}
              </button>
            </form>
          </section>

          <section className="panel" aria-labelledby="intents-title">
            <h2 id="intents-title">{t("licensing.recentIntentsHeading")}</h2>
            {intents.length === 0 ? (
              <p>{t("licensing.recentIntentsEmpty")}</p>
            ) : (
              <ul>
                {intents.map((item) => (
                  <li key={item.id}>
                    {railLabel(item.rail, t)} · {intentStatusLabel(item.status, t)} ·{" "}
                    {item.amount ?? t("licensing.intentNoAmount")} {item.currency ?? ""}
                  </li>
                ))}
              </ul>
            )}
          </section>
        </>
      ) : null}
    </div>
  );
}
