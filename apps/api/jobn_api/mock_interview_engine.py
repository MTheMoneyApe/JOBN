"""Deterministic question generation and rubric scoring for mock interviews.

No LLM, network, or randomness. Candidate claims come only from the profile and
confirmed facts passed in; job text is untrusted data used for wording only.
"""

from __future__ import annotations

import re
import unicodedata
from collections import Counter
from dataclasses import dataclass, field
from typing import Any, Literal

from .voice_briefing import _join_natural, _sanitize_field

Locale = Literal["es", "en"]
Category = Literal["role_fit", "gap_probe", "evidence_metric", "behavioral", "closing"]

TURN_WEIGHTS = {"clarity": 0.3, "evidence": 0.35, "alignment": 0.35}
CATEGORY_WEIGHTS = {
    "role_fit": 1.2,
    "gap_probe": 1.0,
    "evidence_metric": 1.2,
    "behavioral": 1.0,
    "closing": 0.6,
}

_COPY: dict[str, tuple[str, str]] = {
    "q_role": (
        "Para empezar, ¿qué parte de tu experiencia te prepara mejor para el puesto de {title} en {company}?",
        "To start, which part of your experience best prepares you for the {title} role at {company}?",
    ),
    "q_role_req": (
        "El puesto de {title} en {company} pide {req}. ¿Qué parte de tu experiencia te prepara mejor para ello?",
        "The {title} role at {company} asks for {req}. Which part of your experience best prepares you for it?",
    ),
    "q_req": (
        "Esta oferta menciona {req}. ¿Cómo lo abordarías en tus primeros meses en {company}?",
        "This posting mentions {req}. How would you approach it in your first months at {company}?",
    ),
    "q_req_generic": (
        "¿Qué priorizarías en tus primeros 90 días como {title} en {company} y por qué?",
        "What would you prioritize in your first 90 days as {title} at {company}, and why?",
    ),
    "q_gap": (
        "La oferta pide {gap} y no aparece en tu experiencia confirmada. ¿Cómo responderías sobre ese punto?",
        "The posting asks for {gap}, which is not in your confirmed experience. How would you address that?",
    ),
    "q_metric": (
        "En tu perfil consta: «{fact}». ¿Qué hiciste exactamente y cómo mediste el resultado?",
        "Your profile states: “{fact}”. What exactly did you do, and how did you measure the result?",
    ),
    "q_metric_exp": (
        "Como {role} en {employer}, ¿qué resultado concreto conseguiste y cómo lo mediste?",
        "As {role} at {employer}, what concrete result did you achieve and how did you measure it?",
    ),
    "q_metric_none": (
        "Describe un resultado concreto de tu trabajo. ¿Qué hiciste y cómo lo mediste?",
        "Describe one concrete result from your work. What did you do and how did you measure it?",
    ),
    "q_beh_exp": (
        "Piensa en tu etapa en {employer}. Cuéntame un desacuerdo o imprevisto real y cómo lo resolviste.",
        "Think about your time at {employer}. Tell me about a real disagreement or setback and how you handled it.",
    ),
    "q_beh": (
        "Cuéntame un desacuerdo o imprevisto real en un equipo y cómo lo resolviste.",
        "Tell me about a real disagreement or setback on a team and how you handled it.",
    ),
    "q_beh_2": (
        "Describe una ocasión en la que tuviste que cambiar de prioridades con poco margen. ¿Qué decidiste?",
        "Describe a time you had to change priorities on short notice. What did you decide?",
    ),
    "q_close": (
        "Para cerrar, ¿por qué te interesa este puesto en {company} y qué te gustaría preguntar al equipo?",
        "To close, why does this role at {company} interest you, and what would you ask the team?",
    ),
    "s_length": ("La respuesta tiene una extensión adecuada.", "The answer has a good length."),
    "s_structure": (
        "Se distinguen el contexto, tu acción y el resultado.",
        "Context, your action, and the result are all clear.",
    ),
    "s_example": ("Apoyas la respuesta con un ejemplo concreto.", "You back the answer with a concrete example."),
    "s_metric": ("Incluyes cifras que hacen medible tu aporte.", "You include figures that make your impact measurable."),
    "s_grounded": (
        "Mencionas experiencia que consta en tu perfil confirmado.",
        "You mention experience found in your confirmed profile.",
    ),
    "s_keywords": ("Conectas con la oferta: {items}.", "You connect to the posting: {items}."),
    "s_honest": ("Reconoces la brecha con honestidad.", "You acknowledge the gap honestly."),
    "s_plan": ("Propones un plan para cubrirla.", "You propose a plan to close it."),
    "s_question": ("Cierras con una pregunta para el equipo.", "You close with a question for the team."),
    "i_empty": (
        "La respuesta es demasiado corta. Desarrolla al menos tres frases.",
        "The answer is too short. Develop at least three sentences.",
    ),
    "i_short": ("Amplía la respuesta hasta unas 40–150 palabras.", "Expand the answer to about 40–150 words."),
    "i_long": ("Recorta la respuesta y quédate con lo esencial.", "Trim the answer and keep the essentials."),
    "i_context": ("Empieza situando el contexto: cuándo y cuál era el reto.", "Open with context: when it happened and what the challenge was."),
    "i_action": ("Explica en primera persona qué hiciste tú.", "Explain in the first person what you did."),
    "i_result": ("Termina con el resultado que obtuviste.", "Finish with the result you achieved."),
    "i_example": ("Añade un ejemplo real y concreto.", "Add a real, concrete example."),
    "i_metric": ("Si tienes una cifra real, inclúyela. No la inventes.", "If you have a real figure, include it. Do not make one up."),
    "i_grounded": ("Apóyate en experiencia que figure en tu perfil.", "Lean on experience that appears in your profile."),
    "i_keywords": ("Relaciona tu respuesta con lo que pide la oferta: {items}.", "Tie your answer to what the posting asks for: {items}."),
    "i_honest": (
        "Reconoce con claridad qué te falta en {gap}, sin presentarlo como experiencia propia.",
        "Say clearly what you lack in {gap}, without presenting it as your own experience.",
    ),
    "i_plan": ("Añade un plan concreto y un plazo para cubrir la brecha.", "Add a concrete plan and timeline to close the gap."),
    "i_question": ("Prepara una pregunta para el equipo.", "Prepare a question for the team."),
    "i_keep": ("Mantén este enfoque y ensáyalo en voz alta.", "Keep this approach and rehearse it out loud."),
    "sum_strong": ("Tu punto más sólido: {dim}.", "Your strongest area: {dim}."),
    "sum_best": ("Mejor respuesta: {cat} ({score}/100).", "Best answer: {cat} ({score}/100)."),
    "sum_none": ("Completaste la práctica. Ahora tienes una referencia para mejorar.", "You finished the practice and now have a baseline to improve on."),
    "sum_weak": ("Refuerza tus respuestas sobre {cat} ({score}/100).", "Strengthen your answers on {cat} ({score}/100)."),
    "sum_gap": ("Prepara una respuesta honesta y un plan sobre {gap}.", "Prepare an honest answer and a plan for {gap}."),
    "sum_no_gap": ("Ninguna respuesta quedó por debajo de 70.", "No answer scored below 70."),
    "next_clarity": (
        "Reescribe tu respuesta más floja en tres partes: contexto, acción y resultado.",
        "Rewrite your weakest answer in three parts: context, action, and result.",
    ),
    "next_evidence": (
        "Reúne dos ejemplos reales con cifras verificables y confírmalos en tu perfil.",
        "Gather two real examples with verifiable figures and confirm them in your profile.",
    ),
    "next_alignment": (
        "Relee los requisitos de la oferta y asocia un ejemplo real a cada uno.",
        "Reread the posting's requirements and pair a real example with each one.",
    ),
    "next_ready": (
        "Ensaya estas respuestas en voz alta antes de la entrevista.",
        "Rehearse these answers out loud before the interview.",
    ),
    "dim_clarity": ("claridad", "clarity"),
    "dim_evidence": ("evidencia", "evidence"),
    "dim_alignment": ("ajuste al rol", "role fit"),
    "cat_role_fit": ("encaje con el puesto", "role fit"),
    "cat_gap_probe": ("brechas", "skill gaps"),
    "cat_evidence_metric": ("resultados medibles", "measurable results"),
    "cat_behavioral": ("comportamiento", "behavioral"),
    "cat_closing": ("cierre", "closing"),
}


