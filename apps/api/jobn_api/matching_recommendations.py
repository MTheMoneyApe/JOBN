"""Deterministic, evidence-backed match recommendations.

Recommendations only restate confirmed match evidence. JOBN never invents
missing skills, never inflates experience, and never treats the compatibility
score as a hiring probability.
"""

from __future__ import annotations

import json
from typing import Any

DISCLAIMER = "Compatibility score, not a hiring probability or guarantee."
HONESTY = (
    "JOBN never invents missing skills or inflates experience. "
    "Unverified gaps stay unverified until you confirm real evidence."
)

CONSTRAINT_LABELS = {
    "excluded_employer": "empleador excluido",
    "workplace_mode": "modalidad de trabajo",
    "employment_type": "tipo de empleo",
    "minimum_salary": "salario mínimo",
    "location": "ubicación",
    "excluded_industry": "industria excluida",
    "mandatory_requirements": "requisitos obligatorios",
}


def _parse_json_list(value: Any) -> list[str]:
    if isinstance(value, list):
        return [str(item) for item in value if str(item).strip()]
    if not isinstance(value, str) or not value:
        return []
    try:
        parsed = json.loads(value)
    except json.JSONDecodeError:
        return []
    if not isinstance(parsed, list):
        return []
    return [str(item) for item in parsed if str(item).strip()]


def _parse_constraints(value: Any) -> dict[str, dict[str, Any]]:
    if isinstance(value, dict):
        raw = value
    elif isinstance(value, str) and value:
        try:
            parsed = json.loads(value)
        except json.JSONDecodeError:
            return {}
        raw = parsed if isinstance(parsed, dict) else {}
    else:
        return {}
    constraints: dict[str, dict[str, Any]] = {}
    for key, item in raw.items():
        if isinstance(item, dict) and item.get("state") in {"PASS", "FAIL", "UNKNOWN"}:
            constraints[str(key)] = item
    return constraints


def build_recommendations(match: dict[str, Any]) -> dict[str, Any]:
    matched_skills = _parse_json_list(match.get("matched_skills") or match.get("matched_skills_json"))
    skill_gaps = _parse_json_list(match.get("skill_gaps") or match.get("skill_gaps_json"))
    constraints = _parse_constraints(
        match.get("hard_constraints") or match.get("hard_constraints_json")
    )
    eligibility = str(match.get("eligibility_state") or "")
    stale = bool(match.get("stale"))
    title = str(match.get("title") or "esta oferta")
    company = str(match.get("company") or "la empresa")

    strengths: list[str] = []
    if matched_skills:
        strengths.append(
            "Skills confirmadas que coinciden con la oferta: " + ", ".join(matched_skills) + "."
        )
    passed = [
        CONSTRAINT_LABELS.get(name, name.replace("_", " "))
        for name, item in constraints.items()
        if item.get("state") == "PASS"
    ]
    if passed:
        strengths.append("Restricciones comprobadas sin conflicto: " + ", ".join(passed) + ".")
    if not strengths:
        strengths.append(
            "No hay skills confirmadas coincidentes todavía. JOBN no completa huecos con supuestos."
        )

    gaps: list[str] = []
    for skill in skill_gaps:
        gaps.append(
            f"La oferta pide «{skill}» y no hay evidencia confirmada de esa skill en tu perfil."
        )
    if skill_gaps:
        gaps.append(HONESTY)

    blockers: list[str] = []
    for name, item in constraints.items():
        if item.get("state") != "FAIL":
            continue
        label = CONSTRAINT_LABELS.get(name, name.replace("_", " "))
        evidence = item.get("evidence")
        if evidence:
            blockers.append(f"Restricción obligatoria no cumplida ({label}): {evidence}.")
        else:
            blockers.append(f"Restricción obligatoria no cumplida ({label}).")

    next_steps: list[str] = []
    if stale:
        next_steps.append(
            "Recalcula esta coincidencia: el perfil, las evidencias, las preferencias o la oferta cambiaron."
        )
    if blockers:
        next_steps.append(
            f"Omite {title} en {company} mientras persista el bloqueo, o revisa tus preferencias si el dato de la oferta es incorrecto."
        )
    if skill_gaps:
        next_steps.append(
            "Si realmente tienes una skill no registrada, revísala en tu perfil o CV y confírmala. "
            "JOBN no inventará esa skill."
        )
    if eligibility == "needs_review" and not blockers:
        next_steps.append(
            "Revisa las restricciones desconocidas antes de preparar documentos."
        )
    if eligibility == "eligible" and not stale:
        next_steps.append(
            f"Prepara documentos ATS adaptados para {title} en {company} usando solo evidencia confirmada."
        )
    if not next_steps:
        next_steps.append(
            "Revisa la evidencia confirmada y decide si quieres preparar documentos. "
            "El score no es una probabilidad de contratación."
        )

    return {
        "strengths": strengths,
        "gaps": gaps,
        "blockers": blockers,
        "next_steps": next_steps,
        "honesty": HONESTY,
        "disclaimer": DISCLAIMER,
        "invented_skills": [],
    }


def top_opportunities_summary(matches: list[dict[str, Any]], *, limit: int = 3) -> dict[str, Any]:
    ranked = [
        item
        for item in matches
        if not item.get("stale") and item.get("eligibility_state") == "eligible"
    ]
    ranked.sort(
        key=lambda item: (
            float(item.get("score") or 0),
            float(item.get("evidence_coverage") or 0),
        ),
        reverse=True,
    )
    selected = ranked[:limit]
    items = []
    for match in selected:
        recommendations = match.get("recommendations") or build_recommendations(match)
        items.append(
            {
                "job_id": match.get("job_id"),
                "title": match.get("title"),
                "company": match.get("company"),
                "score": match.get("score"),
                "evidence_coverage": match.get("evidence_coverage"),
                "eligibility_state": match.get("eligibility_state"),
                "next_steps": recommendations.get("next_steps", [])[:2],
                "disclaimer": DISCLAIMER,
            }
        )
    return {
        "items": items,
        "count": len(items),
        "disclaimer": DISCLAIMER,
        "honesty": HONESTY,
    }
