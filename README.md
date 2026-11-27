# AI Career Agent — MISSION-01

Base local-first para Dev3pack/Solana. El backend solo escucha en `127.0.0.1`, usa SQLCipher y coordina Ollama de forma secuencial.

## Arranque

```bash
cp .env.example .env
pnpm install --frozen-lockfile
uv sync --all-packages --all-groups
./scripts/start.sh
```

La clave se genera en `.local/` con permisos `0600`; nunca se versiona. Verifica con `./scripts/verify.sh`.
