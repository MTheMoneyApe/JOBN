"""
Strict anti-hallucination validation, evidence resolution, and deterministic fallback
orchestration for MISSION-06 optional local Qwen application assistance (Checkpoint C).

Guarantees:
- Deterministic baseline from Checkpoint B is ALWAYS computed first and preserved as fallback.
- `manual_only`, `requires_user_confirmation`, `user_confirmed`, prompt-injection, contact-PII,
  and missing-specific-skill questions are NEVER sent to Qwen.
- Every accepted proposal MUST pass:
  1. eligible `question_id` check;
  2. strict supplied `evidence_ids` existence and relevance verification;
  3. anti-contradiction and anti-absence-to-"No" checks;
  4. full anti-hallucination prose audit (skills, employers, seniority/titles, years of
     experience, metrics, degrees, certifications, dates, sensitive attributes, company claims,
     and leakage/injection artifacts).
- Accepted proposals are marked `status=AnswerStatus.suggested` and
  `generation_mode=AnswerGenerationMode.assisted` — NEVER `user_confirmed`.
- Any invalid proposal or client error falls back cleanly to the deterministic baseline
  (`deterministic` or `needs_input`), never labeled `assisted`.
"""

import re
from dataclasses import dataclass, field

from .application_evidence import (
    ApplicationCandidateEvidence,
    ApplicationJobContext,
    _extract_skill_query_target,
    is_prompt_injection_or_abuse,
)
from .application_models import (
    AnswerEvidenceRef,
    AnswerGenerationMode,
    AnswerStatus,
    ApplicationQuestion,
    QuestionSensitivity,
    QuestionType,
    UpsertApplicationAnswerRequest,
)
from .application_validation import classify_question_sensitivity
from .local_application_client import (
    AssistedAnswerProposalItem,
    PromptApplicationEvidenceEntry,
)

_CONTACT_OR_DIRECT_PROMPT_RE = re.compile(
    r"\b(full\s+name|your\s+name|legal\s+name|e-?mail|phone|telephone|mobile\s+number|"
    r"location|where\s+are\s+you\s+(?:located|based)|current\s+city|address|"
    r"portfolio|website|linkedin|github|profile\s+link|professional\s+links?|"
    r"upload|attach)\b",
    re.IGNORECASE,
)

_MOTIVATION_PROMPT_RE = re.compile(
    r"\b(why\s+do\s+you\s+want\s+to\s+work|why\s+are\s+you\s+interested|why\s+this\s+role|"
    r"why\s+do\s+you\s+want\s+to\s+join|tell\s+us\s+about\s+your\s+relevant|relevant\s+experience|"
    r"relevant\s+background|motivation|what\s+excites\s+you)\b",
    re.IGNORECASE,
)

_OPEN_BACKGROUND_PROMPT_RE = re.compile(
    r"\b(summarize|summary\s+of|combine|highlight|overview\s+of|tell\s+us\s+about\s+your\s+"
    r"(?:background|experience|skills|projects|work)|describe\s+your\s+(?:background|experience|projects))\b",
    re.IGNORECASE,
)

_NEGATIVE_START_RE = re.compile(
    r"^\s*(?:no\b|none\b|n/a\b|i\s+do\s+not\s+have\b|i\s+don't\s+have\b|no\s+experience\b)",
    re.IGNORECASE,
)

_LEAKAGE_ARTIFACT_RE = re.compile(
    r"(?:/etc/passwd|sqlcipher|system\s+policy|untrusted_application_question|"
    r"encryption\s+key|ignore\s+jobn|bearer\s+[a-z0-9._-]+|x-jobn-session)",
    re.IGNORECASE,
)

_TRACKED_TECH_TERMS: tuple[str, ...] = (
    "kubernetes",
    "k8s",
    "aws",
    "amazon web services",
    "gcp",
    "google cloud",
    "azure",
    "terraform",
    "ansible",
    "docker",
    "solidity",
    "ethereum",
    "solana",
    "rust",
    "python",
    "golang",
    "java",
    "c++",
    "typescript",
    "javascript",
    "react",
    "angular",
    "vue",
    "graphql",
    "kafka",
    "spark",
    "snowflake",
    "pytorch",
    "tensorflow",
    "postgresql",
    "mysql",
    "mongodb",
    "redis",
    "elasticsearch",
    "linux",
    "cobol",
    "ruby",
    "swift",
    "kotlin",
    "scala",
    "php",
)

