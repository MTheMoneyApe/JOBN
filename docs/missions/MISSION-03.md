# JOBN — MISSION-03: Live Job Discovery & Firecrawl

Repository: `MTheMoneyApe/JOBN`

Base branch: `main`

Expected base after MISSION-02 merge:

`c6e001285d33eb2eec2a62f6184b2100badc38e8`

Create branch:

`feat/m03-live-job-discovery`

Do not modify `main` directly.

---

# 0. START FROM REPOSITORY CONTEXT

Before doing substantial work:

1. Read `/AGENTS.md`.
2. Read `/docs/PROJECT_CONTEXT.md`.
3. Inspect only code relevant to MISSION-03.
4. Run the existing verification suite before changing protected components.

Do not reconstruct MISSION-01 or MISSION-02 from chat history.

`docs/PROJECT_CONTEXT.md` is the canonical handoff.

All components listed under `Working Components — PROTECTED` remain protected.

Follow:

`ADD > EXTEND > ADAPT > MODIFY > REWRITE`

Do not perform unrelated refactors or redesigns.

---

# 1. OBJECTIVE

Implement real job discovery for JOBN.

The user must be able to discover and inspect current opportunities from real external sources while preserving the local-first privacy model.

MISSION-03 must provide:

- real external job discovery;
- normalized local job records;
- source provenance;
- duplicate detection;
- freshness verification;
- filters/search;
- source health;
- Firecrawl integration;
- a usable Jobs UI.

Do NOT implement candidate/job matching yet.

Do NOT generate compatibility scores.

Do NOT adapt resumes.

Do NOT submit applications.

---

# 2. REQUIRED SOURCES

Implement source adapters for:

## Greenhouse

Use the official public Job Board API.

Expected public endpoint pattern:

`GET https://boards-api.greenhouse.io/v1/boards/{board_token}/jobs?content=true`

Do not use authenticated Harvest endpoints.

Only ingest publicly published jobs.

---

## Lever

Use the public Lever Postings API.

Expected pattern:

`GET https://api.lever.co/v0/postings/{site}?mode=json`

Support the appropriate public global/EU endpoint distinction where necessary.

Only ingest public published postings.

Do not submit applications.

---

## Ashby

Use the official lightweight public Job Postings API.

Expected pattern:

`GET https://api.ashbyhq.com/posting-api/job-board/{JOB_BOARD_NAME}?includeCompensation=true`

Only display publicly listed jobs.

Do not use authenticated internal Ashby APIs merely to obtain more data.

---

## Superteam Earn

Support the official agent listing interface where credentials are available.

Expected discovery route:

`GET /api/agents/listings/live`

The direct agent endpoint requires authorization.

Rules:

- Never commit an API key.
- Do not automatically register an external Superteam agent without explicit authorization.
- Read the key from environment/config when supplied.
- If no key exists, mark direct Superteam Agent API integration as unavailable rather than inventing results.
- A public-web Firecrawl result from Superteam does NOT count as proof that the authenticated Superteam Agent API is working.

---

# 3. FIRECRAWL — REQUIRED HACKATHON INTEGRATION

Implement Firecrawl as a real external discovery/enrichment adapter.

This integration is intentional and must be visible in the architecture and product.

Use current official Firecrawl v2 APIs/SDK documentation at implementation time rather than relying blindly on stale examples.

Preferred capabilities:

- Search.
- Targeted page extraction/scrape when required.
- Structured normalization.

Support:

- keyless mode where officially available;
- optional `FIRECRAWL_API_KEY`;
- rate-limit handling;
- HTTP 429 handling;
- timeouts;
- unavailable-service handling.

Firecrawl must NOT become mandatory for JOBN to function.

Direct Greenhouse/Lever/Ashby discovery must continue to work if Firecrawl is unavailable.

---

# 4. FIRECRAWL PRIVACY BOUNDARY

CRITICAL.

Never send to Firecrawl:

