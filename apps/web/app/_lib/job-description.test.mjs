import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";

import { decodeHtmlEntities, formatJobDescription } from "./job-description.ts";

const __dirname = path.dirname(fileURLToPath(import.meta.url));

test("returns empty array for null, undefined, empty, and whitespace-only inputs", () => {
  assert.deepEqual(formatJobDescription(null), []);
  assert.deepEqual(formatJobDescription(undefined), []);
  assert.deepEqual(formatJobDescription(""), []);
  assert.deepEqual(formatJobDescription("   \n\t\r\n  "), []);
});

test("preserves plain-text paragraphs and non-tag angle brackets", () => {
  const input = "First paragraph.\n\nExperience with C++ < 20 and Python > 3.10.";
  assert.deepEqual(formatJobDescription(input), [
    "First paragraph.",
    "Experience with C++ < 20 and Python > 3.10.",
  ]);
});

test("decodes and formats Greenhouse entity-encoded HTML into clean paragraphs", () => {
  const greenhouse =
    "&lt;div class=&quot;content-intro&quot;&gt;" +
    "&lt;p&gt;We&#39;re building local-first AI tools &amp;amp; systems.&lt;/p&gt;" +
    "&lt;h2&gt;Requirements&lt;/h2&gt;" +
    "&lt;ul&gt;&lt;li&gt;TypeScript &amp;mdash; 5+ years&lt;/li&gt;" +
    "&lt;li&gt;Python&amp;nbsp;3.12&lt;/li&gt;&lt;/ul&gt;" +
    "&lt;/div&gt;";

  assert.deepEqual(formatJobDescription(greenhouse), [
    "We're building local-first AI tools & systems.",
    "Requirements",
    "• TypeScript — 5+ years",
    "• Python 3.12",
  ]);
});

test("strips script, style, iframe, object, embed, svg, and noscript blocks with their content", () => {
  const malicious = [
    "<p>Role summary</p>",
    "<script>alert('xss')</script>",
    "<SCRIPT SRC='https://evil.example/x.js'>console.log(1)</SCRIPT>",
    "<style>body { display: none; }</style>",
    "<iframe src='https://evil.example'>fallback</iframe>",
    "<object data='evil.swf'>obj</object>",
    "<embed src='evil.swf'>",
    "<svg onload='alert(1)'><script>alert(2)</script></svg>",
    "<noscript>hidden</noscript>",
    "<p>Apply today</p>",
  ].join("");

  const result = formatJobDescription(malicious);
  assert.deepEqual(result, ["Role summary", "Apply today"]);
  const joined = result.join("\n");
  assert.equal(joined.includes("alert"), false);
  assert.equal(joined.includes("evil.example"), false);
  assert.equal(joined.includes("display: none"), false);
});

test("strips double-encoded and mixed-encoded XSS payloads", () => {
  const doubleEncoded =
    "&amp;lt;script&amp;gt;alert(document.cookie)&amp;lt;/script&amp;gt;" +
    "&lt;p&gt;Safe &lt;img src=x onerror=&quot;alert(1)&quot;&gt; text&lt;/p&gt;";

  assert.deepEqual(formatJobDescription(doubleEncoded), ["Safe text"]);
});

test("handles nested, malformed, unclosed tags, and quoted greater-than attributes", () => {
  const malformed = [
    "<scr<script>ipt>alert(1)</script>",
    '<div data-expr="a > b" onclick="alert(1)" onload="alert(2)">Visible line</div>',
    "<a href=\"javascript:alert('xss')\">Official role</a>",
    "<img src=x onerror=alert(1)",
  ].join("\n");

  const result = formatJobDescription(malformed);
  assert.deepEqual(result, ["Visible line", "Official role"]);
  const joined = result.join("\n");
  assert.equal(joined.includes("alert"), false);
  assert.equal(joined.includes("onclick"), false);
  assert.equal(joined.includes("onload"), false);
  assert.equal(joined.includes("onerror"), false);
  assert.equal(joined.includes("javascript:"), false);
});

test("strips unclosed dangerous blocks and HTML comments", () => {
  const input =
    "<!-- internal note --><p>Clean description</p><script>fetch('https://evil.example')<!-- trailing";
  assert.deepEqual(formatJobDescription(input), ["Clean description"]);
});

test("safely ignores invalid numeric HTML entities without throwing", () => {
  assert.equal(decodeHtmlEntities("&#0;&#999999999;&#xD800;ok&#x2014;"), "ok—");
});

test("processes large adversarial input quickly without backtracking", () => {
  const large = "<div data-a='x > y'>Item</div>".repeat(500) + "<script>".repeat(200);
  const start = performance.now();
  const result = formatJobDescription(large);
  const elapsedMs = performance.now() - start;
  assert.equal(result.length, 500);
  assert.ok(elapsedMs < 500, `Expected <500ms, took ${elapsedMs.toFixed(1)}ms`);
});

test("jobs/page.tsx and job-description.ts never use dangerouslySetInnerHTML", () => {
  const jobsPage = fs.readFileSync(path.resolve(__dirname, "../jobs/page.tsx"), "utf8");
  const helper = fs.readFileSync(path.resolve(__dirname, "./job-description.ts"), "utf8");
  assert.equal(jobsPage.includes("dangerouslySetInnerHTML"), false);
  assert.equal(helper.includes("dangerouslySetInnerHTML"), false);
  assert.equal(jobsPage.includes("formatJobDescription"), true);
});

test("communications page renders email as text and never uses dangerouslySetInnerHTML", () => {
  const communicationsPage = fs.readFileSync(
    path.resolve(__dirname, "../communications/page.tsx"),
    "utf8",
  );
  const helper = fs.readFileSync(path.resolve(__dirname, "./email-text.ts"), "utf8");
  assert.equal(communicationsPage.includes("dangerouslySetInnerHTML"), false);
  assert.equal(helper.includes("dangerouslySetInnerHTML"), false);
  assert.equal(communicationsPage.includes("formatEmailText"), true);
});

test("licensing page never uses dangerouslySetInnerHTML", () => {
  const licensingPage = fs.readFileSync(
    path.resolve(__dirname, "../licensing/page.tsx"),
    "utf8",
  );
  const i18nSource = fs.readFileSync(path.resolve(__dirname, "./i18n.ts"), "utf8");
  assert.equal(licensingPage.includes("dangerouslySetInnerHTML"), false);
  assert.equal(licensingPage.includes('t("licensing.planFreeLocal")'), true);
  assert.equal(licensingPage.includes("BYOK"), false);
  assert.equal(
    i18nSource.includes("tus propias claves") && i18nSource.includes("own keys"),
    true,
  );
});

test("settings page never uses dangerouslySetInnerHTML", () => {
  const settingsPage = fs.readFileSync(
    path.resolve(__dirname, "../settings/page.tsx"),
    "utf8",
  );
  assert.equal(settingsPage.includes("dangerouslySetInnerHTML"), false);
  assert.equal(settingsPage.includes("Actualizaciones y migración segura"), true);
  assert.equal(settingsPage.includes("Unsigned") || settingsPage.includes("Authenticode"), true);
});
