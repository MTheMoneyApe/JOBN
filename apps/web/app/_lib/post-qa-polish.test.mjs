import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const appDir = path.resolve(__dirname, "..");

const dateFormatSource = fs.readFileSync(path.resolve(__dirname, "./date-format.ts"), "utf8");
const jobsPageSource = fs.readFileSync(path.resolve(appDir, "jobs/page.tsx"), "utf8");
const docsPageSource = fs.readFileSync(path.resolve(appDir, "documents/page.tsx"), "utf8");
const appsPageSource = fs.readFileSync(path.resolve(appDir, "applications/page.tsx"), "utf8");
const voicePanelSource = fs.readFileSync(
  path.resolve(appDir, "_components/voice-briefing-panel.tsx"),
  "utf8",
);
const globalsCssSource = fs.readFileSync(path.resolve(appDir, "globals.css"), "utf8");

test("date-format helper uses Intl.DateTimeFormat and handles invalid/empty values safely", () => {
  assert.match(dateFormatSource, /export function formatLocalDateTime/);
  assert.match(dateFormatSource, /Intl\.DateTimeFormat/);
  assert.match(dateFormatSource, /Number\.isNaN\(parsed\.getTime\(\)\)/);
});

test("Discover (/jobs) shows syncing card during load and exposes match calculation CTA", () => {
  assert.match(jobsPageSource, /const showSyncingState = \(starterBusy \|\| busy\) && total === 0;/);
  assert.match(jobsPageSource, /t\("discover\.syncingTitle"\)/);
  assert.match(jobsPageSource, /t\("discover\.matchPromptCta"\)/);
  assert.match(jobsPageSource, /\/matches\/recalculate/);
});

test("Documents (/documents) shows inline generating feedback, fallback reason, synced job selector, and mapped diffs", () => {
  assert.match(docsPageSource, /const \[generating, setGenerating\] = useState\(false\);/);
  assert.match(docsPageSource, /t\("docs\.generatingCta"\)/);
  assert.match(docsPageSource, /fallbackReasonText\(outcome\.fallback_reason, t\)/);
  assert.match(docsPageSource, /setSelectedJobId\(detail\.job_id\)/);
  assert.match(docsPageSource, /formatDiffSection\(diff\.section, t\)/);
  assert.match(docsPageSource, /formatDiffReason\(diff\.reason, t\)/);
});

test("Applications (/applications) collapses optional voice panel below questions, formats ISO dates, and localizes backend notices", () => {
  assert.doesNotMatch(appsPageSource, /selectedApp\.human_boundary_notice/);
  assert.doesNotMatch(voicePanelSource, /briefing\.human_boundary_notice/);
  assert.match(appsPageSource, /t\("apps\.humanBoundaryNotice"\)/);
  assert.match(voicePanelSource, /t\("apps\.humanBoundaryNotice"\)/);
  assert.match(appsPageSource, /formatLocalDateTime\(selectedApp\.created_at, locale\)/);
  assert.match(appsPageSource, /formatLocalDateTime\(ev\.created_at, locale\)/);
  assert.match(appsPageSource, /<details className="settings-advanced" data-optional-voice="true">/);
  assert.doesNotMatch(appsPageSource, /no rellenará el formulario/);
  assert.match(appsPageSource, /el envío final siempre es manual/);
  assert.match(appsPageSource, /the final submit always stays manual/);
  const questionsIndex = appsPageSource.indexOf("apps.questionsHeading");
  const voiceIndex = appsPageSource.indexOf('data-optional-voice="true"');
  assert.ok(questionsIndex > 0 && voiceIndex > questionsIndex, "Voice panel must appear below questions");
});

test("Agent (/agent) prevents mid-word wrapping on Conversaciones panel heading", () => {
  assert.match(globalsCssSource, /\.agent-panel h2\s*\{[\s\S]*overflow-wrap:\s*normal;[\s\S]*word-break:\s*normal;/);
});