- user's name;
- email;
- phone;
- imported CV;
- CV text;
- resume files;
- `resume_facts`;
- complete professional profile;
- private notes;
- application data;
- encryption material;
- local database content.

Firecrawl may receive only information necessary for public job discovery, such as:

- role/search terms explicitly chosen for external search;
- location;
- remote preference;
- public company/domain;
- public job URL.

Before the first Firecrawl search, the UI must make clear that the external search query will leave the device.

The user must explicitly initiate external search.

Do not silently transmit profile information.

---

# 5. SOURCE ADAPTER ARCHITECTURE

Create a small explicit adapter interface.

Do not introduce LangGraph or a general agent framework.

Suggested logical contract:

- source identifier;
- source type;
- discover/fetch;
- normalize;
- verify;
- health/status.

Adapters should return normalized internal records.

External source-specific payloads must not leak throughout the rest of the application.

Keep each integration isolated.

---

# 6. JOB DATA MODEL

Create/extend the schema needed for:

## `job_sources`

Represent configured/discovered sources.

Include relevant fields such as:

- ID;
- source type;
- label/company;
- source identifier/slug;
- base URL;
- enabled state;
- configuration;
- last successful sync;
- last error.

Never store secrets in generic configuration JSON.

---

## `jobs`

Normalized job record.

Support where available:

- UUID;
- title;
- company;
- description;
- location;
- country;
- remote/hybrid/onsite;
- employment type;
- department/team;
- compensation minimum;
- compensation maximum;
- currency;
- compensation text;
- public job URL;
- public application URL;
- published timestamp;
- updated timestamp;
- deadline/expiration;
- first seen;
- last seen;
- current open/closed state;
- normalized content hash;
- provenance state.

Do not invent missing fields.

Unknown data remains null/unknown.

---

## `job_source_refs`

Map normalized jobs to one or more external source references.

Support:

- source;
- external job ID;
- external URL;
- source payload hash;
- first observed;
- last observed;
- verification timestamp.

---

## `job_sync_runs`

Record observable sync behavior:

- source;
- start/end;
- number fetched;
- inserted;
- updated;
- deduplicated;
- rejected;
- errors;
- status.

Do not store personal search data unnecessarily.

---

# 7. DATABASE

Create an Alembic revision after current `0002`.

Expected next revision:

`0003`

Do not break existing encrypted storage.

All JOBN persistent state remains under the established SQLCipher architecture.

Preserve:

- existing profiles;
- preferences;
- resumes;
- facts;
- encryption contract;
- current lock/unlock behavior.

Do not attempt to solve the inherited `vectors.profile_id` issue in this mission.

That concern belongs to the future matching/vector mission unless M03 directly requires it.

MISSION-03 must not use embeddings.

---

# 8. NORMALIZATION

Normalize source data deterministically.

Sanitize HTML descriptions into safe displayable content.

Never execute:

- external scripts;
- embedded HTML scripts;
- iframe content;
- remote code;
- document instructions.

External job descriptions are untrusted content.

If they are later presented to an LLM, they must remain explicitly marked as untrusted.

---

# 9. DEDUPLICATION

Implement deterministic duplicate detection.

Prefer evidence such as:

- same source + external ID;
- canonical application URL;
- canonical job URL;
- normalized company/title/location;
- stable normalized content fingerprint.

Do not merge two jobs solely because titles are similar.

A single normalized job may have multiple source references where evidence supports that equivalence.

Record why a duplicate was merged.

---

# 10. FRESHNESS AND VERIFICATION

Jobs must not remain permanently "open" merely because JOBN saw them once.

Track:

- first seen;
- last seen;
- last verified;
- current status.

Direct official ATS APIs should receive a stronger provenance classification than arbitrary web discovery.

Firecrawl-discovered jobs must retain their discovered source URL and provenance.

Do not label a Firecrawl result as ATS-verified unless the underlying ATS listing is actually verified.

If a listing disappears during later synchronization, do not immediately destroy history.

Mark its state appropriately.

---

# 11. SEARCH AND FILTERING