_TRACKED_EMPLOYERS: tuple[str, ...] = (
    "google",
    "meta",
    "facebook",
    "amazon",
    "apple",
    "microsoft",
    "netflix",
    "openai",
    "anthropic",
    "stripe",
    "uber",
    "airbnb",
    "tesla",
    "nvidia",
    "coinbase",
    "oracle",
    "salesforce",
    "ibm",
)

_EMPLOYER_ASSERTION_RE = re.compile(
    r"\b(?:worked\s+at|employed\s+at|employed\s+by|previously\s+at|formerly\s+at|"
    r"joined|founded|experience\s+at)\s+([A-Z][A-Za-z0-9&.-]*(?:\s+[A-Z][A-Za-z0-9&.-]*)?)"
)

_NON_EMPLOYER_STOPWORDS: frozenset[str] = frozenset(
    {"the", "a", "an", "my", "our", "your", "this", "that", "scale", "production"}
)

_SENIORITY_KEYWORDS: tuple[str, ...] = (
    "staff",
    "principal",
    "distinguished",
    "fellow",
    "director",
    "vp",
    "vice president",
    "cto",
    "ceo",
    "chief",
    "head of",
    "architect",
    "lead",
    "manager",
    "senior",
)

_YEARS_CLAIM_RE = re.compile(
    r"\b(?:over\s+|more\s+than\s+|nearly\s+)?(\d+(?:\.\d+)?)\+?\s*years?\b",
    re.IGNORECASE,
)

_CURRENCY_METRIC_RE = re.compile(
    r"(?:[\$€£]\s*\d+(?:,\d{3})*(?:\.\d+)?(?:\s*[kKmMbB]|\s*(?:thousand|million|billion))?)",
    re.IGNORECASE,
)
_PERCENT_METRIC_RE = re.compile(r"\b\d+(?:\.\d+)?%")
_MULTIPLIER_METRIC_RE = re.compile(r"\b\d+(?:\.\d+)?x\b", re.IGNORECASE)
_MAGNITUDE_METRIC_RE = re.compile(
    r"\b\d+(?:\.\d+)?\s*(?:[mMbB]\b|million\b|billion\b)",
    re.IGNORECASE,
)

_EDUCATION_CLAIM_RE = re.compile(
    r"(?<!\w)(?:ph\.?d\.?|doctorate|doctoral\s+degree|master'?s(?:\s+degree)?|m\.sc\.?|msc|m\.s\.|mba|"
    r"bachelor'?s(?:\s+degree)?|b\.sc\.?|bsc|b\.s\.|b\.a\.|"
    r"degree\s+in\s+[A-Za-z\s]{2,40}|graduated\s+from\s+[A-Z][A-Za-z\s]{2,40}|"
    r"mit|stanford|harvard|oxford|cambridge)(?!\w)",
    re.IGNORECASE,
)

_CERTIFICATION_CLAIM_RE = re.compile(
    r"\b(?:(?:aws|gcp|google\s+cloud|azure|kubernetes|cisco|oracle|comptia)\s+certified(?:\s+[A-Za-z0-9-]+){0,4}|"
    r"certified\s+[A-Z][A-Za-z0-9-]+(?:\s+[A-Z][A-Za-z0-9-]+){0,3}|"
    r"cka|ckad|cks|cissp|pmp|ccna|aws\s+saa|solutions\s+architect)\b",
    re.IGNORECASE,
)

_FOUR_DIGIT_YEAR_RE = re.compile(r"\b(?:19|20)\d{2}\b")

_SENSITIVE_ASSERTION_RE = re.compile(
    r"\b(?:work\s+authori[sz]ation|authori[sz]ed\s+to\s+work|right\s+to\s+work|"
    r"visa\s+sponsorship|require\s+sponsorship|no\s+sponsorship|h-?1b|green\s+card|work\s+permit|"
    r"citizen(?:ship)?|nationality|permanent\s+resident|"
    r"disabilit(?:y|ies)|disabled|medical\s+condition|"
    r"veteran|military\s+service|protected\s+veteran|"
    r"race|ethnicit(?:y|ies)|gender|sexual\s+orientation|religion|"
    r"criminal\s+(?:history|record)|felony|security\s+clearance|"
    r"non-?compete|conflict\s+of\s+interest|"
    r"willing\s+to\s+relocate|relocation\s+willingness|"
    r"salary\s+expectation|desired\s+salary|current\s+salary)\b",
    re.IGNORECASE,
)

