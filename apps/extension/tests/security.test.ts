import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";

import { inspectFormControls, canOfferFill } from "../src/lib/forms.ts";
import { isLoopbackApiBase, normalizeLoopbackApiBase } from "../src/lib/loopback.ts";
import { isSubmitControl, assertNoSubmit } from "../src/lib/no-submit.ts";
import { isManualOnlyForAssist } from "../src/lib/sensitive.ts";
import { containsMarkup, escapeHtml, toPlainText } from "../src/lib/sanitize.ts";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");

function readProductSources(): string {
  const files = [
    path.join(root, "manifest.json"),
    path.join(root, "popup.html"),
    path.join(root, "src/content.ts"),
    path.join(root, "src/background.ts"),
    path.join(root, "src/popup.ts"),
  ];
  const libDir = path.join(root, "src/lib");
  for (const entry of fs.readdirSync(libDir)) {
    files.push(path.join(libDir, entry));
  }
  return files.map((file) => fs.readFileSync(file, "utf8")).join("\n");
}

test("loopback URL validation rejects remote and credentialed hosts", () => {
  assert.equal(isLoopbackApiBase("http://127.0.0.1:8000"), true);
  assert.equal(isLoopbackApiBase("http://localhost:8765"), true);
  assert.equal(isLoopbackApiBase("http://127.0.0.1:54321"), true);
  assert.equal(isLoopbackApiBase("https://127.0.0.1:8000"), false);
  assert.equal(isLoopbackApiBase("http://example.com:8000"), false);
  assert.equal(isLoopbackApiBase("http://user:pass@127.0.0.1:8000"), false);
  assert.throws(() => normalizeLoopbackApiBase("http://8.8.8.8:8000"));
  assert.equal(normalizeLoopbackApiBase("http://127.0.0.1:54321/"), "http://127.0.0.1:54321");
});

test("popup accepts custom Desktop loopback URL and manual session token", () => {
  const popupHtml = fs.readFileSync(path.join(root, "popup.html"), "utf8");
  const popupTs = fs.readFileSync(path.join(root, "src/popup.ts"), "utf8");
  const backgroundTs = fs.readFileSync(path.join(root, "src/background.ts"), "utf8");

  assert.equal(popupHtml.includes('id="api-base"'), true);
  assert.equal(popupHtml.includes('id="session-token"'), true);
  assert.equal(popupHtml.includes("http://127.0.0.1:8000"), true);
  assert.equal(popupHtml.includes("/api/session"), true);
  assert.equal(popupHtml.includes("Ajustes"), true);
  assert.equal(popupHtml.includes("puerto es efímero"), true);
  assert.equal(popupHtml.includes("/jobs"), true);
  assert.equal(popupHtml.includes("Calcular afinidad") || popupHtml.includes("calcula la"), true);

  assert.equal(popupTs.includes("waitMs of [0, 50, 150]"), true);
  assert.equal(popupTs.includes(".catch((error: unknown) =>"), true);
  assert.equal(popupTs.includes("Siguiente paso"), true);
  assert.equal(backgroundTs.includes("JOBN_PING"), true);
  assert.equal(backgroundTs.includes("waitMs of [0, 40, 120]"), true);
  assert.equal(backgroundTs.includes("api_unreachable"), true);
  assert.equal(backgroundTs.includes("almacenamiento cifrado está bloqueado"), true);

  assert.equal(popupTs.includes("normalizeLoopbackApiBase"), true);
  assert.equal(popupTs.includes("chrome.storage.session.set({ jobnSessionToken: token })"), true);
  assert.equal(popupTs.includes("chrome.storage.local.set({ jobnLoopbackBase: base })"), true);
  assert.equal(popupTs.includes("chrome.storage.local.set({ jobnSessionToken"), false);

  assert.equal(backgroundTs.includes('fetch(`${base}/api/session`'), true);
  assert.equal(backgroundTs.includes("chrome.storage.session.set({ [SESSION_KEY]: token })"), true);
  assert.equal(backgroundTs.includes("chrome.storage.local.set({ [SESSION_KEY]"), false);
  assert.equal(backgroundTs.includes("desktopTokenRequired"), true);
});

test("untrusted HTML is escaped and never left as markup", () => {
  const dirty = '<img src=x onerror=alert(1)><script>steal()</script>Hello';
  const plain = toPlainText(dirty);
  assert.equal(plain.includes("<"), false);
  assert.equal(containsMarkup(plain), false);
  assert.equal(escapeHtml("<b>x</b>"), "&lt;b&gt;x&lt;/b&gt;");
});

test("sensitive questions including salary and sponsorship are manual-only", () => {
  assert.equal(isManualOnlyForAssist("Will you require visa sponsorship?"), true);
  assert.equal(isManualOnlyForAssist("Desired salary"), true);
  assert.equal(isManualOnlyForAssist("I certify that the information is true"), true);
  assert.equal(isManualOnlyForAssist("Full name"), false);
});

test("submit and apply controls are never fillable", () => {
  assert.equal(isSubmitControl({ tag: "button", type: "submit", text: "Submit application" }), true);
  assert.equal(isSubmitControl({ tag: "button", type: "button", text: "Apply now" }), true);
  assert.throws(() => assertNoSubmit({ tag: "input", type: "submit", text: "Submit" }));
  const fields = inspectFormControls([
    {
      fieldId: "1",
      tag: "input",
      type: "text",
      name: "name",
      id: "name",
      label: "Full name",
      visible: true,
    },
    {
      fieldId: "2",
      tag: "button",
      type: "submit",
      name: "submit",
      id: "submit",
      label: "Submit application",
      visible: true,
    },
    {
      fieldId: "3",
      tag: "input",
      type: "text",
      name: "salary",
      id: "salary",
      label: "Salary expectation",
      visible: true,
    },
  ]);
  assert.equal(fields.length, 2);
  assert.equal(fields[1]?.manual_only, true);
  assert.equal(canOfferFill(fields[1]!, "100000", true), false);
});

test("extension sources forbid innerHTML, auto-submit, localStorage, and remote APIs", () => {
  const sources = readProductSources();
  assert.equal(/\binnerHTML\b/.test(sources), false);
  assert.equal(sources.includes("dangerouslySetInnerHTML"), false);
  assert.equal(/\blocalStorage\b/.test(sources), false);
  assert.equal(/\bform\.submit\s*\(/.test(sources), false);
  assert.equal(/\brequestSubmit\s*\(/.test(sources), false);
  assert.equal(sources.includes("https://api."), false);
  const manifest = JSON.parse(fs.readFileSync(path.join(root, "manifest.json"), "utf8")) as {
    manifest_version: number;
    permissions: string[];
    host_permissions: string[];
    content_scripts?: unknown;
  };
  assert.equal(manifest.manifest_version, 3);
  assert.deepEqual(manifest.permissions.sort(), ["activeTab", "scripting", "storage"].sort());
  assert.deepEqual(manifest.host_permissions, ["http://127.0.0.1/*", "http://localhost/*"]);
  assert.equal(manifest.content_scripts, undefined);
});
