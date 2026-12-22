# MISSION-08 — JOBN Self-Serve Core Flow

## Goal

Turn JOBN from a safety-audited engineering prototype into a self-serve local-first career product without weakening its existing privacy, evidence, staleness, or human-approval boundaries.

The target user should be able to reach useful, explainable job matches and prepare a reviewed application without terminal commands or understanding JOBN's internal mission/module structure.

> **JOBN does the heavy lifting. The user makes the decisions.**

---

## Product Flow

```text
First launch
  -> Local runtime readiness / encrypted storage
  -> Existing profile?
       -> yes: Dashboard
       -> no: CV-first onboarding
  -> Upload PDF/DOCX
  -> Local structured extraction
  -> Pre-filled profile review
  -> Essential job preferences
  -> Opt-in direct job sources
  -> Automatic sync + matching
  -> Explainable matches
  -> Guided application preparation
  -> Human review / approval
  -> Open official application
  -> User manually submits
```

Manual profile entry remains available only as a secondary path for users without a CV.

---

## Non-Negotiable Boundaries

Preserve all existing JOBN guarantees:

- SQLCipher remains the authoritative local store; no plaintext database fallback.
- No autonomous employer submission, final click, browser autofill, login, CAPTCHA/MFA handling, email submission, or mass auto-apply.
- `mark-submitted` remains a local user assertion only.
- Sensitive application answers remain human-confirmed and are never silently inferred.
- External providers remain optional and minimized:
  - Ollama: local only.
  - Firecrawl/Superteam: public job discovery only.
  - ElevenLabs: reviewed minimized briefing only, with explicit consent.
  - Vonage: manually entered destination + reviewed minimized briefing only, with explicit consent.
- Solana stays outside the critical MVP path until the local product flow is reliable.

---

## Success Criteria

A new non-technical user can complete the core MVP in under 3 minutes once local dependencies are ready:

```text
CV
-> reviewed pre-filled profile
-> 4–5 meaningful preferences
-> real jobs
-> explainable matches
-> prepare application
-> review
-> open official application
```

No terminal command is required for normal product use.

A returning user lands on a useful Dashboard rather than the onboarding wizard.

Raw technical errors such as `Failed to fetch`, internal mission labels, raw JSON editing, and provider implementation terminology are not primary user-facing UX.

---

## Checkpoint Plan

### Checkpoint A — Runtime Resilience Foundation

Scope:

- Preserve strict trusted-origin CORS while supporting Chromium Private Network Access for the configured local origin.
- Add regression coverage for allowed PNA and rejected untrusted origins.
- Make local startup resilient: health polling / bounded retry instead of one-shot bootstrap failure.
- Provide human-readable connection states instead of raw `Failed to fetch`.
- Ensure locked SQLCipher can always be unlocked from the UI.
- Decide one canonical browser origin or safely support both `127.0.0.1` and `localhost` without wildcard CORS.

Acceptance:

- PNA preflight from the configured origin returns 200 with explicit allow-private-network.
- Untrusted origins remain rejected.
- Backend startup delay does not strand the UI.
- Restart/session recovery has a clear path.
- Existing backend/frontend regression suites remain green.

### Checkpoint B — CV-First Profile

Scope:

- Make CV upload the primary first-run CTA.
- Keep “No tengo CV / Rellenar manualmente” as the secondary path.
- Extract a typed draft locally from PDF/DOCX:
  - name;
  - email / phone when present;
  - location;
  - headline / summary when supported by evidence;
  - skills;
  - work experience;
  - education;
  - certifications / languages where reliably structured.
- Never invent missing fields.
- Present extracted values as editable, source-attributed draft data.
- Persist profile/facts only after explicit user review.
- Unify fact representation so confirmed manual/extracted facts are consumed consistently by M04/M05/M06.

Acceptance:

- A realistic CV can produce a useful pre-filled profile without retyping the same data.
- Every inferred field is reviewable before confirmation.
- Work experience and education become available to matching/documents through normal UI use.
- No raw JSON editing is required for ordinary onboarding.

### Checkpoint C — Reliable Matching

Scope:

- Improve deterministic requirement parsing for normal bullet-list job descriptions.
- Normalize flexible location comparisons (for example Madrid vs Madrid, Spain).
- Do not create blocking `UNKNOWN` constraints from empty exclusions.
- Feed confirmed facts, work experience, and relevant preferences into matching consistently.
- Connect local requirement analysis only as an optional local enhancement; deterministic fallback must remain truthful.
- Preserve separation between compatibility score and evidence coverage.

Acceptance:

- Common real ATS descriptions produce meaningful skill/experience evidence.
- Valid location variants do not become false hard blocks.
- `eligible` is reachable when evidence supports it.
- Unknown evidence stays unknown rather than being fabricated.

### Checkpoint D — Self-Serve Discovery

Scope:

- Add UI for direct job sources already supported by the backend:
  - Greenhouse;
  - Lever;
  - Ashby;
  - optional Superteam when configured.
- Provide a small opt-in starter/source selection experience.
- Support add/enable/disable/delete/sync without terminal commands.
- Keep Firecrawl clearly optional and external.
- Improve empty states and explain what data leaves the device before external search.

Acceptance:

- A new user can obtain real jobs without `curl`.
- Zero-source state has an obvious recovery path.
- Direct ATS sync remains truthful and provenance-labeled.

### Checkpoint E — Dashboard & Guided Application Flow

Scope:

- When a profile already exists, `/` becomes a returning-user Dashboard.
- Use one consistent navigation across Dashboard, Jobs, Matches, Documents, Applications, and Profile.
- Dashboard prioritizes:
  - next best action;
  - stale alerts;
  - top recent matches;
  - active applications;
  - pending documents / new jobs.
- Convert Documents + Applications into a coherent per-job preparation path.
- Allow draft review/edit where safe.
- Add copy actions for generated answers/content.
- Remove internal labels such as M05, `manual_only`, raw `STALE`, and state-machine jargon from primary UX while preserving precise backend states.

Acceptance:

- A user can move from a match to a reviewed application without discovering hidden prerequisite pages.
- Returning users do not re-enter onboarding.
- Human approval boundaries remain explicit and intact.

### Checkpoint F — Full Product Verification

Required:

- Ruff.
- Full backend pytest suite.
- Frontend typecheck, lint, build.
- Real local-process smoke for `/`, `/jobs`, `/matches`, `/documents`, `/applications`.
- Fresh-user E2E from CV to first match and prepared application.
- Returning-user E2E from Dashboard.
- SQLCipher lock/unlock/restart persistence.
- Provider-offline fallbacks.
- Browser bundle secret audit.
- Windows 11 / WSL2 target-machine verification.

External provider verification is reported separately:

- ElevenLabs live synthesis.
- Vonage live outbound call.
- Superteam live discovery if credentials are supplied.

---

## Priority

Core MVP priority:

1. Runtime reliability.
2. CV-first automatic profile draft.
3. Matching correctness.
4. Self-serve job discovery.
5. Dashboard + guided application flow.
6. Product-wide E2E verification.

Optional differentiators must not block these:

- ElevenLabs: optional differentiator / accessibility enhancement.
- Vonage: optional demo enhancement / post-core differentiator.
- Solana: post-MVP until licensing/payment is deliberately implemented.