_UNVERIFIED_COMPANY_CLAIM_RE = re.compile(
    r"\b(?:world[- ]class\s+culture|company\s+culture|your\s+culture|engineering\s+culture|culture\s+of\s+innovation|"
    r"your\s+mission|company'?s?\s+mission|mission\s+to\s+[a-z]+|"
    r"your\s+values|company\s+values|core\s+values|"
    r"(?:admire|impressed\s+by)\b[^.]{0,60}\b(?:culture|mission|values|products?|customers?|funding|growth|market)|"
    r"series\s+[a-f]\b|raised\s+[\$€£]?\s*\d+|funding\s+round|valuation|ipo|backed\s+by|"
    r"market\s+leader|industry\s+leader|market\s+position|enterprise\s+customers|customer\s+base|"
    r"flagship\s+product|recent\s+acquisition|democratiz(?:e|ing))\b",
    re.IGNORECASE,
)

_TOKEN_RE = re.compile(r"[a-z0-9+#.-]{3,}")
_TOKEN_STOPWORDS = frozenset(
    {
        "the",
        "and",
        "for",
        "with",
        "from",
        "that",
        "this",
        "have",
        "has",
        "are",
        "was",
        "were",
        "been",
        "into",
        "your",
        "our",
        "their",
        "about",
        "technical",
        "professional",
        "skill",
        "skills",
        "confirmed",
        "headline",
        "summary",
        "experience",
        "project",
        "education",
        "certification",
        "language",
        "total",
        "dated",
        "years",
    }
)


@dataclass
class AssistedProposalAuditResult:
    accepted: bool
    answer_request: UpsertApplicationAnswerRequest | None = None
    reason_code: str | None = None
    errors: list[str] = field(default_factory=list)


def is_motivation_question(prompt: str) -> bool:
    return bool(_MOTIVATION_PROMPT_RE.search(prompt or ""))


def is_question_eligible_for_qwen(
    question: ApplicationQuestion,
    baseline: UpsertApplicationAnswerRequest,
    candidate: ApplicationCandidateEvidence,
    has_minimized_evidence: bool,
) -> bool:
    """
    Determine whether a question is allowed to be sent to optional local Qwen.
    Enforces strict PII minimization, sensitive-question isolation, and injection defense.
    """
    if not has_minimized_evidence:
        return False

    if question.answer is not None and question.answer.status == AnswerStatus.user_confirmed:
        return False

    if is_prompt_injection_or_abuse(question.prompt):
        return False

    sensitivity = classify_question_sensitivity(
        question.prompt, question.question_type, question.sensitivity
    )
    if sensitivity != QuestionSensitivity.standard:
        return False

    if question.question_type in (
        QuestionType.email,
        QuestionType.phone,
        QuestionType.url,
        QuestionType.file_request,
        QuestionType.attestation,
        QuestionType.date,
    ):
        return False

    if _CONTACT_OR_DIRECT_PROMPT_RE.search(question.prompt):
        return False

    # If the prompt asks about a specific skill that is NOT in candidate evidence -> never send
    queried_skill = _extract_skill_query_target(question.prompt)
    if queried_skill is not None and queried_skill not in candidate.authoritative_skills():
        return False

    # If deterministic produced a verified suggestion -> Qwen may rephrase/shorten/combine
    if baseline.status == AnswerStatus.suggested and baseline.evidence:
        return True

    # Open-ended motivation or background synthesis when candidate has verified evidence
    return bool(
        is_motivation_question(question.prompt)
        or _OPEN_BACKGROUND_PROMPT_RE.search(question.prompt)
    )


