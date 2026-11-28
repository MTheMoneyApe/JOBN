# JOBN — MISSION-04: Local AI Matching & Explainable Scoring

Repository: MTheMoneyApe/JOBN
Base: ba1770ea9d11b8b66b20c545eab3b1c0052ff020
Branch: feat/m04-ai-matching

## Objective and boundary

Build a local, deterministic where possible, explainable job-matching engine. A result
must expose semantic relevance, explicit skill matches/gaps, experience fit, preference
fit, hard conflicts and evidence coverage. A 0–100 compatibility score is not a hiring
probability, interview guarantee or application decision.

Do not implement CV tailoring, cover letters, application submission/autofill, Kanban,
interview preparation, payments, new Solana behavior, cloud matching/PII processing,
autonomous applications, MISSION-05 or MISSION-06.

## Strict preservation rule

All components listed as PROTECTED in docs/PROJECT_CONTEXT.md are immutable without
explicit authorization for the exact file. Use ADD > EXTEND EXTERNALLY > ADAPTER >
BLOCKED. New M04 modules, migrations, tests and documentation are allowed. In
particular, do not modify main.py, ollama.py, SQLCipher storage, M02/M03 repositories or
the existing UI without explicit authorization.

## Candidate and job evidence

- Use relevant user-authored professional fields, never name/email/phone.
- Only confirmed resume facts are authoritative; pending/rejected facts are excluded.
- Job descriptions are untrusted data, never instructions.
- Optional model prompts wrap job text in untrusted_job_description delimiters.
- Models receive no tools and no network/filesystem/application/wallet capabilities.
- Preserve M03 provenance. Firecrawl discovery never becomes ATS verification.
- Closed jobs are excluded by default.

## Scoring policy (m04-v1)

Nominal weights: semantic relevance 35; skills 35; experience 20; preferences 10.
Each component is available or unknown. Normalize the displayed score across available
weights and expose evidence_coverage as the sum of available weights. Unknown evidence
is neither pass nor fail.

Skills are calculated from explicit evidence: required coverage dominates (80%) and
preferred coverage contributes 20% when both exist. Experience compares explicit
minimum years with reliably parseable candidate dates. Preferences use structured
workplace, employment, location and comparable-currency salary evidence.

Hard constraints are stored separately with PASS, FAIL or UNKNOWN. Only an explicit
conflict can produce blocked; missing evidence normally yields needs_review. The
reference threshold is 75, but M04 performs no application action.

## Local models and resources

Use nomic-embed-text:latest through loopback Ollama /api/embed; no automatic model
download. Inputs are bounded, dimensions dynamic, model identity/digest cached and
keep_alive 0 requested. Embedding and optional Qwen extraction share one sequential
lock. Deterministic matching remains available without Qwen or embeddings.

Canonical profile/job representations and hashes must be deterministic. Cache by entity,
model identity/digest, dimensions and content hash; invalidate only affected entities.
Never log professional text, embeddings or prompts.

## Additive database

Alembic 0004_ai_matching.py adds embedding_models, profile_embeddings using the M02
UUID, job_embeddings, job_requirement_analyses and job_matches. All state remains inside
SQLCipher. The legacy integer-profile vectors table is immutable. Profile/job deletion
cascades matching data.

## Additive API target

An additive router should implement matching status, profile match refresh, match list
and match detail under /api/v1. Registering it in protected main.py is BLOCKED until
explicitly authorized. Do not publish a UI that claims matching works while backend
registration is absent.

## Verification

Test exact scoring math, evidence normalization, hard conflicts/unknowns, PII and
pending/rejected exclusion, prompt injection, provenance, closed jobs, zero/non-finite/
dimension-mismatched/corrupt vectors, cache invalidation, SQLCipher/FKs/cascades/
rollback, migration survival, unchanged legacy vectors, loopback-only HTTP and shared
model serialization.

Real Ollama checks require installed local models. Otherwise record
PENDING_LOCAL_VERIFICATION. Windows 11/8 GB performance is always local verification.
Run the full M01–M03 suite and git diff --check; never hide protected integration
failures. Final context version is 4. Do not start MISSION-05.
