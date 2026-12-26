import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const documentsPage = fs.readFileSync(path.resolve(__dirname, "../documents/page.tsx"), "utf8");
const matchesPage = fs.readFileSync(path.resolve(__dirname, "../matches/page.tsx"), "utf8");
const agentPage = fs.readFileSync(path.resolve(__dirname, "../agent/page.tsx"), "utf8");
const localAiPanel = fs.readFileSync(
  path.resolve(__dirname, "../_components/local-ai-panel.tsx"),
  "utf8",
);
const i18nFile = fs.readFileSync(path.resolve(__dirname, "./i18n.ts"), "utf8");
const globalsCss = fs.readFileSync(path.resolve(__dirname, "../globals.css"), "utf8");

test("Documents page implements side-by-side Original vs JOBN comparison, mode toggle, and friendly evidence notices", () => {
  assert.equal(documentsPage.includes('className="doc-compare-grid"'), true);
  assert.equal(documentsPage.includes('data-compare="original"'), true);
  assert.equal(documentsPage.includes('data-compare="jobn"'), true);
  assert.equal(documentsPage.includes('className="mode-toggle"'), true);
  assert.equal(documentsPage.includes('role="radiogroup"'), true);
  assert.equal(documentsPage.includes('className="evidence-notice-card"'), true);
  assert.equal(documentsPage.includes("EXPERIENCE_INFLATION"), true);
  assert.equal(documentsPage.includes("dangerouslySetInnerHTML"), false);
  assert.equal(documentsPage.includes("localStorage"), false);
  assert.equal(documentsPage.includes("sessionStorage"), false);
});

test("Matches page renders scannable MATCH cards with zero hardcoded Spanglish", () => {
  assert.equal(matchesPage.includes('className="match-card"'), true);
  assert.equal(matchesPage.includes('className="discover-match-badge"'), true);
  assert.equal(matchesPage.includes('className="match-breakdown"'), true);
  assert.equal(matchesPage.includes("formatDisplayRole("), true);
  assert.equal(
    matchesPage.includes("Compatibility score, not a hiring probability or guarantee"),
    false,
  );
  assert.equal(matchesPage.includes("dangerouslySetInnerHTML"), false);
  assert.equal(matchesPage.includes("localStorage"), false);
  assert.equal(matchesPage.includes("sessionStorage"), false);
});

test("AI Engine page renders 3 status cards, Safe Mode checklist, and exposes zero developer jargon", () => {
  assert.equal(agentPage.includes('className="work-grid three"'), true);
  assert.equal(agentPage.includes('className="safe-mode-card"'), true);
  assert.equal(agentPage.includes('className="safe-mode-list"'), true);
  assert.equal(agentPage.includes("✓"), true);
  assert.equal(agentPage.includes("dangerouslySetInnerHTML"), false);
  assert.equal(agentPage.includes("localStorage"), false);
  assert.equal(agentPage.includes("sessionStorage"), false);

  const forbiddenJargon = [
    "keep_alive",
    "auto_pull",
    "127.0.0.1",
    "scrypt",
    "qwen3",
    "nomic-embed",
    "SQLCipher",
  ];
  for (const term of forbiddenJargon) {
    assert.equal(agentPage.includes(term), false, `agent/page.tsx must not expose "${term}"`);
    assert.equal(
      localAiPanel.includes(term),
      false,
      `local-ai-panel.tsx must not expose "${term}"`,
    );
  }
});

test("Phase 4 ES and EN i18n dictionaries have complete key parity for docs, matches, agent, and localAi", () => {
  const esStart = i18nFile.indexOf("const ES_MESSAGES = {");
  const enStart = i18nFile.indexOf("const EN_MESSAGES: Record<MessageKey, string> = {");
  assert.ok(esStart >= 0 && enStart > esStart);

  const esBlock = i18nFile.slice(esStart, enStart);
  const enBlock = i18nFile.slice(enStart);

  for (const prefix of ["docs", "matches", "agent", "localAi"]) {
    const keyPattern = new RegExp(`"(${prefix}\\.[a-zA-Z0-9_]+)"\\s*:`, "g");
    const esKeys = [...esBlock.matchAll(keyPattern)].map((m) => m[1]).sort();
    const enKeys = [...enBlock.matchAll(keyPattern)].map((m) => m[1]).sort();
    assert.ok(esKeys.length >= 15, `Expected >=15 ${prefix}.* keys, found ${esKeys.length}`);
    assert.deepEqual(enKeys, esKeys, `ES/EN mismatch for ${prefix}.* keys`);
  }
});

test("globals.css defines responsive desktop/mobile rules for Phase 4 layouts", () => {
  assert.match(globalsCss, /\.doc-compare-grid\s*\{[^}]*grid-template-columns:\s*repeat\(2,\s*minmax\(0,\s*1fr\)\)/s);
  assert.match(globalsCss, /\.mode-toggle\s*\{[^}]*grid-template-columns:\s*repeat\(2,\s*minmax\(0,\s*1fr\)\)/s);
  assert.match(globalsCss, /\.match-breakdown\s*\{[^}]*grid-template-columns:\s*repeat\(2,\s*minmax\(0,\s*1fr\)\)/s);
  assert.match(globalsCss, /\.safe-mode-list\s*\{[^}]*grid-template-columns:\s*repeat\(2,\s*minmax\(0,\s*1fr\)\)/s);
  assert.match(
    globalsCss,
    /@media \(max-width: 56rem\)\s*\{[^}]*\.doc-compare-grid,[^}]*\.mode-toggle,[^}]*\.match-breakdown,[^}]*\.safe-mode-list\s*\{[^}]*grid-template-columns:\s*minmax\(0,\s*1fr\)/s,
  );
});
