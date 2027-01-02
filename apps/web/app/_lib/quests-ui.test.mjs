import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";

const root = dirname(fileURLToPath(import.meta.url));
const profilePanel = readFileSync(
  join(root, "../_components/profile-editor-panel.tsx"),
  "utf8",
);
const i18nFile = readFileSync(join(root, "i18n.ts"), "utf8");

test("profile quests and checkbox rules stay on /profile without new routes", () => {
  assert.equal(profilePanel.includes("/quests/today"), true);
  assert.equal(profilePanel.includes("/checkbox-rules"), true);
  assert.equal(profilePanel.includes('t("profile.questsHeading")'), true);
  assert.equal(profilePanel.includes('t("profile.checkboxHeading")'), true);
  assert.equal(profilePanel.includes("dangerouslySetInnerHTML"), false);
});

test("quest and checkbox i18n keys exist in both ES and EN dictionaries", () => {
  for (const key of [
    "profile.questsHeading",
    "profile.questsStreak",
    "profile.questsXp",
    "profile.questsComplete",
    "profile.questsSkip",
    "profile.checkboxHeading",
    "profile.checkboxPolicyAuto",
    "profile.checkboxPolicyAsk",
    "profile.checkboxPolicyNever",
    "profile.quest.confirm_pending_facts",
    "profile.quest.checkbox_pref",
  ]) {
    const matches = i18nFile.match(new RegExp(`"${key.replaceAll(".", "\\.")}"\\s*:`, "g")) ?? [];
    assert.equal(matches.length, 2, `Expected ${key} in both ES and EN dictionaries`);
  }
});
