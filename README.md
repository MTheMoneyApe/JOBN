# JOBN — local-first AI Career Agent

JOBN mantiene el perfil profesional, los currículums y los hechos revisados en una base SQLCipher local. El uso básico no requiere wallet, pago, blockchain, cuenta externa ni un servicio comercial de IA.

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

Consulta [docs/PROJECT_CONTEXT.md](docs/PROJECT_CONTEXT.md) para el estado verificado actual y [docs/MISSION-02-REPORT.md](docs/MISSION-02-REPORT.md) para la evidencia de esta misión.
