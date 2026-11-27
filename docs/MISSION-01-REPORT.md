# MISSION-01 Report

Estado: **completada y verificada** el 2026-11-27. No se ha iniciado MISSION-02.

## Seguridad

- API limitada a `127.0.0.1`.
- CORS limitado al frontend local.
- Sesión local aleatoria obligatoria para `/api/status`.
- SQLCipher obligatorio; no existe fallback a SQLite plano.
- Vectores almacenados como BLOB dentro de SQLCipher con similitud coseno NumPy.

## Resultados literales (2026-11-27)

- TypeScript: `tsc --noEmit` — exit 0.
- ESLint: `0 errors, 2 warnings` — exit 0.
- Next.js: `Compiled successfully`; 4 páginas estáticas — exit 0.
- Ruff: `All checks passed!`.
- pytest sin integración: `2 passed, 1 skipped in 0.52s`.
- pytest Ollama real final: `1 passed in 59.73s`.
- SQLCipher: el test confirma que sqlite3 convencional lanza `DatabaseError`.
- Ollama `/api/ps` tras las inferencias: `{"models":[]}`.
- Modelos reales: `qwen3:1.7b` Q4_K_M (digest `8f68893c...`) y `nomic-embed-text:latest` F16 (digest `0a109f42...`).
- Smoke backend: estado `ready: true`, sin blockers.
- Smoke frontend: HTTP 200 y marcador `Foundation status`.
- Ciclo stop/start final: `STOP_API_OK`, `STOP_WEB_OK`, API `{"status":"ok"}`, web HTTP 200.
- Anchor workspace: `Finished dev profile` con exit 0 y advertencias `unexpected cfg` originadas por macros Anchor.
- Anchor CLI: `anchor-cli 0.32.1`; binario oficial verificado con SHA-256 `5f25b850ce80278507a98947833fcd48423391f6d145046ffb0c5fd130dec436`.
- Anchor SBF/IDL: `anchor build` finalizó con exit 0; generó SBF, IDL y ejecutó unit tests.
- Solana CLI: `solana-cli 2.2.20 (src:dabc99a5; feat:3073396398, client:Agave)`.

## Archivos principales

- `apps/web`: panel Next.js conectado al backend.
- `apps/api`: FastAPI, SQLCipher, vectores BLOB/NumPy y cliente Ollama.
- `programs/license-registry`: workspace Anchor.
- `packages/contracts`, `packages/solana-sdk`, `services/commerce`: límites del monorepo.
- `scripts/start.sh`, `scripts/stop.sh`, `scripts/verify.sh`: ciclo reproducible.

## Bloqueos pendientes

Ninguno para MISSION-01. No se ejecutó ningún despliegue y Mainnet queda expresamente fuera de alcance.
