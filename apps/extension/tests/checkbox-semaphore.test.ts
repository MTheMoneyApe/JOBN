import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";

import { decideFill, describeChoice, fillChoice, inspectFormControls } from "../src/lib/forms.ts";
import { FORBIDDEN_AUTOMATION, isSubmitControl } from "../src/lib/no-submit.ts";
import { POLICY_LABELS, resolveFillPolicy } from "../src/lib/sensitive.ts";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const read = (file: string) => fs.readFileSync(path.join(root, file), "utf8");

function control(type: string, value = "on", checked = false) {
  const events: string[] = [];
  return {
    type,
    value,
    checked,
    disabled: false,
    events,
    dispatchEvent(event: Event) {
      events.push(event.type);
      return true;
    },
  };
}

test("checkbox fill updates .checked and leaves .value untouched", () => {
  const box = control("checkbox");
  assert.deepEqual(fillChoice(box, "true"), { ok: true });
  assert.equal(box.checked, true);
  assert.equal(box.value, "on");
  assert.deepEqual(box.events, ["input", "change"]);
  fillChoice(box, "false");
  assert.equal(box.checked, false);
  assert.equal(fillChoice(box, "maybe").ok, false);
  box.disabled = true;
  assert.equal(fillChoice(box, "true").ok, false);
});

test("radio fill selects the matching option in the group", () => {
  const yes = control("radio", "y1");
  const no = control("radio", "n1");
  const label = (option: typeof yes) => (option === yes ? "Sí" : "No");
  assert.equal(fillChoice(yes, "false", [yes, no], label).ok, true);
  assert.equal(no.checked, true);
  assert.equal(yes.checked, false);
  assert.equal(no.value, "n1");
  assert.deepEqual(no.events, ["input", "change"]);
  assert.equal(fillChoice(yes, "Remote", [yes, no], label).ok, false);
});

test("radio groups are inspected once", () => {
  const base = { tag: "input", type: "radio", name: "alerts", id: "", label: "Alerts?", visible: true };
  assert.equal(inspectFormControls([{ ...base, fieldId: "1" }, { ...base, fieldId: "2" }]).length, 1);
});

test("semaphore blocks never_auto and gates ask_first", () => {
  const field = { label: "Job alerts", suggested_value: "true", manual_only: false };
  assert.deepEqual(decideFill({ ...field, policy: "never_auto" }), {
    policy: "never_auto",
    canFill: false,
    requiresConfirmation: true,
  });
  assert.deepEqual(decideFill({ ...field, policy: "ask_first" }), {
    policy: "ask_first",
    canFill: true,
    requiresConfirmation: true,
  });
  assert.equal(decideFill({ ...field, policy: "auto_fill" }).policy, "auto_fill");
  assert.equal(decideFill({ ...field, policy: "auto_fill", manual_only: true }).canFill, false);
  assert.equal(resolveFillPolicy(undefined, "Full name"), "ask_first");
  assert.equal(resolveFillPolicy("auto_fill", "Visa sponsorship"), "ask_first");
  assert.equal(resolveFillPolicy("auto_fill", "Question 4", "visa_sponsorship"), "ask_first");
  assert.equal(describeChoice("checkbox", "true"), "Marcar casilla");
  assert.deepEqual(Object.values(POLICY_LABELS), ["Auto", "Preguntar primero", "Manual / Bloqueado"]);
});

test("popup and content script enforce the semaphore", () => {
  const popup = read("src/popup.ts");
  const content = read("src/content.ts");
  assert.ok(popup.includes("fill.disabled = true"));
  assert.ok(popup.includes("window.confirm(prompt)"));
  assert.ok(content.includes('policy === "never_auto"'));
  assert.ok(content.includes("fillChoice("));
  assert.ok(read("popup.html").includes('id="policy-legend"'));
});

test("no-submit guard and loopback-only permissions stay intact", () => {
  assert.equal(isSubmitControl({ tag: "button", type: "submit", text: "Apply" }), true);
  assert.ok(FORBIDDEN_AUTOMATION.includes("requestSubmit"));
  const sources = ["src/content.ts", "src/popup.ts", "src/lib/forms.ts"].map(read).join("\n");
  assert.equal(/\.(click|submit|requestSubmit)\s*\(/.test(sources), false);
  const manifest = JSON.parse(read("manifest.json"));
  assert.deepEqual(manifest.host_permissions, ["http://127.0.0.1/*", "http://localhost/*"]);
  assert.equal(manifest.optional_host_permissions, undefined);
});
