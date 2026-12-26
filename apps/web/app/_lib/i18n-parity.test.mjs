import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const appDir = path.resolve(__dirname, "..");
const i18nSource = fs.readFileSync(path.resolve(__dirname, "./i18n.ts"), "utf8");

function extractDictionaryEntries(block) {
  const entries = new Map();
  const pattern = /"([a-zA-Z0-9_.-]+)"\s*:\s*\n?\s*"((?:[^"\\]|\\.)*)"/g;
  for (const match of block.matchAll(pattern)) {
    entries.set(match[1], match[2]);
  }
  return entries;
}

function extractPlaceholders(value) {
  return [...value.matchAll(/\{([a-zA-Z0-9_]+)\}/g)].map((m) => m[1]).sort();
}

function listTsxFiles(dir) {
  return fs.readdirSync(dir, { withFileTypes: true }).flatMap((entry) => {
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) return listTsxFiles(full);
    return entry.name.endsWith(".tsx") ? [full] : [];
  });
}

test("ES_MESSAGES and EN_MESSAGES have exact 1:1 key parity, non-empty values, and matching placeholders", () => {
  const esStart = i18nSource.indexOf("const ES_MESSAGES = {");
  const enStart = i18nSource.indexOf("const EN_MESSAGES: Record<MessageKey, string> = {");
  const endMarker = i18nSource.indexOf("export const MESSAGES:");
  assert.ok(esStart >= 0 && enStart > esStart && endMarker > enStart);

  const esEntries = extractDictionaryEntries(i18nSource.slice(esStart, enStart));
  const enEntries = extractDictionaryEntries(i18nSource.slice(enStart, endMarker));

  assert.ok(esEntries.size >= 400, `Expected >= 400 i18n keys, found ${esEntries.size}`);
  assert.deepEqual([...enEntries.keys()].sort(), [...esEntries.keys()].sort());

  for (const [key, esVal] of esEntries.entries()) {
    const enVal = enEntries.get(key);
    assert.ok(esVal && esVal.trim().length > 0, `Empty ES value for key "${key}"`);
    assert.ok(enVal && enVal.trim().length > 0, `Empty EN value for key "${key}"`);
    assert.equal(esVal.includes("`"), false, `ES key "${key}" contains literal backtick`);
    assert.equal(enVal.includes("`"), false, `EN key "${key}" contains literal backtick`);
    assert.deepEqual(
      extractPlaceholders(enVal),
      extractPlaceholders(esVal),
      `Placeholder mismatch for key "${key}"`,
    );
  }
});

test("main UI views outside Settings Advanced Diagnostics contain zero forbidden developer jargon", () => {
  const forbidden = [
    "keep_alive",
    "auto_pull",
    "app_local_data_dir",
    "scrypt",
    "HITL",
    "BYOK",
    "Riel de pago",
    "SQLCipher local · 127.0.0.1",
    "Free Local",
  ];

  for (const file of listTsxFiles(appDir)) {
    const rel = path.relative(appDir, file);
    if (rel === "settings/page.tsx") {
      // Only inspect the section ABOVE the closed-by-default Advanced Diagnostics accordion.
      const source = fs.readFileSync(file, "utf8");
      const diagIdx = source.indexOf('<details className="diagnostics-accordion">');
      assert.ok(diagIdx > 0, "Expected closed-by-default diagnostics-accordion in settings/page.tsx");
      const mainSettings = source.slice(0, diagIdx);
      for (const term of forbidden) {
        assert.equal(
          mainSettings.includes(term),
          false,
          `settings/page.tsx main UI must not expose "${term}" outside Advanced Diagnostics`,
        );
      }
      continue;
    }

    const source = fs.readFileSync(file, "utf8");
    for (const term of forbidden) {
      assert.equal(source.includes(term), false, `${rel} must not expose "${term}"`);
    }
  }
});

test("licensing page protects long keys, addresses, references, and mints from horizontal overflow", () => {
  const licensing = fs.readFileSync(path.join(appDir, "licensing/page.tsx"), "utf8");
  assert.match(licensing, /path-code[^>]*>\{license\.license_key_masked\}/);
  assert.match(licensing, /path-code[^>]*>\s*\{lastCheckout\.intent\.treasury_address\}/);
  assert.match(licensing, /path-code[^>]*>\{lastCheckout\.intent\.reference\}/);
  assert.match(licensing, /path-code[^>]*>\{lastCheckout\.intent\.mint\}/);
});
