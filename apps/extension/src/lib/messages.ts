export const REASON_MESSAGES: Record<string, string> = {
  profile_field: "Dato de tu perfil. Revísalo antes de rellenar.",
  confirmed_fact: "Dato confirmado de tu bóveda de hechos. Revísalo antes de rellenar.",
  package_answer: "Respuesta de tu paquete aprobado. Cópiala o rellénala solo tras confirmarla.",
  checkbox_rule_auto: "Respuesta guardada en tu regla Auto. Revísala en el formulario.",
  checkbox_rule_ask_first: "Respuesta guardada en tu regla de casillas. Confírmala antes de rellenar.",
  checkbox_rule_manual: "Tu regla de casillas mantiene este campo como manual. Respóndelo tú.",
  sensitive_field_manual: "Pregunta sensible o con consecuencias. Respóndela tú; JOBN no rellenará este campo.",
  sensitive_negative_question:
    "Pregunta sensible formulada en negativo. Tu respuesta guardada podría invertirse; respóndela tú.",
  sensitive_mixed_question: "Esta pregunta mezcla varios temas sensibles. Respóndela tú.",
  no_answer_available: "No hay una respuesta confirmada para este campo.",
  skipped_control: "JOBN omite este control y nunca rellena contraseñas, archivos ni botones de envío.",
};

const API_ERROR_MESSAGES: Record<string, string> = {
  application_not_approved: "La asistencia solo está disponible para paquetes aprobados.",
  not_found: "No se encontró la candidatura.",
  invalid_page_url: "La dirección de esta página no es válida para la asistencia.",
  explicit_confirmation_required: "Necesitas confirmar explícitamente esta acción.",
  application_stale: "La candidatura está desactualizada. Actualízala y apruébala de nuevo en JOBN.",
  invalid_state_transition: "La candidatura no admite esta acción en su estado actual.",
  storage_locked: "El almacenamiento cifrado está bloqueado. Desbloquea JOBN y pulsa Reintentar.",
};

function lookup(table: Record<string, string>, code: unknown): string | null {
  return typeof code === "string" && Object.prototype.hasOwnProperty.call(table, code)
    ? table[code]!
    : null;
}

export function reasonMessage(code: unknown, fallback: string): string {
  return lookup(REASON_MESSAGES, code) ?? fallback;
}

export function apiErrorMessage(code: unknown): string | null {
  return lookup(API_ERROR_MESSAGES, code);
}
