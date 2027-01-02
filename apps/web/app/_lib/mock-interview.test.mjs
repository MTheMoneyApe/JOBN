import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

import { canSubmitAnswer, turnScore, upsertSession } from "./mock-interview.ts";

const read = (path) => readFileSync(new URL(path, import.meta.url), "utf8");

test("mock interview answers must be non-empty and bounded", () => {
  assert.equal(canSubmitAnswer("   "), false);
  assert.equal(canSubmitAnswer("ok"), true);
  assert.equal(canSubmitAnswer("x".repeat(6001)), false);
});

test("mock interview history upserts sessions", () => {
  const a = { id: "a", current_index: 0 };
  const b = { id: "b", current_index: 0 };
  assert.deepEqual(upsertSession([a], b), [b, a]);
  assert.deepEqual(upsertSession([b, a], { id: "a", current_index: 1 })[1].current_index, 1);
  assert.equal(turnScore({ score_evidence: 70 }, "evidence"), 70);
});

test("simulator sits beside the voice panel inside /applications", () => {
  const page = read("../applications/page.tsx");
  const mock = page.indexOf("<MockInterviewPanel");
  const voice = page.indexOf('data-optional-voice="true"');
  assert.ok(mock > page.indexOf('id="application-detail-heading"') && mock < voice);
  assert.ok(page.includes("<VoiceBriefingPanel"));
  const panel = read("../_components/mock-interview-panel.tsx");
  assert.ok(panel.includes("profile_id"));
  assert.equal(/dangerouslySetInnerHTML|localStorage/.test(panel), false);
  assert.ok(read("./i18n.ts").includes("Iniciar simulacro local (sin API keys)"));
});

test("mock interview audio is consent-gated and released", async () => {
  const { mockAudioError, mockAudioPath } = await import("./mock-interview.ts");
  assert.equal(mockAudioPath("a/b", 2), "/api/v1/mock-interviews/a%2Fb/turns/2/audio");
  assert.equal(mockAudioError(423), "mock.locked");
  assert.equal(mockAudioError(503), "mock.audioUnavailable");
  assert.equal(mockAudioError(502), "mock.audioError");
  const audio = read("../_components/mock-interview-audio.tsx");
  assert.ok(audio.includes("consent_external_tts: true"));
  assert.ok(audio.includes("disabled={!consent || loading}"));
  assert.ok(audio.includes("URL.revokeObjectURL"));
  assert.ok(read("../_components/mock-interview-panel.tsx").includes("key={activeTurn.id}"));
});

test("mock interview calls validate the number and keep it in memory", async () => {
  const { isE164, mockCallError, mockCallPath } = await import("./mock-interview.ts");
  assert.equal(isE164("+34600111222"), true);
  for (const bad of ["34600111222", "+034600111222", "+34 600", "+34600111222\n"]) {
    assert.equal(isE164(bad), false);
  }
  assert.equal(mockCallPath("a/b", 1), "/api/v1/mock-interviews/a%2Fb/turns/1/call");
  assert.equal(mockCallError(423), "mock.locked");
  assert.equal(mockCallError(400), "mock.callInvalidPhone");
  assert.equal(mockCallError(409), "mock.callBusy");
  assert.equal(mockCallError(503), "mock.callUnavailable");
  assert.equal(mockCallError(502), "mock.callError");
  const call = read("../_components/mock-interview-call.tsx");
  assert.ok(call.includes("consent_external_call: true"));
  assert.ok(call.includes('autoComplete="off"'));
  assert.equal(/localStorage|sessionStorage|indexedDB/.test(call), false);
});
