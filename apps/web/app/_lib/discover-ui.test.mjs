import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const jobsPage = fs.readFileSync(path.resolve(__dirname, "../jobs/page.tsx"), "utf8");
const homePage = fs.readFileSync(path.resolve(__dirname, "../page.tsx"), "utf8");
const i18nFile = fs.readFileSync(path.resolve(__dirname, "./i18n.ts"), "utf8");

test("Discover page exposes 1-click curated starter pack CTA and closed-by-default manual ATS accordion", () => {
  assert.equal(jobsPage.includes("/api/v1/job-sources/starter-pack"), true);
  assert.equal(jobsPage.includes("/api/v1/job-sources/curated"), true);
  assert.equal(jobsPage.includes('t("discover.emptyCta")'), true);
  assert.equal(jobsPage.includes('<details className="discover-advanced-accordion">'), true);
  assert.equal(/<details[^>]*\bopen\b/.test(jobsPage), false);
});

test("Discover page supports natural search, category filters, MATCH badges, and safe XSS rendering", () => {
  assert.equal(jobsPage.includes('id="discover-search-input"'), true);
  assert.equal(jobsPage.includes('id: "traditional"'), true);
  assert.equal(jobsPage.includes('id: "freelance"'), true);
  assert.equal(jobsPage.includes('id: "web3"'), true);
  assert.equal(jobsPage.includes('t("discover.matchBadge"'), true);
  assert.equal(jobsPage.includes('provenance_state === "browser_user_captured"'), true);
  assert.equal(jobsPage.includes('t("matches.provenanceBrowser")'), true);
  assert.equal(jobsPage.includes("formatJobDescription("), true);
  assert.equal(jobsPage.includes("formatDisplayRole("), true);
  assert.equal(jobsPage.includes("dangerouslySetInnerHTML"), false);
  assert.equal(jobsPage.includes("localStorage"), false);
  assert.equal(jobsPage.includes("sessionStorage"), false);
});

test("Discover ES and EN i18n dictionaries have complete key parity", () => {
  const esStart = i18nFile.indexOf("const ES_MESSAGES = {");
  const enStart = i18nFile.indexOf("const EN_MESSAGES: Record<MessageKey, string> = {");
  assert.ok(esStart >= 0 && enStart > esStart);

  const esBlock = i18nFile.slice(esStart, enStart);
  const enBlock = i18nFile.slice(enStart);
  const keyPattern = /"(discover\.[a-zA-Z0-9_]+)"\s*:/g;

  const esKeys = [...esBlock.matchAll(keyPattern)].map((m) => m[1]).sort();
  const enKeys = [...enBlock.matchAll(keyPattern)].map((m) => m[1]).sort();

  assert.ok(esKeys.length >= 40, `Expected >=40 discover.* keys, found ${esKeys.length}`);
  assert.deepEqual(enKeys, esKeys);
});

test("Dashboard Best matches empty state links directly to /jobs", () => {
  assert.equal(homePage.includes('href="/jobs"'), true);
  assert.equal(homePage.includes('t("dashboard.ctaDiscover")'), true);
});