Implement local filtering over discovered jobs for:

- text;
- title;
- company;
- location;
- country;
- remote/hybrid/onsite;
- employment type;
- source;
- compensation where available;
- freshness.

This is deterministic filtering.

Do NOT implement semantic matching or a candidate compatibility score.

---

# 12. API

Preserve `/api/v1`.

Implement clean equivalents for:

## Sources

`GET /api/v1/job-sources`

`POST /api/v1/job-sources`

`PATCH /api/v1/job-sources/{source_id}`

`DELETE /api/v1/job-sources/{source_id}`

`POST /api/v1/job-sources/{source_id}/sync`

---

## Discovery

`POST /api/v1/jobs/discover`

This may orchestrate enabled direct sources.

---

## Firecrawl

Provide an explicit external-web-search operation, for example:

`POST /api/v1/jobs/discover/firecrawl`

It must not automatically receive a full local profile.

Its request schema should contain only explicit discovery fields.

---

## Jobs

`GET /api/v1/jobs`

`GET /api/v1/jobs/{job_id}`

Support filters through validated query parameters.

---

## Synchronization

`GET /api/v1/job-sync-runs`

or equivalent.

Preserve local session and encrypted-storage security requirements.

Use structured errors.

Update OpenAPI.

---

# 13. FRONTEND

Add a real Jobs workspace.

The user should be able to:

- view jobs;
- filter them;
- inspect a job;
- see company/source;
- see location/workplace type;
- see compensation when actually supplied;
- open the original listing;
- open the application URL;
- see provenance;
- see when it was last verified;
- refresh configured sources;
- initiate Firecrawl external search explicitly;
- see source failures rather than fake empty success.

Clearly distinguish:

- direct ATS;
- Superteam Agent API;
- Firecrawl-discovered web result.

Do not display:

- compatibility percentage;
- AI match score;
- "perfect fit";
- application status;
- generated resume;
- generated cover letter.

Those belong to later missions.

---

# 14. SOURCE HEALTH

Expose useful source state:

- enabled;
- last sync;
- last successful sync;
- last error;
- jobs discovered.

Failures in one source must not destroy successful results from other sources.

A Greenhouse failure must not prevent Lever results, etc.

---

# 15. RATE LIMITING AND NETWORK SAFETY

Implement:

- reasonable request timeout;
- limited concurrency;
- bounded retries;
- exponential backoff where appropriate;
- explicit 429 handling;
- user-agent identifying JOBN where appropriate;
- no uncontrolled crawling;
- no infinite pagination;
- bounded result counts.

Respect public API contracts and robots/site policies where applicable.

Do not attempt CAPTCHA bypass.

Do not use Firecrawl Interact to bypass login walls or access restrictions.

---

# 16. REAL INTEGRATION VERIFICATION

Unit-test normalization using synthetic fixtures.

However, fixtures do NOT prove external integrations.

Where Cloud networking permits, perform real read-only requests against:

- at least one real Greenhouse board;
- at least one real Lever board;
- at least one real Ashby board;
- Firecrawl real Search.

For Superteam:

- perform a real Agent API request only if an authorized key is present;
- otherwise mark it `PENDING_CREDENTIAL_VERIFICATION`.

Do not create external accounts automatically.

Record:

- endpoint/source used;
- HTTP result;
- number of records observed;
- normalized result count;
- no secret values.

Do not record entire third-party payloads unnecessarily.

---

# 17. FIRECRAWL HACKATHON EVIDENCE

MISSION-03 must make it easy to demonstrate that JOBN genuinely uses Firecrawl.

Document in README/report:

- what Firecrawl does inside JOBN;
- where integration code lives;
- how to run a Firecrawl discovery;
- whether keyless or API-key mode was tested;
- evidence of a successful real query;
- graceful behavior when unavailable.

Do not claim eligibility for the Firecrawl prize unless a real Firecrawl request succeeds.

---

# 18. TESTS

Add coverage for:

