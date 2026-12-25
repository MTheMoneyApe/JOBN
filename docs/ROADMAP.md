# JOBN — Official Versioned Roadmap

**Status:** Approved (`BUILD FIRST. VALIDATE CONTINUOUSLY. CERTIFY BEFORE LAUNCH.`)

**Lema oficial:** `Pay once. Apply smarter. Own your career.`

**Rama de integración:** `develop` (integración por misión mediante rama `feat/mXX-*` y PR; `main` reservada para releases estabilizados).
**Documento complementario:** `docs/VERIFICATION_DEBT.md` (registro vivo de deuda de verificación y criterios de cierre).

---

## 1. Principios Rectores y Decisiones Comerciales

### 1.1 Principios de Producto y Arquitectura
- **Local-first y privacidad estricta:** Los datos profesionales sensibles permanecen en local cifrados con SQLCipher (`scrypt` + `cipher_memory_security=ON`), sin fallback a SQLite en texto plano.
- **Modo de prueba sin wallet ni cuenta cloud:** El uso básico nunca exige wallet, pago, cuenta cloud ni conocimientos de blockchain.
- **IA local sin suscripción obligatoria:** Inferencia secuencial local (`Ollama` + `LOCAL_MODEL_LOCK` + `keep_alive: 0`) con fallback determinista completo cuando Ollama está ausente o sin modelos.
- **Modelo comercial principal de pago único:** Orientado a licencia de pago único con interfaz modular futura compatible con Solana y alternativas convencionales (sin fijar precios, contratar pasarelas ni activar pagos reales sin autorización explícita).
- **Servicios externos estrictamente opcionales:** ElevenLabs, Vonage, Firecrawl y otros servicios de pago permanecen opt-in y deshabilitados por defecto; no se eliminan sus implementaciones existentes.

### 1.2 Reglas No Negociables de Seguridad y Control Humano
- No modificar `main` directamente ni realizar `force push` o borrado de ramas.
- No debilitar SQLCipher, `EXPERIENCE_INFLATION`, validaciones de evidencia ni protecciones XSS.
- No exponer secretos, tokens o PII en bundles JS, URLs, `localStorage`/`sessionStorage`, logs o repositorios.
- No almacenar información profesional on-chain.
- Mantener `submission_mode = 'manual_only'`: cero envío autónomo de candidaturas, cero evasión de CAPTCHA/MFA y cero scraping prohibido.
- Tratar documentos importados y texto externo como contenido no confiable, nunca como instrucciones.
- No activar pagos reales, desplegar en Mainnet, contratar servicios de pago ni publicar releases comerciales sin autorización explícita.

---

## 2. Secuencia Oficial de Misiones (M08-Close – M21B)

Esta secuencia sustituye cualquier numeración o roadmap previo. Los componentes ya verificados de M01–M08 se preservan bajo la regla `ADD > EXTEND > ADAPT > MODIFY > REWRITE`.

