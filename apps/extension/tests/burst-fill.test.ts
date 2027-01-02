import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";

import { bulkButtonLabel, bulkSummary, canBulkFill, planBulkFill, runBulkFill } from "../src/lib/bulk-fill.ts";
import { captchaNotice, detectCaptcha, isCaptchaControl } from "../src/lib/captcha.ts";
import { fillChoice } from "../src/lib/forms.ts";
import { MARK_SUBMITTED_PROMPT, confirmAndMarkSubmitted, markSubmittedRequest } from "../src/lib/mark-submitted.ts";
import { REASON_MESSAGES, reasonMessage } from "../src/lib/messages.ts";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const read = (file: string) => fs.readFileSync(path.join(root, file), "utf8");

function page(...elements: Array<Record<string, string>>) {
  return {
    querySelectorAll: () =>
      elements.map((attrs) => ({
        getAttribute: (name: string) => attrs[name] ?? null,
        value: attrs.value,
      })),
  };
}

function control(type: string, extra: Record<string, unknown> = {}) {
  return {
    tag: "input",
    type,
    value: "",
    checked: false,
    clicks: 0,
    highlighted: false,
    click() {
      this.clicks += 1;
    },
    dispatchEvent: () => true,
    ...extra,
  };
}

function target(controls: Record<string, ReturnType<typeof control>>, dom = page()) {
  return {
    detect: () => detectCaptcha(dom),
    find: (id: string) => controls[id] ?? null,
    describe: (c: ReturnType<typeof control>) => ({ tag: c.tag, type: c.type }),
    fill: (c: ReturnType<typeof control>, _id: string, value: string) => {
      if (c.type === "checkbox" || c.type === "radio") return fillChoice(c, value);
      c.value = value;
      return { ok: true };
    },
    highlight: (c: ReturnType<typeof control>) => {
      c.highlighted = true;
    },
  };
}

const field = (field_id: string, policy: string, suggested_value: string | null = "x") => ({
  field_id,
  label: `Field ${field_id}`,
  policy,
  suggested_value,
  manual_only: false,
});

test("detects common CAPTCHA widgets and frames", () => {
  const cases: Array<[Record<string, string>, string]> = [
    [{ class: "box g-recaptcha" }, "recaptcha"],
    [{ class: "h-captcha" }, "hcaptcha"],
    [{ class: "cf-turnstile" }, "turnstile"],
    [{ "data-sitekey": "k" }, "generic"],
    [{ src: "https://www.google.com/recaptcha/api2/anchor?k=1" }, "recaptcha"],
    [{ src: "https://newassets.hcaptcha.com/captcha/v1/x" }, "hcaptcha"],
    [{ src: "https://challenges.cloudflare.com/cdn-cgi/challenge-platform/x" }, "turnstile"],
  ];
  for (const [attrs, type] of cases) {
    assert.deepEqual(detectCaptcha(page(attrs)), { captchaDetected: true, captchaType: type });
  }
  assert.equal(detectCaptcha(page({ src: "https://www.youtube.com/embed/x" })).captchaDetected, false);
  assert.equal(isCaptchaControl("g-recaptcha-response", ""), true);
  assert.match(captchaNotice("hcaptcha"), /hCaptcha.*pausa/);
});

test("a solved CAPTCHA no longer pauses after re-inspection", () => {
  const widget = { class: "g-recaptcha", "data-sitekey": "k" };
  const response = (value: string) => ({ name: "g-recaptcha-response", value });
  assert.equal(detectCaptcha(page(widget, response(""))).captchaDetected, true);
  assert.equal(detectCaptcha(page(widget, response("token"))).captchaDetected, false);
});

test("bulk fill is blocked while a CAPTCHA is present", () => {
  const plan = planBulkFill([field("a", "auto_fill")]);
  assert.equal(canBulkFill(plan, true), false);
  assert.equal(canBulkFill(planBulkFill([]), false), false);
  assert.equal(canBulkFill(plan, false), true);
  const controls = { a: control("text") };
  const result = runBulkFill(plan.entries, true, target(controls, page({ class: "cf-turnstile" })));
  assert.equal(result.ok, false);
  assert.equal(result.captchaType, "turnstile");
  assert.equal(controls.a.value, "");
});

