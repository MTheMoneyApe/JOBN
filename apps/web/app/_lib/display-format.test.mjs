import assert from "node:assert/strict";
import test from "node:test";

import { formatDisplayName, formatDisplayRole } from "./display-format.ts";

test("formatDisplayName converts an ALL-CAPS name to Title Case", () => {
  assert.equal(formatDisplayName("MARCO"), "Marco");
  assert.equal(formatDisplayName("MARÍA JOSÉ"), "María José");
});

test("formatDisplayName keeps mixed-case names untouched", () => {
  assert.equal(formatDisplayName("Marco McDonald"), "Marco McDonald");
});

test("formatDisplayName handles empty, null and whitespace input", () => {
  assert.equal(formatDisplayName(null), "");
  assert.equal(formatDisplayName(undefined), "");
  assert.equal(formatDisplayName("   "), "");
});

test("formatDisplayName handles apostrophes and hyphens", () => {
  assert.equal(formatDisplayName("O'BRIEN-SMITH"), "O'Brien-Smith");
});

test("formatDisplayRole converts ALL-CAPS roles to Title Case", () => {
  assert.equal(formatDisplayRole("FULL STACK DEVELOPER"), "Full Stack Developer");
});

test("formatDisplayRole preserves common acronyms", () => {
  assert.equal(formatDisplayRole("AI ENGINEER"), "AI Engineer");
  assert.equal(formatDisplayRole("UX UI DESIGNER"), "UX UI Designer");
  assert.equal(formatDisplayRole("QA LEAD"), "QA Lead");
  assert.equal(formatDisplayRole("CTO"), "CTO");
  assert.equal(formatDisplayRole("CEO AND FOUNDER"), "CEO and Founder");
  assert.equal(formatDisplayRole("SQL API DEVELOPER"), "SQL API Developer");
  assert.equal(formatDisplayRole("IOS DEVELOPER"), "iOS Developer");
});

test("formatDisplayRole does not alter already mixed-case values", () => {
  assert.equal(formatDisplayRole("Senior iOS Engineer"), "Senior iOS Engineer");
  assert.equal(formatDisplayRole("Full Stack Developer"), "Full Stack Developer");
});

test("formatDisplayRole keeps non-letter tokens intact", () => {
  assert.equal(formatDisplayRole("DEVELOPER (REMOTE) 2024"), "Developer (Remote) 2024");
});

test("formatDisplayRole preserves acronyms next to punctuation, parentheses, and slashes", () => {
  assert.equal(formatDisplayRole("SQL, API DEVELOPER"), "SQL, API Developer");
  assert.equal(formatDisplayRole("ENGINEER (AI)"), "Engineer (AI)");
  assert.equal(formatDisplayRole("UX/UI DESIGNER"), "UX/UI Designer");
});

test("formatDisplayName preserves lowercase Spanish particles after the first word", () => {
  assert.equal(formatDisplayName("JUAN DE LA CRUZ"), "Juan de la Cruz");
  assert.equal(formatDisplayName("DE LA CRUZ"), "De la Cruz");
});
