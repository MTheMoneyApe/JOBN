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
  "dashboard.openApplications": "Abrir candidaturas",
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
    "Motor local detectado; puedes descargar un modelo desde Motor IA cuando quieras.",
  "dashboard.privacyLocalLine":
    "Tus datos permanecen cifrados en este equipo y nunca salen sin tu permiso.",
  "dashboard.humanControlLine":
    "JOBN prepara cada paso, pero nunca envía candidaturas sin tu aprobación.",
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
  "dashboard.cardsAriaLabel": "Resumen principal del espacio de trabajo",
  "dashboard.startingKicker": "Arranque local",
  "dashboard.startingBody": "Estamos conectando con tu espacio local cifrado.",
  "dashboard.errorPrefix": "No se pudo continuar.",
  "dashboard.backendUnavailable": "Servicio local no disponible.",
  "dashboard.unexpectedError": "Error inesperado.",
  "dashboard.busyProgress": "Procesando solicitud local",
  "dashboard.noticeLocked": "Datos locales bloqueados.",
  "dashboard.noticeUnlocked": "Datos locales desbloqueados.",
  "dashboard.matchPrepareDocs": "Preparar documentos",
  "dashboard.matchEligible": "Elegible",
  "dashboard.matchBlocked": "No elegible por una restricción",
  "dashboard.matchNeedsReview": "Requiere revisión",

  // Onboarding wizard
  "onboarding.stepResume": "Currículum",
  "onboarding.stepReview": "Revisar perfil",
  "onboarding.stepPreferences": "Qué buscas",
  "onboarding.progressAria": "Progreso de configuración",
  "onboarding.progressLabel": "Configuración: paso {step} de {total}",
  "onboarding.step1Kicker": "Paso 1 · Empieza con lo que ya tienes",
  "onboarding.step1Title": "Sube tu CV. JOBN rellena el resto.",
  "onboarding.step1Body":
    "PDF o DOCX, máximo 10 MB. Primero lo analizamos en tu equipo; no creamos ningún perfil hasta que revises el borrador.",
  "onboarding.step1FileLabel": "Tu currículum",
  "onboarding.step1Submit": "Analizar mi CV",
  "onboarding.step1Manual": "No tengo CV · Rellenar manualmente",
  "onboarding.step2Kicker": "Paso 2 · Revisión humana",
  "onboarding.step2Title": "Esto es lo que JOBN entendió de tu perfil",
  "onboarding.step2Body":
    "Corrige cualquier dato antes de guardarlo. Los campos marcados como “Detectado del CV” tienen evidencia directa en el archivo.",
  "onboarding.fileAnalyzed": "Archivo analizado: {file}",
  "onboarding.detectedFromCv": "Detectado del CV",
  "onboarding.detectedFromCvLines": "Detectados del CV · uno por línea",
  "onboarding.detectedFromCvSkills": "Detectadas del CV · una por línea",
  "onboarding.experienceHeading": "Experiencia detectada",
  "onboarding.experienceEmpty":
    "No se detectó experiencia estructurada. Puedes continuar y completarla más adelante.",
  "onboarding.workRole": "Cargo",
  "onboarding.workEmployer": "Empresa",
  "onboarding.workStart": "Desde",
  "onboarding.workEnd": "Hasta",
  "onboarding.workLocation": "Ubicación del puesto",
  "onboarding.workDescription": "Descripción detectada",
  "onboarding.educationHeading": "Formación detectada",
  "onboarding.educationEmpty": "No se detectó formación estructurada.",
  "onboarding.eduCredential": "Titulación",
  "onboarding.eduInstitution": "Institución",
  "onboarding.languagesHeading": "Idiomas detectados",
  "onboarding.languagesEmpty": "No se detectaron idiomas estructurados.",
  "onboarding.langName": "Idioma",
  "onboarding.langLevel": "Nivel",
  "onboarding.langBasic": "Básico",
  "onboarding.langConversational": "Conversacional",
  "onboarding.langProfessional": "Profesional",
  "onboarding.langNative": "Nativo",
  "onboarding.confirmSave": "Confirmar y guardar perfil",
  "onboarding.uploadAnother": "Subir otro CV",
  "onboarding.step3Kicker": "Paso 3 · Solo lo que el CV no sabe",
  "onboarding.step3Title": "¿Qué estás buscando?",
  "onboarding.step3Body":
    "Estas preferencias vienen de ti, no del CV. Puedes cambiarlas más adelante en Perfil.",
  "onboarding.finishSetup": "Terminar configuración",
  "onboarding.noticeDraftReady":
    "JOBN preparó un borrador local. Revísalo antes de guardar nada.",
  "onboarding.noticeManualMode": "Modo manual. Solo guardaremos lo que confirmes.",
  "onboarding.noticeProfileWithCv": "Perfil confirmado y CV guardado cifrado en este equipo.",
  "onboarding.noticeProfileManual": "Perfil manual guardado cifrado en este equipo.",
  "onboarding.noticeSetupComplete": "Configuración lista. Tu panel principal ya está preparado.",
  "onboarding.errorInvalidCv": "Selecciona un PDF o DOCX válido.",
  "onboarding.errorWrongPassphrase": "Frase de acceso incorrecta o ausente.",

  // Local AI Panel (mounted in /agent)
  "localAi.title": "Motor de IA local",
  "localAi.intro":
    "JOBN ejecuta modelos en tu equipo cuando los descargas. Si no hay modelos activos, el modo seguro sin IA sigue funcionando con total privacidad.",
  "localAi.loading": "Consultando el estado de la IA local",
  "localAi.engineLabel": "Motor local",
  "localAi.engineDetected": "Detectado",
  "localAi.engineNotDetected": "No detectado",
  "localAi.memoryLabel": "Memoria disponible",
  "localAi.memoryValue": "{available} GiB libres / {total} GiB",
  "localAi.profileLabel": "Modo recomendado",
  "localAi.profileSafe": "Modo seguro sin IA",
  "localAi.profileCompatible": "Compatible con 8 GB de RAM",
  "localAi.explainSafe":
    "La memoria disponible es justa para modelos locales. JOBN sigue funcionando en modo seguro para extraer datos, calcular coincidencias y redactar documentos.",
  "localAi.explainCompatible":
    "Optimizado para equipos de 8 GB de RAM: carga un modelo a la vez y solo descarga cuando tú lo pides.",
  "localAi.fallbackAlways":
    "El modo seguro sin IA sigue disponible siempre, incluso si el motor local está detenido.",
  "localAi.installHeading": "Instalar el motor local en este equipo",
  "localAi.installDownloadLabel": "Descarga oficial:",
  "localAi.installStep1": "Abre el sitio oficial e instala el motor local en este equipo.",
  "localAi.installStep2":
    "Inicia el motor en modo solo local en tu equipo (sin acceso externo).",
  "localAi.installStep3":
    "Vuelve a JOBN y pulsa Descargar en los asistentes que quieras activar. JOBN nunca descarga modelos automáticamente.",
  "localAi.installStep4":
    "Si prefieres no instalarlo, JOBN sigue funcionando por completo en modo seguro sin IA.",
  "localAi.installControlNote":
    "JOBN nunca ejecuta instaladores ni descarga modelos por su cuenta. Cada descarga requiere tu clic explícito.",
  "localAi.roleWriting": "Asistente de redacción local",
  "localAi.roleSemantic": "Búsqueda semántica local",
  "localAi.roleOther": "Asistente local",
  "localAi.modelInstalled": "Instalado",
  "localAi.modelNotInstalled": "No instalado",
  "localAi.downloadButton": "Descargar",
  "localAi.startingButton": "Iniciando…",
  "localAi.activeInMemory": "En uso ahora: {models}",
  "localAi.pullHeading": "Descargando {model}: {state}",
  "localAi.pullPreparing": "Preparando…",
  "localAi.pullCancel": "Cancelar descarga",
  "localAi.pullStateQueued": "En cola",
  "localAi.pullStatePulling": "Descargando",
  "localAi.pullStateSucceeded": "Completada",
  "localAi.pullStateFailed": "Error",
  "localAi.pullStateCancelled": "Cancelada",
  "localAi.errorStatus": "No se pudo leer el estado de la IA local.",
  "localAi.errorPullProgress": "No se pudo consultar el progreso de descarga.",
  "localAi.errorStartPull": "No se pudo iniciar la descarga.",
  "localAi.errorCancelPull": "No se pudo cancelar la descarga.",

  // Career Agent & AI Engine (/agent)
  "agent.runtimeAi": "IA local",
  "agent.runtimeSafe": "Modo seguro sin IA",
  "agent.privacyNotice":
    "Tus conversaciones y recuerdos permanecen cifrados en este equipo y nunca se envían a la nube.",
  "agent.humanBoundary":
    "JOBN solo usa evidencia local confirmada. Nunca inventa habilidades ni envía candidaturas por ti.",
  "agent.fallbackNotice":
    "La IA local no estuvo disponible en este momento. JOBN respondió en modo seguro usando tus datos confirmados.",
  "agent.statusReadyHint":
    "IA local lista en tu equipo. Su uso es opcional y nunca descarga modelos sin tu permiso.",
  "agent.statusSafeHint":
    "Modo seguro sin IA activo. Puedes conversar con tus datos confirmados o activar modelos locales abajo.",
  "agent.useLocalAiLabel": "Usar IA local si está disponible",
  "agent.memoryPrivacyHint":
    "Estos recuerdos se guardan cifrados solo en este equipo. Puedes editarlos o borrarlos cuando quieras.",
  "agent.memoryUpdated": "Memoria actualizada cifrada en este equipo.",
  "agent.memorySaved": "Memoria guardada cifrada en este equipo.",
  "agent.engineSectionKicker": "Motor de IA",
  "agent.engineSectionIntro":
    "Gestiona el motor local de IA y descarga los asistentes opcionales para redacción y búsqueda semántica.",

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
  "settings.securityEncryptedLabel": "Cifrado",
  "settings.securityEncryptedValue": "Local y cifrado",
  "settings.statusLabel": "Estado",
  "settings.statusUnlocked": "Desbloqueado",
  "settings.statusLocked": "Bloqueado",
  "settings.modeLabel": "Modo de acceso",
  "settings.modePassphrase": "Frase de acceso",
  "settings.modeAutoKey": "Clave local automática",
  "settings.recoveryLabel": "Recuperación",
  "settings.recoveryNone": "Sin recuperación en la nube",
  "settings.noRecoveryStrong": "Sin recuperación en la nube.",
  "settings.noRecoveryBody":
    "JOBN no guarda tu frase de acceso ni puede restablecerla. Si la olvidas, solo una copia de seguridad .jobnbackup y su frase pueden recuperar tus datos.",
  "settings.lockButton": "Bloquear datos locales",
  "settings.passphraseHeading": "Frase de acceso",
  "settings.passphraseSetupTitle": "Configurar frase de acceso",
  "settings.passphraseSetupBody":
    "Sustituye la clave automática por una frase tuya. JOBN protege tu clave localmente y nunca guarda tu frase de acceso en disco.",
  "settings.passphraseNewLabel": "Nueva frase de acceso",
  "settings.passphraseConfirmLabel": "Confirmar frase de acceso",
  "settings.passphraseActivateBtn": "Activar frase de acceso",
  "settings.passphraseRotateTitle": "Cambiar frase de acceso",
  "settings.passphraseRotateBody":
    "Vuelve a cifrar tu espacio local y comprueba la nueva frase antes de descartar la anterior.",
  "settings.passphraseCurrentLabel": "Frase actual",
  "settings.passphraseConfirmNewLabel": "Confirmar nueva frase",
  "settings.passphraseRotateBtn": "Cambiar frase de acceso",
  "settings.backupsHeading": "Copias de seguridad cifradas",
  "settings.exportBackupHeading": "Exportar copia de seguridad (.jobnbackup)",
  "settings.exportBackupBody":
    "La copia se cifra con una frase independiente y se verifica su integridad. Guárdala fuera de este equipo si lo necesitas.",
  "settings.backupPassphraseLabel": "Frase de la copia",
  "settings.backupPassphraseConfirmLabel": "Confirmar frase de la copia",
  "settings.exportBackupBtn": "Descargar copia cifrada",
  "settings.restoreBackupHeading": "Restaurar copia de seguridad (.jobnbackup)",
  "settings.restoreBackupBody":
    "JOBN verifica la frase y la integridad del archivo antes de reemplazar tus datos actuales.",
  "settings.restoreFileLabel": "Archivo de copia (.jobnbackup)",
  "settings.restoreWorkspacePassphraseLabel":
    "Frase del espacio (si la copia usa frase de acceso)",
  "settings.restoreConfirmLabel": "Confirmo que quiero sustituir el espacio local actual",
  "settings.restoreBackupBtn": "Restaurar copia",
  "settings.updatesHeading": "Actualizaciones",
  "settings.updatesIntro":
    "JOBN nunca reinicia en silencio ni instala actualizaciones sin tu confirmación. Puedes crear una copia de seguridad antes de actualizar.",
  "settings.appVersionLabel": "Versión de la aplicación",
  "settings.updaterLabel": "Actualizador",
  "settings.updaterConfigured": "Configurado · requiere tu confirmación",
  "settings.updaterNotConfigured": "No configurado",
  "settings.checkUpdates": "Buscar actualizaciones",
  "settings.createPreUpdateBackup": "Crear copia previa",
  "settings.unlockForBackup":
    "Desbloquea tus datos locales para crear una copia previa a una actualización.",
  "settings.snapshotsCount": "{count} copia(s) previa(s) guardada(s) en este equipo.",
  "settings.snapshotsEmpty": "Todavía no hay copias previas a una actualización.",
  "settings.updateAvailable": "Actualización {version} disponible",
  "settings.updateVerifiedSuffix": " con firma verificada",
  "settings.updateConfirmInstall":
    "Confirmo que quiero instalar esta actualización verificada",
  "settings.updateInstallBtn": "Instalar actualización",
  "settings.licenseHeading": "Licencia y opciones",
  "settings.licenseBody":
    "El uso básico de JOBN es gratuito y no requiere wallet. La licencia Personal 1.x es un pago único con verificación sin conexión. Los servicios cloud opcionales funcionan con tus propias claves o créditos prepago, separados de esta licencia.",
  "settings.openLicensing": "Gestionar licencia",
  "settings.dangerZoneHeading": "Borrar datos locales",
  "settings.dangerZoneBody":
    "Elimina tus datos cifrados y la clave local de este equipo. Esta acción no se puede deshacer.",
  "settings.dangerConfirmLabel":
    "Confirmo que quiero borrar todos los datos locales de JOBN",
  "settings.dangerWipeBtn": "Borrar datos locales",
  "settings.noticePreUpdateBackup": "Copia previa a la actualización creada y verificada.",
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
  "dashboard.greeting": "Hello, {name}.",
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
  "dashboard.openApplications": "Open applications",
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
    "Local engine detected; you can download a model in AI Engine whenever you want.",
  "dashboard.privacyLocalLine":
    "Your data stays encrypted on this device and never leaves without your consent.",
  "dashboard.humanControlLine":
    "JOBN prepares each step, and never submits applications without your approval.",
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
  "dashboard.cardsAriaLabel": "Primary workspace overview",
  "dashboard.startingKicker": "Local startup",
  "dashboard.startingBody": "Connecting to your encrypted local workspace.",
  "dashboard.errorPrefix": "Could not continue.",
  "dashboard.backendUnavailable": "Local service is unavailable.",
  "dashboard.unexpectedError": "Unexpected error.",
  "dashboard.busyProgress": "Processing local request",
  "dashboard.noticeLocked": "Local data locked.",
  "dashboard.noticeUnlocked": "Local data unlocked.",
  "dashboard.matchPrepareDocs": "Prepare documents",
  "dashboard.matchEligible": "Eligible",
  "dashboard.matchBlocked": "Not eligible due to a requirement",
  "dashboard.matchNeedsReview": "Needs review",

  // Onboarding wizard
  "onboarding.stepResume": "Resume",
  "onboarding.stepReview": "Review profile",
  "onboarding.stepPreferences": "Job preferences",
  "onboarding.progressAria": "Setup progress",
  "onboarding.progressLabel": "Setup: step {step} of {total}",
  "onboarding.step1Kicker": "Step 1 · Start with what you have",
  "onboarding.step1Title": "Upload your CV. JOBN fills the rest.",
  "onboarding.step1Body":
    "PDF or DOCX, up to 10 MB. We analyze it locally on your device first; nothing is saved until you review the draft.",
  "onboarding.step1FileLabel": "Your resume",
  "onboarding.step1Submit": "Analyze my CV",
  "onboarding.step1Manual": "I don't have a CV · Fill manually",
  "onboarding.step2Kicker": "Step 2 · Human review",
  "onboarding.step2Title": "Here is what JOBN found in your profile",
  "onboarding.step2Body":
    "Edit any detail before saving. Fields marked “Detected from CV” have direct evidence in your file.",
  "onboarding.fileAnalyzed": "Analyzed file: {file}",
  "onboarding.detectedFromCv": "Detected from CV",
  "onboarding.detectedFromCvLines": "Detected from CV · one per line",
  "onboarding.detectedFromCvSkills": "Detected from CV · one per line",
  "onboarding.experienceHeading": "Detected experience",
  "onboarding.experienceEmpty":
    "No structured work experience detected. You can continue and add it later.",
  "onboarding.workRole": "Role",
  "onboarding.workEmployer": "Company",
  "onboarding.workStart": "From",
  "onboarding.workEnd": "To",
  "onboarding.workLocation": "Role location",
  "onboarding.workDescription": "Detected description",
  "onboarding.educationHeading": "Detected education",
  "onboarding.educationEmpty": "No structured education detected.",
  "onboarding.eduCredential": "Degree or credential",
  "onboarding.eduInstitution": "Institution",
  "onboarding.languagesHeading": "Detected languages",
  "onboarding.languagesEmpty": "No structured languages detected.",
  "onboarding.langName": "Language",
  "onboarding.langLevel": "Proficiency",
  "onboarding.langBasic": "Basic",
  "onboarding.langConversational": "Conversational",
  "onboarding.langProfessional": "Professional",
  "onboarding.langNative": "Native",
  "onboarding.confirmSave": "Confirm and save profile",
  "onboarding.uploadAnother": "Upload another CV",
  "onboarding.step3Kicker": "Step 3 · What your CV cannot say",
  "onboarding.step3Title": "What are you looking for?",
  "onboarding.step3Body":
    "These preferences come from you, not from your resume. You can update them anytime in Profile.",
  "onboarding.finishSetup": "Finish setup",
  "onboarding.noticeDraftReady":
    "JOBN prepared a local draft. Review it before saving.",
  "onboarding.noticeManualMode": "Manual mode. We will only save what you confirm.",
  "onboarding.noticeProfileWithCv": "Profile confirmed and resume saved encrypted on this device.",
  "onboarding.noticeProfileManual": "Manual profile saved encrypted on this device.",
  "onboarding.noticeSetupComplete": "Setup complete. Your workspace is ready.",
  "onboarding.errorInvalidCv": "Select a valid PDF or DOCX file.",
  "onboarding.errorWrongPassphrase": "Incorrect or missing passphrase.",

  // Local AI Panel (mounted in /agent)
  "localAi.title": "Local AI Engine",
  "localAi.intro":
    "JOBN runs models on your device when you download them. Without active models, safe mode without AI keeps working privately.",
  "localAi.loading": "Checking local AI status",
  "localAi.engineLabel": "Local engine",
  "localAi.engineDetected": "Detected",
  "localAi.engineNotDetected": "Not detected",
  "localAi.memoryLabel": "Available memory",
  "localAi.memoryValue": "{available} GiB free / {total} GiB",
  "localAi.profileLabel": "Recommended mode",
  "localAi.profileSafe": "Safe mode without AI",
  "localAi.profileCompatible": "8 GB RAM compatible",
  "localAi.explainSafe":
    "Available memory is tight for local models. JOBN continues working in safe mode for extraction, matching, and document drafting.",
  "localAi.explainCompatible":
    "Optimized for 8 GB RAM devices: loads one model at a time and only downloads when you ask.",
  "localAi.fallbackAlways":
    "Safe mode without AI always stays available, even if the local engine is stopped.",
  "localAi.installHeading": "Install the local engine on this device",
  "localAi.installDownloadLabel": "Official download:",
  "localAi.installStep1": "Open the official site and install the local engine on this device.",
  "localAi.installStep2":
    "Start the engine in local-only mode on your device (no external access).",
  "localAi.installStep3":
    "Return to JOBN and click Download on any assistant you want to enable. JOBN never downloads models automatically.",
  "localAi.installStep4":
    "If you prefer not to install it, JOBN still works completely in safe mode without AI.",
  "localAi.installControlNote":
    "JOBN never runs installers or downloads models on its own. Every download requires your explicit click.",
  "localAi.roleWriting": "Local writing assistant",
  "localAi.roleSemantic": "Local semantic search",
  "localAi.roleOther": "Local assistant",
  "localAi.modelInstalled": "Installed",
  "localAi.modelNotInstalled": "Not installed",
  "localAi.downloadButton": "Download",
  "localAi.startingButton": "Starting…",
  "localAi.activeInMemory": "Active now: {models}",
  "localAi.pullHeading": "Downloading {model}: {state}",
  "localAi.pullPreparing": "Preparing…",
  "localAi.pullCancel": "Cancel download",
  "localAi.pullStateQueued": "Queued",
  "localAi.pullStatePulling": "Downloading",
  "localAi.pullStateSucceeded": "Completed",
  "localAi.pullStateFailed": "Failed",
  "localAi.pullStateCancelled": "Cancelled",
  "localAi.errorStatus": "Could not read local AI status.",
  "localAi.errorPullProgress": "Could not check download progress.",
  "localAi.errorStartPull": "Could not start the download.",
  "localAi.errorCancelPull": "Could not cancel the download.",

  // Career Agent & AI Engine (/agent)
  "agent.runtimeAi": "Local AI",
  "agent.runtimeSafe": "Safe mode without AI",
  "agent.privacyNotice":
    "Your conversations and memories stay encrypted on this device and are never sent to the cloud.",
  "agent.humanBoundary":
    "JOBN only uses confirmed local evidence. It never fabricates skills or submits applications for you.",
  "agent.fallbackNotice":
    "Local AI was unavailable right now. JOBN replied in safe mode using your confirmed data.",
  "agent.statusReadyHint":
    "Local AI is ready on your device. Usage is optional and models are never downloaded without your consent.",
  "agent.statusSafeHint":
    "Safe mode without AI is active. You can chat using your confirmed data or download local models below.",
  "agent.useLocalAiLabel": "Use local AI when available",
  "agent.memoryPrivacyHint":
    "These memories are stored encrypted only on this device. You can edit or delete them anytime.",
  "agent.memoryUpdated": "Memory updated encrypted on this device.",
  "agent.memorySaved": "Memory saved encrypted on this device.",
  "agent.engineSectionKicker": "AI Engine",
  "agent.engineSectionIntro":
    "Manage your local AI engine and download optional assistants for writing and semantic search.",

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
  "settings.securityEncryptedLabel": "Encryption",
  "settings.securityEncryptedValue": "Local & encrypted",
  "settings.statusLabel": "Status",
  "settings.statusUnlocked": "Unlocked",
  "settings.statusLocked": "Locked",
  "settings.modeLabel": "Access mode",
  "settings.modePassphrase": "Passphrase",
  "settings.modeAutoKey": "Automatic local key",
  "settings.recoveryLabel": "Recovery",
  "settings.recoveryNone": "No cloud recovery",
  "settings.noRecoveryStrong": "No cloud recovery.",
  "settings.noRecoveryBody":
    "JOBN does not store your passphrase and cannot reset it. If you forget it, only a .jobnbackup file and its passphrase can recover your workspace.",
  "settings.lockButton": "Lock local data",
  "settings.passphraseHeading": "Passphrase",
  "settings.passphraseSetupTitle": "Set up passphrase",
  "settings.passphraseSetupBody":
    "Replace the automatic local key with your own passphrase. JOBN protects your key locally and never writes your passphrase to disk.",
  "settings.passphraseNewLabel": "New passphrase",
  "settings.passphraseConfirmLabel": "Confirm passphrase",
  "settings.passphraseActivateBtn": "Enable passphrase",
  "settings.passphraseRotateTitle": "Change passphrase",
  "settings.passphraseRotateBody":
    "Re-encrypt your local workspace and verify the new passphrase before discarding the previous one.",
  "settings.passphraseCurrentLabel": "Current passphrase",
  "settings.passphraseConfirmNewLabel": "Confirm new passphrase",
  "settings.passphraseRotateBtn": "Change passphrase",
  "settings.backupsHeading": "Encrypted backups",
  "settings.exportBackupHeading": "Export encrypted backup (.jobnbackup)",
  "settings.exportBackupBody":
    "The backup is encrypted with an independent passphrase and verified for integrity. Store a copy safely outside this device if needed.",
  "settings.backupPassphraseLabel": "Backup passphrase",
  "settings.backupPassphraseConfirmLabel": "Confirm backup passphrase",
  "settings.exportBackupBtn": "Download encrypted backup",
  "settings.restoreBackupHeading": "Restore encrypted backup (.jobnbackup)",
  "settings.restoreBackupBody":
    "JOBN validates the passphrase and file integrity before replacing your current workspace.",
  "settings.restoreFileLabel": "Backup file (.jobnbackup)",
  "settings.restoreWorkspacePassphraseLabel":
    "Workspace passphrase (if the backup uses a passphrase)",
  "settings.restoreConfirmLabel": "I confirm I want to replace my current local workspace",
  "settings.restoreBackupBtn": "Restore backup",
  "settings.updatesHeading": "Updates",
  "settings.updatesIntro":
    "JOBN never restarts silently or installs updates without your confirmation. You can create a backup before updating.",
  "settings.appVersionLabel": "App version",
  "settings.updaterLabel": "Updater",
  "settings.updaterConfigured": "Configured · requires your confirmation",
  "settings.updaterNotConfigured": "Not configured",
  "settings.checkUpdates": "Check for updates",
  "settings.createPreUpdateBackup": "Create pre-update backup",
  "settings.unlockForBackup":
    "Unlock your local workspace to create a pre-update backup.",
  "settings.snapshotsCount": "{count} pre-update backup(s) stored on this device.",
  "settings.snapshotsEmpty": "No pre-update backups yet.",
  "settings.updateAvailable": "Update {version} available",
  "settings.updateVerifiedSuffix": " with verified signature",
  "settings.updateConfirmInstall":
    "I confirm I want to install this verified update",
  "settings.updateInstallBtn": "Install update",
  "settings.licenseHeading": "License & options",
  "settings.licenseBody":
    "Basic JOBN usage is free and never requires a wallet. Personal 1.x is a one-time license verified offline. Optional cloud services use your own keys or prepaid credits, separate from this license.",
  "settings.openLicensing": "Manage license",
  "settings.dangerZoneHeading": "Wipe local data",
  "settings.dangerZoneBody":
    "Deletes your encrypted workspace and local key material from this device. This action cannot be undone.",
  "settings.dangerConfirmLabel":
    "I confirm I want to delete all local JOBN data",
  "settings.dangerWipeBtn": "Wipe local data",
  "settings.noticePreUpdateBackup": "Pre-update backup created and verified.",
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
