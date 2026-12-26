import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const homePage = fs.readFileSync(path.resolve(__dirname, "../page.tsx"), "utf8");
const profilePanel = fs.readFileSync(
  path.resolve(__dirname, "../_components/profile-editor-panel.tsx"),
  "utf8",
);
const globalsCss = fs.readFileSync(path.resolve(__dirname, "../globals.css"), "utf8");
const i18nFile = fs.readFileSync(path.resolve(__dirname, "./i18n.ts"), "utf8");

test("onboarding CV review and profile editor both use full-width experience-card description layout", () => {
  assert.equal(homePage.includes('className="experience-card"'), true);
  assert.equal(homePage.includes('className="field experience-field-full"'), true);
  assert.equal(profilePanel.includes('className="experience-card"'), true);
  assert.equal(profilePanel.includes('className="field experience-field-full"'), true);
  assert.equal(profilePanel.includes("work_experience: sanitizedExperience"), true);
});

test("globals.css defines 2-column experience-card grid with full-width textarea and mobile collapse", () => {
  assert.match(globalsCss, /\.experience-card\s*\{[\s\S]*?display:\s*grid;[\s\S]*?grid-template-columns:\s*repeat\(2,\s*minmax\(0,\s*1fr\)\);/);
  assert.match(globalsCss, /\.experience-card\s+\.experience-field-full\s*\{[\s\S]*?grid-column:\s*1\s*\/\s*-1;/);
  assert.match(globalsCss, /\.experience-card\s+textarea\s*\{[\s\S]*?inline-size:\s*100%;[\s\S]*?resize:\s*vertical;/);
});

test("profile experience i18n keys exist in both ES and EN dictionaries", () => {
  for (const key of [
    "profile.experienceHeading",
    "profile.experienceEmpty",
    "profile.experienceAdd",
    "profile.experienceRemove",
    "profile.experienceItemLabel",
  ]) {
    const matches = i18nFile.match(new RegExp(`"${key.replace(".", "\\.")}"\\s*:`, "g")) ?? [];
    assert.equal(matches.length, 2, `Expected ${key} in both ES and EN dictionaries`);
  }
});