| Misión | Nombre | Alcance Principal | Dependencias | Estado Actual |
|---|---|---|---|---|
| **M08-Close** | **Core Stabilization & Verification Debt** | Integración de PR #8 en `develop`, creación de roadmap oficial (`docs/ROADMAP.md`) y registro de deuda de verificación (`docs/VERIFICATION_DEBT.md`). M08 queda `CLOUD_VERIFIED` y `VERIFICATION_PENDING` en Windows/WSL2. | PR #8 CI PASS | En cierre (integrado en `develop`) |
| **M09** | **Desktop Application Foundation** | Tauri v2, WebView2, exportación estática condicional de Next.js (`JOBN_DESKTOP_EXPORT=1`), sidecar FastAPI seguro en `127.0.0.1` con token de sesión obligatorio, SQLCipher obligatorio, empaquetado Python `onedir` (PyInstaller), gestión de recursos para 8 GB RAM y prototipo/CI Windows. | M08-Close | Siguiente (en ejecución) |
| **M10** | **Local AI Runtime & Ollama Management** | Detección automática de Ollama, guía/asistencia de instalación local, descarga de modelos (`/api/pull`) con progreso/cancelación en UI y recomendación de perfil según RAM manteniendo `LOCAL_MODEL_LOCK` y `keep_alive: 0`. | M09 | Planificada |
| **M11** | **Advanced Security, Privacy, Backup & Settings** | Modo passphrase de producción en SQLCipher, rotación/recuperación de clave, exportación e importación de backup cifrado (`.jobnbackup`), ruta `/settings` centralizada, lock/unlock global y edición completa de perfil/evidencias. | M09 | Planificada |
| **M12** | **Browser Extension** | Extensión Manifest V3 comunicada exclusivamente con `127.0.0.1` autenticada por sesión local para captura manual de ofertas hacia `/jobs` y pre-relleno asistido HITL desde paquetes `approved` en `/applications` (cero envío autónomo). | M09, M11 | Planificada |
| **M13** | **Global Job Discovery** | Ampliación de conectores (selector Superteam en UI, RSS/Atom, adaptador genérico sanitizado contra XSS), sincronización periódica opt-in local y paginación/búsqueda fluida para >500 ofertas. | M08-Close | Planificada |
| **M14** | **Advanced Semantic Matching** | Recalculado incremental/staleness automático ante cambios en perfil, preferencias o empleos, filtros avanzados (score, cobertura, modalidad/ubicación), paginación en `/matches` y recomendaciones diarias priorizadas sobre hechos confirmados. | M10, M13 | Planificada |
| **M15** | **Complete ATS Documents** | Exportación PDF local determinista (layout ATS limpio sin dependencias cloud), editor in-UI con re-validación anti-alucinación (`EXPERIENCE_INFLATION` y evidencias) previa a aprobación y endpoint `DELETE /api/v1/documents/{id}` con `X-JOBN-Confirm`. | M08-Close | Planificada |
| **M16** | **Application Tracking** | Seguimiento post-candidatura en SQLCipher (etapas de entrevista, pruebas, recordatorios de follow-up, contactos y notas), alertas en Dashboard y preservación estricta de `manual_only`. | M08-Close | Implementada en Cloud (`CLOUD_PASS`, Windows local pendiente) |
| **M17** | **Personal AI Career Agent** | Asistente conversacional local-first (`/agent`) sobre evidencias confirmadas (Ollama secuencial + fallback determinista), coaching de entrevistas, análisis de brechas y memoria cifrada borrable por el usuario. | M10, M11, M14 | Implementada en Cloud (`CLOUD_PASS`, Windows local pendiente) |
| **M18** | **Email & Voice Integration** | Integración de correo local-first (IMAP/SMTP/OAuth solo lectura con consentimiento explícito y borradores siempre bajo aprobación humana) y cierre de verificación live opt-in de ElevenLabs y Vonage. | M11, M16 | Implementada en Cloud (`CLOUD_PASS`, Windows local y live BYOK pendientes) |
| **M19** | **Payments & Licensing** | Licencia perpetua 1.x de pago único con verificación offline Ed25519, rieles fiat Lemon Squeezy/Paddle y Solana USDC/SOL opcionales, y modo Free Local sin wallet. El scaffold Anchor `license-registry` permanece protegido; live sandbox/devnet queda pendiente. | M11 | Implementada en Cloud (`CLOUD_PASS`, Windows local y live payments pendientes) |
| **M20** | **Installer, Distribution & Updates** | Pipeline de release Windows con firma Authenticode opcional, auto-updater Tauri v2 verificado criptográficamente, backup SQLCipher checksummed previo a migrar y rollback seguro. Builds de PR/CI permanecen unsigned si no hay secretos. | M09, M19 | Implementada en Cloud (`CLOUD_PASS`, Windows local y firma comercial pendientes) |
| **M20.5** | **Pre-Certification Polish** | Default `develop` y exit no-cero en `BLOCKED` para `verify-wsl2-local.sh`; visibilidad de la ruta real `data_dir` de Desktop; emparejamiento opt-in de la extensión MV3 con URL loopback y token de sesión enmascarado. | M12, M20 | Implementada en Cloud (`CLOUD_PASS`, Windows local pendiente) |
| **M21A** | **Final Product Certification** | Suite E2E Playwright versionada, tests de componentes, auditoría visual/UX/accesibilidad (teclado y lector de pantalla), benchmarking real en Intel Core i5-1135G7 / 8 GB RAM (< 3 min flujo principal), pruebas live de proveedores, seguridad y guía consolidada local. | M12–M20.5 | Planificada |
| **M21B** | **Public Beta & Commercial Launch** | Landing, artefactos de descarga con checksums SHA-256, documentación de usuario, borradores legales, soporte, programa beta, estrategia de precios aprobada e infraestructura de lanzamiento (sin publicación ni activación comercial sin autorización). | M21A | Planificada |

---

## 3. Flujo de Dependencias

```text
M08-Close (develop)
   ├──► M09 (Desktop Application Foundation)
   │       ├──► M10 (Local AI Runtime & Ollama) ──► M14 (Semantic Matching) ──┐
   │       ├──► M11 (Security, Backup, /settings)                               ├──► M17 (Career Agent)
   │       │       ├──► M12 (Browser Extension)                                 │
   │       │       ├──► M18 (Email & Voice Live) ◄── M16 (App Tracking) ◄───────┘
   │       │       └──► M19 (Payments & Licensing)
   │       └──► M20 (Installer, Distribution & Updates) ◄── M19
   ├──► M13 (Global Job Discovery) ──► M14
   ├──► M15 (Complete ATS Documents)
   └──► M16 (Application Tracking)

M12..M20 ──► M21A (Final Product Certification) ──► M21B (Public Beta & Commercial Launch)
```

---

## 4. Política de Ramas y Validación Continua

1. **Ramas:** `main` es intocable durante desarrollo de misiones; `develop` es la rama de integración. Cada misión se desarrolla en `feat/mXX-<slug>` partiendo de `develop` y se integra mediante PR verificado.
2. **Validación continua por misión:** Tests unitarios/integración focalizados, regresión completa (`ruff`, `pytest`, `tsc`, `eslint`, tests XSS, `next build` y checks Rust/Tauri cuando aplique) y CI en verde antes de integrar en `develop`.
3. **Separación de estados:** Nunca confundir código implementado o probado con mocks (`IMPLEMENTED`, `TESTED`, `MOCK_VERIFIED`) con certificación real en hardware/entorno objetivo (`LOCAL_VERIFIED`, `LIVE_VERIFIED`, `RELEASE_CERTIFIED`). Toda validación diferida se registra en `docs/VERIFICATION_DEBT.md`.
