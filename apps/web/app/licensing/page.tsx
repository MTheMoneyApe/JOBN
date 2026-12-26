"use client";

import Link from "next/link";
import { FormEvent, useEffect, useState } from "react";

import { useI18n } from "../_components/app-preferences-provider";
import {
  StorageUnlockPanel,
  type StorageSecurityStatus,
} from "../_components/storage-unlock-panel";
import { bootstrapLocalSession, localFetch } from "../_lib/local-api";
import { fetchStorageStatus, unlockStorage } from "../_lib/storage-security";

type RailStatus = "not_configured" | "configured";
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

const RAILS = [
  { id: "fiat_lemon_squeezy", label: "Fiat · Lemon Squeezy" },
  { id: "fiat_paddle", label: "Fiat · Paddle" },
  { id: "solana_usdc", label: "Solana USDC (opcional)" },
  { id: "solana_sol", label: "Solana SOL (opcional)" },
] as const;

function messageFrom(value: unknown): string {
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
  return "La operación no pudo completarse.";
}

function railLabel(value: string): string {
  return RAILS.find((item) => item.id === value)?.label ?? value;
}

function configLabel(value: RailStatus): string {
  return value === "configured" ? "Configurado" : "No configurado";
}

export default function LicensingPage() {
  const { locale } = useI18n();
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
  const [rail, setRail] = useState<(typeof RAILS)[number]["id"]>("fiat_lemon_squeezy");
  const [lastCheckout, setLastCheckout] = useState<CheckoutResult | null>(null);
  const [intentId, setIntentId] = useState("");
  const [txSignature, setTxSignature] = useState("");
  const [receiptToken, setReceiptToken] = useState("");

  const locked = Boolean(status && !status.unlocked);

  function formatCheckoutNotice(result: CheckoutResult): string {
    const methodName = railLabel(result.intent.rail);
    if (result.intent.configuration_status === "not_configured") {
      return locale === "en"
        ? `Payment method ${methodName} is not configured. JOBN remains usable in Free Local without a wallet.`
        : `El método de pago ${methodName} no está configurado. JOBN sigue usable en Free Local sin necesidad de wallet.`;
    }
    return locale === "en"
      ? `Payment intent created for ${methodName}.`
      : `Intento de pago creado para ${methodName}.`;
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
      throw new Error(`${messageFrom(payload)} (HTTP ${response.status})`);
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
        setError(reason instanceof Error ? reason.message : "Servicio local no disponible.");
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
      setUnlockError(reason instanceof Error ? reason.message : "No se pudo desbloquear.");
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
      setNotice(
        locale === "en"
          ? "License verified offline and stored encrypted on this device."
          : "Licencia verificada sin conexión y guardada cifrada en este equipo.",
      );
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "No se pudo activar la licencia.");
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
      setNotice("Licencia desactivada. JOBN volvió a Free Local.");
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "No se pudo desactivar la licencia.");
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
      setError(reason instanceof Error ? reason.message : "No se pudo crear el intento de pago.");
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
            ? "Recibo Solana verificado. Activa después el token firmado de la licencia."
            : "Recibo Solana verificado y licencia activada."
          : `Verificación del recibo: ${result.receipt.verification_status}.`,
      );
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "No se pudo verificar el recibo.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="jobs-shell">
        <header className="jobs-intro">
          <p className="eyebrow">
            {locale === "en" ? "One-time payment · offline verification" : "Pago único · verificación sin conexión"}
          </p>
          <h1 id="licensing-heading" tabIndex={-1}>
            Licencia JOBN Personal 1.x
          </h1>
          <p className="lede">
            {locale === "en"
              ? "Basic usage is free in Free Local mode and never requires a wallet. Personal 1.x is a one-time license, not a subscription. Optional cloud services use your own keys or prepaid credits, separate from this license."
              : "El uso básico es gratuito en modo Free Local y no requiere wallet. La licencia perpetua 1.x es un pago único, no una suscripción. Los servicios cloud opcionales funcionan con tus propias claves o créditos prepago, separados de esta licencia."}
          </p>
        </header>

        <div className="announcer" role="status" aria-live="polite">
          {notice}
        </div>
        {error ? (
          <div className="error-banner" role="alert">
            <strong>No se pudo continuar.</strong> {error}
          </div>
        ) : null}
        {busy ? <progress aria-label="Procesando licencia local" /> : null}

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
              <h2 id="license-status-title">Estado de la licencia</h2>
              <p className="privacy-note">
                {locale === "en"
                  ? "License stored encrypted on this device."
                  : "Licencia guardada y cifrada en este equipo."}
              </p>
              <dl className="status-list">
                <div>
                  <dt>Plan</dt>
                  <dd data-state={license.tier === "personal_1x_perpetual" ? "ok" : "warn"}>
                    {license.tier_label}
                  </dd>
                </div>
                <div>
                  <dt>Verificación</dt>
                  <dd>{license.verification_status}</dd>
                </div>
                <div>
                  <dt>Clave</dt>
                  <dd>{license.license_key_masked ?? "Sin licencia activada"}</dd>
                </div>
                <div>
                  <dt>{locale === "en" ? "Payment method" : "Método de pago"}</dt>
                  <dd>{license.payment_rail === "none" ? "Ninguno" : railLabel(license.payment_rail)}</dd>
                </div>
                <div>
                  <dt>Wallet</dt>
                  <dd>{license.wallet_required ? "Requerida" : "No requerida"}</dd>
                </div>
                <div>
                  <dt>Activada</dt>
                  <dd>{license.activated_at ?? "No activada"}</dd>
                </div>
              </dl>
              <p>
                {locale === "en"
                  ? "Basic JOBN usage is free in Free Local mode: no wallet, payment, cloud login, or blockchain knowledge required."
                  : "El uso básico de JOBN es gratuito en modo Free Local: no requiere wallet, pago, cuenta cloud ni conocimientos de blockchain."}
              </p>
              <p>
                {locale === "en"
                  ? "JOBN Personal 1.x Perpetual is a one-time license for the 1.x line, not a recurring subscription. Once activated, your license is verified 100% offline and stored encrypted on this device."
                  : "JOBN Personal 1.x Perpetual es una licencia de pago único para la línea 1.x, no una suscripción recurrente. Tras activarla, se verifica 100% sin conexión y se guarda cifrada en este equipo."}
              </p>
              <p>
                {locale === "en"
                  ? "Optional cloud services (using your own keys or prepaid credits) are independent from the 1.x license and are not bundled as unlimited cloud usage."
                  : "Los servicios cloud opcionales (con tus propias claves o créditos prepago) son independientes de la licencia 1.x y no incluyen uso cloud ilimitado."}
              </p>
              <p>
                {locale === "en"
                  ? "Paying with Solana USDC/SOL is completely optional. JOBN never requires connecting a wallet for local usage or for activating a license bought with another payment method."
                  : "Pagar con Solana USDC/SOL es totalmente opcional. JOBN nunca exige conectar una wallet para el uso local ni para activar una licencia adquirida con otro método de pago."}
              </p>
              <p>
                También puedes revisar el cifrado y el bloqueo en{" "}
                <Link href="/settings">Ajustes</Link>.
              </p>
            </section>

            <section className="panel" aria-labelledby="activate-title">
              <h2 id="activate-title">Activar licencia sin conexión</h2>
              <p>
                {locale === "en"
                  ? "Paste your signed license token. JOBN verifies your license offline on this device and never displays the full key."
                  : "Pega el token firmado. JOBN verifica tu licencia sin conexión en este equipo y no muestra la clave completa."}
              </p>
              <form onSubmit={handleActivate}>
                <div className="field">
                  <label htmlFor="license-token">Token de licencia</label>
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
                  Activar licencia
                </button>
              </form>
            </section>

            <section className="panel" aria-labelledby="deactivate-title">
              <h2 id="deactivate-title">Desactivar licencia</h2>
              <p>
                Vuelve a Free Local. El uso básico sigue disponible. Esta acción exige
                confirmación explícita.
              </p>
              <label className="checks">
                <input
                  type="checkbox"
                  checked={deactivateConfirmed}
                  onChange={(event) => setDeactivateConfirmed(event.target.checked)}
                />
                Confirmo que quiero desactivar la licencia en este equipo
              </label>
              <button
                className="danger"
                type="button"
                disabled={busy || !deactivateConfirmed}
                onClick={() => void handleDeactivate()}
              >
                Desactivar licencia
              </button>
            </section>

            <section className="panel" aria-labelledby="checkout-title">
              <h2 id="checkout-title">Checkout de pago único</h2>
              <p>
                {locale === "en" ? (
                  <>
                    Fiat (Lemon Squeezy / Paddle) and Solana USDC/SOL are optional. If payment
                    credentials are not configured, JOBN clearly shows <strong>Not configured</strong>{" "}
                    and Free Local stays fully usable.
                  </>
                ) : (
                  <>
                    Fiat (Lemon Squeezy / Paddle) y Solana USDC/SOL son opcionales. Si faltan
                    credenciales de pago, JOBN informa <strong>No configurado</strong> y el modo
                    Free Local sigue usable.
                  </>
                )}
              </p>
              <dl className="status-list">
                <div>
                  <dt>Lemon Squeezy</dt>
                  <dd>{configLabel(license.fiat_lemon_squeezy)}</dd>
                </div>
                <div>
                  <dt>Paddle</dt>
                  <dd>{configLabel(license.fiat_paddle)}</dd>
                </div>
                <div>
                  <dt>Solana USDC</dt>
                  <dd>{configLabel(license.solana_usdc)}</dd>
                </div>
                <div>
                  <dt>Solana SOL</dt>
                  <dd>{configLabel(license.solana_sol)}</dd>
                </div>
              </dl>
              <form onSubmit={handleCheckout}>
                <div className="field">
                  <label htmlFor="payment-rail">
                    {locale === "en" ? "Payment method" : "Método de pago"}
                  </label>
                  <select
                    id="payment-rail"
                    value={rail}
                    onChange={(event) =>
                      setRail(event.target.value as (typeof RAILS)[number]["id"])
                    }
                  >
                    {RAILS.map((item) => (
                      <option key={item.id} value={item.id}>
                        {item.label}
                      </option>
                    ))}
                  </select>
                </div>
                <button type="submit" disabled={busy}>
                  Crear intento de pago
                </button>
              </form>
              {lastCheckout ? (
                <div>
                  <p>{formatCheckoutNotice(lastCheckout)}</p>
                  <dl className="status-list">
                    <div>
                      <dt>Estado</dt>
                      <dd>{lastCheckout.intent.status}</dd>
                    </div>
                    <div>
                      <dt>Importe</dt>
                      <dd>
                        {lastCheckout.intent.amount ?? "—"} {lastCheckout.intent.currency ?? ""}
                      </dd>
                    </div>
                    {lastCheckout.intent.checkout_url ? (
                      <div>
                        <dt>Checkout</dt>
                        <dd>
                          <a href={lastCheckout.intent.checkout_url} rel="noreferrer">
                            Abrir checkout del proveedor
                          </a>
                        </dd>
                      </div>
                    ) : null}
                    {lastCheckout.intent.treasury_address ? (
                      <div>
                        <dt>Tesorería</dt>
                        <dd>{lastCheckout.intent.treasury_address}</dd>
                      </div>
                    ) : null}
                    {lastCheckout.intent.reference ? (
                      <div>
                        <dt>Referencia</dt>
                        <dd>{lastCheckout.intent.reference}</dd>
                      </div>
                    ) : null}
                    {lastCheckout.intent.mint ? (
                      <div>
                        <dt>Mint USDC</dt>
                        <dd>{lastCheckout.intent.mint}</dd>
                      </div>
                    ) : null}
                  </dl>
                </div>
              ) : null}
            </section>

            <section className="panel" aria-labelledby="solana-verify-title">
              <h2 id="solana-verify-title">Verificar recibo Solana</h2>
              <p>
                {locale === "en"
                  ? "Paste the transaction signature. JOBN never connects a wallet. If network verification is not configured, the status is shown honestly and Free Local stays unlocked."
                  : "Pega la firma de la transacción. JOBN no conecta una wallet. Si la verificación de red no está configurada, el resultado es honesto y Free Local no se bloquea."}
              </p>
              <form onSubmit={handleVerifyReceipt}>
                <div className="field">
                  <label htmlFor="intent-id">ID del intento</label>
                  <input
                    id="intent-id"
                    required
                    value={intentId}
                    onChange={(event) => setIntentId(event.target.value)}
                  />
                </div>
                <div className="field">
                  <label htmlFor="tx-signature">Firma de la transacción</label>
                  <input
                    id="tx-signature"
                    required
                    minLength={32}
                    value={txSignature}
                    onChange={(event) => setTxSignature(event.target.value)}
                  />
                </div>
                <div className="field">
                  <label htmlFor="receipt-license-token">
                    Token firmado (opcional, si ya lo recibiste)
                  </label>
                  <input
                    id="receipt-license-token"
                    type="password"
                    autoComplete="off"
                    value={receiptToken}
                    onChange={(event) => setReceiptToken(event.target.value)}
                  />
                </div>
                <button type="submit" disabled={busy}>
                  Verificar recibo
                </button>
              </form>
            </section>

            <section className="panel" aria-labelledby="intents-title">
              <h2 id="intents-title">Intentos recientes</h2>
              {intents.length === 0 ? (
                <p>Todavía no hay intentos de pago en este espacio local.</p>
              ) : (
                <ul>
                  {intents.map((item) => (
                    <li key={item.id}>
                      {railLabel(item.rail)} · {item.status} · {item.amount ?? "sin importe"}{" "}
                      {item.currency ?? ""}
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