def copy(locale: str, key: str, **values: Any) -> str:
    return _COPY[key][0 if locale == "es" else 1].format(**values)


def clean(value: Any, limit: int = 160, excluded: tuple[str, ...] = ()) -> str:
    if not isinstance(value, str):
        return ""
    return _sanitize_field(value, max_chars=limit, excluded_terms=excluded)[0]


def fold(text: str) -> str:
    text = unicodedata.normalize("NFKD", text.casefold())
    return "".join(ch for ch in text if not unicodedata.combining(ch))


_STOP_WORDS = """about above after also and are based been being both build can could company
    experience experiences from have having help into join knowledge looking more must
    other over role skills strong team teams that their them they this through using
    very well what when where which while will with within work working would year years
    your able ability across including preferred required requirements responsibilities
    senior junior lead plus great opportunity position candidate candidates benefits
    remote hybrid office full time people make need needs such than these those were
    para como con del las los una unos unas por que sobre entre desde hasta experiencia
    anos trabajo equipo equipos empresa conocimiento conocimientos puesto requisitos
    buscamos nuestro nuestra nuestros nuestras somos sera tener capacidad"""
_STOP = frozenset(_STOP_WORDS.split())


def tokens(text: str) -> list[str]:
    return re.findall(r"[a-z0-9][a-z0-9+#.]*[a-z0-9+#]|[a-z0-9]", fold(text))


