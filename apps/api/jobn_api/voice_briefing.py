"""
Deterministic evidence-backed voice briefing builder for MISSION-07A (Checkpoint A).

Core guarantees:
- 100% deterministic: no LLM, no Ollama/Qwen, no network imports, no API keys,
  no filesystem I/O, no randomness, and no wall-clock timestamps.
- Supports strictly two briefing kinds (`match`, `application`) in three languages
  (`en`, `es`, `zh`).
- Privacy-minimized inputs (`extra="forbid"`) plus defense-in-depth PII redaction:
  never includes emails, phone numbers, street addresses, personal URLs, candidate
  full names, private salary numbers, raw profile/resume dumps, or sensitive/legal/EEO
  application answers.
- Preserves M04 compatibility-score semantics (never hiring probability) and M06
  human-in-the-loop lifecycle boundaries (`approved != submitted`,
  `opened_external != submitted`, `submitted == manual user assertion`).
"""

import re
from collections.abc import Sequence
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from .application_models import (
    AnswerStatus,
    ApplicationPacket,
    ApplicationReadinessReport,
    ApplicationState,
    QuestionSensitivity,
)
from .matching_models import ConstraintState, EligibilityState, MatchResult

BriefingLanguage = Literal["en", "es", "zh"]
BriefingKind = Literal["match", "application"]

MAX_TRANSCRIPT_CHARS = 2000

MAX_TITLE_CHARS = 200
MAX_COMPANY_CHARS = 200
MAX_SKILL_CHARS = 100
MAX_UNKNOWN_CHARS = 200
MAX_CONFLICT_CHARS = 120
MAX_NEXT_ACTION_CHARS = 240

MAX_VERIFIED_SKILLS = 5
MAX_SKILL_GAPS = 5
MAX_UNKNOWNS = 5
MAX_CONFLICTS = 3

# Unsafe markup & control character normalization patterns
_SCRIPT_STYLE_BLOCK_RE = re.compile(
    r"<\s*(?:script|style)\b[^>]*>.*?<\s*/\s*(?:script|style)\s*>",
    re.IGNORECASE | re.DOTALL,
)
_HTML_TAG_RE = re.compile(r"<[^>]+>")
_ANSI_ESCAPE_RE = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
_CONTROL_CHAR_RE = re.compile(r"[\x00-\x1f\x7f-\x9f\u2028\u2029]+")
_MULTISPACE_RE = re.compile(r"\s+")

# Conservative defense-in-depth PII detection patterns
_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_URL_RE = re.compile(r"(?:https?://\S+|www\.[A-Za-z0-9.-]+\.[A-Za-z]{2,}\S*)", re.IGNORECASE)
_PHONE_RE = re.compile(
    r"(?<!\w)(?:\+\d{1,3}[\s().-]*)?(?:\(?\d{2,4}\)?[\s().-]*){2,4}\d{2,4}(?!\w)"
)
_ADDRESS_RE = re.compile(
    r"\b\d{1,5}\s+[A-Za-z0-9.'-]+(?:\s+[A-Za-z0-9.'-]+){0,3}\s+"
    r"(?:Street|St\.?|Avenue|Ave\.?|Road|Rd\.?|Boulevard|Blvd\.?|Terrace|Lane|Ln\.?|"
    r"Drive|Dr\.?|Way|Court|Ct\.?|Place|Pl\.?|Parkway|Pkwy\.?)\b"
    r"|\b(?:Calle|Avenida|Avda\.?|Paseo|Plaza)\s+[A-Za-z0-9.'-]+(?:\s+[A-Za-z0-9.'-]+){0,3}\s+\d{1,5}\b",
    re.IGNORECASE,
)

# Digits whose English spoken form begins with a vowel sound ("eight", "eleven", "eighteen", "eighty")
_EN_AN_LEADING_NUMS = frozenset({"8", "11", "18"})