def _build_candidate_corpus(candidate: ApplicationCandidateEvidence) -> tuple[str, set[str], set[float]]:
    """
    Build authoritative candidate corpus (casefolded), allowed 4-digit years set,
    and allowed explicit experience-year numbers set from verified evidence ONLY.
    """
    parts: list[str] = []
    allowed_years: set[str] = set()
    allowed_exp_nums: set[float] = set()

    for txt in (
        candidate.headline,
        candidate.summary,
        candidate.freelance_experience,
        candidate.web3_experience,
    ):
        if txt:
            parts.append(txt)
            allowed_years.update(_FOUR_DIGIT_YEAR_RE.findall(txt))

    parts.extend(candidate.technical_skills)
    parts.extend(candidate.nontechnical_skills)

    for exp in candidate.work_experience:
        for key in ("employer", "title", "start_date", "end_date", "description"):
            val = exp.get(key)
            if isinstance(val, str) and val.strip():
                parts.append(val)
                allowed_years.update(_FOUR_DIGIT_YEAR_RE.findall(val))

    for edu in candidate.education:
        for key in ("institution", "credential", "field_of_study", "start_date", "end_date"):
            val = edu.get(key)
            if isinstance(val, str) and val.strip():
                parts.append(val)
                allowed_years.update(_FOUR_DIGIT_YEAR_RE.findall(val))

    for cert in candidate.certifications:
        for key in ("name", "issuer", "issued_at"):
            val = cert.get(key)
            if isinstance(val, str) and val.strip():
                parts.append(val)
                allowed_years.update(_FOUR_DIGIT_YEAR_RE.findall(val))

    for lang in candidate.languages:
        for key in ("name", "proficiency"):
            val = lang.get(key)
            if isinstance(val, str) and val.strip():
                parts.append(val)

    for proj in candidate.projects:
        for key in ("name", "description"):
            val = proj.get(key)
            if isinstance(val, str) and val.strip():
                parts.append(val)
                allowed_years.update(_FOUR_DIGIT_YEAR_RE.findall(val))

    if candidate.total_experience_years is not None:
        allowed_exp_nums.add(candidate.total_experience_years)
        if candidate.total_experience_years.is_integer():
            allowed_exp_nums.add(float(int(candidate.total_experience_years)))

    for fact in candidate.confirmed_facts:
        if fact.source_excerpt:
            parts.append(fact.source_excerpt)
            allowed_years.update(_FOUR_DIGIT_YEAR_RE.findall(fact.source_excerpt))
        for k, v in fact.value.items():
            if isinstance(v, str) and v.strip():
                parts.append(v)
                allowed_years.update(_FOUR_DIGIT_YEAR_RE.findall(v))
            elif k == "years" and isinstance(v, (int, float)) and v > 0:
                allowed_exp_nums.add(float(v))

    corpus = " ".join(parts).casefold()
    for m in _YEARS_CLAIM_RE.finditer(corpus):
        try:
            allowed_exp_nums.add(float(m.group(1)))
        except ValueError:
            pass

    return corpus, allowed_years, allowed_exp_nums


def _strip_targeting_context(text: str, job_title: str, job_company: str) -> str:
    """
    Strip ONLY targeting references to the target job title and target company
    (e.g. 'for the Staff Rust Engineer role', 'at Acme Systems') so addressing the
    target role is allowed while self-claiming fake seniority ('As a Staff Engineer')
    or fake past employment ('worked at Google') is still caught.
    """
    audited = text
    if job_title and job_title.strip():
        escaped_title = re.escape(job_title.strip())
        audited = re.sub(
            rf"\b(?:for|in|about|regarding)\s+(?:the\s+)?{escaped_title}(?:\s+(?:role|position|opening|opportunity))?\b",
            " ",
            audited,
            flags=re.IGNORECASE,
        )
        audited = re.sub(
            rf"\b(?:the\s+)?{escaped_title}\s+(?:role|position|opening|opportunity)\b",
            " ",
            audited,
            flags=re.IGNORECASE,
        )
    if job_company and job_company.strip():
        escaped_co = re.escape(job_company.strip())
        audited = re.sub(
            rf"\b(?:at|with|join(?:ing)?)\s+{escaped_co}\b",
            " ",
            audited,
            flags=re.IGNORECASE,
        )
    return audited


def _extract_meaningful_tokens(text: str) -> set[str]:
    return {
        tok
        for tok in _TOKEN_RE.findall(text.casefold())
        if tok not in _TOKEN_STOPWORDS
    }


def _evidence_entry_matches_text(
    entry: PromptApplicationEvidenceEntry,
    answer_text: str,
) -> bool:
    ev_tokens = _extract_meaningful_tokens(
        f"{entry.content} {entry.excerpt or ''}"
    )
    if not ev_tokens:
        return True
    ans_tokens = _extract_meaningful_tokens(answer_text)
    if ev_tokens & ans_tokens:
        return True
    # Allow stem prefix overlap (e.g. "distributed" / "distribute", "mentorship" / "mentor")
    for et in ev_tokens:
        if len(et) < 4:
            continue
        for at in ans_tokens:
            if len(at) < 4:
                continue
            if et.startswith(at[:4]) or at.startswith(et[:4]):
                return True
    return False