def keywords(text: str) -> list[str]:
    return [t for t in tokens(text) if len(t) > 3 and t not in _STOP and not t.isdigit()]


def mentions(answer: str, term: str) -> bool:
    folded_term = " ".join(tokens(term))
    if not folded_term:
        return False
    if f" {folded_term} " in f" {' '.join(tokens(answer))} ":
        return True
    parts = keywords(term)
    if len(parts) < 2:
        return False
    present = set(tokens(answer))
    return sum(part in present for part in parts) / len(parts) >= 0.6


def _unique(items: list[str], limit: int) -> list[str]:
    seen: dict[str, str] = {}
    for item in items:
        value = clean(item, 80)
        if value:
            seen.setdefault(value.casefold(), value)
    return list(seen.values())[:limit]


_EXCLUDED_FACT = re.compile(
    r"email|mail|phone|telefono|address|direccion|location|ubicacion|^name$|^nombre$|"
    r"full.?name|link|url|contact|salary|salario|compensat|availab|disponib|visa|"
    r"birth|gender|nationality|citizen|disab"
)
_FACT_KEYS = (
    "text", "name", "skill", "title", "role", "employer", "company", "institution",
    "credential", "degree", "metric", "value", "description", "summary", "achievement",
    "result", "impact",
)


def fact_text(fact_type: str, value: Any, excluded: tuple[str, ...] = ()) -> str:
    """Render a confirmed fact from its reviewed value only."""
    if _EXCLUDED_FACT.search(fold(fact_type)):
        return ""
    if not isinstance(value, dict):
        return clean(value, 200, excluded)
    parts: list[str] = []
    for key in _FACT_KEYS:
        item = value.get(key)
        if isinstance(item, (int, float)) and not isinstance(item, bool):
            item = str(item)
        text = clean(item, 200, excluded)
        if text and text not in parts:
            parts.append(text)
    return clean(" · ".join(parts), 200, excluded)


@dataclass(frozen=True)
class Fact:
    id: str
    kind: str
    text: str


@dataclass
class InterviewContext:
    title: str
    company: str
    description: str = ""
    requirements: list[str] = field(default_factory=list)
    matched: list[str] = field(default_factory=list)
    gaps: list[str] = field(default_factory=list)
    facts: list[Fact] = field(default_factory=list)
    experience: list[tuple[str, str]] = field(default_factory=list)
    anchors: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class Question:
    category: Category
    text: str
    focus: dict[str, Any]


_METRIC = re.compile(r"\d")


def _is_metric_fact(fact: Fact) -> bool:
    return "metric" in fact.kind or "achievement" in fact.kind or bool(_METRIC.search(fact.text))