class MatchBriefingData(BaseModel):
    """Minimized, privacy-safe match evidence input for deterministic voice briefings."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    role_title: str = Field(min_length=1)
    company: str = Field(min_length=1)
    compatibility_score: float = Field(ge=0.0, le=100.0)
    evidence_coverage: float = Field(default=0.0, ge=0.0, le=100.0)
    verified_skills: list[str] = Field(default_factory=list)
    skill_gaps: list[str] = Field(default_factory=list)
    unknowns: list[str] = Field(default_factory=list)
    hard_constraint_conflicts: list[str] = Field(default_factory=list)
    eligibility_state: EligibilityState = EligibilityState.eligible
    next_action: str | None = None


class ApplicationBriefingData(BaseModel):
    """
    Minimized, privacy-safe application metadata input for deterministic voice briefings.
    Never accepts raw question prompts or answer bodies (including sensitive/legal/EEO answers).
    """

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    role_title: str = Field(min_length=1)
    company: str = Field(min_length=1)
    state: ApplicationState
    resume_approved: bool = False
    cover_letter_attached: bool = False
    cover_letter_approved: bool = False
    required_question_count: int = Field(default=0, ge=0)
    confirmed_question_count: int = Field(default=0, ge=0)
    questions_needing_input_count: int = Field(default=0, ge=0)
    outstanding_sensitive_count: int = Field(default=0, ge=0)
    is_stale: bool = False
    is_ready: bool = False
    staleness_reasons: list[str] = Field(default_factory=list)
    next_action: str | None = None


class VoiceBriefingMetadata(BaseModel):
    """Deterministic privacy and bounding metadata for a generated voice briefing."""

    model_config = ConfigDict(extra="forbid")

    pii_redacted: bool = False
    sensitive_content_included: bool = False
    truncated: bool = False
    source_item_counts: dict[str, int] = Field(default_factory=dict)


class VoiceBriefing(BaseModel):
    """Provider-agnostic deterministic voice briefing transcript and safety metadata."""

    model_config = ConfigDict(extra="forbid")

    kind: BriefingKind
    language: BriefingLanguage
    transcript: str = Field(max_length=MAX_TRANSCRIPT_CHARS)
    character_count: int = Field(ge=0, le=MAX_TRANSCRIPT_CHARS)
    contains_sensitive_data: bool = False
    metadata: VoiceBriefingMetadata


def _is_likely_phone_match(text: str) -> bool:
    """Only treat numeric sequences with >= 7 digits and phone separators/leading + as phone PII."""
    digits = sum(ch.isdigit() for ch in text)
    if digits < 7:
        return False
    return "+" in text or any(sep in text for sep in ("-", "(", ")", " ", ".")) or digits >= 9


def _strip_pii_patterns(
    text: str,
    excluded_terms: Sequence[str] = (),
) -> tuple[str, bool]:
    """Conservatively remove obvious PII patterns and explicit excluded terms (e.g., candidate name)."""
    redacted = False
    cleaned = text

    for term in excluded_terms:
        norm_term = _MULTISPACE_RE.sub(" ", _CONTROL_CHAR_RE.sub(" ", term)).strip()
        if len(norm_term) < 2:
            continue
        pattern = re.compile(
            r"(?<!\w)" + re.escape(norm_term) + r"(?!\w)",
            re.IGNORECASE,
        )
        updated = pattern.sub("", cleaned)
        if updated != cleaned:
            redacted = True
            cleaned = updated

    for regex in (_EMAIL_RE, _URL_RE, _ADDRESS_RE):
        updated = regex.sub("", cleaned)
        if updated != cleaned:
            redacted = True
            cleaned = updated

    def _phone_repl(match: re.Match[str]) -> str:
        nonlocal redacted
        raw = match.group(0)
        if _is_likely_phone_match(raw):
            redacted = True
            return ""
        return raw

    cleaned = _PHONE_RE.sub(_phone_repl, cleaned)
    cleaned = _MULTISPACE_RE.sub(" ", cleaned).strip(" ,;:-")
    return cleaned, redacted


def _truncate_text(text: str, max_chars: int) -> tuple[str, bool]:
    if len(text) <= max_chars:
        return text, False
    candidate = text[:max_chars].rstrip()
    if " " in candidate:
        word_safe = candidate.rsplit(" ", 1)[0].rstrip(" ,;:-")
        if len(word_safe) >= max_chars // 2:
            return word_safe, True
    return candidate.rstrip(" ,;:-"), True


def _sanitize_field(
    value: str,
    *,
    max_chars: int,
    excluded_terms: Sequence[str] = (),
    fallback: str = "",
) -> tuple[str, bool, bool]:
    """
    Normalize control characters/newlines, neutralize HTML/script markup, redact obvious PII,
    and enforce deterministic per-field character limits.
    Returns `(sanitized_value, pii_redacted, truncated)`.
    """
    text = _SCRIPT_STYLE_BLOCK_RE.sub(" ", value)
    text = _HTML_TAG_RE.sub(" ", text)
    text = _ANSI_ESCAPE_RE.sub("", text)
    text = _CONTROL_CHAR_RE.sub(" ", text)
    text = _MULTISPACE_RE.sub(" ", text).strip()

    text, pii_redacted = _strip_pii_patterns(text, excluded_terms=excluded_terms)
    text, truncated = _truncate_text(text, max_chars)
    if not text and fallback:
        return fallback, pii_redacted, truncated
    return text, pii_redacted, truncated


def _normalize_dedupe_and_bound(
    items: Sequence[str],
    *,
    max_item_chars: int,
    max_items: int,
    excluded_terms: Sequence[str] = (),
) -> tuple[list[str], bool, bool]:
    """
    Sanitize, deduplicate case-insensitively with permutation-invariant deterministic ordering,
    and cap to `max_items`.
    """
    any_pii = False
    any_trunc = False
    cleaned_items: list[str] = []

    for raw in items:
        item, pii, trunc = _sanitize_field(
            raw,
            max_chars=max_item_chars,
            excluded_terms=excluded_terms,
        )
        any_pii = any_pii or pii
        any_trunc = any_trunc or trunc
        if item:
            cleaned_items.append(item)

    # Sort deterministically before case-insensitive dedupe so canonical casing is permutation-invariant
    cleaned_items.sort(key=lambda s: (s.casefold(), s))
    deduped: list[str] = []
    seen: set[str] = set()
    for item in cleaned_items:
        key = item.casefold()
        if key not in seen:
            seen.add(key)
            deduped.append(item)

    if len(deduped) > max_items:
        any_trunc = True
        deduped = deduped[:max_items]

    return deduped, any_pii, any_trunc


def _format_number(value: float) -> str:
    rounded = round(float(value), 1)
    if rounded.is_integer():
        return str(int(rounded))
    return f"{rounded:.1f}"


def _en_article_for_number(num_text: str) -> str:
    whole = num_text.split(".", 1)[0]
    if whole in _EN_AN_LEADING_NUMS or (len(whole) == 2 and whole.startswith("8")):
        return "an"
    return "a"


def _join_natural(items: Sequence[str], language: BriefingLanguage) -> str:
    if not items:
        return ""
    if len(items) == 1:
        return items[0]
    if language == "en":
        return f"{', '.join(items[:-1])} and {items[-1]}"
    if language == "es":
        conj = " e " if items[-1].casefold().startswith(("i", "hi")) else " y "
        return f"{', '.join(items[:-1])}{conj}{items[-1]}"
    return "、".join(items)


def _format_constraint_conflict(conflict_key: str, language: BriefingLanguage) -> str:
    norm = conflict_key.strip().casefold().replace(" ", "_")
    templates: dict[str, dict[BriefingLanguage, str]] = {
        "location": {
            "en": "A required location constraint conflicts with your current preferences.",
            "es": "Una restricción obligatoria de ubicación entra en conflicto con tus preferencias actuales.",
            "zh": "该职位的地点要求与你当前的偏好存在冲突。",
        },
        "workplace_mode": {
            "en": "The role's workplace mode conflicts with your current preferences.",
            "es": "La modalidad de trabajo del puesto entra en conflicto con tus preferencias actuales.",
            "zh": "该职位的工作模式与你当前的偏好存在冲突。",
        },
        "employment_type": {
            "en": "The role's employment type conflicts with your current preferences.",
            "es": "El tipo de contrato del puesto entra en conflicto con tus preferencias actuales.",
            "zh": "该职位的雇佣类型与你当前的偏好存在冲突。",
        },
        "minimum_salary": {
            "en": "The role's listed compensation conflicts with your current preferences.",
            "es": "La compensación publicada del puesto entra en conflicto con tus preferencias actuales.",
            "zh": "该职位公布的薪酬范围与你当前的偏好存在冲突。",
        },
        "excluded_employer": {
            "en": "This employer matches your excluded-employers preference.",
            "es": "Este empleador coincide con tu lista de empleadores excluidos.",
            "zh": "该雇主位于你当前的排除雇主列表中。",
        },
        "excluded_industry": {
            "en": "This industry matches your excluded-industries preference.",
            "es": "Este sector coincide con tu lista de sectores excluidos.",
            "zh": "该行业位于你当前的排除行业列表中。",
        },
        "mandatory_requirements": {
            "en": "A mandatory requirement conflicts with your current preferences.",
            "es": "Un requisito obligatorio entra en conflicto con tus preferencias actuales.",
            "zh": "一项硬性要求与你当前的偏好存在冲突。",
        },
    }
    if norm in templates:
        return templates[norm][language]
    label = conflict_key.replace("_", " ").strip()
    if language == "en":
        return f"A {label} constraint conflicts with your current preferences."
    if language == "es":
        return f"Una restricción de {label} entra en conflicto con tus preferencias actuales."
    return f"与 {label} 相关的要求和你当前的偏好存在冲突。"


def _default_match_next_action(
    data: MatchBriefingData,
    conflicts: Sequence[str],
    unknowns: Sequence[str],
    language: BriefingLanguage,
) -> str:
    if data.eligibility_state == EligibilityState.blocked or conflicts:
        if language == "en":
            return "Review the constraint conflicts before deciding whether to prepare an application."
        if language == "es":
            return "Revisa los conflictos de restricciones antes de decidir si preparas una candidatura."
        return "在决定是否准备申请前，请先核对硬性条件冲突。"
    if data.eligibility_state == EligibilityState.needs_review or unknowns:
        if language == "en":
            return "Review the match evidence and remaining unknowns before preparing your application."
        if language == "es":
            return "Revisa la evidencia de la coincidencia y los datos sin confirmar antes de preparar tu candidatura."
        return "在准备申请材料前，请先核对匹配证据和仍未知的信息。"
    if language == "en":
        return "Review the match evidence before preparing your application."
    if language == "es":
        return "Revisa la evidencia de la coincidencia antes de preparar tu candidatura."
    return "在准备申请材料前，请先核对匹配证据。"


def _default_application_next_action(
    data: ApplicationBriefingData,
    language: BriefingLanguage,
) -> str:
    if data.state == ApplicationState.submitted:
        if language == "en":
            return "No further action is required in JOBN."
        if language == "es":
            return "No se requiere ninguna acción adicional en JOBN."
        return "JOBN 中无需进一步操作。"
    if data.state == ApplicationState.withdrawn:
        if language == "en":
            return "No further action is required for this withdrawn application."
        if language == "es":
            return "No se requiere ninguna acción adicional para esta candidatura retirada."
        return "此已撤回申请无需进一步操作。"
    if data.is_stale or data.state == ApplicationState.stale:
        if language == "en":
            return "Review your updated sources and approved documents before approving this packet."
        if language == "es":
            return "Revisa tus fuentes actualizadas y documentos aprobados antes de aprobar este paquete."
        return "在批准此材料包前，请先核对已更新的源信息与已批准文档。"
    if data.state == ApplicationState.opened_external:
        if language == "en":
            return "Submit on the employer's site yourself, then mark it in JOBN if you choose."
        if language == "es":
            return "Envía la candidatura tú mismo en la web del empleador y márcala después en JOBN si lo deseas."
        return "请在雇主网站自行提交申请，随后可选择在 JOBN 中手动标记。"
    if data.state == ApplicationState.approved:
        if language == "en":
            return "Open the employer's official application when you are ready."
        if language == "es":
            return "Abre la solicitud oficial del empleador cuando estés listo."
        return "准备好后，你可以自行打开雇主的官方申请页面。"
    if data.state == ApplicationState.ready_for_review or data.is_ready:
        if language == "en":
            return "Review the packet before approving it."
        if language == "es":
            return "Revisa el paquete antes de aprobarlo localmente."
        return "请在批准前仔细审核该申请材料包。"
    if (
        data.outstanding_sensitive_count > 0
        or data.questions_needing_input_count > 0
        or data.state == ApplicationState.needs_input
    ):
        if language == "en":
            return "Answer the remaining questions before review."
        if language == "es":
            return "Responde las preguntas pendientes antes de revisar el paquete."
        return "请先回答剩余问题，再进行审核。"
    if not data.resume_approved:
        if language == "en":
            return "Attach a current, approved resume before preparing for review."
        if language == "es":
            return "Adjunta un CV vigente y aprobado antes de preparar la revisión."
        return "在准备审核前，请先附加一份当前有效的已批准简历。"
    if language == "en":
        return "Complete packet preparation and check readiness before review."
    if language == "es":
        return "Completa la preparación del paquete y comprueba su estado antes de revisarlo."
    return "请完成材料包准备并在审核前检查就绪状态。"


def _assemble_bounded_transcript(
    required_sentences: Sequence[str],
    optional_sentences: Sequence[str],
    *,
    language: BriefingLanguage,
    excluded_terms: Sequence[str] = (),
) -> tuple[str, bool, bool]:
    """
    Assemble transcript within `MAX_TRANSCRIPT_CHARS` without breaking mid-sentence when avoidable,
    then run final defense-in-depth PII sweep.
    Returns `(transcript, pii_redacted, truncated)`.
    """
    sep = "" if language == "zh" else " "
    truncated = False

    def _clean_list(parts: Sequence[str]) -> list[str]:
        return [p.strip() for p in parts if p and p.strip()]

    req = _clean_list(required_sentences)
    opt = _clean_list(optional_sentences)

    selected = list(req)
    for sentence in opt:
        candidate = sep.join(selected + [sentence])
        if len(candidate) <= MAX_TRANSCRIPT_CHARS:
            selected.append(sentence)
        else:
            truncated = True

    transcript = sep.join(selected)
    if len(transcript) > MAX_TRANSCRIPT_CHARS:
        transcript, cut = _truncate_text(transcript, MAX_TRANSCRIPT_CHARS - 1)
        if cut:
            truncated = True
            end_punct = "。" if language == "zh" else "."
            if transcript and not transcript.endswith((".", "!", "?", "。")):
                transcript = f"{transcript}{end_punct}"

    # Final defense-in-depth PII sweep across the complete transcript
    transcript, final_pii = _strip_pii_patterns(transcript, excluded_terms=excluded_terms)
    if len(transcript) > MAX_TRANSCRIPT_CHARS:
        transcript, _ = _truncate_text(transcript, MAX_TRANSCRIPT_CHARS)
        truncated = True
    return transcript, final_pii, truncated


def build_match_briefing(
    data: MatchBriefingData,
    *,
    language: BriefingLanguage = "en",
    excluded_terms: Sequence[str] = (),
) -> VoiceBriefing:
    """Build a deterministic, privacy-safe match compatibility voice briefing."""
    role_fallback = {"en": "target role", "es": "puesto objetivo", "zh": "目标职位"}[language]
    company_fallback = {"en": "the employer", "es": "la empresa", "zh": "该雇主"}[language]

    role, pii_role, trunc_role = _sanitize_field(
        data.role_title,
        max_chars=MAX_TITLE_CHARS,
        excluded_terms=excluded_terms,
        fallback=role_fallback,
    )
    company, pii_company, trunc_company = _sanitize_field(
        data.company,
        max_chars=MAX_COMPANY_CHARS,
        excluded_terms=excluded_terms,
        fallback=company_fallback,
    )
    verified_skills, pii_skills, trunc_skills = _normalize_dedupe_and_bound(
        data.verified_skills,
        max_item_chars=MAX_SKILL_CHARS,
        max_items=MAX_VERIFIED_SKILLS,
        excluded_terms=excluded_terms,
    )
    skill_gaps, pii_gaps, trunc_gaps = _normalize_dedupe_and_bound(
        data.skill_gaps,
        max_item_chars=MAX_SKILL_CHARS,
        max_items=MAX_SKILL_GAPS,
        excluded_terms=excluded_terms,
    )
    unknowns, pii_unknowns, trunc_unknowns = _normalize_dedupe_and_bound(
        data.unknowns,
        max_item_chars=MAX_UNKNOWN_CHARS,
        max_items=MAX_UNKNOWNS,
        excluded_terms=excluded_terms,
    )
    conflicts, pii_conflicts, trunc_conflicts = _normalize_dedupe_and_bound(
        data.hard_constraint_conflicts,
        max_item_chars=MAX_CONFLICT_CHARS,
        max_items=MAX_CONFLICTS,
        excluded_terms=excluded_terms,
    )

    pii_next = False
    trunc_next = False
    if data.next_action:
        next_action, pii_next, trunc_next = _sanitize_field(
            data.next_action,
            max_chars=MAX_NEXT_ACTION_CHARS,
            excluded_terms=excluded_terms,
        )
        if next_action and not next_action.endswith((".", "!", "?", "。")):
            next_action += "。" if language == "zh" else "."
    else:
        next_action = _default_match_next_action(data, conflicts, unknowns, language)

    score_str = _format_number(data.compatibility_score)
    coverage_str = _format_number(data.evidence_coverage)

    if language == "en":
        article = _en_article_for_number(score_str)
        lead = (
            f"You have {article} {score_str} out of 100 compatibility score "
            f"for the {role} role at {company}."
        )
        optional: list[str] = []
        if data.evidence_coverage > 0:
            optional.append(
                f"Verified evidence covers {coverage_str} percent of the evaluated criteria."
            )
        if verified_skills:
            verb = "is" if len(verified_skills) == 1 else "are"
            optional.append(
                f"{_join_natural(verified_skills, 'en')} {verb} supported by verified evidence."
            )
        if skill_gaps:
            joined_gaps = _join_natural(skill_gaps, "en")
            pronoun = "it" if len(skill_gaps) == 1 else "they"
            optional.append(
                f"JOBN found no verified evidence for {joined_gaps}, "
                f"so {pronoun} will not be added to your application."
            )
        if unknowns:
            joined_unk = _join_natural(unknowns, "en")
            verb = "remains" if len(unknowns) == 1 else "remain"
            optional.append(f"{joined_unk} {verb} unknown.")
        for conflict in conflicts:
            optional.append(_format_constraint_conflict(conflict, "en"))
    elif language == "es":
        lead = (
            f"Tienes una compatibilidad de {score_str} sobre 100 "
            f"con el puesto de {role} en {company}."
        )
        optional = []
        if data.evidence_coverage > 0:
            optional.append(
                f"La evidencia verificada cubre el {coverage_str} por ciento de los criterios evaluados."
            )
        if verified_skills:
            verb = "cuenta" if len(verified_skills) == 1 else "cuentan"
            optional.append(
                f"{_join_natural(verified_skills, 'es')} {verb} con evidencia verificada."
            )
        if skill_gaps:
            joined_gaps = _join_natural(skill_gaps, "es")
            optional.append(
                f"JOBN no encontró evidencia verificada de {joined_gaps}, "
                "así que no añadirá esa información a tu candidatura."
            )
        if unknowns:
            joined_unk = _join_natural(unknowns, "es")
            verb = "sigue" if len(unknowns) == 1 else "siguen"
            optional.append(f"{joined_unk} {verb} sin confirmar.")
        for conflict in conflicts:
            optional.append(_format_constraint_conflict(conflict, "es"))
    else:
        lead = f"你与 {company} 的 {role} 职位匹配度为 {score_str}/100。"
        optional = []
        if data.evidence_coverage > 0:
            optional.append(f"已验证证据覆盖了 {coverage_str}% 的评估条件。")
        if verified_skills:
            optional.append(f"{_join_natural(verified_skills, 'zh')} 已有已验证证据支持。")
        if skill_gaps:
            optional.append(
                f"JOBN 未找到关于 {_join_natural(skill_gaps, 'zh')} 的已验证证据，"
                "因此不会将其加入你的申请材料。"
            )
        if unknowns:
            optional.append(f"{_join_natural(unknowns, 'zh')} 仍处于未知状态。")
        for conflict in conflicts:
            optional.append(_format_constraint_conflict(conflict, "zh"))

    required_sentences = [lead]
    if next_action:
        optional.append(next_action)

    transcript, final_pii, trunc_final = _assemble_bounded_transcript(
        required_sentences,
        optional,
        language=language,
        excluded_terms=excluded_terms,
    )

    any_pii = any(
        (pii_role, pii_company, pii_skills, pii_gaps, pii_unknowns, pii_conflicts, pii_next, final_pii)
    )
    any_trunc = any(
        (
            trunc_role,
            trunc_company,
            trunc_skills,
            trunc_gaps,
            trunc_unknowns,
            trunc_conflicts,
            trunc_next,
            trunc_final,
        )
    )

    return VoiceBriefing(
        kind="match",
        language=language,
        transcript=transcript,
        character_count=len(transcript),
        contains_sensitive_data=False,
        metadata=VoiceBriefingMetadata(
            pii_redacted=any_pii,
            sensitive_content_included=False,
            truncated=any_trunc,
            source_item_counts={
                "verified_skills": len(verified_skills),
                "skill_gaps": len(skill_gaps),
                "unknowns": len(unknowns),
                "hard_constraint_conflicts": len(conflicts),
            },
        ),
    )


def _application_state_sentence(
    state: ApplicationState,
    *,
    role: str,
    company: str,
    language: BriefingLanguage,
) -> str:
    """Mandatory M06 human-boundary lifecycle statements."""
    if language == "en":
        mapping = {
            ApplicationState.draft: (
                f"For the {role} role at {company}, your application packet is still being prepared."
            ),
            ApplicationState.needs_input: (
                f"For the {role} role at {company}, your application still needs information from you."
            ),
            ApplicationState.ready_for_review: (
                f"For the {role} role at {company}, your application packet is ready for your review."
            ),
            ApplicationState.approved: (
                f"For the {role} role at {company}, your application packet is approved locally. "
                "Nothing has been submitted."
            ),
            ApplicationState.opened_external: (
                f"For the {role} role at {company}, you opened the employer's application page. "
                "JOBN has not confirmed a submission."
            ),
            ApplicationState.submitted: (
                f"For the {role} role at {company}, you marked this application as submitted manually."
            ),
            ApplicationState.withdrawn: (
                f"For the {role} role at {company}, you marked this application as withdrawn."
            ),
            ApplicationState.stale: (
                f"For the {role} role at {company}, the application needs review "
                "because its source information changed."
            ),
        }
        return mapping[state]

    if language == "es":
        mapping = {
            ApplicationState.draft: (
                f"Para el puesto de {role} en {company}, tu paquete de candidatura todavía está en preparación."
            ),
            ApplicationState.needs_input: (
                f"Para el puesto de {role} en {company}, tu candidatura todavía necesita información tuya."
            ),
            ApplicationState.ready_for_review: (
                f"Para el puesto de {role} en {company}, tu paquete de candidatura está listo para tu revisión."
            ),
            ApplicationState.approved: (
                f"Para el puesto de {role} en {company}, tu paquete de candidatura está aprobado localmente. "
                "No se ha enviado nada."
            ),
            ApplicationState.opened_external: (
                f"Para el puesto de {role} en {company}, abriste la página de solicitud del empleador. "
                "JOBN no ha confirmado ningún envío."
            ),
            ApplicationState.submitted: (
                f"Para el puesto de {role} en {company}, marcaste esta candidatura como enviada manualmente."
            ),
            ApplicationState.withdrawn: (
                f"Para el puesto de {role} en {company}, marcaste esta candidatura como retirada."
            ),
            ApplicationState.stale: (
                f"Para el puesto de {role} en {company}, la candidatura necesita revisión "
                "porque cambió su información de origen."
            ),
        }
        return mapping[state]

    mapping = {
        ApplicationState.draft: f"关于 {company} 的 {role} 职位，你的申请材料包仍在准备中。",
        ApplicationState.needs_input: f"关于 {company} 的 {role} 职位，你的申请仍需要你补充信息。",
        ApplicationState.ready_for_review: f"关于 {company} 的 {role} 职位，你的申请材料包已准备好供你审核。",
        ApplicationState.approved: (
            f"关于 {company} 的 {role} 职位，你的申请材料包已在本地批准，尚未提交任何申请。"
        ),
        ApplicationState.opened_external: (
            f"关于 {company} 的 {role} 职位，你已打开雇主的申请页面。JOBN 未确认已提交。"
        ),
        ApplicationState.submitted: f"关于 {company} 的 {role} 职位，你已手动将此申请标记为已提交。",
        ApplicationState.withdrawn: f"关于 {company} 的 {role} 职位，你已将此申请标记为已撤回。",
        ApplicationState.stale: f"关于 {company} 的 {role} 职位，由于源信息已变更，此申请需要重新审核。",
    }
    return mapping[state]


def build_application_briefing(
    data: ApplicationBriefingData,
    *,
    language: BriefingLanguage = "en",
    excluded_terms: Sequence[str] = (),
) -> VoiceBriefing:
    """
    Build a deterministic, privacy-safe application status voice briefing.
    Never exposes raw answers or sensitive/legal/EEO question content.
    """
    role_fallback = {"en": "target role", "es": "puesto objetivo", "zh": "目标职位"}[language]
    company_fallback = {"en": "the employer", "es": "la empresa", "zh": "该雇主"}[language]

    role, pii_role, trunc_role = _sanitize_field(
        data.role_title,
        max_chars=MAX_TITLE_CHARS,
        excluded_terms=excluded_terms,
        fallback=role_fallback,
    )
    company, pii_company, trunc_company = _sanitize_field(
        data.company,
        max_chars=MAX_COMPANY_CHARS,
        excluded_terms=excluded_terms,
        fallback=company_fallback,
    )

    pii_next = False
    trunc_next = False
    if data.next_action:
        next_action, pii_next, trunc_next = _sanitize_field(
            data.next_action,
            max_chars=MAX_NEXT_ACTION_CHARS,
            excluded_terms=excluded_terms,
        )
        if next_action and not next_action.endswith((".", "!", "?", "。")):
            next_action += "。" if language == "zh" else "."
    else:
        next_action = _default_application_next_action(data, language)

    lead = _application_state_sentence(
        data.state,
        role=role,
        company=company,
        language=language,
    )

    optional: list[str] = []

    # Document readiness summary (only for non-terminal states)
    if data.state not in (ApplicationState.submitted, ApplicationState.withdrawn):
        if language == "en":
            if data.resume_approved and data.cover_letter_attached and data.cover_letter_approved:
                optional.append("Your tailored resume and cover letter are approved and current.")
            elif data.resume_approved and data.cover_letter_attached and not data.cover_letter_approved:
                optional.append(
                    "Your tailored resume is approved, while the attached cover letter needs approval or refresh."
                )
            elif data.resume_approved:
                optional.append("Your tailored resume is approved and current.")
            else:
                optional.append("An approved and current resume is still required.")
        elif language == "es":
            if data.resume_approved and data.cover_letter_attached and data.cover_letter_approved:
                optional.append("Tu CV adaptado y tu carta de presentación están aprobados y vigentes.")
            elif data.resume_approved and data.cover_letter_attached and not data.cover_letter_approved:
                optional.append(
                    "Tu CV adaptado está aprobado, pero la carta adjunta necesita aprobación o actualización."
                )
            elif data.resume_approved:
                optional.append("Tu CV adaptado está aprobado y vigente.")
            else:
                optional.append("Todavía se necesita un CV aprobado y vigente.")
        else:
            if data.resume_approved and data.cover_letter_attached and data.cover_letter_approved:
                optional.append("你的定制简历和求职信均已批准且处于有效状态。")
            elif data.resume_approved and data.cover_letter_attached and not data.cover_letter_approved:
                optional.append("你的定制简历已批准，但附带的求职信需要批准或更新。")
            elif data.resume_approved:
                optional.append("你的定制简历已批准且处于有效状态。")
            else:
                optional.append("仍需要一份已批准且有效的简历。")

        # Question counts only — NEVER sensitive answer content
        if data.outstanding_sensitive_count > 0:
            n = data.outstanding_sensitive_count
            if language == "en":
                optional.append(
                    "One sensitive question still requires your input."
                    if n == 1
                    else f"{n} sensitive questions still require your input."
                )
            elif language == "es":
                optional.append(
                    "Una pregunta sensible todavía requiere tu respuesta manual."
                    if n == 1
                    else f"{n} preguntas sensibles todavía requieren tu respuesta manual."
                )
            else:
                optional.append(f"还有 {n} 个敏感问题需要你手动填写。")

        remaining_non_sensitive = max(
            0, data.questions_needing_input_count - data.outstanding_sensitive_count
        )
        if remaining_non_sensitive > 0:
            n = remaining_non_sensitive
            if language == "en":
                optional.append(
                    "One additional required question still needs your input."
                    if n == 1
                    else f"{n} additional required questions still need your input."
                )
            elif language == "es":
                optional.append(
                    "Una pregunta obligatoria adicional todavía necesita tu respuesta."
                    if n == 1
                    else f"{n} preguntas obligatorias adicionales todavía necesitan tu respuesta."
                )
            else:
                optional.append(f"另有 {n} 个必填问题仍需补充。")
        elif (
            data.required_question_count > 0
            and data.outstanding_sensitive_count == 0
            and data.questions_needing_input_count == 0
        ):
            if language == "en":
                optional.append("All required questions are complete.")
            elif language == "es":
                optional.append("Todas las preguntas obligatorias están completas.")
            else:
                optional.append("所有必填问题已完成。")

        if data.is_stale and data.state != ApplicationState.stale:
            if language == "en":
                optional.append("Source information changed, so this packet requires re-review.")
            elif language == "es":
                optional.append("La información de origen cambió, así que este paquete requiere nueva revisión.")
            else:
                optional.append("源信息已发生变更，此材料包需要重新审核。")

    required_sentences = [lead]
    if next_action:
        optional.append(next_action)

    transcript, final_pii, trunc_final = _assemble_bounded_transcript(
        required_sentences,
        optional,
        language=language,
        excluded_terms=excluded_terms,
    )

    any_pii = any((pii_role, pii_company, pii_next, final_pii))
    any_trunc = any((trunc_role, trunc_company, trunc_next, trunc_final))

    return VoiceBriefing(
        kind="application",
        language=language,
        transcript=transcript,
        character_count=len(transcript),
        contains_sensitive_data=False,
        metadata=VoiceBriefingMetadata(
            pii_redacted=any_pii,
            sensitive_content_included=False,
            truncated=any_trunc,
            source_item_counts={
                "required_questions": data.required_question_count,
                "confirmed_questions": data.confirmed_question_count,
                "questions_needing_input": data.questions_needing_input_count,
                "outstanding_sensitive": data.outstanding_sensitive_count,
            },
        ),
    )


def build_voice_briefing(
    payload: MatchBriefingData | ApplicationBriefingData,
    *,
    language: BriefingLanguage = "en",
    excluded_terms: Sequence[str] = (),
) -> VoiceBriefing:
    """Unified deterministic entry point for match and application voice briefings."""
    if isinstance(payload, MatchBriefingData):
        return build_match_briefing(
            payload,
            language=language,
            excluded_terms=excluded_terms,
        )
    return build_application_briefing(
        payload,
        language=language,
        excluded_terms=excluded_terms,
    )


def match_briefing_from_result(
    result: MatchResult,
    *,
    role_title: str,
    company: str,
) -> MatchBriefingData:
    """
    Pure read-only adapter from M04 `MatchResult` into minimized `MatchBriefingData`.
    Includes ONLY real `FAIL` hard constraints (never converts `UNKNOWN` into conflict)
    and never extracts skills from free-text job descriptions.
    """
    conflicts = sorted(
        key
        for key, constraint in result.hard_constraints.items()
        if constraint.state == ConstraintState.failed
    )
    return MatchBriefingData(
        role_title=role_title,
        company=company,
        compatibility_score=result.score,
        evidence_coverage=result.evidence_coverage,
        verified_skills=list(result.matched_skills),
        skill_gaps=list(result.skill_gaps),
        unknowns=list(result.unknowns),
        hard_constraint_conflicts=conflicts,
        eligibility_state=result.eligibility_state,
    )


def application_briefing_from_packet(
    packet: ApplicationPacket,
    *,
    role_title: str,
    company: str,
    readiness: ApplicationReadinessReport | None = None,
) -> ApplicationBriefingData:
    """
    Pure read-only adapter from M06 `ApplicationPacket` (and optional `ApplicationReadinessReport`)
    into minimized `ApplicationBriefingData`.
    Reads aggregate metadata counts only — NEVER reads `question.prompt` or `answer.answer_text`.
    """
    required_count = sum(1 for q in packet.questions if q.required)
    confirmed_count = sum(
        1 for q in packet.questions if q.answer and q.answer.status == AnswerStatus.user_confirmed
    )

    if readiness is not None:
        resume_approved = readiness.has_approved_resume
        cover_letter_approved = readiness.has_approved_cover_letter
        needing_input_count = len(readiness.missing_required_question_ids)
        outstanding_sensitive_count = len(readiness.unconfirmed_sensitive_question_ids)
        is_stale = readiness.is_stale
        is_ready = readiness.is_ready
        staleness_reasons = list(readiness.staleness.reasons)
    else:
        resume_approved = bool(packet.resume_document_id) and packet.state != ApplicationState.stale
        cover_letter_approved = (
            bool(packet.cover_letter_document_id) and packet.state != ApplicationState.stale
        )
        outstanding_sensitive_count = sum(
            1
            for q in packet.questions
            if q.required
            and q.sensitivity
            in (QuestionSensitivity.manual_only, QuestionSensitivity.requires_user_confirmation)
            and (q.answer is None or q.answer.status != AnswerStatus.user_confirmed)
        )
        needing_input_count = sum(
            1
            for q in packet.questions
            if q.required
            and (
                q.answer is None
                or q.answer.status in (AnswerStatus.needs_input, AnswerStatus.manual_only)
                or (
                    q.sensitivity
                    in (
                        QuestionSensitivity.manual_only,
                        QuestionSensitivity.requires_user_confirmation,
                    )
                    and q.answer.status != AnswerStatus.user_confirmed
                )
            )
        )
        is_stale = packet.state == ApplicationState.stale
        is_ready = packet.state == ApplicationState.ready_for_review
        staleness_reasons = []

    return ApplicationBriefingData(
        role_title=role_title,
        company=company,
        state=packet.state,
        resume_approved=resume_approved,
        cover_letter_attached=bool(packet.cover_letter_document_id),
        cover_letter_approved=cover_letter_approved,
        required_question_count=required_count,
        confirmed_question_count=confirmed_count,
        questions_needing_input_count=needing_input_count,
        outstanding_sensitive_count=outstanding_sensitive_count,
        is_stale=is_stale,
        is_ready=is_ready,
        staleness_reasons=staleness_reasons,
    )
