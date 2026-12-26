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
  "profile.loadingTitle": "Cargando tu perfil…",
  "profile.loadingBody": "Estamos conectando con tu espacio local cifrado.",
  "profile.loadingProgress": "Cargando perfil local",
  "profile.busyProgress": "Procesando solicitud local",
  "profile.errorPrefix": "No se pudo continuar.",
  "profile.backendUnavailable": "No se pudo conectar con el servicio local.",
  "profile.unexpectedError": "Ocurrió un error inesperado.",
  "profile.emptyTitle": "Todavía no has configurado tu perfil",
  "profile.emptyBody":
    "Importa tu currículum o crea tu perfil paso a paso para activar coincidencias y documentos.",
  "profile.startOnboarding": "Comenzar configuración",
  "profile.basicInfoHeading": "Datos principales",
  "profile.basicInfoIntro":
    "JOBN usa este perfil confirmado para tus coincidencias y documentos. Puedes corregirlo cuando quieras.",
  "profile.fieldName": "Nombre completo",
  "profile.fieldEmail": "Correo electrónico",
  "profile.fieldPhone": "Teléfono",
  "profile.fieldLocation": "Ubicación",
  "profile.fieldHeadline": "Titular profesional",
  "profile.fieldSummary": "Resumen",
  "profile.fieldTechnicalSkills": "Habilidades técnicas · una por línea",
  "profile.fieldNontechnicalSkills": "Otras habilidades · una por línea",
  "profile.fieldLinks": "Enlaces profesionales · uno por línea",
  "profile.saveProfile": "Guardar perfil",
  "profile.preferencesHeading": "Preferencias de empleo",
  "profile.preferencesIntro":
    "Ajusta los roles, ubicaciones, modalidad o salario mínimo que buscas. Al guardar, JOBN actualizará tus coincidencias.",
  "profile.prefRoles": "Roles objetivo",
  "profile.prefCountries": "Países",
  "profile.prefCities": "Ciudades",
  "profile.prefMinSalary": "Salario mínimo opcional",
  "profile.prefCurrency": "Moneda",
  "profile.prefWorkplaceLegend": "Modalidad",
  "profile.modeRemote": "Remoto",
  "profile.modeHybrid": "Híbrido",
  "profile.modeOnsite": "Presencial",
  "profile.prefExcludedEmployers": "Empresas que no quieres ver",
  "profile.savePreferences": "Guardar preferencias",
  "profile.refreshMatches": "Actualizar coincidencias",
  "profile.experienceSummaryTitle": "Experiencia guardada",
  "profile.experienceSummaryCount":
    "{count} puesto(s) estructurado(s) disponibles para coincidencias y documentos.",
  "profile.resumesHeading": "Currículums guardados",
  "profile.resumesCount": "{count} archivo(s) cifrado(s) guardados localmente.",
  "profile.resumesEmpty": "Todavía no has importado ningún currículum.",
  "profile.resumeActiveBadge": "Activo",
  "profile.resumePreviewSummary": "Ver texto extraído",
  "profile.resumeFileLabel": "Añadir otro CV (PDF o DOCX)",
  "profile.resumeInvalidFile": "Selecciona un archivo PDF o DOCX válido.",
  "profile.importResume": "Importar otro CV",
  "profile.privacyHeading": "Privacidad y control de datos",
  "profile.privacyIntro":
    "Tus datos permanecen cifrados en este equipo. Puedes exportar una copia en JSON o eliminar tu perfil cuando quieras.",
  "profile.exportData": "Exportar perfil (JSON)",
  "profile.deleteProfile": "Eliminar perfil",
  "profile.deleteConfirm":
    "¿Eliminar definitivamente tu perfil y todos sus datos asociados?",
  "profile.noticeProfileSaved":
    "Perfil actualizado. JOBN revisará la vigencia de los documentos y candidaturas relacionados.",
  "profile.noticePrefsSavedRefreshed":
    "Preferencias guardadas y coincidencias recalculadas.",
  "profile.noticePrefsSaved":
    "Preferencias guardadas. JOBN las usará al calcular coincidencias.",
  "profile.noticeMatchesRefreshed":
    "Coincidencias actualizadas con tu perfil y preferencias actuales.",
  "profile.noticeResumeImported": "Currículum guardado cifrado en este equipo.",
  "profile.noticeExported": "Copia JSON descargada. Guárdala en un lugar seguro.",
  "profile.noticeDeleted": "Perfil y datos asociados eliminados.",
  "profile.noticeUnlocked": "Datos locales desbloqueados.",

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
  "profile.loadingTitle": "Loading your profile…",
  "profile.loadingBody": "Connecting to your encrypted local workspace.",
  "profile.loadingProgress": "Loading local profile",
  "profile.busyProgress": "Processing local request",
  "profile.errorPrefix": "Could not continue.",
  "profile.backendUnavailable": "Local service is unavailable.",
  "profile.unexpectedError": "An unexpected error occurred.",
  "profile.emptyTitle": "You haven't set up your profile yet",
  "profile.emptyBody":
    "Import your resume or create your profile step by step to unlock matching and tailored documents.",
  "profile.startOnboarding": "Start onboarding",
  "profile.basicInfoHeading": "Core details",
  "profile.basicInfoIntro":
    "JOBN uses this confirmed profile for matches and documents. You can update it anytime.",
  "profile.fieldName": "Full name",
  "profile.fieldEmail": "Email",
  "profile.fieldPhone": "Phone",
  "profile.fieldLocation": "Location",
  "profile.fieldHeadline": "Professional headline",
  "profile.fieldSummary": "Summary",
  "profile.fieldTechnicalSkills": "Technical skills · one per line",
  "profile.fieldNontechnicalSkills": "Other skills · one per line",
  "profile.fieldLinks": "Professional links · one per line",
  "profile.saveProfile": "Save profile",
  "profile.preferencesHeading": "Job preferences",
  "profile.preferencesIntro":
    "Adjust target roles, locations, work mode, or minimum salary. Saving updates your matches.",
  "profile.prefRoles": "Target roles",
  "profile.prefCountries": "Countries",
  "profile.prefCities": "Cities",
  "profile.prefMinSalary": "Optional minimum salary",
  "profile.prefCurrency": "Currency",
  "profile.prefWorkplaceLegend": "Work mode",
  "profile.modeRemote": "Remote",
  "profile.modeHybrid": "Hybrid",
  "profile.modeOnsite": "On-site",
  "profile.prefExcludedEmployers": "Excluded employers",
  "profile.savePreferences": "Save preferences",
  "profile.refreshMatches": "Refresh matches",
  "profile.experienceSummaryTitle": "Saved experience",
  "profile.experienceSummaryCount":
    "{count} structured role(s) available for matches and documents.",
  "profile.resumesHeading": "Saved resumes",
  "profile.resumesCount": "{count} encrypted file(s) saved locally.",
  "profile.resumesEmpty": "No resumes imported yet.",
  "profile.resumeActiveBadge": "Active",
  "profile.resumePreviewSummary": "View extracted text",
  "profile.resumeFileLabel": "Add another resume (PDF or DOCX)",
  "profile.resumeInvalidFile": "Select a valid PDF or DOCX file.",
  "profile.importResume": "Import another resume",
  "profile.privacyHeading": "Privacy & data control",
  "profile.privacyIntro":
    "Your data stays encrypted on this device. You can export a JSON copy or delete your profile anytime.",
  "profile.exportData": "Export profile (JSON)",
  "profile.deleteProfile": "Delete profile",
  "profile.deleteConfirm":
    "Permanently delete your profile and all associated data?",
  "profile.noticeProfileSaved":
    "Profile updated. JOBN will review related documents and applications for freshness.",
  "profile.noticePrefsSavedRefreshed":
    "Preferences saved and matches refreshed.",
  "profile.noticePrefsSaved":
    "Preferences saved. JOBN will use them when calculating matches.",
  "profile.noticeMatchesRefreshed":
    "Matches refreshed using your current profile and preferences.",
  "profile.noticeResumeImported": "Resume saved encrypted on this device.",
  "profile.noticeExported": "JSON export downloaded. Store it safely.",
  "profile.noticeDeleted": "Profile and associated data deleted.",
  "profile.noticeUnlocked": "Local data unlocked.",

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
