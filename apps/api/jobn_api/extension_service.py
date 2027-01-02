"""HITL form-assist suggestions and user-confirmed submission records."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from typing import Any

from .application_models import (
    AnswerStatus,
    ApplicationPacket,
    ApplicationState,
    QuestionSensitivity,
)
from .application_service import ApplicationService
from .application_validation import classify_question_sensitivity
from .extension_models import (
    AssistableApplicationSummary,
    ExtensionMarkSubmittedResponse,
    FormAssistFieldSuggestion,
    FormAssistRequest,
    FormAssistResponse,
    InspectedFormField,
    ReasonCode,
)
from .job_capture import validate_capture_url
from .job_repository import JobRepository
from .models import ReviewState
from .quest_service import SAFE_DEFAULT_RULES
from .repository import NotFoundError, Repository

ASSISTABLE_STATES = frozenset(
    {ApplicationState.approved, ApplicationState.opened_external}
)

_HUMAN_BOUNDARY = (
    "JOBN never submits applications. Review every field, copy or fill only after "
    "explicit confirmation, and click Submit yourself on the employer site."
)

_TOKEN_RE = re.compile(r"[a-z0-9]+")
_SKIP_INPUT_TYPES = frozenset(
    {"hidden", "submit", "button", "reset", "image", "file", "password"}
)


def _tokens(value: str) -> set[str]:
    return {token for token in _TOKEN_RE.findall(value.casefold()) if len(token) > 1}


def _match_score(label: str, prompt: str) -> float:
    left = label.casefold().strip()
    right = prompt.casefold().strip()
    if not left or not right:
        return 0.0
    if left == right:
        return 1.0
    if left in right or right in left:
        return 0.92
    left_tokens = _tokens(left)
    right_tokens = _tokens(right)
    if not left_tokens or not right_tokens:
        return 0.0
    overlap = len(left_tokens & right_tokens)
    return overlap / max(len(left_tokens), len(right_tokens))


def _extension_manual_only(label: str, sensitivity: QuestionSensitivity) -> bool:
    """M12 treats legal, sponsorship, salary, and confirmation-gated items as manual-only."""
    if sensitivity in {
        QuestionSensitivity.manual_only,
        QuestionSensitivity.requires_user_confirmation,
    }:
        return True
    detected = classify_question_sensitivity(label)
    return detected in {
        QuestionSensitivity.manual_only,
        QuestionSensitivity.requires_user_confirmation,
    }


_CHOICE_TYPES = frozenset({"checkbox", "radio"})
_POLICY_RANK = {"auto_fill": 0, "ask_first": 1, "never_auto": 2}
_TRUE_WORDS = frozenset({"true", "yes", "y", "si", "1", "checked", "on"})
_FALSE_WORDS = frozenset({"false", "no", "n", "0", "unchecked", "off"})

# Order matters: the strictest built-in categories are checked first.
_RULE_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "diversity_consent",
        re.compile(
            r"\b(diversity|diversidad|demographic\w*|demografic\w*|eeo|equal (employment )?opportunity"
            r"|gender|genero|ethnicit\w*|etnia|race|disabilit\w*|discapacidad|veteran\w*)\b"
        ),
    ),
    (
        "legal_declaration",
        re.compile(
            r"\b(legal declaration|declaracion|i certify|certify|attest\w*|i declare|i agree"
            r"|terms|condiciones|terminos|privacy|privacidad|gdpr|rgpd|consent\w*|acknowledge"
            r"|acepto|under penalty|background check|non ?compete)\b"
        ),
    ),
    (
        "visa_sponsorship",
        re.compile(r"\b(visa|visado|sponsor\w*|patrocinio|h ?1b|immigration|inmigracion)\b"),
    ),
    (
        "work_auth",
        re.compile(
            r"\b(work auth\w*|authori[sz]\w* to work|eligible to work|eligibility to work"
            r"|right to work|work permit|permiso de trabajo|autoriza\w* (para|a) trabajar)\b"
        ),
    ),
    (
        "relocation",
        re.compile(r"\b(relocat\w*|reubica\w*|traslad\w*|mudar\w*|mudanza)\b"),
    ),
)
# A stored yes/no cannot be applied safely when the wording inverts or mixes questions.
_AMBIGUOUS_WORDING = re.compile(
    r"\b(not|no|never|without|dont|don t|won t|wont|cannot|can t|unable|unwilling|sin|nunca"
    r"|opt out|unsubscribe|decline|refuse)\b"
)
_THIRD_PARTY = re.compile(
    r"\b(company|employer|empresa|empleador|reference\w*|referencia\w*|referee|referr\w*"
    r"|recruiter|manager|emergency|emergencia|school|university|universidad|institution"
    r"|first|last|middle|given|family|surname|apellido\w*|preferred|user ?name|usuario"
    r"|job|office|oficina|desired|deseada|extension|code|codigo|confirm\w*|search|buscar)\b"
)
_PROFILE_FIELDS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("linkedin", re.compile(r"\blinked ?in\b")),
    ("github", re.compile(r"\bgit ?hub\b")),
    ("email", re.compile(r"\b(e ?mail|correo)\b")),
    ("phone", re.compile(r"\b(phone|telephone|mobile|telefono|movil|celular)\b")),
    ("name", re.compile(r"^(your |tu |su )?(full ?name|name|nombre|nombre completo|nombre y apellidos?)$")),
    ("location", re.compile(r"^(your |tu |current |actual )?(location|ubicacion|city|ciudad|localidad)( actual| current)?$|^location city$")),
    ("portfolio", re.compile(r"\b(portfolio|portafolio|website|web site|sitio web|pagina web|personal site)\b")),
    ("link", re.compile(r"^(other |otro )?(professional )?(link|enlace|url|links|enlaces)s?( profesional(es)?)?$")),
)
_FACT_ALIASES = {
    "availability": {"availability", "availability notice", "notice period", "disponibilidad", "preaviso"},
    "skill": {"skill", "skills", "habilidades", "competencias", "technical skills"},
    "certification": {"certification", "certifications", "certificaciones", "certificacion"},
    "language": {"language", "languages", "idiomas", "idioma"},
    "headline": {"headline", "titular"},
    "education": {"education", "educacion", "formacion"},
}
_FACT_NOISE = frozenset({"your", "tu", "tus", "su", "sus", "what", "is", "are", "cual", "es", "the", "optional", "opcional", "required"})


@dataclass(frozen=True)
class _Rule:
    pattern: str
    policy: str
    default_value: bool | None = None


@dataclass
class _AssistContext:
    profile: Any | None = None
    facts: list[Any] = field(default_factory=list)
    rules: dict[str, _Rule] = field(default_factory=dict)


def _normalize(value: str | None) -> str:
    text = re.sub(r"([a-z])([A-Z])", r"\1 \2", value or "")
    text = unicodedata.normalize("NFKD", text.casefold())
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    return " ".join(re.findall(r"[a-z0-9]+", text))


def _as_bool(value: str | None) -> str | None:
    word = _normalize(value)
    if word in _TRUE_WORDS:
        return "true"
    if word in _FALSE_WORDS:
        return "false"
    return None


def _fact_text(value: dict[str, Any]) -> str | None:
    parts = []
    for item in value.values():
        if isinstance(item, bool):
            parts.append("true" if item else "false")
        elif isinstance(item, (str, int, float)) and str(item).strip():
            parts.append(str(item).strip())
    return ", ".join(parts) or None


def _fact_key(value: str) -> str:
    key = " ".join(t for t in _normalize(value).split() if t not in _FACT_NOISE)
    for canonical, aliases in _FACT_ALIASES.items():
        if key in aliases:
            return canonical
    return key


def _builtin_rules(text: str) -> list[str]:
    return [name for name, pattern in _RULE_PATTERNS if pattern.search(text)]


def _resolve_rule(context: _AssistContext, label: str, name: str) -> _Rule | None:
    text = f"{label} {name}".strip()
    matches = [context.rules[key] for key in _builtin_rules(text) if key in context.rules]
    for key, rule in context.rules.items():
        if key in SAFE_DEFAULT_RULES:
            continue
        needle = _normalize(key)
        if needle and (needle == name or f" {needle} " in f" {label} "):
            matches.append(rule)
    if not matches:
        return None
    return max(matches, key=lambda rule: _POLICY_RANK.get(rule.policy, 2))


def _profile_key(label: str, name: str, input_type: str) -> str | None:
    for text in (label, name):
        if not text:
            continue
        cleaned = re.sub(r"\b(required|optional|obligatorio|opcional)\b", "", text).strip()
        if cleaned in {"nombre y apellidos", "nombre y apellido"}:
            return "name"
        if _THIRD_PARTY.search(cleaned):
            return None
        if len(cleaned.split()) > 5:
            continue
        for key, pattern in _PROFILE_FIELDS:
            if pattern.search(cleaned):
                return key
    if not _THIRD_PARTY.search(f"{label} {name}"):
        return {"email": "email", "tel": "phone"}.get(input_type)
    return None


def _profile_value(profile: Any, key: str) -> str | None:
    if profile is None:
        return None
    links = [str(link) for link in profile.professional_links]
    if key in {"linkedin", "github"}:
        return next((link for link in links if key in link.casefold()), None)
    if key == "portfolio":
        return str(profile.portfolio) if profile.portfolio else None
    if key == "link":
        return links[0] if links else (str(profile.portfolio) if profile.portfolio else None)
    value = getattr(profile, key, None)
    return str(value) if value else None


def _fact_value(context: _AssistContext, label: str, name: str) -> str | None:
    keys = {key for key in (_fact_key(label), _fact_key(name)) if key}
    values: list[str] = []
    for fact in context.facts:
        if fact.review_state != ReviewState.confirmed:
            continue
        fact_type = _normalize(fact.fact_type)
        if _fact_key(fact_type) not in keys:
            continue
        if _builtin_rules(fact_type) or _extension_manual_only(
            fact_type, QuestionSensitivity.standard
        ):
            continue
        text = _fact_text(fact.value)
        if text and text not in values:
            values.append(text)
    return ", ".join(values) or None


_SOURCE_CODES: dict[str, ReasonCode] = {
    "application": "package_answer",
    "profile": "profile_field",
    "confirmed_fact": "confirmed_fact",
}


def _with_reason_code(item: FormAssistFieldSuggestion) -> FormAssistFieldSuggestion:
    if item.reason_code is not None:
        return item
    code: ReasonCode = "no_answer_available"
    if item.source == "checkbox_rule":
        code = "checkbox_rule_auto" if item.policy == "auto_fill" else "checkbox_rule_ask_first"
    elif item.source is not None:
        code = _SOURCE_CODES[item.source]
    return item.model_copy(update={"reason_code": code})


class ExtensionAssistService:
    def __init__(
        self,
        application_service: ApplicationService,
        job_repository: JobRepository,
        profile_repository: Repository,
    ):
        self.application_service = application_service
        self.job_repository = job_repository
        self.profile_repository = profile_repository

    def list_assistable_applications(self) -> list[AssistableApplicationSummary]:
        summaries: list[AssistableApplicationSummary] = []
        for profile in self.profile_repository.list_profiles():
            packets = self.application_service.list_applications(profile.id)
            for packet in packets:
                if packet.state not in ASSISTABLE_STATES:
                    continue
                try:
                    job = self.job_repository.get_job(packet.job_id)
                except NotFoundError:
                    continue
                summaries.append(
                    AssistableApplicationSummary(
                        id=packet.id,
                        profile_id=profile.id,
                        profile_name=profile.name,
                        job_id=packet.job_id,
                        job_title=job.title,
                        company=job.company,
                        state=packet.state,
                        application_url=packet.application_url or job.application_url,
                        public_job_url=job.public_job_url,
                    )
                )
        return summaries

    def mark_submitted(
        self, application_id: str, *, confirmed_by_user: bool
    ) -> ExtensionMarkSubmittedResponse:
        """Record a submission the user says they made; delegates every M06 check."""
        packet = self.application_service.mark_submitted_manually(
            application_id, explicit_confirmation=confirmed_by_user
        )
        return ExtensionMarkSubmittedResponse(
            id=packet.id,
            profile_id=packet.profile_id,
            state=packet.state,
            submitted_at=packet.submitted_at,
        )

    def suggest_fields(self, request: FormAssistRequest) -> FormAssistResponse:
        packet = self.application_service.get_application(request.application_id)
        if packet.state not in ASSISTABLE_STATES:
            raise PermissionError(
                "Form assist is available only for locally approved application packages."
            )
        if request.page_url:
            validate_capture_url(request.page_url, field_name="page_url")
        context = self._load_context(packet.profile_id)
        suggestions = [
            _with_reason_code(self._suggest_for_field(packet, item, context))
            for item in request.fields
        ]
        return FormAssistResponse(
            application_id=packet.id,
            state=packet.state,
            auto_submit=False,
            human_boundary_notice=_HUMAN_BOUNDARY,
            fields=suggestions,
        )

    def _load_context(self, profile_id: str) -> _AssistContext:
        """Read the packet owner's profile, confirmed facts, and rules without writing."""
        rules = {key: _Rule(key, policy) for key, policy in SAFE_DEFAULT_RULES.items()}
        context = _AssistContext(rules=rules)
        storage = getattr(self.profile_repository, "storage", None)
        if storage is None:
            return context
        context.profile = self.profile_repository.get_profile(profile_id)
        context.facts = [
            fact
            for fact in self.profile_repository.list_facts(profile_id)
            if fact.profile_id == profile_id and fact.review_state == ReviewState.confirmed
        ]
        with storage.transaction() as connection:
            rows = connection.execute(
                "SELECT field_pattern, policy, default_value FROM checkbox_rules "
                "WHERE profile_id=?",
                (profile_id,),
            ).fetchall()
        for row in rows:
            default = row["default_value"]
            rules[row["field_pattern"]] = _Rule(
                row["field_pattern"],
                row["policy"],
                None if default is None else bool(default),
            )
        return context

    def _suggest_for_field(
        self, packet: ApplicationPacket, field: InspectedFormField, context: _AssistContext
    ) -> FormAssistFieldSuggestion:
        base, user_confirmed = self._package_suggestion(packet, field)
        input_type = (field.input_type or "").casefold()
        if input_type in _SKIP_INPUT_TYPES:
            return base
        label, name = _normalize(field.label), _normalize(field.name)
        text = f"{label} {name}".strip()
        rule = _resolve_rule(context, label, name)
        is_choice = input_type in _CHOICE_TYPES
        sensitive = (
            base.manual_only
            or bool(_builtin_rules(text))
            or (bool(name) and _extension_manual_only(name, QuestionSensitivity.standard))
        )
        data = base.model_dump()
        data["rule_pattern"] = rule.pattern if rule else None

        def build(**changes: Any) -> FormAssistFieldSuggestion:
            return FormAssistFieldSuggestion(**{**data, **changes})

        def blocked(reason: str, **changes: Any) -> FormAssistFieldSuggestion:
            return build(
                action="manual_only",
                manual_only=True,
                suggested_value=None,
                source=None,
                reason=reason,
                **changes,
            )

        if rule is not None and rule.policy == "never_auto":
            return blocked(
                "Your checkbox rule keeps this field manual. Answer it yourself.",
                policy="never_auto",
                reason_code="checkbox_rule_manual",
                sensitivity=base.sensitivity
                if base.sensitivity != QuestionSensitivity.standard or not sensitive
                else QuestionSensitivity.manual_only,
            )

        ambiguous = bool(_AMBIGUOUS_WORDING.search(text)) or len(_builtin_rules(text)) > 1
        rule_value = None
        if rule is not None and rule.default_value is not None and not ambiguous:
            rule_value = "true" if rule.default_value else "false"

        if sensitive:
            sensitivity = (
                base.sensitivity
                if base.sensitivity != QuestionSensitivity.standard
                else classify_question_sensitivity(name)
            )
            if sensitivity == QuestionSensitivity.standard:
                sensitivity = QuestionSensitivity.requires_user_confirmation
            if rule is None:
                return blocked(
                    base.reason
                    if base.manual_only
                    else "Sensitive or consequential question. Answer it yourself; "
                    "JOBN will not copy or fill this field.",
                    policy="never_auto",
                    reason_code="sensitive_field_manual",
                    sensitivity=sensitivity,
                )
            # Only an answer the user stored on this exact built-in rule may be offered.
            if is_choice and rule_value is not None and rule.pattern in SAFE_DEFAULT_RULES:
                return build(
                    sensitivity=sensitivity,
                    action="copy_or_confirm_fill",
                    manual_only=False,
                    policy="ask_first",
                    suggested_value=rule_value,
                    source="checkbox_rule",
                    reason="Saved answer from your checkbox rule. Confirm it before filling.",
                )
            code: ReasonCode = "sensitive_field_manual"
            if _AMBIGUOUS_WORDING.search(text):
                code = "sensitive_negative_question"
            elif len(_builtin_rules(text)) > 1:
                code = "sensitive_mixed_question"
            return blocked(
                "Sensitive question. Answer it yourself; JOBN will not fill this field.",
                policy="ask_first",
                reason_code=code,
                sensitivity=sensitivity,
            )

        policy = rule.policy if rule is not None else "ask_first"
        if is_choice:
            value, source = None, None
            if user_confirmed and base.suggested_value:
                value = _as_bool(base.suggested_value)
                if value is None and input_type == "radio":
                    value = base.suggested_value
                source = "application" if value else None
            if value is None and rule_value is not None:
                value, source = rule_value, "checkbox_rule"
            if value is None and not ambiguous:
                value = _as_bool(_fact_value(context, label, name))
                source = "confirmed_fact" if value else None
            if value is None:
                return build(
                    action="none",
                    suggested_value=None,
                    source=None,
                    policy="ask_first",
                    reason="No confirmed answer is available for this choice.",
                )
            return build(
                action="copy_or_confirm_fill",
                suggested_value=value,
                source=source,
                policy=policy,
                reason="Confirmed answer for this choice. Review it before filling.",
            )

        if base.suggested_value:
            return build(policy=policy if user_confirmed else "ask_first")
        if input_type == "textarea" or (field.tag or "").casefold() == "textarea":
            key = None
        else:
            key = _profile_key(label, name, input_type)
        value = _profile_value(context.profile, key) if key else None
        source, reason = "profile", "From your profile. Review it before filling."
        if value is None:
            value = _fact_value(context, label, name)
            source, reason = "confirmed_fact", "Confirmed fact from your vault. Review it before filling."
        if value is None:
            return build(policy="ask_first")
        return build(
            action="copy_or_confirm_fill",
            suggested_value=value,
            source=source,
            policy=policy,
            reason=reason,
        )

    def _package_suggestion(
        self, packet: ApplicationPacket, field: InspectedFormField
    ) -> tuple[FormAssistFieldSuggestion, bool]:
        input_type = (field.input_type or "").casefold()
        label_sensitivity = classify_question_sensitivity(field.label)
        if input_type in _SKIP_INPUT_TYPES:
            return (FormAssistFieldSuggestion(
                policy="never_auto",
                field_id=field.field_id,
                label=field.label,
                sensitivity=QuestionSensitivity.manual_only,
                action="manual_only",
                suggested_value=None,
                manual_only=True,
                reason_code="skipped_control",
                reason="This control is skipped. JOBN never fills passwords, files, or submit buttons.",
            ), False)

        best_question = None
        best_score = 0.0
        for question in packet.questions:
            score = _match_score(field.label, question.prompt)
            if field.name:
                score = max(score, _match_score(field.name.replace("_", " "), question.prompt))
            if score > best_score:
                best_score = score
                best_question = question

        matched = best_question if best_score >= 0.45 else None
        sensitivity = label_sensitivity
        if matched is not None:
            severity = {
                QuestionSensitivity.standard: 0,
                QuestionSensitivity.requires_user_confirmation: 1,
                QuestionSensitivity.manual_only: 2,
            }
            if severity[matched.sensitivity] > severity[sensitivity]:
                sensitivity = matched.sensitivity

        if _extension_manual_only(field.label, sensitivity) or (
            matched is not None and _extension_manual_only(matched.prompt, matched.sensitivity)
        ):
            return (FormAssistFieldSuggestion(
                policy="never_auto",
                field_id=field.field_id,
                label=field.label,
                matched_question_id=matched.id if matched else None,
                matched_prompt=matched.prompt if matched else None,
                sensitivity=QuestionSensitivity.manual_only
                if sensitivity == QuestionSensitivity.standard
                else sensitivity,
                action="manual_only",
                suggested_value=None,
                manual_only=True,
                reason=(
                    "Sensitive or consequential question. Answer it yourself; "
                    "JOBN will not copy or fill this field."
                ),
            ), False)

        answer_text = None
        if matched is not None and matched.answer is not None:
            answer = matched.answer
            confirmed = (
                answer.status == AnswerStatus.user_confirmed and answer.answer_text
            )
            suggested_standard = (
                answer.status == AnswerStatus.suggested
                and answer.answer_text
                and matched.sensitivity == QuestionSensitivity.standard
            )
            if confirmed or suggested_standard:
                answer_text = answer.answer_text

        user_confirmed = bool(
            answer_text and matched.answer.status == AnswerStatus.user_confirmed
        )
        if not answer_text:
            return (FormAssistFieldSuggestion(
                policy="never_auto",
                field_id=field.field_id,
                label=field.label,
                matched_question_id=matched.id if matched else None,
                matched_prompt=matched.prompt if matched else None,
                sensitivity=sensitivity,
                action="none",
                suggested_value=None,
                manual_only=False,
                reason="No approved answer is available for this field.",
            ), False)

        return (FormAssistFieldSuggestion(
            field_id=field.field_id,
            label=field.label,
            matched_question_id=matched.id if matched else None,
            matched_prompt=matched.prompt if matched else None,
            sensitivity=sensitivity,
            action="copy_or_confirm_fill",
            source="application",
            suggested_value=answer_text,
            manual_only=False,
            reason="Approved package answer. Copy or fill only after you confirm this field.",
        ), user_confirmed)
