# AI Career Agent — MISSION-01

Base local-first para Dev3pack/Solana. El backend solo escucha en `127.0.0.1`, usa SQLCipher y coordina Ollama de forma secuencial.

## Instalación

```bash
cp .env.example .env
XDG_DATA_HOME=/tmp/jobn-pnpm-data XDG_CACHE_HOME=/tmp/jobn-pnpm-cache \
  pnpm install --frozen-lockfile --store-dir /tmp/jobn-pnpm-store
UV_CACHE_DIR=/tmp/jobn-uv-cache UV_LINK_MODE=copy \
  uv sync --all-packages --all-groups --frozen
```

Para compilar Anchor en Ubuntu/WSL2:

```bash
sudo apt-get update
sudo apt-get install -y libudev-dev pkg-config
cargo install anchor-cli --version 0.32.1 --locked
anchor --version
```

El workspace usa Solana/Agave 2.2.20 y nunca apunta a Mainnet. Para desarrollo local instala esa versión desde la distribución oficial de Agave.

## Arranque y verificación

```bash
./scripts/start.sh
curl http://127.0.0.1:8000/health
UV_CACHE_DIR=/tmp/jobn-uv-cache ./scripts/verify.sh
./scripts/stop.sh
```

Web: `http://127.0.0.1:3000`. API: `http://127.0.0.1:8000`. La clave de almacenamiento se genera en `.local/` con permisos `0600`; nunca se versiona.

## Ollama Lite Mode

Con Ollama iniciado, descarga siempre en serie:

```bash
ollama pull qwen3:1.7b
ollama pull nomic-embed-text
```

La API usa una cola exclusiva y `keep_alive: 0`, por lo que no conserva modelos simultáneos en memoria.
