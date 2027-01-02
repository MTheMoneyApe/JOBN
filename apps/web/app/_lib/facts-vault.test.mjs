import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";

import {
  classifyFactsError,
  filterFacts,
  formatFactValue,
  pickResumeForExtraction,
  valueDraftFromFact,
  valueFromDraft,
} from "./facts-vault.ts";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const homePage = fs.readFileSync(path.resolve(__dirname, "../page.tsx"), "utf8");
const profilePanel = fs.readFileSync(
  path.resolve(__dirname, "../_components/profile-editor-panel.tsx"),
  "utf8",
);
const i18nFile = fs.readFileSync(path.resolve(__dirname, "./i18n.ts"), "utf8");

const sampleFacts = [
  {
    id: "1",
    profile_id: "p",
    fact_type: "email",
    value: { email: "a@example.com" },
    source_resume_id: "r",
    source_excerpt: "a@example.com",
    source_locator: "line 1",
    extraction_method: "deterministic",
    review_state: "pending",
  },
  {
    id: "2",
    profile_id: "p",
    fact_type: "skill",
    value: { name: "Python" },
    source_resume_id: "r",
    source_excerpt: "Python",
    source_locator: "line 4",
    extraction_method: "manual",
    review_state: "confirmed",
  },
  {
    id: "3",
    profile_id: "p",
    fact_type: "phone",
    value: { phone: "600000000" },
    source_resume_id: "r",
    source_excerpt: "600000000",
    source_locator: "line 2",
    extraction_method: "deterministic",
    review_state: "rejected",
  },
];

test("facts vault helpers filter, format, and classify extraction errors", () => {
  assert.equal(filterFacts(sampleFacts, "all").length, 3);
  assert.deepEqual(
    filterFacts(sampleFacts, "pending").map((fact) => fact.id),
    ["1"],
  );
  assert.equal(formatFactValue({ email: "a@example.com", extra: 2 }), "email: a@example.com · extra: 2");
  assert.equal(
    pickResumeForExtraction([
      { id: "old", extractable: true, is_active: false },
      { id: "active", extractable: true, is_active: true },
    ])?.id,
    "active",
  );
  assert.equal(pickResumeForExtraction([{ id: "scan", extractable: false, is_active: true }]), null);
  assert.equal(classifyFactsError("encrypted storage is locked (HTTP 423)"), "locked");
  assert.equal(classifyFactsError("resume contains no extractable text (HTTP 422)"), "unextractable");
  assert.deepEqual(valueFromDraft(valueDraftFromFact({ name: "Python" })), { name: "Python" });
});

test("onboarding and profile wire existing facts endpoints without new routes", () => {
  assert.equal(homePage.includes("/extract"), true);
  assert.equal(homePage.includes("use_ai: false"), true);
  assert.equal(profilePanel.includes("/api/v1/profiles/${profile.id}/facts"), true);
  assert.equal(profilePanel.includes("/api/v1/facts/${fact.id}/confirm"), true);
  assert.equal(profilePanel.includes("/api/v1/facts/${fact.id}/reject"), true);
  assert.equal(profilePanel.includes('t("profile.factsHeading")'), true);
  assert.equal(profilePanel.includes('t("profile.factsConfirmedOnly")'), true);
  assert.equal(profilePanel.includes('t("profile.factsReextract")'), true);
  assert.equal(profilePanel.includes("dangerouslySetInnerHTML"), false);
});

test("facts vault i18n keys exist in both ES and EN dictionaries", () => {
  for (const key of [
    "profile.factsHeading",
    "profile.factsIntro",
    "profile.factsConfirmedOnly",
    "profile.factsReextract",
    "profile.factsConfirm",
    "profile.factsReject",
    "onboarding.noticeProfileWithCvFacts",
    "onboarding.factsReviewCta",
  ]) {
    const matches = i18nFile.match(new RegExp(`"${key.replace(".", "\\.")}"\\s*:`, "g")) ?? [];
    assert.equal(matches.length, 2, `Expected ${key} in both ES and EN dictionaries`);
  }
});
