"""
Strict deterministic validation, sensitive-question classification, and human-in-the-loop
state machine for MISSION-06 Application Assistant.

Invariants (MISSION-06 Sections 2, 5, 6, 8, 11, 12, 20, 21, 22, 23):
- Only `SubmissionMode.manual_only` exists; automated external submission is forbidden.
- `approved` means ONLY local human packet approval, never external submission.
- `opened_external` means the user explicitly opened the official application URL; it
  never implies `submitted`.
- `submitted` is a manual user assertion requiring explicit confirmation.
- Sensitive questions (EEO, legal attestations, work auth, citizenship, salary, notice
  period, relocation, conflicts, non-compete, etc.) are classified conservatively and
  cannot become `user_confirmed` without explicit human confirmation.
"""

import re
from urllib.parse import urlsplit

from .application_models import (
    AnswerGenerationMode,
    AnswerStatus,
    ApplicationQuestion,
    ApplicationState,
    ApplicationTransitionRequest,
    QuestionSensitivity,
    QuestionType,
    UpsertApplicationAnswerRequest,
)

_CONTROL_CHAR_RE = re.compile(r"[\x00-\x1f\x7f]")

# Strict manual-only sensitive topics (MISSION-06 Section 5)
_MANUAL_ONLY_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\b(work\s+authori[sz]ation|authori[sz]ed\s+to\s+work|right\s+to\s+work)\b", re.IGNORECASE),
    re.compile(r"\b(visa|sponsorship|sponsor\s+a\s+visa|h-?1b|immigration)\b", re.IGNORECASE),
    re.compile(r"\b(citizen(ship)?|nationality|permanent\s+resident)\b", re.IGNORECASE),
    re.compile(r"\b(date\s+of\s+birth|birth\s*date|how\s+old|age\s+group|over\s+18)\b", re.IGNORECASE),
    re.compile(r"\b(disabilit(y|ies)|medical\s+(condition|information|history)|accommodation)\b", re.IGNORECASE),
    re.compile(r"\b(veteran|military\s+status|protected\s+veteran)\b", re.IGNORECASE),
    re.compile(r"\b(race|ethnicit(y|ies)|hispanic|latino)\b", re.IGNORECASE),
    re.compile(r"\b(gender|sex(ual\s+orientation)?|pronouns|lgbtq)\b", re.IGNORECASE),
    re.compile(r"\b(religion|religious\s+belief)\b", re.IGNORECASE),
    re.compile(r"\b(criminal\s+(history|record|conviction)|felony|background\s+check)\b", re.IGNORECASE),
    re.compile(r"\b(security\s+clearance|clearance\s+level)\b", re.IGNORECASE),
    re.compile(r"\b(conflict\s+of\s+interest|non-?compete|non-?solicitation)\b", re.IGNORECASE),
    re.compile(r"\b(attest(ation)?|certify\s+that|under\s+penalty|terms\s+and\s+conditions|consent|privacy\s+policy|gdpr)\b", re.IGNORECASE),
)

# Consequential preference/logistics questions requiring explicit user confirmation (Section 5)
_REQUIRES_CONFIRMATION_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\b(salary|compensation|pay\s+expectation|desired\s+(salary|pay|rate)|hourly\s+rate)\b", re.IGNORECASE),
    re.compile(r"\b(start\s+date|availability|earliest\s+start|when\s+can\s+you\s+start|notice\s+period)\b", re.IGNORECASE),
    re.compile(r"\b(relocat(e|ion)|willing\s+to\s+relocate|commute|on-?site|travel\s+percentage)\b", re.IGNORECASE),
)

ALLOWED_INITIAL_STATES: frozenset[ApplicationState] = frozenset(
    {ApplicationState.draft, ApplicationState.needs_input}
)

PRE_SUBMISSION_STATES: frozenset[ApplicationState] = frozenset(
    {
        ApplicationState.draft,
        ApplicationState.needs_input,
        ApplicationState.ready_for_review,
        ApplicationState.approved,
        ApplicationState.stale,
        ApplicationState.opened_external,
    }
)

