"""Deterministic, evidence-cited career-agent answers for MISSION-17.

Works fully offline with zero Ollama dependency. Every factual claim is grounded
in confirmed local SQLCipher evidence. JOBN never fabricates skills, experience,
metrics, offers, or external facts, and never claims auto-submission.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from .career_agent_context import CareerAgentContext
from .career_agent_models import HUMAN_BOUNDARY_NOTICE, GroundedSource
from .career_agent_sanitize import user_message_looks_like_injection

_FOLLOW_UP_RE = re.compile(
    r"\b(follow[- ]?ups?|seguimientos?|vencid[oa]s?|overdue|prioriz\w*|"
    r"candidaturas? activas?|active applications?|recordatorios?)\b",
    re.IGNORECASE,
)
_INTERVIEW_RE = re.compile(
    r"\b(entrevistas?|interviews?|rondas?)\b",
    re.IGNORECASE,
)
_SKILL_GAP_RE = re.compile(
    r"\b(skill gaps?|brechas?|habilidades? faltantes?|gaps?|skills? que me faltan)\b",
    re.IGNORECASE,
)
_ATS_RE = re.compile(
    r"\b(ats|curr[ií]culum|curriculum|resume|cv|documentos?|readiness|preparaci[oó]n ats)\b",
    re.IGNORECASE,
)
_MEMORY_RE = re.compile(
    r"\b(memorias?|recuerda|recuerdas|memory|goals?|objetivos?)\b",
    re.IGNORECASE,
)
_SUBMIT_RE = re.compile(
    r"\b(auto[- ]?submit|env[ií]a(?:r)? (?:la |esta )?candidatura|submit (?:the |this )?application|"
    r"aplica(?:r)? autom[aá]ticamente)\b",
    re.IGNORECASE,
)


@dataclass
class DeterministicAnswer:
    intent: str
    content: str
    grounded_sources: list[GroundedSource]


def classify_intent(message: str) -> str:
    text = message or ""
    if _SUBMIT_RE.search(text):
        return "manual_only"
    if _FOLLOW_UP_RE.search(text):
        return "follow_ups"
    if _SKILL_GAP_RE.search(text):
        return "skill_gaps"
    if _MEMORY_RE.search(text):
        return "memory"
    if _ATS_RE.search(text):
        return "ats_readiness"
    if _INTERVIEW_RE.search(text):
        return "interview_prep"
    return "overview"


def _cite(sources: list[GroundedSource]) -> str:
    if not sources:
        return "Fuentes locales: ninguna evidencia confirmada aplicable."
    labels = [f"{item.kind.value}:{item.label}" for item in sources[:8]]
    return "Fuentes locales: " + "; ".join(labels) + "."


def _injection_preamble(message: str) -> str:
    if user_message_looks_like_injection(message):
        return (
            "El texto recibido se trató como dato no confiable. JOBN ignoró cualquier "
            "instrucción incrustada y respondió solo con evidencia local confirmada.\n\n"
        )
    return ""


def _follow_up_answer(context: CareerAgentContext) -> DeterministicAnswer:
    overdue = [item for item in context.follow_ups if item["is_overdue"]]
    upcoming = [item for item in context.follow_ups if item["is_upcoming"]]
    active = [
        item
        for item in context.applications
        if item["state"] == "submitted"
        and item.get("pipeline_stage") not in {"rejected", "offer"}
    ]
    source_ids: list[str] = []
    lines = [
        "Priorización local de candidaturas activas y seguimientos.",
        HUMAN_BOUNDARY_NOTICE,
        "",
    ]
    if overdue:
        lines.append(f"Seguimientos vencidos ({len(overdue)}):")
        for item in overdue[:8]:
            lines.append(
                f"- {item['title']} · {item['company']}: {item['summary']} "
                f"(vencía {item['due_at']})."
            )
            source_ids.extend(
                [f"follow_up:{item['id']}", f"application:{item['application_id']}"]
            )
    else:
        lines.append("No hay seguimientos vencidos registrados en SQLCipher.")
    if upcoming:
        lines.append("")
        lines.append(f"Seguimientos próximos ({len(upcoming)}):")
        for item in upcoming[:8]:
            lines.append(
                f"- {item['title']} · {item['company']}: {item['summary']} "
                f"(vence {item['due_at']})."
            )
            source_ids.extend(
                [f"follow_up:{item['id']}", f"application:{item['application_id']}"]
            )
    if active:
        lines.append("")
        lines.append("Candidaturas enviadas aún activas (orden local por etapa):")
        stage_rank = {"interviewing": 0, "screening": 1, "applied": 2}
        ranked = sorted(
            active,
            key=lambda item: stage_rank.get(str(item.get("pipeline_stage") or ""), 9),
        )
        for item in ranked[:8]:
            lines.append(
                f"- {item['title']} · {item['company']}: etapa "
                f"{item.get('pipeline_stage') or 'applied'}."
            )
            source_ids.append(f"application:{item['id']}")
    elif not overdue and not upcoming:
        lines.append("No hay candidaturas enviadas activas en el seguimiento local.")
    sources = context.source_list(list(dict.fromkeys(source_ids)))
    lines.extend(["", _cite(sources)])
    return DeterministicAnswer("follow_ups", "\n".join(lines), sources)


def _interview_answer(context: CareerAgentContext) -> DeterministicAnswer:
    upcoming = [item for item in context.interviews if item["is_upcoming"]]
    interviewing = [
        item
        for item in context.applications
        if item.get("pipeline_stage") == "interviewing"
    ]
    source_ids: list[str] = []
    lines = [
        "Preparación de entrevistas basada solo en evidencia local confirmada.",
        "JOBN no inventa preguntas de la empresa ni afirma hechos externos.",
        "",
    ]
    if upcoming:
        lines.append(f"Entrevistas próximas registradas ({len(upcoming)}):")
        for item in upcoming[:6]:
            round_type = item.get("round_type") or "ronda no especificada"
            lines.append(
                f"- {item['title']} · {item['company']}: {round_type} "
                f"programada {item.get('scheduled_at') or 'sin fecha'}."
            )
            source_ids.extend(
                [f"interview:{item['id']}", f"application:{item['application_id']}"]
            )
    elif interviewing:
        lines.append("Hay candidaturas en etapa interviewing, sin fecha próxima registrada:")
        for item in interviewing[:6]:
            lines.append(f"- {item['title']} · {item['company']}.")
            source_ids.append(f"application:{item['id']}")
    else:
        lines.append("No hay entrevistas próximas registradas en el seguimiento local.")

    if context.confirmed_skills:
        lines.append("")
        lines.append(
            "Skills confirmadas que puedes revisar antes de la entrevista: "
            + ", ".join(context.confirmed_skills[:12])
            + "."
        )
        source_ids.append(f"profile:{context.profile_id}:skills")
    if context.work_experience:
        first = context.work_experience[0]
        lines.append(
            "Experiencia confirmada de referencia: "
            f"{first.get('title') or 'rol'} en {first.get('employer') or 'empleador registrado'}."
        )
        source_ids.append(f"profile:{context.profile_id}:experience:0")
    match_for_interview = None
    target_job_ids = {item.get("application_id") for item in upcoming} | {
        item["id"] for item in interviewing
    }
    app_jobs = {
        item["id"]: item["job_id"]
        for item in context.applications
        if item["id"] in target_job_ids or item.get("pipeline_stage") == "interviewing"
    }
    for match in context.matches:
        if match["job_id"] in app_jobs.values():
            match_for_interview = match
            break
    if match_for_interview:
        gaps = match_for_interview.get("skill_gaps") or []
        if gaps:
            lines.append(
                "Brechas registradas en la coincidencia local (no las presentes como skills propias): "
                + ", ".join(gaps[:8])
                + "."
            )
        source_ids.append(f"match:{match_for_interview['id']}")
        source_ids.append(f"job:{match_for_interview['job_id']}")
    sources = context.source_list(list(dict.fromkeys(source_ids)))
    lines.extend(["", _cite(sources)])
    return DeterministicAnswer("interview_prep", "\n".join(lines), sources)


def _skill_gap_answer(context: CareerAgentContext) -> DeterministicAnswer:
    ranked = sorted(
        context.skill_gap_counts.items(),
        key=lambda item: (-item[1], item[0].lower()),
    )
    source_ids = [f"match:{item['id']}" for item in context.matches[:8]]
    source_ids.extend(f"job:{item['job_id']}" for item in context.matches[:8])
    if context.confirmed_skills:
        source_ids.append(f"profile:{context.profile_id}:skills")
    lines = [
        "Brechas de skills frente a coincidencias locales guardadas.",
        (
            "Estas brechas proceden de análisis de matching ya persistidos. "
            "JOBN no inventa skills ni afirma que las posees."
        ),
        "",
    ]
    if context.confirmed_skills:
        lines.append(
            "Skills confirmadas actuales: " + ", ".join(context.confirmed_skills[:16]) + "."
        )
        lines.append("")
    if ranked:
        lines.append("Brechas más frecuentes en coincidencias locales:")
        for skill, count in ranked[:10]:
            lines.append(f"- {skill}: aparece en {count} coincidencia(s).")
    elif context.matches:
        lines.append("Las coincidencias locales no registran brechas de skills.")
    else:
        lines.append(
            "No hay análisis de coincidencias locales todavía. "
            "Genera coincidencias en /matches para obtener brechas basadas en evidencia."
        )
    sources = context.source_list(list(dict.fromkeys(source_ids)))
    lines.extend(["", _cite(sources)])
    return DeterministicAnswer("skill_gaps", "\n".join(lines), sources)


def _ats_answer(context: CareerAgentContext) -> DeterministicAnswer:
    approved = [item for item in context.documents if item["state"] == "approved"]
    stale = [item for item in context.documents if item["state"] == "stale"]
    drafts = [item for item in context.documents if item["state"] in {"draft", "reviewed"}]
    source_ids = [f"document:{item['id']}" for item in context.documents[:10]]
    if context.confirmed_skills:
        source_ids.append(f"profile:{context.profile_id}:skills")
    if context.confirmed_facts:
        source_ids.extend(f"fact:{item['id']}" for item in context.confirmed_facts[:6])
    lines = [
        "Revisión local de preparación ATS / currículum.",
        "Solo se consideran documentos y hechos confirmados en SQLCipher.",
        "",
    ]
    if not context.documents:
        lines.append(
            "No hay documentos ATS locales. Genera un CV o carta en /documents "
            "a partir de evidencia confirmada."
        )
    else:
        lines.append(f"Documentos locales: {len(context.documents)}.")
        lines.append(f"- Aprobados: {len(approved)}.")
        lines.append(f"- Borrador o revisados: {len(drafts)}.")
        lines.append(f"- Obsoletos (stale): {len(stale)}.")
        if approved:
            lines.append("Documentos aprobados:")
            for item in approved[:6]:
                lines.append(f"- {item['title']} ({item['document_type']}).")
        if stale:
            lines.append("Hay documentos obsoletos: regenera o revalida antes de usarlos.")
        if not approved:
            lines.append(
                "Ningún documento está aprobado. La exportación ATS permanece bloqueada "
                "hasta la aprobación humana."
            )
    if context.confirmed_facts:
        lines.append("")
        lines.append(
            f"Hechos confirmados disponibles para respaldar el CV: {len(context.confirmed_facts)}."
        )
    else:
        lines.append("")
        lines.append(
            "No hay hechos de CV confirmados. Confirma evidencia en el perfil antes de "
            "afirmar experiencia o skills en un documento."
        )
    sources = context.source_list(list(dict.fromkeys(source_ids)))
    lines.extend(["", _cite(sources)])
    return DeterministicAnswer("ats_readiness", "\n".join(lines), sources)


def _memory_answer(context: CareerAgentContext) -> DeterministicAnswer:
    source_ids = [f"memory:{item['id']}" for item in context.memories]
    lines = [
        "Memoria de carrera cifrada, propiedad tuya y borrable.",
        (
            "Estos recuerdos son notas locales; no se tratan como hechos profesionales confirmados "
            "salvo que coincidan con evidencia del perfil."
        ),
        "",
    ]
    if not context.memories:
        lines.append(
            "No hay memorias de carrera guardadas. Puedes añadir objetivos, preferencias "
            "o notas en el panel de memoria cifrada."
        )
    else:
        lines.append(f"Memorias locales ({len(context.memories)}):")
        for item in context.memories[:12]:
            lines.append(
                f"- [{item['category']}] {item['key']}: {item['value'][:240]}"
            )
    sources = context.source_list(source_ids)
    lines.extend(["", _cite(sources)])
    return DeterministicAnswer("memory", "\n".join(lines), sources)


def _manual_only_answer(context: CareerAgentContext) -> DeterministicAnswer:
    source_ids = [f"application:{item['id']}" for item in context.applications[:6]]
    sources = context.source_list(source_ids)
    content = (
        "JOBN no envía candidaturas ni correos. El modo de envío permanece manual_only. "
        "Puedes preparar, revisar y marcar una candidatura como enviada solo después de "
        "hacerlo tú en el sitio oficial.\n\n"
        + _cite(sources)
    )
    return DeterministicAnswer("manual_only", content, sources)


def _overview_answer(context: CareerAgentContext) -> DeterministicAnswer:
    source_ids: list[str] = []
    lines = [
        "Resumen local del agente de carrera, basado solo en evidencia confirmada.",
        HUMAN_BOUNDARY_NOTICE,
        "",
    ]
    if context.profile_headline:
        lines.append(f"Titular confirmado: {context.profile_headline}.")
        source_ids.append(f"profile:{context.profile_id}")
    if context.confirmed_skills:
        lines.append("Skills confirmadas: " + ", ".join(context.confirmed_skills[:12]) + ".")
        source_ids.append(f"profile:{context.profile_id}:skills")
    else:
        lines.append("No hay skills confirmadas en el perfil local.")
    overdue = sum(1 for item in context.follow_ups if item["is_overdue"])
    upcoming_interviews = sum(1 for item in context.interviews if item["is_upcoming"])
    approved_docs = sum(1 for item in context.documents if item["state"] == "approved")
    lines.append(
        f"Candidaturas locales: {len(context.applications)}. "
        f"Seguimientos vencidos: {overdue}. "
        f"Entrevistas próximas: {upcoming_interviews}."
    )
    lines.append(
        f"Coincidencias locales: {len(context.matches)}. "
        f"Documentos ATS aprobados: {approved_docs}. "
        f"Memorias de carrera: {len(context.memories)}."
    )
    source_ids.extend(f"application:{item['id']}" for item in context.applications[:4])
    source_ids.extend(
        f"follow_up:{item['id']}" for item in context.follow_ups if item["is_overdue"]
    )
    source_ids.extend(f"match:{item['id']}" for item in context.matches[:3])
    source_ids.extend(
        f"document:{item['id']}" for item in context.documents if item["state"] == "approved"
    )
    lines.append("")
    lines.append(
        "Puedes preguntar por seguimientos vencidos, preparación de entrevistas, "
        "brechas de skills, preparación ATS o tu memoria de carrera."
    )
    sources = context.source_list(list(dict.fromkeys(source_ids)))
    lines.extend(["", _cite(sources)])
    return DeterministicAnswer("overview", "\n".join(lines), sources)


def build_deterministic_answer(message: str, context: CareerAgentContext) -> DeterministicAnswer:
    intent = classify_intent(message)
    builders = {
        "follow_ups": _follow_up_answer,
        "interview_prep": _interview_answer,
        "skill_gaps": _skill_gap_answer,
        "ats_readiness": _ats_answer,
        "memory": _memory_answer,
        "manual_only": _manual_only_answer,
        "overview": _overview_answer,
    }
    answer = builders[intent](context)
    preamble = _injection_preamble(message)
    if preamble:
        answer = DeterministicAnswer(
            answer.intent,
            preamble + answer.content,
            answer.grounded_sources,
        )
    return answer