def generate_questions(ctx: InterviewContext, locale: Locale, variant: int = 0) -> list[Question]:
    """Five questions, or six when there is a second real gap. `variant` rotates topics."""

    def rotate(items: list[Any]) -> list[Any]:
        if not items:
            return items
        shift = variant % len(items)
        return items[shift:] + items[:shift]

    gaps = rotate(_unique(ctx.gaps, 8))
    gap_keys = {g.casefold() for g in gaps}
    matched = [m for m in _unique(ctx.matched, 8) if m.casefold() not in gap_keys]
    reqs = rotate(
        [r for r in _unique(matched + ctx.requirements, 10) if r.casefold() not in gap_keys]
    )
    frequent = [w for w, _ in Counter(keywords(ctx.description)).most_common(12)]
    job_terms = _unique(reqs + keywords(ctx.title) + frequent, 14)
    suggested = _unique(reqs or [ctx.title], 5)
    base = {"title": ctx.title, "company": ctx.company}

    def q(category: Category, key: str, focus: list[str] | None = None, **extra: Any) -> Question:
        params = {**base, **extra}
        data: dict[str, Any] = {
            "keywords": _unique((focus or []) + job_terms, 14),
            "company": ctx.company,
            "requirements": suggested,
        }
        if "gap" in extra:
            data["gap"] = extra["gap"]
        return Question(category, copy(locale, key, **params), data)

    questions = [
        q("role_fit", "q_role_req", reqs[:2], req=_join_natural(reqs[:2], locale))
        if reqs
        else q("role_fit", "q_role")
    ]
    if not gaps:
        third = reqs[2] if len(reqs) > 2 else None
        questions.append(
            q("role_fit", "q_req", [third], req=third) if third else q("role_fit", "q_req_generic")
        )

    metric_facts = rotate([f for f in ctx.facts if _is_metric_fact(f)])
    experience = rotate(list(ctx.experience))
    if metric_facts:
        fact = metric_facts[0]
        item = q("evidence_metric", "q_metric", keywords(fact.text)[:4], fact=fact.text)
        item.focus["fact_id"] = fact.id
        questions.append(item)
    elif experience:
        role, employer = experience[0]
        questions.append(q("evidence_metric", "q_metric_exp", [employer], role=role, employer=employer))
    else:
        questions.append(q("evidence_metric", "q_metric_none"))

    for gap in gaps[:2]:
        questions.append(q("gap_probe", "q_gap", [gap], gap=gap))

    if experience:
        employer = experience[0][1]
        questions.append(q("behavioral", "q_beh_exp", [employer], employer=employer))
    else:
        questions.append(q("behavioral", "q_beh_2" if variant % 2 else "q_beh"))
    questions.append(q("closing", "q_close", [ctx.company]))
    return questions


def _has(text: str, pattern: str) -> bool:
    return re.search(rf"\b(?:{pattern})\b", text) is not None


