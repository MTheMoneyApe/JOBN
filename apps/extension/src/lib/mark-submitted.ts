export const MARK_SUBMITTED_PROMPT =
  "¿Confirmas que ya enviaste manualmente esta candidatura en el portal?";

export interface MarkSubmittedMessage {
  type: "JOBN_MARK_SUBMITTED";
  applicationId: string;
  confirmedByUser: true;
}

export function canMarkSubmitted(application: { id: string; state?: string } | undefined): boolean {
  return Boolean(
    application?.id && (application.state === "approved" || application.state === "opened_external"),
  );
}

/** Asks once and only then contacts the background worker. Returns null when cancelled. */
export async function confirmAndMarkSubmitted<T>(
  application: { id: string; state?: string } | undefined,
  confirm: (prompt: string) => boolean,
  send: (message: MarkSubmittedMessage) => Promise<T>,
): Promise<T | null> {
  if (!application || !canMarkSubmitted(application)) {
    throw new Error("Selecciona un paquete aprobado o abierto en el portal.");
  }
  if (confirm(MARK_SUBMITTED_PROMPT) !== true) {
    return null;
  }
  return send({ type: "JOBN_MARK_SUBMITTED", applicationId: application.id, confirmedByUser: true });
}

export function markSubmittedRequest(message: { applicationId?: unknown; confirmedByUser?: unknown }) {
  if (message.confirmedByUser !== true) {
    throw new Error("Necesitas confirmar explícitamente que enviaste la candidatura.");
  }
  if (typeof message.applicationId !== "string" || !message.applicationId) {
    throw new Error("Selecciona un paquete de candidatura.");
  }
  return {
    path: `/api/v1/extension/applications/${encodeURIComponent(message.applicationId)}/mark-submitted`,
    method: "POST",
    body: { confirmed_by_user: true },
  };
}
