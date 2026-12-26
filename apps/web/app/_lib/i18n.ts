export type Locale = "es" | "en";
export type ThemeMode = "dark" | "light";

const ES_MESSAGES = {
  // Shell & Topbar
  "shell.skipToContent": "Ir al contenido principal",
  "shell.brandTagline": "Tu espacio profesional local",
  "shell.openMenu": "Abrir menú de navegación",
  "shell.closeMenu": "Cerrar menú de navegación",
  "shell.collapseSidebar": "Contraer barra lateral",
  "shell.expandSidebar": "Expandir barra lateral",
  "shell.switchToLight": "Cambiar a modo claro",
  "shell.switchToDark": "Cambiar a modo oscuro",
  "shell.themeLabel": "Tema visual",
  "shell.themeDark": "Oscuro",
  "shell.themeLight": "Claro",
  "shell.languageLabel": "Idioma",
  "shell.languageEs": "Cambiar idioma a español",
  "shell.languageEn": "Cambiar idioma a inglés",
  "shell.settings": "Ajustes",
  "shell.encryptedBadge": "Datos cifrados",
  "shell.encryptedLocalNote": "Cifrado en este equipo",

  // Sidebar Navigation (9 entries)
  "nav.ariaLabel": "Navegación principal",
  "nav.home": "Inicio",
  "nav.discover": "Explorar",
  "nav.matches": "Coincidencias",
  "nav.applications": "Candidaturas",
  "nav.documents": "Documentos",
  "nav.profile": "Perfil",
  "nav.inbox": "Bandeja",
  "nav.aiEngine": "Motor IA",
  "nav.settings": "Ajustes",

  // Home Dashboard (3-card grid)
  "dashboard.kicker": "Panel principal",
  "dashboard.greeting": "Hola, {name}.",
  "dashboard.greetingFallback": "Hola.",
  "dashboard.subtitle": "Tu actividad profesional local y cifrada de un vistazo.",
  "dashboard.statusAiReady": "IA local lista · Datos cifrados",
  "dashboard.statusSafeMode": "Modo seguro sin IA · Datos cifrados",
  "dashboard.statusLocked": "Datos bloqueados",
  "dashboard.starting": "Iniciando JOBN…",
  "dashboard.bestMatches": "Mejores coincidencias",
  "dashboard.bestMatchesSubtitle": "Ofertas recientes ordenadas según tu perfil confirmado.",
  "dashboard.viewMatches": "Ver coincidencias",
  "dashboard.matchScore": "{score}% afinidad",
  "dashboard.matchesEmptyNoCv":
    "Sube tu currículum o explora ofertas para ver tus mejores coincidencias.",
  "dashboard.matchesEmptyNoJobs":
    "Aún no tienes ofertas guardadas. Explora fuentes públicas para empezar.",
  "dashboard.matchesEmptyNotRun":
    "Ya tienes ofertas listas. Calcula tus coincidencias para ver las más afines.",
  "dashboard.ctaDiscover": "Explorar",
  "dashboard.ctaUploadCv": "Subir CV",
  "dashboard.ctaRunMatching": "Calcular coincidencias",
  "dashboard.applications": "Candidaturas",
  "dashboard.applicationsSubtitle": "Seguimiento real de tus candidaturas bajo tu control.",
  "dashboard.viewApplications": "Ver candidaturas",
  "dashboard.prepared": "Preparadas",
  "dashboard.approved": "Aprobadas",
  "dashboard.openedExternally": "Abiertas externamente",
  "dashboard.submitted": "Enviadas",
  "dashboard.applicationsEmpty": "Todavía no has preparado ninguna candidatura.",
  "dashboard.localAi": "IA local",
  "dashboard.localAiReadyDesc":
    "Tu motor local está listo para ayudarte a redactar y comparar sin salir de tu equipo.",
  "dashboard.localAiSafeModeDesc":
    "Modo seguro sin IA activo. Puedes usar JOBN por completo con análisis local sin descargar modelos.",
  "dashboard.localAiNoModelsHint":
    "Motor detectado; descarga un modelo desde Motor IA cuando quieras.",
  "dashboard.privacyLocalLine":
    "Tus datos permanecen cifrados en este equipo y nunca salen sin tu permiso.",
  "dashboard.aiEngine": "Motor IA",
  "dashboard.settings": "Ajustes",
  "dashboard.lockData": "Bloquear datos",
  "dashboard.staleTitle": "Actualización pendiente",
  "dashboard.staleDocumentsAlert":
    "Tienes {count} documento(s) que conviene revisar tras los últimos cambios de tu perfil.",
  "dashboard.staleApplicationsAlert":
    "Tienes {count} candidatura(s) pendiente(s) de actualizar antes de abrir la oferta.",
  "dashboard.staleBothAlert":
    "Tienes {docs} documento(s) y {apps} candidatura(s) pendientes de revisar tras tus últimos cambios.",
  "dashboard.reviewDocuments": "Revisar documentos",
  "dashboard.reviewApplications": "Revisar candidaturas",

  // Profile page
  "profile.kicker": "Perfil profesional",
  "profile.title": "Tu perfil y preferencias",
  "profile.subtitle":
    "Actualiza tus datos confirmados, tus preferencias de búsqueda y tus currículums locales.",
  "profile.emptyTitle": "Todavía no has configurado tu perfil",
  "profile.emptyBody":
    "Importa tu currículum o crea tu perfil paso a paso para activar coincidencias y documentos.",
  "profile.startOnboarding": "Comenzar configuración",
  "profile.basicInfoHeading": "Datos principales",
  "profile.saveProfile": "Guardar perfil",
  "profile.preferencesHeading": "Preferencias de empleo",
  "profile.savePreferences": "Guardar preferencias",
  "profile.refreshMatches": "Actualizar coincidencias",
  "profile.resumesHeading": "Currículums guardados",
  "profile.importResume": "Importar otro CV",
  "profile.privacyHeading": "Privacidad y control de datos",
  "profile.exportData": "Exportar perfil (JSON)",
  "profile.deleteProfile": "Eliminar perfil",

  // Settings & Advanced Diagnostics
  "settings.kicker": "Preferencias y seguridad",
  "settings.title": "Ajustes",
  "settings.subtitle":
    "Protege tu espacio local, gestiona copias cifradas, actualizaciones y tu licencia.",
  "settings.securityHeading": "Seguridad y cifrado",
  "settings.securityEncryptedValue": "Local y cifrado",
  "settings.statusLabel": "Estado",
  "settings.statusUnlocked": "Desbloqueado",
  "settings.statusLocked": "Bloqueado",
  "settings.modeLabel": "Modo de acceso",
  "settings.modePassphrase": "Frase de acceso",
  "settings.modeAutoKey": "Clave local automática",
  "settings.recoveryLabel": "Recuperación",
  "settings.recoveryNone": "Sin recuperación en la nube",
  "settings.lockButton": "Bloquear datos locales",
  "settings.passphraseHeading": "Frase de acceso",
  "settings.passphraseSetupTitle": "Configurar frase de acceso",
  "settings.passphraseRotateTitle": "Cambiar frase de acceso",
  "settings.backupsHeading": "Copias de seguridad cifradas",
  "settings.exportBackupHeading": "Exportar copia de seguridad (.jobnbackup)",
  "settings.restoreBackupHeading": "Restaurar copia de seguridad (.jobnbackup)",
  "settings.updatesHeading": "Actualizaciones",
  "settings.checkUpdates": "Buscar actualizaciones",
  "settings.createPreUpdateBackup": "Crear copia previa",
  "settings.licenseHeading": "Licencia y opciones",
  "settings.openLicensing": "Gestionar licencia",
  "settings.dangerZoneHeading": "Borrar datos locales",
  "settings.diagnosticsTitle": "Diagnóstico avanzado",
  "settings.diagnosticsSummary":
    "Rutas locales, motor de cifrado, estado de migraciones y emparejamiento de la extensión del navegador.",
  "settings.diagnosticsDataDirTitle": "Directorio de datos activo",
  "settings.diagnosticsEncryptionTitle": "Cifrado y migraciones",
  "settings.diagnosticsExtensionTitle": "Emparejamiento de la extensión del navegador",
  "settings.diagnosticsLocalAiTitle": "Parámetros de IA local",
} as const;