_CONTEXT = (
    r"when|while|during|at the time|situation|context|challenge|problem|before|previously|"
    r"in my (?:last|previous|current)|cuando|mientras|durante|en ese momento|situacion|"
    r"contexto|reto|desafio|problema|antes|anteriormente|en mi (?:ultimo|anterior|actual)"
)
_ACTION = (
    r"i (?:\w+ed|built|led|made|ran|wrote|took|chose|drove|set up|oversaw|began|taught|grew|"
    r"would|will|plan)|my (?:approach|role|task)|"
    r"(?:implemente|disene|lidere|cree|desarrolle|organice|propuse|construi|reduje|hice|"
    r"mejore|analice|gestione|coordine|decidi|automatice|lance|migre|negocie|resolvi|"
    r"defini|priorice|empece|hable|reuni|escribi|optimice|prepare|planifique)|"
    r"me encargue|mi (?:enfoque|rol|tarea|funcion)|priorizaria|empezaria|haria|comenzaria|"
    r"voy a|planeo"
)
_RESULT = (
    r"result\w*|outcome|impact|achiev\w*|reduc\w*|increas\w*|improv\w*|sav(?:ed|ing)|grew|"
    r"deliver\w*|learn(?:ed|t)|therefore|so that|thanks to|"
    r"resultad\w*|impacto|logr\w*|consegu\w*|consigu\w*|reduc\w*|reduj\w*|aument\w*|"
    r"mejor\w*|ahorr\w*|gracias a|por lo que|aprendi|entreg\w*"
)
_EXAMPLE = (
    r"for example|for instance|such as|specifically|in particular|project|client|customer|"
    r"por ejemplo|en concreto|concretamente|especificamente|proyecto|cliente"
)
_HONEST = (
    r"gap|lack\w*|limited|little|no (?:direct |hands.on |professional |formal )?experience|"
    r"(?:have|has|did)(?:n't| not|n’t)|haven.t|not yet|never|unfamiliar|new to|less experience|"
    r"brecha|carencia|limitad\w*|poca|escasa|no (?:tengo|he|cuento|domino|conozco)|"
    r"sin experiencia|todavia no|aun no|nunca|me falta|falta"
)
_PLAN = (
    r"learn\w*|course|train\w*|study\w*|practic\w*|certif\w*|ramp|plan|mentor\w*|tutorial\w*|"
    r"transfer\w*|similar|related|aprend\w*|curso|formacion|formar\w*|estudi\w*|"
    r"certific\w*|transfer\w*|parecid\w*|relacionad\w*|similar"
)
_NUMBER = re.compile(r"(?<![a-z])\d+(?:[.,]\d+)?")


def _clamp(value: float) -> int:
    return max(0, min(100, round(value)))


def _support(facts: list[Fact], focus: dict[str, Any], answer: str, category: str) -> list[dict[str, str]]:
    target = set(keywords(" ".join(focus.get("keywords", []))))
    answered = set(keywords(answer))

    def rank(pair: tuple[int, Fact]) -> tuple[int, int]:
        index, fact = pair
        words = set(keywords(fact.text))
        score = 3 * len(words & target) + 2 * len(words & answered)
        if fact.id == focus.get("fact_id"):
            score += 100
        if category == "evidence_metric" and _is_metric_fact(fact):
            score += 4
        return (-score, index)

    return [{"fact_id": f.id, "text": f.text} for _, f in sorted(enumerate(facts), key=rank)[:2]]


