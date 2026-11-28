# JOBN — Local-first AI career agent

JOBN finds jobs, explains where you fit, and helps prepare evidence-backed applications that you review before sending.

## Demo

[Open the CloudScale scenario](https://jobn-career.juicyparsnip3.chatgpt.site/app/matches/?job=cloudscale) · [@jobn_ai](https://x.com/jobn_ai)

The private web demo uses sample data. The local product keeps your profile and resumes on your device. JOBN prepares materials for your review. You submit the application yourself on the employer’s site.

## Run locally

Install the [requirements](#requisitos), follow the [reproducible installation](#instalación-reproducible), then run `UV_CACHE_DIR=/tmp/jobn-uv-cache ./scripts/start.sh`. Open `http://127.0.0.1:3000`. The local FastAPI health endpoint runs on `127.0.0.1:8000`. [Ollama](#ollama-opcional) is optional.

## Architecture

```mermaid
flowchart TD
    WEB["Next.js interface"] --> API["FastAPI on loopback"]
    API --> DB["Encrypted SQLCipher workspace"]
    API --> CORE["Deterministic evidence and scoring"]
    API -.-> OLLAMA["Optional local Ollama"]
    OLLAMA --> QWEN["Qwen 3 1.7B"]
    OLLAMA --> NOMIC["nomic-embed-text"]
```

The core workflow remains usable without generative AI. When you approve an external search, only the search terms, location and remote preference are sent.

## Solana and development status

JOBN is exploring SOL or USDC as an optional way to pay for a one-time license. The hosted checkout is an interactive prototype. Career profiles, resumes and applications stay off-chain. See [project context](docs/PROJECT_CONTEXT.md) for the verified implementation status.

## Requisitos

- Node.js 22+, pnpm 10+
- Python 3.12+, uv
- Rust/Cargo, Solana/Agave 2.2.20 y Anchor 0.32.1 para verificar el workspace existente
- Ollama opcional para extracción asistida; el modo manual y determinista funciona sin él

En Ubuntu o WSL2, Anchor necesita:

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

- Aplicación: `http://127.0.0.1:3000`
- API: `http://127.0.0.1:8000`
- La API y Ollama solo escuchan en loopback.
- Los datos, clave y salt se crean bajo `.local/`, ignorado por Git. La clave y el salt usan permisos `0600` cuando el sistema lo permite.

El onboarding permite crear/editar un perfil, importar PDF/DOCX de hasta 10 MB, revisar texto, extraer hechos, corregirlos, confirmarlos o rechazarlos, guardar preferencias, exportar JSON, bloquear SQLCipher y eliminar datos gestionados por JOBN. El JSON exportado contiene datos personales en texto plano.

## Descubrimiento de empleos

El workspace `http://127.0.0.1:3000/jobs` consulta el backend real y permite filtrar
vacantes guardadas dentro de SQLCipher, actualizar fuentes Greenhouse, Lever, Ashby o
Superteam configuradas y abrir la publicación original. Crea una fuente mediante
`POST /api/v1/job-sources` usando el token local de `/api/session`; después usa el botón
«Actualizar fuentes directas» o `POST /api/v1/job-sources/{source_id}/sync`.

Firecrawl v2 es opcional y se usa únicamente cuando el usuario confirma una búsqueda
externa. Solo salen del dispositivo los términos escritos, ubicación y preferencia
remota; nunca se envían el perfil, CV, hechos ni datos de SQLCipher. El modo keyless fue
verificado el 28 de noviembre de 2026. Para instalaciones que lo requieran, configura
`JOBN_FIRECRAWL_API_KEY` fuera de Git. Superteam requiere
`JOBN_SUPERTEAM_API_KEY`; sin ella se muestra como no disponible y no se simula éxito.

## Ollama opcional

Descarga los modelos de uno en uno:

```bash
ollama pull qwen3:1.7b
ollama pull nomic-embed-text
```

Los tags verificados usan Qwen3 1.7B Q4_K_M y nomic-embed-text F16; ambos declaran Apache-2.0. La extracción usa JSON estructurado, una cola exclusiva y `keep_alive: 0`; el modelo se descarga de memoria después de cada tarea.

## Verificación

```bash
UV_CACHE_DIR=/tmp/jobn-uv-cache ./scripts/verify.sh
RUN_OLLAMA_INTEGRATION=1 OLLAMA_URL=http://127.0.0.1:11434 \
  UV_CACHE_DIR=/tmp/jobn-uv-cache uv run --project apps/api \
  pytest -c apps/api/pyproject.toml apps/api/tests/test_ollama.py \
  apps/api/tests/test_extraction.py::test_live_local_ollama_structured_extraction_and_unload -q
curl http://127.0.0.1:11434/api/ps
```

La última línea debe mostrar `{"models":[]}`. No se despliega a Mainnet.

Consulta [docs/PROJECT_CONTEXT.md](docs/PROJECT_CONTEXT.md) para el estado verificado actual y [docs/MISSION-03-REPORT.md](docs/MISSION-03-REPORT.md) para la evidencia de descubrimiento.
