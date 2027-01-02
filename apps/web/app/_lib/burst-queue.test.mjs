import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

import { addCompany, formatMatchScore, parseBoundedInt, removeCompany } from "./burst-queue.ts";
import {
  allowedPolicies,
  checkboxRuleBody,
  defaultValueToOption,
  isSensitivePattern,
  optionToDefaultValue,
  validateCustomPattern,
} from "./checkbox-rules.ts";

const read = (path) => readFileSync(new URL(path, import.meta.url), "utf8");

test("checkbox rule bodies follow the PUT contract", () => {
  assert.deepEqual(checkboxRuleBody("open to travel", "auto_fill", false), {
    policy: "auto_fill",
    default_value: false,
    confirm_auto_fill: false,
  });
  for (const value of [true, false, null]) {
    assert.equal(optionToDefaultValue(defaultValueToOption(value)), value);
  }
});

test("sensitive checkbox rules never exceed ask_first", () => {
  for (const pattern of ["work_auth", "diversity_consent", "Need visa?", "reubicación"]) {
    assert.equal(isSensitivePattern(pattern), true);
    assert.equal(allowedPolicies(pattern).includes("auto_fill"), false);
    assert.equal(checkboxRuleBody(pattern, "auto_fill", true).policy, "ask_first");
  }
  assert.equal(isSensitivePattern("open to travel"), false);
});

test("custom patterns reject empty, duplicate, and unroutable values", () => {
  assert.equal(validateCustomPattern("  ", []), "invalid");
  assert.equal(validateCustomPattern("a/b", []), "invalid");
  assert.equal(validateCustomPattern("x".repeat(101), []), "invalid");
  assert.equal(validateCustomPattern("Work Auth", ["work_auth"]), "duplicate");
  assert.equal(validateCustomPattern("open to travel", ["work_auth"]), null);
});

test("burst guardrail helpers validate ranges and dedupe companies", () => {
  assert.equal(parseBoundedInt("0", 0, 100), 0);
  assert.equal(parseBoundedInt("0", 1, 100), null);
  assert.equal(parseBoundedInt("", 0, 100), null);
  assert.equal(parseBoundedInt("7.5", 0, 100), null);
  assert.deepEqual(addCompany(["Acme"], " acme "), ["Acme"]);
  assert.deepEqual(addCompany(["Acme"], " Big  Co "), ["Acme", "Big Co"]);
  assert.deepEqual(removeCompany(["Acme", "Big Co"], "Acme"), ["Big Co"]);
  assert.equal(formatMatchScore(74.96), "74.9");
  assert.equal(formatMatchScore(80), "80");
});

test("burst queue lives inside /applications and reuses the existing flow", () => {
  const page = read("../applications/page.tsx");
  const panel = read("../_components/burst-queue-panel.tsx");
  assert.match(page, /<BurstQueuePanel/);
  assert.match(page, /await handleSelectApplication\(item\.application_id\)/);
  assert.match(page, /handleJobChange\(item\.job_id\)/);
  assert.equal(panel.includes("mark-submitted"), false);
  assert.equal(read("./i18n.ts").includes("Enviadas hoy ({count} / {limit})"), true);
});