test("bulk fill touches only auto_fill fields and never submits", () => {
  const plan = planBulkFill([
    field("text", "auto_fill", "Ada"),
    field("box", "auto_fill", "true"),
    field("radio", "auto_fill", "yes"),
    field("ask", "ask_first"),
    field("never", "never_auto"),
    { ...field("visa", "auto_fill"), label: "Visa sponsorship" },
  ]);
  assert.deepEqual([plan.autoCount, plan.askCount, plan.manualCount], [3, 2, 1]);
  assert.equal(bulkButtonLabel(plan.autoCount), "Rellenar campos Auto (3)");
  const controls = {
    text: control("text"),
    box: control("checkbox", { value: "on" }),
    radio: control("radio", { value: "yes" }),
    ask: control("text"),
    never: control("text"),
    visa: control("text"),
    submit: control("submit", { tag: "button" }),
  };
  assert.equal(runBulkFill(plan.entries, false, target(controls)).ok, false);
  assert.equal(controls.text.value, "");

  const result = runBulkFill(plan.entries, true, target(controls));
  assert.deepEqual(result.filled, ["text", "box", "radio"]);
  assert.equal(controls.text.value, "Ada");
  assert.equal(controls.box.checked, true);
  assert.equal(controls.radio.checked, true);
  assert.equal(controls.ask.value, "");
  assert.equal(controls.ask.highlighted, true);
  assert.equal(controls.visa.value, "");
  assert.equal(controls.never.value, "");
  assert.equal(controls.never.highlighted, false);

  const forged = runBulkFill(
    [
      { fieldId: "never", policy: "never_auto", value: "x" },
      { fieldId: "submit", policy: "auto_fill", value: "x" },
    ],
    true,
    target(controls),
  );
  assert.deepEqual(forged.failed, ["submit"]);
  assert.equal(controls.never.value + controls.submit.value, "");
  assert.ok(Object.values(controls).every((c) => c.clicks === 0));
  assert.match(bulkSummary(result, plan), /Auto rellenados: 3.*revisión: 2.*manual: 1/);
});

test("mark-submitted requires explicit confirmation", async () => {
  const sent: unknown[] = [];
  const send = async (message: unknown) => {
    sent.push(message);
    return "done";
  };
  const app = { id: "app-1", state: "approved" };
  let asked = "";
  assert.equal(await confirmAndMarkSubmitted(app, (p) => ((asked = p), false), send), null);
  assert.equal(asked, "¿Confirmas que ya enviaste manualmente esta candidatura en el portal?");
  assert.equal(asked, MARK_SUBMITTED_PROMPT);
  assert.equal(sent.length, 0);
  await assert.rejects(confirmAndMarkSubmitted({ id: "d", state: "draft" }, () => true, send));
  assert.equal(
    await confirmAndMarkSubmitted({ id: "app-1", state: "opened_external" }, () => true, send),
    "done",
  );
  assert.deepEqual(markSubmittedRequest(sent[0] as object), {
    path: "/api/v1/extension/applications/app-1/mark-submitted",
    method: "POST",
    body: { confirmed_by_user: true },
  });
  assert.throws(() => markSubmittedRequest({ applicationId: "app-1", confirmedByUser: false }));
});

test("every backend reason_code maps to Spanish", () => {
  const models = read("../api/jobn_api/extension_models.py");
  const block = models.slice(models.indexOf("ReasonCode = Literal["), models.indexOf("]", models.indexOf("ReasonCode")));
  const codes = [...block.matchAll(/"([a-z_]+)"/g)].map((m) => m[1]!);
  assert.ok(codes.length >= 8);
  assert.deepEqual(Object.keys(REASON_MESSAGES).sort(), codes.sort());
  assert.match(reasonMessage("profile_field", "From your profile."), /perfil/);
  assert.equal(reasonMessage("unknown_code", "fallback"), "fallback");
  assert.equal(reasonMessage("toString", "fallback"), "fallback");
  assert.equal(reasonMessage(null, "fallback"), "fallback");
});

test("popup and page wiring keep the safety guards", () => {
  const html = read("popup.html");
  assert.ok(html.includes("Marcar como enviada (Ya envié)"));
  assert.match(html, /id="bulk-fill"[^>]*disabled/);
  assert.ok(read("src/popup.ts").includes("window.confirm(bulkConfirmPrompt("));
  assert.ok(read("src/content.ts").includes("detectCaptcha(document)"));
  const sources = ["src/content.ts", "src/lib/bulk-fill.ts", "src/lib/captcha.ts"].map(read).join("\n");
  assert.equal(/\.(click|submit|requestSubmit)\s*\(/.test(sources), false);
});