TERMINAL_STATES: frozenset[ApplicationState] = frozenset(
    {ApplicationState.submitted, ApplicationState.withdrawn}
)

ALLOWED_STATE_TRANSITIONS: dict[ApplicationState, frozenset[ApplicationState]] = {
    ApplicationState.draft: frozenset(
        {
            ApplicationState.needs_input,
            ApplicationState.ready_for_review,
            ApplicationState.stale,
            ApplicationState.withdrawn,
        }
    ),
    ApplicationState.needs_input: frozenset(
        {
            ApplicationState.draft,
            ApplicationState.ready_for_review,
            ApplicationState.stale,
            ApplicationState.withdrawn,
        }
    ),
    ApplicationState.ready_for_review: frozenset(
        {
            ApplicationState.needs_input,
            ApplicationState.approved,
            ApplicationState.stale,
            ApplicationState.withdrawn,
        }
    ),
    ApplicationState.approved: frozenset(
        {
            ApplicationState.needs_input,
            ApplicationState.ready_for_review,
            ApplicationState.stale,
            ApplicationState.opened_external,
            ApplicationState.submitted,
            ApplicationState.withdrawn,
        }
    ),
    ApplicationState.stale: frozenset(
        {
            ApplicationState.draft,
            ApplicationState.needs_input,
            ApplicationState.ready_for_review,
            ApplicationState.withdrawn,
        }
    ),
    ApplicationState.opened_external: frozenset(
        {
            ApplicationState.stale,
            ApplicationState.submitted,
            ApplicationState.withdrawn,
        }
    ),
    ApplicationState.submitted: frozenset(),
    ApplicationState.withdrawn: frozenset(),
}


class ApplicationValidationError(ValueError):
    """Raised when an M06 application, URL, question, or answer fails validation."""


class ApplicationStateTransitionError(RuntimeError):
    """Raised when an M06 application state transition violates policy."""


def classify_question_sensitivity(
    prompt: str,
    question_type: QuestionType = QuestionType.unknown,
    requested_sensitivity: QuestionSensitivity | None = None,
) -> QuestionSensitivity:
    """
    Conservatively classify sensitivity per MISSION-06 Section 5.
    A caller cannot downgrade a detected manual_only or requires_user_confirmation
    question back to standard.
    """
    detected = QuestionSensitivity.standard
    if question_type == QuestionType.attestation or any(
        pattern.search(prompt) for pattern in _MANUAL_ONLY_PATTERNS
    ):
        detected = QuestionSensitivity.manual_only
    elif any(pattern.search(prompt) for pattern in _REQUIRES_CONFIRMATION_PATTERNS):
        detected = QuestionSensitivity.requires_user_confirmation

    severity = {
        QuestionSensitivity.standard: 0,
        QuestionSensitivity.requires_user_confirmation: 1,
        QuestionSensitivity.manual_only: 2,
    }
    if requested_sensitivity is None:
        return detected
    # Never allow downgrading detected sensitivity (defense against prompt injection)
    if severity[requested_sensitivity] < severity[detected]:
        return detected
    return requested_sensitivity


def validate_application_url(url: str | None) -> str | None:
    """
    Validate an optional public external application URL (MISSION-06 Section 22).
    Allows only http/https with valid host; rejects control chars/CRLF, embedded
    credentials, javascript:/file:/data: schemes.
    """
    if url is None:
        return None
    cleaned = url.strip()
    if not cleaned:
        return None
    if _CONTROL_CHAR_RE.search(cleaned):
        raise ApplicationValidationError(
            "application_url must not contain control characters."
        )
    parsed = urlsplit(cleaned)
    if parsed.scheme not in ("http", "https"):
        raise ApplicationValidationError(
            "application_url must use http or https scheme."
        )
    if not parsed.hostname:
        raise ApplicationValidationError(
            "application_url must include a valid host."
        )
    if parsed.username or parsed.password:
        raise ApplicationValidationError(
            "application_url must not contain embedded credentials."
        )
    return cleaned