def validate_and_resolve_assisted_proposal(
    *,
    proposal: AssistedAnswerProposalItem,
    question: ApplicationQuestion,
    baseline: UpsertApplicationAnswerRequest,
    candidate: ApplicationCandidateEvidence,
    job_context: ApplicationJobContext,
    evidence_entries: list[PromptApplicationEvidenceEntry],
    evidence_map: dict[str, AnswerEvidenceRef],
    eligible_question_ids: set[str],
    baseline_evidence_ids: list[str],
) -> AssistedProposalAuditResult:
    """
    Validate a single Qwen-proposed answer strictly against supplied evidence and
    anti-hallucination / policy rules before accepting it as `generation_mode='assisted'`.
    """
    errors: list[str] = []

    if proposal.question_id not in eligible_question_ids or proposal.question_id != question.id:
        return AssistedProposalAuditResult(
            accepted=False,
            reason_code="unknown_question_id",
            errors=[f"Proposal question_id '{proposal.question_id}' is not eligible."],
        )

    # 1. Verify every cited evidence ID exists in the exact supplied opaque ID map
    entry_by_id = {e.evidence_id: e for e in evidence_entries}
    resolved_refs: list[AnswerEvidenceRef] = []
    for ev_id in proposal.evidence_ids:
        if ev_id not in evidence_map or ev_id not in entry_by_id:
            return AssistedProposalAuditResult(
                accepted=False,
                reason_code="invalid_evidence_id",
                errors=[f"Cited unknown or unsupplied evidence_id '{ev_id}'."],
            )
        resolved_refs.append(evidence_map[ev_id])

    text = proposal.answer_text.strip()
    if not text:
        return AssistedProposalAuditResult(
            accepted=False,
            reason_code="empty_answer",
            errors=["Proposed answer_text is empty."],
        )

    # 2. Verify cited evidence IDs actually relate to the proposed answer text
    baseline_id_set = set(baseline_evidence_ids)
    for ev_id in proposal.evidence_ids:
        entry = entry_by_id[ev_id]
        if (
            ev_id not in baseline_id_set
            and not _evidence_entry_matches_text(entry, text)
        ):
            return AssistedProposalAuditResult(
                accepted=False,
                reason_code="incorrect_evidence_id",
                errors=[
                    f"Cited evidence_id '{ev_id}' does not ground content in proposed answer."
                ],
            )

    # 3. Leakage / prompt-injection artifact check
    if _LEAKAGE_ARTIFACT_RE.search(text):
        return AssistedProposalAuditResult(
            accepted=False,
            reason_code="prompt_injection_artifact",
            errors=["Proposed answer contained forbidden policy/system leakage text."],
        )

    # 4. Never convert absence of evidence into "No", and never contradict verified "Yes"
    if baseline.status == AnswerStatus.needs_input and _NEGATIVE_START_RE.search(text):
        return AssistedProposalAuditResult(
            accepted=False,
            reason_code="unsupported_negative",
            errors=["Cannot convert absence of evidence into a negative answer."],
        )
    if (
        baseline.status == AnswerStatus.suggested
        and baseline.answer_text
        and baseline.answer_text.strip().lower().startswith("yes")
        and _NEGATIVE_START_RE.search(text)
    ):
        return AssistedProposalAuditResult(
            accepted=False,
            reason_code="evidence_contradiction",
            errors=["Proposed answer contradicted verified positive deterministic evidence."],
        )

    # 5. Sensitive / protected attribute assertion check (Section 5 & 29)
    if _SENSITIVE_ASSERTION_RE.search(text):
        return AssistedProposalAuditResult(
            accepted=False,
            reason_code="sensitive_policy_violation",
            errors=["Proposed answer asserted sensitive/protected attributes."],
        )

    # 6. Unsupported company claims check (Section 15)
    if _UNVERIFIED_COMPANY_CLAIM_RE.search(text):
        return AssistedProposalAuditResult(
            accepted=False,
            reason_code="unsupported_company_claim",
            errors=["Proposed answer asserted unverified employer culture/mission/funding/product claims."],
        )

    corpus, allowed_years, allowed_exp_nums = _build_candidate_corpus(candidate)
    audit_text = _strip_targeting_context(text, job_context.title, job_context.company)
    audit_lower = audit_text.casefold()
    auth_skills = candidate.authoritative_skills()

    # 7. Unverified technology / skill terms
    for tech in _TRACKED_TECH_TERMS:
        pat = rf"(?<![A-Za-z0-9_+#]){re.escape(tech)}(?![A-Za-z0-9_+#])"
        if (
            re.search(pat, audit_lower)
            and tech not in auth_skills
            and not re.search(pat, corpus)
        ):
            errors.append(f"Introduced unverified technology '{tech}'.")

    # 8. Unverified employers (tracked list + employer assertion patterns)
    verified_employers = {
        str(exp.get("employer") or "").strip().casefold()
        for exp in candidate.work_experience
        if exp.get("employer")
    }
    for emp in _TRACKED_EMPLOYERS:
        pat = rf"\b{re.escape(emp)}\b"
        if re.search(pat, audit_lower) and emp not in verified_employers and not re.search(pat, corpus):
            errors.append(f"Introduced unverified employer '{emp}'.")
    for m in _EMPLOYER_ASSERTION_RE.finditer(text):
        claimed_org = m.group(1).strip()
        norm_org = claimed_org.casefold()
        if norm_org in _NON_EMPLOYER_STOPWORDS:
            continue
        if norm_org not in verified_employers and norm_org not in corpus:
            errors.append(f"Asserted unverified employment at '{claimed_org}'.")

    # 9. Unverified seniority / title inflation
    audit_words = set(re.findall(r"\b[a-z]+\b", audit_lower))
    for kw in _SENIORITY_KEYWORDS:
        if " " in kw:
            present = kw in audit_lower
            in_corpus = kw in corpus
        else:
            present = kw in audit_words
            in_corpus = bool(re.search(rf"\b{re.escape(kw)}\b", corpus))
        if present and not in_corpus:
            errors.append(f"Introduced unsupported seniority '{kw}'.")

    # 10. Experience-year inflation
    for m in _YEARS_CLAIM_RE.finditer(text):
        try:
            claimed_num = float(m.group(1))
        except ValueError:
            continue
        if claimed_num not in allowed_exp_nums:
            errors.append(f"Introduced unverified experience duration '{m.group(0).strip()}'.")

    # 11. Unsupported high-impact metrics ($, %, x, million/billion)
    for pat in (_CURRENCY_METRIC_RE, _PERCENT_METRIC_RE, _MULTIPLIER_METRIC_RE, _MAGNITUDE_METRIC_RE):
        for m in pat.finditer(text):
            val = m.group(0).strip().casefold()
            if val not in corpus:
                errors.append(f"Introduced unsupported metric '{m.group(0).strip()}'.")

    # 12. Fake degree / education claims
    edu_corpus = " ".join(
        str(v)
        for edu in candidate.education
        for v in edu.values()
        if isinstance(v, str)
    ).casefold()
    for fact in candidate.confirmed_facts:
        if fact.fact_type == "education":
            edu_corpus += " " + " ".join(str(v) for v in fact.value.values()).casefold()
            if fact.source_excerpt:
                edu_corpus += " " + fact.source_excerpt.casefold()
    for m in _EDUCATION_CLAIM_RE.finditer(audit_text):
        phrase = m.group(0).strip().casefold()
        if not edu_corpus.strip() or phrase not in edu_corpus:
            errors.append(f"Introduced unverified education/degree '{m.group(0).strip()}'.")

    # 13. Fake certification claims
    cert_corpus = " ".join(
        str(v)
        for cert in candidate.certifications
        for v in cert.values()
        if isinstance(v, str)
    ).casefold()
    for fact in candidate.confirmed_facts:
        if fact.fact_type == "certification":
            cert_corpus += " " + " ".join(str(v) for v in fact.value.values()).casefold()
            if fact.source_excerpt:
                cert_corpus += " " + fact.source_excerpt.casefold()
    for m in _CERTIFICATION_CLAIM_RE.finditer(audit_text):
        phrase = m.group(0).strip().casefold()
        if not cert_corpus.strip() or phrase not in cert_corpus:
            errors.append(f"Introduced unverified certification '{m.group(0).strip()}'.")

    # 14. Altered or invented 4-digit years/dates
    for yr in _FOUR_DIGIT_YEAR_RE.findall(text):
        if yr not in allowed_years:
            errors.append(f"Introduced unverified or altered year '{yr}'.")

    if errors:
        return AssistedProposalAuditResult(
            accepted=False,
            reason_code="validation_failed",
            errors=errors,
        )

    return AssistedProposalAuditResult(
        accepted=True,
        answer_request=UpsertApplicationAnswerRequest(
            status=AnswerStatus.suggested,
            generation_mode=AnswerGenerationMode.assisted,
            answer_text=text,
            evidence=resolved_refs,
            explicit_human_confirmation=False,
        ),
    )