- Greenhouse normalization;
- Lever normalization;
- Ashby normalization;
- Superteam normalization;
- Firecrawl normalization;
- malformed responses;
- timeouts;
- 429 responses;
- partial source failure;
- source health;
- duplicate detection;
- canonical URLs;
- freshness;
- closed/disappeared jobs;
- HTML sanitization;
- external-content safety;
- Firecrawl privacy boundary;
- no PII sent to Firecrawl;
- SQLCipher persistence;
- locked-storage behavior;
- source CRUD;
- job filtering;
- OpenAPI;
- frontend build/typecheck/lint.

Regression-test all protected M01/M02 functionality affected by integration.

---

# 19. ACCEPTANCE CRITERIA

MISSION-03 may be declared Cloud-implemented when:

- [ ] Existing M01/M02 verification remains passing.
- [ ] Greenhouse adapter works with a real public source.
- [ ] Lever adapter works with a real public source.
- [ ] Ashby adapter works with a real public source.
- [ ] Superteam adapter exists and is honestly labeled according to credential state.
- [ ] Firecrawl executes at least one real successful search.
- [ ] Firecrawl is optional, not a hard dependency.
- [ ] No CV or personal profile data is sent to Firecrawl.
- [ ] External search requires explicit user action.
- [ ] Jobs normalize into one internal schema.
- [ ] Duplicates are handled deterministically.
- [ ] Provenance is retained.
- [ ] Freshness is tracked.
- [ ] Source failures are isolated.
- [ ] Jobs can be filtered locally.
- [ ] User can inspect the original listing.
- [ ] No matching score exists yet.
- [ ] Existing encrypted storage remains readable and protected.
- [ ] Frontend typecheck/lint/build pass.
- [ ] Backend tests pass.
- [ ] `git diff --check` passes.
- [ ] Documentation reflects real behavior.
- [ ] PROJECT_CONTEXT is updated.

Use only:

- PASS
- FAIL
- BLOCKED
- PENDING_LOCAL_VERIFICATION
- PENDING_CREDENTIAL_VERIFICATION

Do not turn pending items into PASS.

---

# 20. DOCUMENTATION AND CONTEXT

Create:

`docs/missions/MISSION-03.md`

containing this mission's durable specification.

Create:

`docs/MISSION-03-REPORT.md`

with actual evidence.

At completion update:

`docs/PROJECT_CONTEXT.md`

Expected context version:

`3`

if version 2 remains the current base.

Record:

- actual agent/model;
- final branch;
- final commits;
- PR;
- new protected components;
- any protected component modified;
- live source tests;
- Firecrawl evidence;
- unresolved issues;
- pending local verification.

Because M02 has now been merged, correct stale context statements that still say PR #1 is open/unmerged.

Do not rewrite unrelated context.

---

# 21. GIT

Branch:

`feat/m03-live-job-discovery`

Suggested main implementation commit:

`feat(discovery): add live job sources and Firecrawl`

PR title:

`MISSION-03 — Live Job Discovery & Firecrawl`

Do not automatically merge the PR.

---

# 22. FINAL RESPONSE

Return:

- mission status;
- branch;
- base commit;
- final commit;
- PR;
- files changed;
- tests passed/failed/skipped;
- Greenhouse live status;
- Lever live status;
- Ashby live status;
- Superteam status;
- Firecrawl live status;
- Firecrawl privacy verification;
- job count observed during real tests;
- duplicate/freshness verification;
- protected components modified;
- context version;
- agent/model;
- pending Windows verification;
- blockers;
- explicit confirmation that MISSION-04 matching was NOT implemented.

---

# 23. EXECUTE

Do not merely plan.

Read AGENTS.md.

Read PROJECT_CONTEXT.md.

Verify the merged M02 baseline.

Create the mission branch.

Implement real MISSION-03 functionality.

Use real public sources where permitted.

Integrate Firecrawl.

Run verification.

Fix mission-scope failures.

Update the mission report.

Update PROJECT_CONTEXT.md.

Open the PR.

Do not merge it.

Stop before MISSION-04.