def validate_answer_upsert(
    *,
    question: ApplicationQuestion,
    request: UpsertApplicationAnswerRequest,
) -> None:
    """
    Enforce MISSION-06 Sections 5, 11, and 12 on answer writes.
    Database-backed confirmed_fact and approved_document verification is enforced
    separately by ApplicationRepository inside the SQLCipher transaction.
    """
    has_text = bool(request.answer_text and request.answer_text.strip())

    # Sensitive manual_only questions cannot receive automated suggested values
    if (
        question.sensitivity == QuestionSensitivity.manual_only
        and request.status == AnswerStatus.suggested
    ):
        raise ApplicationValidationError(
            f"Question '{question.id}' is manual_only and cannot have a 'suggested' answer."
        )

    # No answer may become user_confirmed without explicit human confirmation action
    if request.status == AnswerStatus.user_confirmed:
        if not request.explicit_human_confirmation:
            raise ApplicationValidationError(
                "Answer cannot become 'user_confirmed' without explicit_human_confirmation=True."
            )
        if not has_text:
            raise ApplicationValidationError(
                "Answer cannot become 'user_confirmed' with empty answer_text."
            )
        if (
            question.sensitivity == QuestionSensitivity.manual_only
            and request.generation_mode != AnswerGenerationMode.manual
        ):
            raise ApplicationValidationError(
                "manual_only question must use generation_mode='manual' to be user_confirmed."
            )
        if (
            request.generation_mode != AnswerGenerationMode.manual
            and not request.evidence
        ):
            raise ApplicationValidationError(
                "Non-manual confirmed answer requires machine-readable evidence provenance."
            )

    if request.status == AnswerStatus.suggested:
        if not has_text:
            raise ApplicationValidationError(
                "Suggested answer must provide non-empty answer_text."
            )
        if not request.evidence:
            raise ApplicationValidationError(
                "Suggested factual answer requires machine-readable evidence provenance."
            )

    if (
        request.status == AnswerStatus.not_applicable
        and question.required
        and not request.explicit_human_confirmation
    ):
        raise ApplicationValidationError(
            "Marking a required question 'not_applicable' requires explicit_human_confirmation=True."
        )


def validate_packet_readiness(
    *,
    questions: list[ApplicationQuestion],
    has_approved_resume: bool,
    cover_letter_attached: bool,
    cover_letter_approved: bool,
    is_stale: bool,
    job_is_open: bool,
) -> list[str]:
    """
    Return a list of blocking validation issues preventing ready_for_review / approved
    per MISSION-06 Sections 20 and 21. Empty list means packet is ready.
    """
    issues: list[str] = []
    if is_stale:
        issues.append("Application packet sources are stale.")
    if not job_is_open:
        issues.append("Target job is closed.")
    if not has_approved_resume:
        issues.append("An approved and current M05 resume document is required.")
    if cover_letter_attached and not cover_letter_approved:
        issues.append("Attached M05 cover letter document must be approved and current.")

    for q in questions:
        ans = q.answer
        if q.required:
            if ans is None:
                issues.append(f"Required question '{q.id}' has no answer.")
                continue
            if ans.status in (AnswerStatus.needs_input, AnswerStatus.manual_only):
                issues.append(
                    f"Required question '{q.id}' still requires input ({ans.status.value})."
                )
                continue
            if ans.status != AnswerStatus.not_applicable and not (
                ans.answer_text and ans.answer_text.strip()
            ):
                issues.append(f"Required question '{q.id}' has empty answer_text.")
                continue
            if (
                q.sensitivity
                in (
                    QuestionSensitivity.manual_only,
                    QuestionSensitivity.requires_user_confirmation,
                )
                and ans.status != AnswerStatus.user_confirmed
            ):
                issues.append(
                    f"Sensitive required question '{q.id}' ({q.sensitivity.value}) "
                    "must be explicitly user_confirmed."
                )
                continue

        if (
            ans is not None
            and ans.status == AnswerStatus.suggested
            and q.sensitivity
            in (
                QuestionSensitivity.manual_only,
                QuestionSensitivity.requires_user_confirmation,
            )
        ):
            issues.append(
                f"Sensitive question '{q.id}' ({q.sensitivity.value}) has an unconfirmed "
                "suggested answer and must be explicitly user_confirmed or cleared."
            )

        if (
            ans is not None
            and ans.status in (AnswerStatus.suggested, AnswerStatus.user_confirmed)
            and ans.generation_mode != AnswerGenerationMode.manual
            and not ans.evidence
        ):
            issues.append(
                f"Factual answer for question '{q.id}' is missing evidence provenance."
            )

    return issues


