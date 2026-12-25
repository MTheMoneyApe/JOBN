# JOBN — Local-first AI career agent

**Discover → Match → Prepare → Review → Apply.**

JOBN is a local-first AI career agent that finds jobs, explains your fit with verified evidence, prepares tailored application materials, and guides you through the application process while keeping you in control.

**JOBN does the heavy lifting. You make the decisions.**

Your career profile, evidence, documents, application state, and review history stay in an encrypted local workspace. Optional cloud integrations are explicit, minimized, and never required for the core workflow.

## Demo

[Open the JOBN demo](https://jobn-career.juicyparsnip3.chatgpt.site) · [@jobn_ai](https://x.com/jobn_ai)

The hosted demo uses sample data. The local product keeps private career data on your device. JOBN prepares materials for your review; **you submit every application yourself on the employer's site**.

## What JOBN does

1. **Discover jobs** — sync supported direct sources and optionally run user-approved external search.
2. **Explain compatibility** — score matches against confirmed evidence, skills, preferences, experience, and hard constraints.
3. **Prepare documents** — generate evidence-backed resumes and cover letters for human review.
4. **Assist applications** — organize required questions, suggest supported answers, track readiness, and preserve the manual-submit boundary.
5. **Create voice briefings** — build deterministic EN/ES/ZH summaries from verified JOBN evidence.
6. **Optional voice delivery** — generate in-app audio through ElevenLabs or prepare a user-authorized outbound briefing call through Vonage.

JOBN never treats a compatibility score as a hiring probability and never interprets missing evidence as proof that the candidate lacks a skill.

## Human-control boundary

JOBN does **not** autonomously submit applications, click final employer actions, bypass CAPTCHA/MFA, log into employer accounts, mass-apply, or contact employers by phone.

Application lifecycle is explicit:

- **Approved** means approved locally — not submitted.
- **Opened externally** means the employer page was opened — not submitted.
- **Submitted** means the user manually marked the application as submitted.

Voice features are read-only and cannot mutate application state.

## Architecture

```mermaid
flowchart TD
    WEB["Next.js interface"] --> API["FastAPI on loopback"]
    API --> DB["Encrypted SQLCipher workspace"]
    API --> CORE["Deterministic evidence, scoring & application state"]
    API -. optional local .-> OLLAMA["Ollama"]
    OLLAMA --> QWEN["Qwen 3 1.7B"]
    OLLAMA --> NOMIC["nomic-embed-text"]
    API -. explicit consent .-> ELEVEN["ElevenLabs TTS"]
    API -. explicit consent .-> VONAGE["Vonage Voice API"]
    API -. optional / experimental .-> SOLANA["Solana licensing rail"]
```

The core workflow remains usable without generative AI or cloud voice providers.

## Privacy model

JOBN is **local-first**:

- profile and resume data stay in SQLCipher;
- local AI runs through loopback Ollama;
- external job search sends only user-approved search terms/location/remote preference;
- ElevenLabs receives only a minimized briefing transcript after explicit review/consent;
- Vonage receives only the user-entered destination number, configured source number, minimized reviewed transcript, and language when a live call is explicitly authorized;
- raw CVs, raw application answers, legal/EEO answers, employer credentials, and application state are not sent to voice providers;
- provider keys stay server-side;
- voice responses use `Cache-Control: no-store`;
- browser voice/phone controls do not persist phone numbers or provider secrets.

## Current implementation status

### Core application

Implemented and regression-tested:

- encrypted local profile/evidence workspace;
- PDF/DOCX resume ingestion and evidence review;
- direct-source job discovery plus optional Firecrawl search;
- deterministic/local-AI matching;
- ATS-oriented resume and cover-letter preparation;
- human-in-the-loop Application Assistant;
- M07A evidence-backed voice briefings;
- M07B phone-delivery flow;
- Next.js UI for profiles, jobs, matches, documents, applications, voice briefing playback, and phone delivery controls.

Latest M07B branch verification:

- Ruff: **PASS**
- backend: **463 passed, 6 skipped, 1 warning**
- frontend typecheck/lint/build: **PASS**
- real-process `uvicorn` + Next.js smoke: **PASS**
- real OpenAPI: **59 paths**
- application state unchanged by voice flows: **PASS**

See [PROJECT_CONTEXT.md](docs/PROJECT_CONTEXT.md), [MISSION-07 report](docs/MISSION-07-REPORT.md), and [MISSION-07B report](docs/MISSION-07B-REPORT.md) for literal verification results.

### ElevenLabs

The M07A integration is implemented: deterministic EN/ES/ZH briefing → explicit transcript review → digest-bound consent → optional TTS → in-app playback/fallback.

**Live external ElevenLabs synthesis remains `PENDING_EXTERNAL_VERIFICATION`** until real credentials are supplied for the opt-in integration test. MockTransport results are not presented as live-provider proof.

### Vonage

The M07B integration is implemented: reviewed JOBN briefing → manual E.164 phone entry → local delivery preview → digest validation → explicit consent → optional outbound `talk` call.

**Live Vonage outbound calling remains `PENDING_EXTERNAL_VERIFICATION`** until real credentials and an explicitly supplied test number are used.

JOBN does not implement employer calling, SMS/WhatsApp, IVR, call recording, STT, or an autonomous voice agent.

### Solana

Solana is an **optional payment/licensing direction**, not a storage layer for career data and not required for JOBN's core workflow.

JOBN includes a local `/licensing` workspace for a perpetual 1.x one-time license with offline Ed25519 verification, optional Lemon Squeezy/Paddle fiat checkout, and optional Solana USDC/SOL payment intents. Basic use remains free without a wallet. Live merchant sandbox and Solana devnet/mainnet receipt checks are **not claimed as complete**. The Anchor `license-registry` program remains the MISSION-01 scaffold. Career profiles, resumes, evidence, applications, and voice data remain off-chain. Optional cloud services stay BYOK / prepaid and are not unlimited.

## Run locally

Install the [requirements](#requisitos), follow the [reproducible installation](#instalación-reproducible), then run:

```bash
UV_CACHE_DIR=/tmp/jobn-uv-cache ./scripts/start.sh
```

Open `http://127.0.0.1:3000`. The local FastAPI health endpoint runs on `127.0.0.1:8000`. [Ollama](#ollama-opcional) is optional.

### Browser extension (HITL)

```bash
pnpm --filter jobn-extension build
```

Load `apps/extension/dist` as an unpacked extension in Chrome, Brave, or Edge. The extension talks only to the loopback JOBN API, captures a job only after you click and review, and never submits applications.

On WSL2 / local web, keep `http://127.0.0.1:8000` and leave the session token empty so the extension can call `/api/session`. On packaged JOBN Desktop, open `/settings`, copy the active loopback URL, and reveal the session token only when you are ready to paste it into the extension popup. Packaged Desktop stores the encrypted workspace under Tauri `app_local_data_dir()` (`%LOCALAPPDATA%\com.jobn.desktop` on Windows 11); `/settings` shows the exact resolved path.

## Requisitos

- Node.js 22+, pnpm 10+
- Python 3.12+, uv
- Rust/Cargo, Solana/Agave 2.2.20 and Anchor 0.32.1 to verify the existing Solana workspace
- Ollama optional for assisted extraction/matching/document/application flows; deterministic/manual paths remain available without it

On Ubuntu or WSL2, Anchor requires:

```bash
sudo apt-get update
sudo apt-get install -y libudev-dev pkg-config
cargo install anchor-cli --version 0.32.1 --locked
```

## Instalación reproducible

```bash
cp .env.example .env
CI=true XDG_DATA_HOME=/tmp/jobn-pnpm-data XDG_CACHE_HOME=/tmp/jobn-pnpm-cache \
  pnpm install --frozen-lockfile --store-dir /tmp/jobn-pnpm-store
UV_CACHE_DIR=/tmp/jobn-uv-cache UV_LINK_MODE=copy \
  uv sync --all-packages --all-groups --frozen
```

## Arranque y parada

```bash
UV_CACHE_DIR=/tmp/jobn-uv-cache ./scripts/start.sh
curl http://127.0.0.1:8000/health
./scripts/stop.sh
```

- Application: `http://127.0.0.1:3000`
- API: `http://127.0.0.1:8000`
- The API and Ollama bind to loopback.
- Local data, key and salt are created under `.local/`, which is ignored by Git. Key/salt files use `0600` permissions when supported.

The onboarding flow can create/edit a professional profile, import PDF/DOCX up to 10 MB, review extracted text, extract/correct/confirm/reject evidence, save preferences, export JSON, lock SQLCipher, and delete JOBN-managed data. Exported JSON contains personal data in plaintext.

## Descubrimiento de empleos

The workspace at `http://127.0.0.1:3000/jobs` is the primary self-serve discovery surface. A normal user can add a public Greenhouse, Lever, or Ashby company portal by pasting its public URL, add a public RSS or Atom feed URL, opt in to Superteam, sync immediately, enable/disable a source, retry a sync, or delete it without terminal commands. Optional per-source scheduled sync stays off until the user enables it. Jobs remain stored in SQLCipher with source provenance and links back to the original posting. Listing supports local filters and pagination.

The authenticated `/api/v1/job-sources` routes remain available for integration and development, but they are not required for normal product use.

Firecrawl v2 is optional and visibly separated from direct ATS sources. It runs only after the user confirms an external search. Only the typed search terms, location, and remote preference leave the device; JOBN does not send the profile, CV, confirmed evidence, skills, or SQLCipher data. `JOBN_FIRECRAWL_API_KEY` remains supported where required. Superteam requires `JOBN_SUPERTEAM_API_KEY`; without it, the source is reported unavailable rather than faking success. RSS/Atom URLs must be public HTTP(S) feeds; JOBN rejects private/loopback/metadata destinations and sanitizes feed text before storage.

## Ollama opcional

Pull models one at a time:

```bash
ollama pull qwen3:1.7b
ollama pull nomic-embed-text
```

The verified tags use Qwen3 1.7B Q4_K_M and nomic-embed-text F16; both declare Apache-2.0. JOBN uses structured JSON, serialized local-model access, and `keep_alive: 0` so models can unload after tasks.

## Verification

```bash
UV_CACHE_DIR=/tmp/jobn-uv-cache ./scripts/verify.sh
RUN_OLLAMA_INTEGRATION=1 OLLAMA_URL=http://127.0.0.1:11434 \
  UV_CACHE_DIR=/tmp/jobn-uv-cache uv run --project apps/api \
  pytest -c apps/api/pyproject.toml apps/api/tests/test_ollama.py \
  apps/api/tests/test_extraction.py::test_live_local_ollama_structured_extraction_and_unload -q
curl http://127.0.0.1:11434/api/ps
```

The last command should show `{"models":[]}`.

Live ElevenLabs and Vonage verification is intentionally opt-in and remains pending until real credentials are supplied. No Mainnet deployment is claimed.

## Project status

- MISSION-04 — merged
- MISSION-05 — merged
- MISSION-06 — merged
- MISSION-07A — merged
- MISSION-07B — Cloud implementation PASS; [PR #7](https://github.com/MTheMoneyApe/JOBN/pull/7) open; live Vonage verification pending
- ElevenLabs live verification — pending
- Vonage live verification — pending

For the detailed verified handoff, see [docs/PROJECT_CONTEXT.md](docs/PROJECT_CONTEXT.md).