export type MessageKey = keyof typeof ES_MESSAGES;

const EN_MESSAGES: Record<MessageKey, string> = {
  // Shell & Topbar
  "shell.skipToContent": "Skip to main content",
  "shell.brandTagline": "Your local career workspace",
  "shell.openMenu": "Open navigation menu",
  "shell.closeMenu": "Close navigation menu",
  "shell.collapseSidebar": "Collapse sidebar",
  "shell.expandSidebar": "Expand sidebar",
  "shell.switchToLight": "Switch to light theme",
  "shell.switchToDark": "Switch to dark theme",
  "shell.themeLabel": "Color theme",
  "shell.themeDark": "Dark",
  "shell.themeLight": "Light",
  "shell.languageLabel": "Language",
  "shell.languageEs": "Switch language to Spanish",
  "shell.languageEn": "Switch language to English",
  "shell.settings": "Settings",
  "shell.encryptedBadge": "Encrypted data",
  "shell.encryptedLocalNote": "Encrypted on this device",

  // Sidebar Navigation (9 entries)
  "nav.ariaLabel": "Primary navigation",
  "nav.home": "Home",
  "nav.discover": "Discover",
  "nav.matches": "Matches",
  "nav.applications": "Applications",
  "nav.documents": "Documents",
  "nav.profile": "Profile",
  "nav.inbox": "Inbox",
  "nav.aiEngine": "AI Engine",
  "nav.settings": "Settings",

  // Home Dashboard (3-card grid)
  "dashboard.kicker": "Workspace",
  "dashboard.greeting": "Hi, {name}.",
  "dashboard.greetingFallback": "Hello.",
  "dashboard.subtitle": "Your local, encrypted career workspace at a glance.",
  "dashboard.statusAiReady": "Local AI ready · Encrypted data",
  "dashboard.statusSafeMode": "Safe mode without AI · Encrypted data",
  "dashboard.statusLocked": "Data locked",
  "dashboard.starting": "Starting JOBN…",
  "dashboard.bestMatches": "Best matches",
  "dashboard.bestMatchesSubtitle": "Recent opportunities ranked against your confirmed profile.",
  "dashboard.viewMatches": "View matches",
  "dashboard.matchScore": "{score}% match",
  "dashboard.matchesEmptyNoCv":
    "Upload your resume or explore jobs to see your best matches.",
  "dashboard.matchesEmptyNoJobs":
    "You don't have saved jobs yet. Discover public sources to get started.",
  "dashboard.matchesEmptyNotRun":
    "You have open jobs ready. Run matching to see your best fits.",
  "dashboard.ctaDiscover": "Discover",
  "dashboard.ctaUploadCv": "Upload CV",
  "dashboard.ctaRunMatching": "Run matching",
  "dashboard.applications": "Applications",
  "dashboard.applicationsSubtitle": "Live status of your applications, always under your approval.",
  "dashboard.viewApplications": "View applications",
  "dashboard.prepared": "Prepared",
  "dashboard.approved": "Approved",
  "dashboard.openedExternally": "Opened externally",
  "dashboard.submitted": "Submitted",
  "dashboard.applicationsEmpty": "You haven't prepared any applications yet.",
  "dashboard.localAi": "Local AI",
  "dashboard.localAiReadyDesc":
    "Your local engine is ready to assist with drafting and matching right on your device.",
  "dashboard.localAiSafeModeDesc":
    "Safe mode without AI is active. You can use all of JOBN with local analysis without downloading models.",
  "dashboard.localAiNoModelsHint":
    "Engine detected; download a model in AI Engine whenever you want.",
  "dashboard.privacyLocalLine":
    "Your data stays encrypted on this device and never leaves without your consent.",
  "dashboard.aiEngine": "AI Engine",
  "dashboard.settings": "Settings",
  "dashboard.lockData": "Lock data",
  "dashboard.staleTitle": "Update recommended",
  "dashboard.staleDocumentsAlert":
    "You have {count} document(s) to review after recent profile changes.",
  "dashboard.staleApplicationsAlert":
    "You have {count} application(s) to refresh before opening the job posting.",
  "dashboard.staleBothAlert":
    "You have {docs} document(s) and {apps} application(s) to review after your latest changes.",
  "dashboard.reviewDocuments": "Review documents",
  "dashboard.reviewApplications": "Review applications",

  // Profile page
  "profile.kicker": "Professional profile",
  "profile.title": "Your profile & preferences",
  "profile.subtitle":
    "Manage your confirmed details, job preferences, and local resumes.",
  "profile.emptyTitle": "You haven't set up your profile yet",
  "profile.emptyBody":
    "Import your resume or create your profile step by step to unlock matching and tailored documents.",
  "profile.startOnboarding": "Start onboarding",
  "profile.basicInfoHeading": "Core details",
  "profile.saveProfile": "Save profile",
  "profile.preferencesHeading": "Job preferences",
  "profile.savePreferences": "Save preferences",
  "profile.refreshMatches": "Refresh matches",
  "profile.resumesHeading": "Saved resumes",
  "profile.importResume": "Import another resume",
  "profile.privacyHeading": "Privacy & data control",
  "profile.exportData": "Export profile (JSON)",
  "profile.deleteProfile": "Delete profile",

  // Settings & Advanced Diagnostics
  "settings.kicker": "Preferences & security",
  "settings.title": "Settings",
  "settings.subtitle":
    "Protect your local workspace, manage encrypted backups, updates, and your license.",
  "settings.securityHeading": "Security & encryption",
  "settings.securityEncryptedValue": "Local & encrypted",
  "settings.statusLabel": "Status",
  "settings.statusUnlocked": "Unlocked",
  "settings.statusLocked": "Locked",
  "settings.modeLabel": "Access mode",
  "settings.modePassphrase": "Passphrase",
  "settings.modeAutoKey": "Automatic local key",
  "settings.recoveryLabel": "Recovery",
  "settings.recoveryNone": "No cloud recovery",
  "settings.lockButton": "Lock local data",
  "settings.passphraseHeading": "Passphrase",
  "settings.passphraseSetupTitle": "Set up passphrase",
  "settings.passphraseRotateTitle": "Change passphrase",
  "settings.backupsHeading": "Encrypted backups",
  "settings.exportBackupHeading": "Export encrypted backup (.jobnbackup)",
  "settings.restoreBackupHeading": "Restore encrypted backup (.jobnbackup)",
  "settings.updatesHeading": "Updates",
  "settings.checkUpdates": "Check for updates",
  "settings.createPreUpdateBackup": "Create pre-update backup",
  "settings.licenseHeading": "License & options",
  "settings.openLicensing": "Manage license",
  "settings.dangerZoneHeading": "Wipe local data",
  "settings.diagnosticsTitle": "Advanced diagnostics",
  "settings.diagnosticsSummary":
    "Local paths, encryption engine, migration status, and browser extension pairing.",
  "settings.diagnosticsDataDirTitle": "Active data directory",
  "settings.diagnosticsEncryptionTitle": "Encryption & migrations",
  "settings.diagnosticsExtensionTitle": "Browser extension pairing",
  "settings.diagnosticsLocalAiTitle": "Local AI guardrails",
};

export const MESSAGES: Record<Locale, Record<MessageKey, string>> = {
  es: ES_MESSAGES,
  en: EN_MESSAGES,
};

export function translate(
  locale: Locale,
  key: MessageKey,
  params?: Record<string, string | number>,
): string {
  const template = MESSAGES[locale][key];
  if (!params) return template;
  return template.replace(/\{([a-zA-Z0-9_]+)\}/g, (match, token: string) => {
    if (Object.prototype.hasOwnProperty.call(params, token)) {
      return String(params[token]);
    }
    return match;
  });
}