def evaluate(
    category: str,
    focus: dict[str, Any],
    answer: str,
    locale: Locale,
    facts: list[Fact],
    anchors: list[str],
) -> dict[str, Any]:
    text = fold(answer)
    words = tokens(answer)
    count = len(words)
    strengths: list[str] = []
    improvements: list[str] = []

    def t(key: str, **values: Any) -> str:
        return copy(locale, key, **values)

    closing = category == "closing"
    gap = focus.get("gap")
    ideal = 20 if closing else 40

    # Clarity
    if count < 5:
        length = 5
        improvements.append(t("i_empty"))
    elif count < ideal:
        length = 10 + 40 * count / ideal
        improvements.append(t("i_short"))
    elif count <= 220:
        length = 50
        strengths.append(t("s_length"))
    else:
        length = max(25, 50 - (count - 220) / 10)
        improvements.append(t("i_long"))
    parts = {
        "context": _has(text, _CONTEXT),
        "action": _has(text, _ACTION),
        "result": _has(text, _RESULT),
    }
    sentences = len([s for s in re.split(r"[.!?;\n]+", answer) if len(s.split()) >= 4])
    if closing:
        asked = "?" in answer
        structure = (30 if asked else 0) + min(sentences, 2) * 10
        (strengths if asked else improvements).append(t("s_question" if asked else "i_question"))
    else:
        structure = sum(parts.values()) * 40 / 3 + min(sentences, 2) * 5
        if all(parts.values()):
            strengths.append(t("s_structure"))
        elif count >= 5:
            improvements.extend(t(f"i_{name}") for name, ok in parts.items() if not ok)
    clarity = _clamp(length + structure)

    # Evidence
    example = _has(text, _EXAMPLE)
    numbers = len(set(_NUMBER.findall(text)))
    grounded = any(mentions(answer, a) for a in anchors) or any(
        mentions(answer, f.text) for f in facts
    )
    evidence = (30 if example else 0) + (35 if numbers else 0) + (10 if numbers > 1 else 0)
    evidence += 25 if grounded else 0
    if example:
        strengths.append(t("s_example"))
    elif not closing:
        improvements.append(t("i_example"))
    if numbers:
        strengths.append(t("s_metric"))
    elif not closing and not gap:
        improvements.append(t("i_metric"))
    if grounded:
        strengths.append(t("s_grounded"))
    elif (facts or anchors) and not gap:
        improvements.append(t("i_grounded"))

    # Alignment
    terms: list[str] = focus.get("keywords", [])
    hits = [term for term in terms if mentions(answer, term)]
    if category == "gap_probe" and gap:
        honest, plan = _has(text, _HONEST), _has(text, _PLAN)
        alignment = (20 if mentions(answer, gap) else 0) + (40 if honest else 0) + (40 if plan else 0)
        (strengths if honest else improvements).append(t("s_honest") if honest else t("i_honest", gap=gap))
        (strengths if plan else improvements).append(t("s_plan" if plan else "i_plan"))
        # A concrete plan is the relevant evidence for a gap.
        evidence = (40 if plan else 0) + (30 if numbers else 0) + (30 if grounded or example else 0)
        if not honest:
            evidence = min(evidence, 40)
    else:
        needed = 2 if category in {"behavioral", "closing"} else 3
        needed = max(1, min(needed, len(terms)))
        alignment = 10 + 90 * min(len(hits), needed) / needed if terms else 50
        if hits:
            strengths.append(t("s_keywords", items=_join_natural(hits[:3], locale)))
        pool = focus.get("requirements") or terms
        missing = [term for term in pool if not mentions(answer, term)][:3]
        if len(hits) < needed and missing:
            improvements.append(t("i_keywords", items=_join_natural(missing, locale)))
    if closing:
        evidence = max(evidence, 50 if count >= ideal else 0)

    if count < 5:
        clarity, evidence, alignment = min(clarity, 15), min(evidence, 15), min(alignment, 15)
    scores = {"clarity": _clamp(clarity), "evidence": _clamp(evidence), "alignment": _clamp(alignment)}
    return {
        **scores,
        "turn_score": _clamp(sum(scores[k] * w for k, w in TURN_WEIGHTS.items())),
        "feedback": {
            "strengths": strengths[:3],
            "improvements": improvements[:3] or [t("i_keep")],
            "support_points": _support(facts, focus, answer, category),
        },
    }


def summarize(turns: list[dict[str, Any]], locale: Locale) -> tuple[int, dict[str, Any]]:
    total = sum(CATEGORY_WEIGHTS[turn["category"]] for turn in turns)

    def weighted(key: str) -> int:
        return _clamp(sum(turn[key] * CATEGORY_WEIGHTS[turn["category"]] for turn in turns) / total)

    overall = weighted("turn_score")
    averages = {dim: weighted(dim) for dim in TURN_WEIGHTS}
    best_dim = max(averages, key=lambda d: averages[d])
    worst_dim = min(averages, key=lambda d: averages[d])
    ranked = sorted(turns, key=lambda turn: -turn["turn_score"])

    def label(turn: dict[str, Any]) -> dict[str, Any]:
        return {"cat": copy(locale, f"cat_{turn['category']}"), "score": turn["turn_score"]}

    strengths = []
    if averages[best_dim] >= 50:
        strengths.append(copy(locale, "sum_strong", dim=copy(locale, f"dim_{best_dim}")))
    if ranked[0]["turn_score"] >= 50:
        strengths.append(copy(locale, "sum_best", **label(ranked[0])))
    gaps: list[str] = []
    seen: set[str] = set()
    for turn in reversed(ranked):
        if turn["turn_score"] >= 70:
            break
        gap = turn["focus"].get("gap")
        key = gap or turn["category"]
        if key in seen:
            continue
        seen.add(key)
        gaps.append(copy(locale, "sum_gap", gap=gap) if gap else copy(locale, "sum_weak", **label(turn)))
    return overall, {
        "strengths": strengths or [copy(locale, "sum_none")],
        "gaps_to_strengthen": gaps[:3] or [copy(locale, "sum_no_gap")],
        "next_step": copy(locale, "next_ready" if overall >= 80 else f"next_{worst_dim}"),
        "averages": averages,
    }
