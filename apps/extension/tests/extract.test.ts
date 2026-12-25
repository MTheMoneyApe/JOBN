import assert from "node:assert/strict";
import test from "node:test";

import { extractJobFromSnapshot } from "../src/lib/extract.ts";
import { toPlainText } from "../src/lib/sanitize.ts";

test("extracts Greenhouse/JSON-LD JobPosting fields as plain text", () => {
  const extracted = extractJobFromSnapshot({
    url: "https://boards.greenhouse.io/acme/jobs/123",
    documentTitle: "Staff Engineer | Acme",
    hostname: "boards.greenhouse.io",
    h1: ["Staff Engineer"],
    jsonLd: [
      {
        "@type": "JobPosting",
        title: "Staff Engineer",
        hiringOrganization: { name: "Acme" },
        jobLocation: { address: { addressLocality: "Remote" } },
        description: "<p>Build <b>local-first</b> systems.</p><script>alert(1)</script>",
      },
    ],
    mainText: "ignored when JSON-LD exists",
  });
  assert.equal(extracted.title, "Staff Engineer");
  assert.equal(extracted.company, "Acme");
  assert.equal(extracted.location, "Remote");
  assert.equal(extracted.sourceHint, "greenhouse");
  assert.match(extracted.description, /local-first/);
  assert.equal(extracted.description.includes("<"), false);
  assert.equal(extracted.description.includes("alert"), false);
});

test("falls back to generic page text and strips markup", () => {
  const extracted = extractJobFromSnapshot({
    url: "https://jobs.example/role",
    documentTitle: "Designer - Northwind",
    hostname: "jobs.example",
    h1: ["<img src=x onerror=alert(1)>Product Designer"],
    jsonLd: [],
    mainText: "<div>Design&nbsp;systems</div>",
  });
  assert.equal(extracted.title.includes("<"), false);
  assert.equal(extracted.company, "Northwind");
  assert.equal(toPlainText("<script>x</script>Hello"), "Hello");
});