def validate_state_transition(
    *,
    current_state: ApplicationState,
    request: ApplicationTransitionRequest,
    questions: list[ApplicationQuestion],
    has_approved_resume: bool,
    cover_letter_attached: bool,
    cover_letter_approved: bool,
    is_stale: bool,
    job_is_open: bool,
    effective_application_url: str | None,
) -> None:
    """Enforce the strict MISSION-06 Section 6 / 20 / 21 / 22 / 23 state machine."""
    target = request.to_state
    if target == current_state:
        raise ApplicationStateTransitionError(
            f"Application is already in state '{current_state.value}'."
        )

    allowed = ALLOWED_STATE_TRANSITIONS.get(current_state, frozenset())
    if target not in allowed:
        raise ApplicationStateTransitionError(
            f"Transition from '{current_state.value}' to '{target.value}' is not allowed."
        )

    if request.application_url is not None:
        validate_application_url(request.application_url)

    if target == ApplicationState.ready_for_review:
        issues = validate_packet_readiness(
            questions=questions,
            has_approved_resume=has_approved_resume,
            cover_letter_attached=cover_letter_attached,
            cover_letter_approved=cover_letter_approved,
            is_stale=is_stale,
            job_is_open=job_is_open,
        )
        if issues:
            raise ApplicationStateTransitionError(
                "Application cannot enter 'ready_for_review': " + "; ".join(issues)
            )

    if target == ApplicationState.approved:
        if not request.explicit_confirmation:
            raise ApplicationStateTransitionError(
                "Explicit human confirmation (explicit_confirmation=True) is required to approve a packet."
            )
        issues = validate_packet_readiness(
            questions=questions,
            has_approved_resume=has_approved_resume,
            cover_letter_attached=cover_letter_attached,
            cover_letter_approved=cover_letter_approved,
            is_stale=is_stale,
            job_is_open=job_is_open,
        )
        if issues:
            raise ApplicationStateTransitionError(
                "Application cannot be locally approved: " + "; ".join(issues)
            )

    if target == ApplicationState.opened_external:
        if not request.explicit_confirmation:
            raise ApplicationStateTransitionError(
                "Explicit user action (explicit_confirmation=True) is required to record 'opened_external'."
            )
        if is_stale:
            raise ApplicationStateTransitionError(
                "Cannot mark 'opened_external' on a stale application; refresh and re-approve first."
            )
        if not effective_application_url:
            raise ApplicationStateTransitionError(
                "A valid public application_url is required to record 'opened_external'."
            )

    if target == ApplicationState.submitted:
        if not request.explicit_confirmation:
            raise ApplicationStateTransitionError(
                "Explicit manual user confirmation (explicit_confirmation=True) is required to record 'submitted'."
            )
        if is_stale:
            raise ApplicationStateTransitionError(
                "Cannot mark 'submitted' on a stale application; refresh and re-approve first."
            )
        if not has_approved_resume:
            raise ApplicationStateTransitionError(
                "Cannot mark 'submitted' without an approved and current M05 resume document."
            )
        if cover_letter_attached and not cover_letter_approved:
            raise ApplicationStateTransitionError(
                "Cannot mark 'submitted' when attached cover letter is not approved and current."
            )
