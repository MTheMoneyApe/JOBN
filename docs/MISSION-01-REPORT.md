# MISSION-01 Report

Estado: **no completada**. La base funcional y Solana CLI están verificadas; Anchor CLI sigue bloqueado.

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
- pytest sin integración: `2 passed, 1 skipped in 0.47s`.
- pytest Ollama real: `1 passed in 67.74s`.
- SQLCipher: el test confirma que sqlite3 convencional lanza `DatabaseError`.
- Ollama `/api/ps` tras las inferencias: `{"models":[]}`.
- Modelos reales: `qwen3:1.7b` Q4_K_M (digest `8f68893c...`) y `nomic-embed-text:latest` F16 (digest `0a109f42...`).
- Smoke backend: estado `ready: true`, sin blockers.
- Smoke frontend: HTTP 200 y marcador `Foundation status`.
- Anchor workspace: `Finished dev profile` con exit 0 y advertencias `unexpected cfg` originadas por macros Anchor.
- Solana CLI: `solana-cli 2.2.20 (src:dabc99a5; feat:3073396398, client:Agave)`.

## Bloqueos

- `anchor-cli 0.32.1` no compila porque falta `libudev-dev`; `apt-get` no tiene permisos y `sudo` no existe.
- No se ha ejecutado ningún despliegue, y Mainnet queda expresamente fuera de alcance.
