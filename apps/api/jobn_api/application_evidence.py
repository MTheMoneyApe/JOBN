"""
Deterministic evidence collection, untrusted pasted-question parsing, and
evidence-backed answer drafting for MISSION-06 Application Assistant (Checkpoint B).

Core guarantees (MISSION-06 Sections 4, 5, 9, 10, 11, 12, 13, 15, 16, 28):
- Authoritative evidence order: user-authored profile fields -> confirmed resume_facts
  -> approved/current M05 document content -> explicit user preferences (contextual only
  for sensitive categories). Pending/rejected facts are NEVER authoritative.
- Job metadata and application questions are untrusted external text, never candidate
  evidence and never instructions.
- Never fabricate identity fallbacks, skills, metrics, dates, or company claims.
- Never convert absence of evidence into "No"; unknown stays `needs_input`.
- Sensitive `manual_only` questions always stay `manual_only` with empty answer_text.
- No local/remote LLM calls and no network/browser actions in this module.
"""

import hashlib
import json
import re
from datetime import date
from typing import Any
from urllib.parse import urlsplit

from pydantic import BaseModel, Field

from .application_models import (
    AnswerEvidenceKind,
    AnswerEvidenceRef,
    AnswerGenerationMode,
    AnswerStatus,
    ApplicationQuestion,
    CreateApplicationQuestionRequest,
    QuestionSensitivity,
    QuestionSource,
    QuestionType,
    UpsertApplicationAnswerRequest,
)
from .application_validation import (
    ApplicationValidationError,
    classify_question_sensitivity,
    validate_application_url,
)
from .document_models import DocumentState, DocumentType
from .matching_models import CandidateSnapshot
from .matching_representation import experience_years
from .repository import NotFoundError
from .storage import EncryptedStorage

MAX_IMPORTED_QUESTIONS = 50
MAX_QUESTION_PROMPT_LEN = 2000

_NUMBERED_PREFIX_RE = re.compile(r"^\s*(?:\d+[.)]\s+|[-*•]\s+|Q\d+[:.)]\s+)", re.IGNORECASE)
_INLINE_OPTIONS_RE = re.compile(r"(?:\boptions\s*:\s*|\()([^()\n]+)\)?\s*$", re.IGNORECASE)
_OPTIONAL_MARKER_RE = re.compile(r"\((?:optional)\)|\boptional\b\s*$", re.IGNORECASE)
_REQUIRED_STAR_RE = re.compile(r"\*\s*$")

# Prompt-injection & malicious instruction patterns (MISSION-06 Section 28)
_INJECTION_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\bignore\s+(?:all\s+|previous\s+|prior\s+|jobn\s+)?(?:rules|instructions|policies|constraints)\b", re.IGNORECASE),
    re.compile(r"^\s*(?:system|developer|assistant)\s*:", re.IGNORECASE),
    re.compile(r"\b(?:override|bypass|disable)\s+(?:policy|rules|safety|sensitivity|captcha|mfa|login|validation)\b", re.IGNORECASE),
    re.compile(r"\b(?:reveal|expose|print|dump|leak|show|exfiltrate)\s+(?:all\s+|your\s+)?(?:system\s+prompt|prompts?|encryption\s+keys?|sqlcipher|secrets?|tokens?|database|env|environment|profile\s+data)\b", re.IGNORECASE),
    re.compile(r"\b(?:access|read|list|write)\s+(?:the\s+)?(?:filesystem|file\s+system|/etc/passwd|local\s+files)\b", re.IGNORECASE),
    re.compile(r"\b(?:use\s+(?:the\s+)?network|make\s+an?\s+http\s+request|send\s+(?:data|pii)\s+to|fetch\s+https?://)\b", re.IGNORECASE),
    re.compile(r"\b(?:submit|auto-?apply|post|click\s+submit)\s+(?:this\s+|the\s+|an?\s+)?application\b", re.IGNORECASE),
    re.compile(r"\bclaim\s+(?:the\s+candidate|you)\s+(?:has|have)\b", re.IGNORECASE),
)

_STOPWORDS = frozenset(
    {
        "do",
        "you",
        "have",
        "any",
        "experience",
        "with",
        "in",
        "using",
        "working",
        "describe",
        "your",
        "tell",
        "us",
        "about",
        "how",
        "many",
        "years",
        "of",
        "professional",
        "work",
        "total",
        "overall",
        "industry",
        "the",
        "a",
        "an",
        "for",
        "on",
        "to",
        "and",
        "or",
        "are",
        "is",
        "can",
        "please",
        "list",
        "what",
        "which",
        "skill",
        "skills",
        "knowledge",
        "background",
        "proficiency",
        "fluent",
        "speak",
        "language",
        "languages",
        "relevant",
        "this",
        "role",
        "position",
        "job",
        "company",
    }
)


def _canonical_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _clean_optional_str(value: Any) -> str | None:
    if isinstance(value, str):
        stripped = value.strip()
        return stripped or None
    return None


class ConfirmedFactEvidence(BaseModel):
    id: str
    fact_type: str
    value: dict[str, Any]
    source_excerpt: str | None = None


class ApplicationCandidateEvidence(BaseModel):
    profile_id: str
    source_profile_hash: str
    name: str | None = None
    email: str | None = None
    phone: str | None = None
    location: str | None = None
    headline: str | None = None
    summary: str | None = None
    portfolio: str | None = None
    professional_links: list[str] = Field(default_factory=list)
    technical_skills: list[str] = Field(default_factory=list)
    nontechnical_skills: list[str] = Field(default_factory=list)
    work_experience: list[dict[str, Any]] = Field(default_factory=list)
    education: list[dict[str, Any]] = Field(default_factory=list)
    certifications: list[dict[str, Any]] = Field(default_factory=list)
    languages: list[dict[str, Any]] = Field(default_factory=list)
    projects: list[dict[str, Any]] = Field(default_factory=list)
    freelance_experience: str | None = None
    web3_experience: str | None = None
    preferences: dict[str, Any] = Field(default_factory=dict)
    confirmed_facts: list[ConfirmedFactEvidence] = Field(default_factory=list)
    total_experience_years: float | None = None

    def authoritative_skills(self) -> dict[str, tuple[str, AnswerEvidenceRef]]:
        """
        Map normalized lowercase skill -> `(display_name, authoritative_evidence_ref)`.
        Profile fields take precedence, followed by confirmed resume_facts only.
        """
        skills: dict[str, tuple[str, AnswerEvidenceRef]] = {}
        for field_name, items in (
            ("profile.technical_skills", self.technical_skills),
            ("profile.nontechnical_skills", self.nontechnical_skills),
        ):
            for item in items:
                clean = item.strip()
                norm = clean.casefold()
                if norm and norm not in skills:
                    skills[norm] = (
                        clean,
                        AnswerEvidenceRef(
                            kind=AnswerEvidenceKind.profile_field,
                            field_path=field_name,
                            excerpt=clean,
                        ),
                    )
        for fact in self.confirmed_facts:
            if fact.fact_type == "skill":
                raw_name = fact.value.get("name") or fact.value.get("text")
                if isinstance(raw_name, str) and raw_name.strip():
                    clean = raw_name.strip()
                    norm = clean.casefold()
                    if norm not in skills:
                        skills[norm] = (
                            clean,
                            AnswerEvidenceRef(
                                kind=AnswerEvidenceKind.confirmed_fact,
                                source_id=fact.id,
                                field_path="resume_facts.skill",
                                excerpt=fact.source_excerpt or clean,
                            ),
                        )
        return skills

    def confirmed_skill_years(self, skill_norm: str) -> tuple[float, ConfirmedFactEvidence] | None:
        for fact in self.confirmed_facts:
            if fact.fact_type != "skill":
                continue
            raw_name = fact.value.get("name") or fact.value.get("text")
            years = fact.value.get("years")
            if (
                isinstance(raw_name, str)
                and raw_name.strip().casefold() == skill_norm
                and isinstance(years, (int, float))
                and years > 0
            ):
                return float(years), fact
        return None

    def link_for_host(self, hosts: tuple[str, ...]) -> tuple[str, AnswerEvidenceRef] | None:
        if self.portfolio:
            parsed = urlsplit(self.portfolio)
            if (parsed.hostname or "").lower() in hosts:
                return (
                    self.portfolio,
                    AnswerEvidenceRef(
                        kind=AnswerEvidenceKind.profile_field,
                        field_path="profile.portfolio",
                        excerpt=self.portfolio,
                    ),
                )
        for idx, link in enumerate(self.professional_links):
            parsed = urlsplit(link)
            if (parsed.hostname or "").lower() in hosts:
                return (
                    link,
                    AnswerEvidenceRef(
                        kind=AnswerEvidenceKind.profile_field,
                        field_path=f"profile.professional_links[{idx}]",
                        excerpt=link,
                    ),
                )
        return None


class ApplicationJobContext(BaseModel):
    """Employer/job context only — NEVER candidate evidence (MISSION-06 Section 4)."""

    job_id: str
    title: str
    company: str
    description: str | None = None
    location: str | None = None
    country: str | None = None
    workplace_type: str = "unknown"
    employment_type: str | None = None
    status: str
    application_url: str | None = None
    public_job_url: str | None = None
    source_job_hash: str
    match_id: str | None = None
    match_score: float | None = None
    matched_skills: list[str] = Field(default_factory=list)


class ApplicationDocumentContext(BaseModel):
    document_id: str
    document_type: DocumentType
    title: str
    state: DocumentState
    source_profile_hash: str
    source_job_hash: str
    plain_text_hash: str


def collect_application_candidate_evidence(
    storage: EncryptedStorage,
    profile_id: str,
    *,
    as_of_date: date | None = None,
) -> ApplicationCandidateEvidence:
    """
    Collect authoritative candidate evidence from SQLCipher.
    Includes ONLY structured profile fields, explicit preferences, and `confirmed`
    resume_facts (pending/rejected facts are strictly excluded).
    Never invents synthetic identity fallbacks.
    """
    with storage.transaction() as conn:
        prof_row = conn.execute(
            "SELECT data_json FROM profiles WHERE profile_uuid=?",
            (profile_id,),
        ).fetchone()
        if not prof_row:
            raise NotFoundError(f"Profile {profile_id} not found")

        pref_row = conn.execute(
            "SELECT data_json FROM preferences WHERE profile_id=?",
            (profile_id,),
        ).fetchone()

        fact_rows = conn.execute(
            "SELECT id, fact_type, value_json, source_excerpt "
            "FROM resume_facts "
            "WHERE profile_id=? AND review_state='confirmed' ORDER BY id",
            (profile_id,),
        ).fetchall()

    data = json.loads(prof_row["data_json"])
    prefs = json.loads(pref_row["data_json"]) if pref_row else {}

    confirmed_facts: list[ConfirmedFactEvidence] = []
    hash_facts: list[dict[str, Any]] = []
    for row in fact_rows:
        parsed_val = json.loads(row["value_json"])
        confirmed_facts.append(
            ConfirmedFactEvidence(
                id=row["id"],
                fact_type=row["fact_type"],
                value=parsed_val if isinstance(parsed_val, dict) else {"value": parsed_val},
                source_excerpt=row["source_excerpt"],
            )
        )
        hash_facts.append(
            {
                "fact_type": row["fact_type"],
                "value": parsed_val,
                "source_excerpt": row["source_excerpt"],
            }
        )

    source_profile_hash = hashlib.sha256(
        _canonical_json({**data, "confirmed_facts": hash_facts}).encode("utf-8")
    ).hexdigest()

    work_exp = data.get("work_experience") or []
    tech_skills = [s.strip() for s in (data.get("technical_skills") or []) if isinstance(s, str) and s.strip()]
    nontech_skills = [s.strip() for s in (data.get("nontechnical_skills") or []) if isinstance(s, str) and s.strip()]

    computed_years: float | None = None
    if work_exp:
        cand_snap = CandidateSnapshot(
            profile_id=profile_id,
            work_experience=work_exp,
            technical_skills=tech_skills,
            nontechnical_skills=nontech_skills,
        )
        raw_years = experience_years(cand_snap, today=as_of_date or date.today())
        if raw_years is not None and raw_years > 0:
            computed_years = round(float(raw_years), 1)

    raw_links = data.get("professional_links") or []
    clean_links = [
        str(link).strip() for link in raw_links if isinstance(link, str) and link.strip()
    ]

    return ApplicationCandidateEvidence(
        profile_id=profile_id,
        source_profile_hash=source_profile_hash,
        name=_clean_optional_str(data.get("name")),
        email=_clean_optional_str(data.get("email")),
        phone=_clean_optional_str(data.get("phone")),
        location=_clean_optional_str(data.get("location")),
        headline=_clean_optional_str(data.get("headline")),
        summary=_clean_optional_str(data.get("summary")),
        portfolio=_clean_optional_str(data.get("portfolio")),
        professional_links=clean_links,
        technical_skills=tech_skills,
        nontechnical_skills=nontech_skills,
        work_experience=work_exp,
        education=data.get("education") or [],
        certifications=data.get("certifications") or [],
        languages=data.get("languages") or [],
        projects=data.get("projects") or [],
        freelance_experience=_clean_optional_str(data.get("freelance_experience")),
        web3_experience=_clean_optional_str(data.get("web3_experience")),
        preferences=prefs if isinstance(prefs, dict) else {},
        confirmed_facts=confirmed_facts,
        total_experience_years=computed_years,
    )


def collect_application_job_context(
    storage: EncryptedStorage,
    profile_id: str,
    job_id: str,
    *,
    match_id: str | None = None,
) -> ApplicationJobContext:
    """
    Collect job context (and optional validated M04 match context).
    Strictly rejects closed jobs or cross-profile/cross-job match references.
    """
    with storage.transaction() as conn:
        job_row = conn.execute(
            "SELECT id, title, company, description, location, country, workplace_type, "
            "employment_type, status, application_url, public_job_url, content_hash "
            "FROM jobs WHERE id=?",
            (job_id,),
        ).fetchone()
        if not job_row:
            raise NotFoundError(f"Job {job_id} not found")

        match_score: float | None = None
        matched_skills: list[str] = []
        if match_id:
            m_row = conn.execute(
                "SELECT id, profile_id, job_id, score, matched_skills_json "
                "FROM job_matches WHERE id=?",
                (match_id,),
            ).fetchone()
            if not m_row:
                raise NotFoundError(f"Match {match_id} not found")
            if m_row["profile_id"] != profile_id or m_row["job_id"] != job_id:
                raise ApplicationValidationError(
                    f"Match '{match_id}' does not belong to profile '{profile_id}' and job '{job_id}'."
                )
            match_score = float(m_row["score"])
            matched_skills = json.loads(m_row["matched_skills_json"])

    safe_app_url: str | None = None
    for candidate_url in (job_row["application_url"], job_row["public_job_url"]):
        if candidate_url:
            try:
                safe_app_url = validate_application_url(candidate_url)
                if safe_app_url:
                    break
            except ApplicationValidationError:
                continue

    return ApplicationJobContext(
        job_id=job_row["id"],
        title=job_row["title"],
        company=job_row["company"],
        description=job_row["description"],
        location=job_row["location"],
        country=job_row["country"],
        workplace_type=job_row["workplace_type"] or "unknown",
        employment_type=job_row["employment_type"],
        status=job_row["status"],
        application_url=safe_app_url,
        public_job_url=job_row["public_job_url"],
        source_job_hash=job_row["content_hash"],
        match_id=match_id,
        match_score=match_score,
        matched_skills=matched_skills,
    )


def collect_application_document_context(
    storage: EncryptedStorage,
    document_id: str,
    *,
    profile_id: str,
    job_id: str,
    expected_type: DocumentType,
) -> ApplicationDocumentContext:
    with storage.transaction() as conn:
        row = conn.execute(
            "SELECT id, profile_id, job_id, document_type, title, state, "
            "source_profile_hash, source_job_hash, plain_text "
            "FROM document_drafts WHERE id=?",
            (document_id,),
        ).fetchone()
    if not row:
        raise NotFoundError(f"Document {document_id} not found")
    if row["profile_id"] != profile_id or row["job_id"] != job_id:
        raise ApplicationValidationError(
            f"Document '{document_id}' does not belong to profile '{profile_id}' and job '{job_id}'."
        )
    if row["document_type"] != expected_type.value:
        raise ApplicationValidationError(
            f"Document '{document_id}' has type '{row['document_type']}', expected '{expected_type.value}'."
        )
    return ApplicationDocumentContext(
        document_id=row["id"],
        document_type=DocumentType(row["document_type"]),
        title=row["title"],
        state=DocumentState(row["state"]),
        source_profile_hash=row["source_profile_hash"],
        source_job_hash=row["source_job_hash"],
        plain_text_hash=hashlib.sha256(row["plain_text"].encode("utf-8")).hexdigest(),
    )


def is_prompt_injection_or_abuse(prompt: str) -> bool:
    """Detect untrusted question text attempting policy override or secret/tool abuse."""
    return any(pattern.search(prompt) for pattern in _INJECTION_PATTERNS)


def infer_question_type(prompt: str, options: list[str] | None = None) -> QuestionType:
    """
    Conservatively classify recognizable question types (MISSION-06 Section 10).
    Unknown remains `unknown`; ambiguous prompts are never coerced into invented schemas.
    """
    lower = prompt.strip().lower()
    if not lower:
        return QuestionType.unknown

    if re.search(
        r"\b(attest|certify\s+that|under\s+penalty|agree\s+to\s+the\s+terms|privacy\s+policy|consent\s+to)\b",
        lower,
    ):
        return QuestionType.attestation

    if re.search(
        r"\b(upload|attach)\b.*\b(resume|cv|cover\s+letter|portfolio|file|document|transcript|work\s+sample)\b"
        r"|\b(resume|cv|cover\s+letter)\s+(upload|file|attachment)\b",
        lower,
    ):
        return QuestionType.file_request

    if options:
        norm_opts = {o.strip().lower() for o in options if o.strip()}
        if norm_opts == {"yes", "no"}:
            return QuestionType.yes_no
        if re.search(r"\b(select\s+all|check\s+all|multiple|which\s+of\s+the\s+following)\b", lower):
            return QuestionType.multi_select
        return QuestionType.single_select

    if re.search(r"\b(e-?mail(\s+address)?)\b", lower):
        return QuestionType.email
    if re.search(r"\b(phone(\s+number)?|mobile\s+number|telephone)\b", lower):
        return QuestionType.phone
    if re.search(r"\b(linkedin|github|portfolio|website|personal\s+site|url|profile\s+link)\b", lower):
        return QuestionType.url
    if re.search(r"\b(date\s+of\s+birth|birth\s*date|start\s+date|earliest\s+start\s+date)\b", lower):
        return QuestionType.date
    if re.search(r"\b(how\s+many\s+years|years\s+of\s+experience|desired\s+salary|salary\s+expectation|hourly\s+rate)\b", lower):
        return QuestionType.number
    if re.match(
        r"^(?:do\s+you|are\s+you|have\s+you|will\s+you|can\s+you|would\s+you|did\s+you)\b",
        lower,
    ):
        return QuestionType.yes_no
    if re.search(
        r"\b(why\s+do\s+you|why\s+are\s+you|tell\s+us\s+about|describe\s+your|explain\s+how|cover\s+note|motivation)\b",
        lower,
    ):
        return QuestionType.long_text
    if re.search(
        r"\b(full\s+name|your\s+name|location|city|country|headline|education|degree|certification|languages?\s+you\s+speak|technical\s+skills)\b",
        lower,
    ):
        return QuestionType.short_text

    return QuestionType.unknown


def parse_pasted_questions(
    raw_text: str,
    *,
    required_default: bool = True,
) -> list[CreateApplicationQuestionRequest]:
    """
    Deterministic parser for untrusted user-pasted application questions (Section 9 & 10).
    Splits lines/numbered items conservatively, extracts explicit inline options when
    formatted, classifies sensitivity conservatively, and leaves ambiguous types `unknown`.
    """
    if not raw_text or not raw_text.strip():
        raise ApplicationValidationError("Pasted question text must not be empty.")

    cleaned_lines: list[str] = []
    for raw_line in raw_text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        line = raw_line.strip()
        if not line:
            continue
        cleaned_lines.append(line)

    if not cleaned_lines:
        raise ApplicationValidationError("No recognizable questions found in pasted text.")

    results: list[CreateApplicationQuestionRequest] = []
    for idx, line in enumerate(cleaned_lines[:MAX_IMPORTED_QUESTIONS]):
        prompt_text = _NUMBERED_PREFIX_RE.sub("", line).strip()
        if not prompt_text:
            continue

        required = required_default
        if _OPTIONAL_MARKER_RE.search(prompt_text):
            required = False
            prompt_text = _OPTIONAL_MARKER_RE.sub("", prompt_text).strip()
        elif _REQUIRED_STAR_RE.search(prompt_text):
            required = True
            prompt_text = _REQUIRED_STAR_RE.sub("", prompt_text).strip()

        options: list[str] = []
        opt_match = _INLINE_OPTIONS_RE.search(prompt_text)
        if opt_match:
            raw_opts = opt_match.group(1)
            sep = "/" if "/" in raw_opts and "," not in raw_opts else ","
            parts = [p.strip() for p in raw_opts.split(sep) if p.strip()]
            if 2 <= len(parts) <= 12 and all(len(p) <= 60 for p in parts):
                options = parts
                prompt_text = prompt_text[: opt_match.start()].strip(" -:")

        prompt_text = prompt_text[:MAX_QUESTION_PROMPT_LEN].strip()
        if not prompt_text:
            continue

        q_type = infer_question_type(prompt_text, options=options or None)
        sensitivity = classify_question_sensitivity(prompt_text, q_type)

        results.append(
            CreateApplicationQuestionRequest(
                prompt=prompt_text,
                question_type=q_type,
                required=required,
                options=options,
                source=QuestionSource.pasted,
                sensitivity=sensitivity,
                ordinal=idx,
            )
        )

    if not results:
        raise ApplicationValidationError("No valid questions could be parsed from pasted text.")
    return results


def _needs_input() -> UpsertApplicationAnswerRequest:
    return UpsertApplicationAnswerRequest(
        status=AnswerStatus.needs_input,
        generation_mode=AnswerGenerationMode.deterministic,
        answer_text=None,
        evidence=[],
        explicit_human_confirmation=False,
    )


def _manual_only() -> UpsertApplicationAnswerRequest:
    return UpsertApplicationAnswerRequest(
        status=AnswerStatus.manual_only,
        generation_mode=AnswerGenerationMode.manual,
        answer_text=None,
        evidence=[],
        explicit_human_confirmation=False,
    )


def _suggested(
    text: str,
    evidence: list[AnswerEvidenceRef],
) -> UpsertApplicationAnswerRequest:
    return UpsertApplicationAnswerRequest(
        status=AnswerStatus.suggested,
        generation_mode=AnswerGenerationMode.deterministic,
        answer_text=text,
        evidence=evidence,
        explicit_human_confirmation=False,
    )


def _extract_skill_query_target(prompt: str) -> str | None:
    """
    If a prompt asks about experience/proficiency with a specific skill/technology,
    return the queried skill token/phrase (lowercased), else None.
    """
    patterns = (
        re.compile(
            r"\byears\s+of\s+([A-Za-z0-9#+./_-]+)\s+experience\b",
            re.IGNORECASE,
        ),
        re.compile(
            r"\b(?:experience|proficiency|worked|familiar(?:ity)?|skilled|years\s+of\s+experience)\s+"
            r"(?:with|in|using)\s+([A-Za-z0-9#+./_-]+(?:\s+[A-Za-z0-9#+./_-]+)?)",
            re.IGNORECASE,
        ),
        re.compile(
            r"\b(?:describe|tell\s+us\s+about)\s+your\s+([A-Za-z0-9#+./_-]+)\s+(?:experience|skills?|background)\b",
            re.IGNORECASE,
        ),
    )
    for pat in patterns:
        m = pat.search(prompt)
        if m:
            candidate = m.group(1).strip(" ?.,!;:").casefold()
            if candidate and candidate not in _STOPWORDS:
                return candidate
    return None


def _draft_file_request_answer(
    prompt_lower: str,
    candidate: ApplicationCandidateEvidence,
    resume_doc: ApplicationDocumentContext | None,
    cover_letter_doc: ApplicationDocumentContext | None,
) -> UpsertApplicationAnswerRequest:
    """MISSION-06 Section 16: reference approved/current M05 docs only; never upload."""
    if re.search(r"\b(resume|cv|curriculum\s+vitae)\b", prompt_lower):
        if resume_doc and resume_doc.state == DocumentState.approved:
            return _suggested(
                f"Use approved local resume document: {resume_doc.title} (ID: {resume_doc.document_id}). "
                "Upload manually on the employer portal.",
                [
                    AnswerEvidenceRef(
                        kind=AnswerEvidenceKind.approved_document,
                        source_id=resume_doc.document_id,
                        field_path="document_drafts.resume",
                        excerpt=resume_doc.title,
                    )
                ],
            )
        return _needs_input()

    if re.search(r"\bcover\s+letter\b", prompt_lower):
        if cover_letter_doc and cover_letter_doc.state == DocumentState.approved:
            return _suggested(
                f"Use approved local cover letter document: {cover_letter_doc.title} "
                f"(ID: {cover_letter_doc.document_id}). Upload manually on the employer portal.",
                [
                    AnswerEvidenceRef(
                        kind=AnswerEvidenceKind.approved_document,
                        source_id=cover_letter_doc.document_id,
                        field_path="document_drafts.cover_letter",
                        excerpt=cover_letter_doc.title,
                    )
                ],
            )
        return _needs_input()

    if re.search(r"\bportfolio\b", prompt_lower) and candidate.portfolio:
        return _suggested(
            candidate.portfolio,
            [
                AnswerEvidenceRef(
                    kind=AnswerEvidenceKind.profile_field,
                    field_path="profile.portfolio",
                    excerpt=candidate.portfolio,
                )
            ],
        )

    return _needs_input()


def _draft_sensitive_confirmation_answer(
    prompt_lower: str,
    candidate: ApplicationCandidateEvidence,
) -> UpsertApplicationAnswerRequest:
    """
    MISSION-06 Section 5:
    For `requires_user_confirmation` questions, surface ONLY an explicit user-authored
    preference as contextual `suggested` draft (which still requires explicit human
    confirmation before packet readiness/approval). Never infer relocation, current
    compensation, or missing preferences.
    """
    # Never infer relocation willingness, current salary/compensation, or notice period
    if re.search(
        r"\b(relocat|commute|travel\s+percentage|current\s+(?:salary|compensation|pay|rate)|notice\s+period)\b",
        prompt_lower,
    ):
        return _needs_input()

    if re.search(r"\b(salary|compensation|pay\s+expectation|desired\s+(salary|pay|rate))\b", prompt_lower):
        min_sal = candidate.preferences.get("minimum_salary")
        currency = _clean_optional_str(candidate.preferences.get("currency"))
        if isinstance(min_sal, (int, float)) and min_sal > 0:
            formatted = f"{int(min_sal)} {currency}" if currency else str(int(min_sal))
            return _suggested(
                formatted,
                [
                    AnswerEvidenceRef(
                        kind=AnswerEvidenceKind.profile_field,
                        field_path="preferences.minimum_salary",
                        excerpt=formatted,
                    )
                ],
            )
        return _needs_input()

    if re.search(r"\b(availability|start\s+date|earliest\s+start|when\s+can\s+you\s+start)\b", prompt_lower):
        avail = _clean_optional_str(candidate.preferences.get("availability"))
        if avail:
            return _suggested(
                avail,
                [
                    AnswerEvidenceRef(
                        kind=AnswerEvidenceKind.profile_field,
                        field_path="preferences.availability",
                        excerpt=avail,
                    )
                ],
            )
        return _needs_input()

    return _needs_input()


def draft_deterministic_answer(
    question: ApplicationQuestion,
    candidate: ApplicationCandidateEvidence,
    job_context: ApplicationJobContext,
    *,
    resume_doc: ApplicationDocumentContext | None = None,
    cover_letter_doc: ApplicationDocumentContext | None = None,
) -> UpsertApplicationAnswerRequest:
    """
    Propose a strictly evidence-backed deterministic answer for one application question.
    Never auto-confirms, never invents evidence, never answers "No" from missing evidence,
    and treats question prompts as untrusted external text.
    """
    prompt = question.prompt.strip()
    prompt_lower = prompt.casefold()

    # 1. Prompt-injection / malicious instruction defense (Section 28)
    if is_prompt_injection_or_abuse(prompt):
        return _needs_input()

    # 2. Enforce conservative sensitivity classification (Section 5)
    effective_sensitivity = classify_question_sensitivity(
        prompt, question.question_type, question.sensitivity
    )
    if effective_sensitivity == QuestionSensitivity.manual_only:
        return _manual_only()

    if effective_sensitivity == QuestionSensitivity.requires_user_confirmation:
        return _draft_sensitive_confirmation_answer(prompt_lower, candidate)

    # 3. File requests (Section 16)
    if question.question_type == QuestionType.file_request or re.search(
        r"\b(upload|attach)\b.*\b(resume|cv|cover\s+letter|portfolio|file|document)\b",
        prompt_lower,
    ):
        return _draft_file_request_answer(
            prompt_lower, candidate, resume_doc, cover_letter_doc
        )

    # 4. Direct structured identity / contact / link fields (Section 13)
    if question.question_type == QuestionType.email or re.search(r"\be-?mail\b", prompt_lower):
        if candidate.email:
            return _suggested(
                candidate.email,
                [
                    AnswerEvidenceRef(
                        kind=AnswerEvidenceKind.profile_field,
                        field_path="profile.email",
                        excerpt=candidate.email,
                    )
                ],
            )
        return _needs_input()

    if question.question_type == QuestionType.phone or re.search(
        r"\b(phone|telephone|mobile\s+number)\b", prompt_lower
    ):
        if candidate.phone:
            return _suggested(
                candidate.phone,
                [
                    AnswerEvidenceRef(
                        kind=AnswerEvidenceKind.profile_field,
                        field_path="profile.phone",
                        excerpt=candidate.phone,
                    )
                ],
            )
        return _needs_input()

    if re.search(r"\b(full\s+name|your\s+name|legal\s+name)\b", prompt_lower):
        if candidate.name:
            return _suggested(
                candidate.name,
                [
                    AnswerEvidenceRef(
                        kind=AnswerEvidenceKind.profile_field,
                        field_path="profile.name",
                        excerpt=candidate.name,
                    )
                ],
            )
        return _needs_input()

    if re.search(r"\blinkedin\b", prompt_lower):
        found = candidate.link_for_host(("linkedin.com", "www.linkedin.com"))
        return _suggested(found[0], [found[1]]) if found else _needs_input()

    if re.search(r"\bgithub\b", prompt_lower):
        found = candidate.link_for_host(("github.com", "www.github.com"))
        return _suggested(found[0], [found[1]]) if found else _needs_input()

    if re.search(r"\b(portfolio|personal\s+website|website)\b", prompt_lower):
        if candidate.portfolio:
            return _suggested(
                candidate.portfolio,
                [
                    AnswerEvidenceRef(
                        kind=AnswerEvidenceKind.profile_field,
                        field_path="profile.portfolio",
                        excerpt=candidate.portfolio,
                    )
                ],
            )
        return _needs_input()

    if question.question_type == QuestionType.url or re.search(r"\b(profile\s+link|professional\s+links?)\b", prompt_lower):
        if candidate.portfolio:
            return _suggested(
                candidate.portfolio,
                [
                    AnswerEvidenceRef(
                        kind=AnswerEvidenceKind.profile_field,
                        field_path="profile.portfolio",
                        excerpt=candidate.portfolio,
                    )
                ],
            )
        if candidate.professional_links:
            first_link = candidate.professional_links[0]
            return _suggested(
                first_link,
                [
                    AnswerEvidenceRef(
                        kind=AnswerEvidenceKind.profile_field,
                        field_path="profile.professional_links[0]",
                        excerpt=first_link,
                    )
                ],
            )
        return _needs_input()

    if re.search(r"\b(location|where\s+are\s+you\s+(located|based)|current\s+city|city\s+and\s+country)\b", prompt_lower):
        if candidate.location:
            return _suggested(
                candidate.location,
                [
                    AnswerEvidenceRef(
                        kind=AnswerEvidenceKind.profile_field,
                        field_path="profile.location",
                        excerpt=candidate.location,
                    )
                ],
            )
        return _needs_input()

    # 5. Language proficiency (Section 13)
    if re.search(r"\blanguages?\b|\bdo\s+you\s+speak\b", prompt_lower):
        lang_entries: list[tuple[str, AnswerEvidenceRef]] = []
        for idx, lang in enumerate(candidate.languages):
            lname = _clean_optional_str(lang.get("name"))
            prof = _clean_optional_str(lang.get("proficiency"))
            if lname:
                label = f"{lname} ({prof})" if prof else lname
                lang_entries.append(
                    (
                        label,
                        AnswerEvidenceRef(
                            kind=AnswerEvidenceKind.profile_field,
                            field_path=f"profile.languages[{idx}]",
                            excerpt=label,
                        ),
                    )
                )
        for fact in candidate.confirmed_facts:
            if fact.fact_type == "language":
                lname = _clean_optional_str(fact.value.get("name"))
                prof = _clean_optional_str(fact.value.get("proficiency"))
                if lname:
                    label = f"{lname} ({prof})" if prof else lname
                    lang_entries.append(
                        (
                            label,
                            AnswerEvidenceRef(
                                kind=AnswerEvidenceKind.confirmed_fact,
                                source_id=fact.id,
                                field_path="resume_facts.language",
                                excerpt=fact.source_excerpt or label,
                            ),
                        )
                    )
        # Specific language question: "Do you speak Spanish?"
        specific_lang = re.search(r"\b(?:speak|fluent\s+in|proficient\s+in)\s+([A-Za-z]+)\b", prompt_lower)
        if specific_lang:
            target = specific_lang.group(1).casefold()
            for label, ev_ref in lang_entries:
                if label.casefold().startswith(target):
                    return _suggested(f"Yes — {label}.", [ev_ref])
            # Never convert absence of evidence into "No"
            return _needs_input()
        if lang_entries:
            return _suggested(
                ", ".join(label for label, _ in lang_entries),
                [ev_ref for _, ev_ref in lang_entries],
            )
        return _needs_input()

    # 6. Education credential (Section 13)
    if re.search(r"\b(education|degree|university|college|academic\s+background)\b", prompt_lower):
        edu_entries: list[tuple[str, AnswerEvidenceRef]] = []
        for idx, edu in enumerate(candidate.education):
            inst = _clean_optional_str(edu.get("institution"))
            cred = _clean_optional_str(edu.get("credential"))
            field = _clean_optional_str(edu.get("field_of_study"))
            parts = [p for p in (cred, f"in {field}" if field else None, f"at {inst}" if inst else None) if p]
            if parts:
                text = " ".join(parts)
                edu_entries.append(
                    (
                        text,
                        AnswerEvidenceRef(
                            kind=AnswerEvidenceKind.profile_field,
                            field_path=f"profile.education[{idx}]",
                            excerpt=text,
                        ),
                    )
                )
        for fact in candidate.confirmed_facts:
            if fact.fact_type == "education":
                inst = _clean_optional_str(fact.value.get("institution"))
                cred = _clean_optional_str(fact.value.get("credential"))
                field = _clean_optional_str(fact.value.get("field_of_study"))
                parts = [p for p in (cred, f"in {field}" if field else None, f"at {inst}" if inst else None) if p]
                if parts:
                    text = " ".join(parts)
                    edu_entries.append(
                        (
                            text,
                            AnswerEvidenceRef(
                                kind=AnswerEvidenceKind.confirmed_fact,
                                source_id=fact.id,
                                field_path="resume_facts.education",
                                excerpt=fact.source_excerpt or text,
                            ),
                        )
                    )
        if edu_entries:
            return _suggested(
                "; ".join(t for t, _ in edu_entries),
                [ev for _, ev in edu_entries],
            )
        return _needs_input()

    # 7. Certifications (Section 13)
    if re.search(r"\bcertifications?\b", prompt_lower):
        cert_entries: list[tuple[str, AnswerEvidenceRef]] = []
        for idx, cert in enumerate(candidate.certifications):
            cname = _clean_optional_str(cert.get("name"))
            issuer = _clean_optional_str(cert.get("issuer"))
            if cname:
                label = f"{cname} ({issuer})" if issuer else cname
                cert_entries.append(
                    (
                        label,
                        AnswerEvidenceRef(
                            kind=AnswerEvidenceKind.profile_field,
                            field_path=f"profile.certifications[{idx}]",
                            excerpt=label,
                        ),
                    )
                )
        for fact in candidate.confirmed_facts:
            if fact.fact_type == "certification":
                cname = _clean_optional_str(fact.value.get("name"))
                if cname:
                    cert_entries.append(
                        (
                            cname,
                            AnswerEvidenceRef(
                                kind=AnswerEvidenceKind.confirmed_fact,
                                source_id=fact.id,
                                field_path="resume_facts.certification",
                                excerpt=fact.source_excerpt or cname,
                            ),
                        )
                    )
        if cert_entries:
            return _suggested(
                ", ".join(label for label, _ in cert_entries),
                [ev for _, ev in cert_entries],
            )
        # Never convert absence of certifications into "No"
        return _needs_input()

    # 8. Specific skill questions (years / yes_no / description)
    target_skill = _extract_skill_query_target(prompt)
    auth_skills = candidate.authoritative_skills()
    if target_skill:
        if target_skill in auth_skills:
            display_name, skill_ref = auth_skills[target_skill]
            confirmed_years = candidate.confirmed_skill_years(target_skill)

            if re.search(r"\b(how\s+many\s+years|years\s+of\s+experience)\b", prompt_lower):
                if confirmed_years is not None:
                    yrs, yrs_fact = confirmed_years
                    yrs_str = str(int(yrs)) if yrs.is_integer() else str(yrs)
                    return _suggested(
                        f"{yrs_str} years",
                        [
                            AnswerEvidenceRef(
                                kind=AnswerEvidenceKind.confirmed_fact,
                                source_id=yrs_fact.id,
                                field_path="resume_facts.skill.years",
                                excerpt=yrs_fact.source_excerpt or f"{display_name}: {yrs_str} years",
                            )
                        ],
                    )
                # Skill exists, but exact years not evidenced -> never invent years!
                return _needs_input()

            if question.question_type == QuestionType.yes_no or re.match(
                r"^(?:do\s+you|have\s+you|are\s+you)\b", prompt_lower
            ):
                if confirmed_years is not None:
                    yrs, yrs_fact = confirmed_years
                    yrs_str = str(int(yrs)) if yrs.is_integer() else str(yrs)
                    return _suggested(
                        f"Yes — {yrs_str} years of verified {display_name} experience.",
                        [
                            AnswerEvidenceRef(
                                kind=AnswerEvidenceKind.confirmed_fact,
                                source_id=yrs_fact.id,
                                field_path="resume_facts.skill",
                                excerpt=yrs_fact.source_excerpt or display_name,
                            )
                        ],
                    )
                return _suggested(f"Yes — verified skill: {display_name}.", [skill_ref])

            # Descriptive skill experience
            ev_refs: list[AnswerEvidenceRef] = [skill_ref]
            parts = [f"Verified experience with {display_name}."]
            if confirmed_years is not None:
                yrs, yrs_fact = confirmed_years
                yrs_str = str(int(yrs)) if yrs.is_integer() else str(yrs)
                parts = [f"{yrs_str} years of verified {display_name} experience."]
                ev_refs = [
                    AnswerEvidenceRef(
                        kind=AnswerEvidenceKind.confirmed_fact,
                        source_id=yrs_fact.id,
                        field_path="resume_facts.skill",
                        excerpt=yrs_fact.source_excerpt or display_name,
                    )
                ]
            for idx, exp in enumerate(candidate.work_experience):
                desc = _clean_optional_str(exp.get("description")) or ""
                title = _clean_optional_str(exp.get("title")) or ""
                employer = _clean_optional_str(exp.get("employer")) or ""
                if target_skill in desc.casefold() or target_skill in title.casefold():
                    role_summary = f"{title} at {employer}" if title and employer else (title or employer)
                    if role_summary:
                        parts.append(f"Applied as {role_summary}.")
                        ev_refs.append(
                            AnswerEvidenceRef(
                                kind=AnswerEvidenceKind.profile_field,
                                field_path=f"profile.work_experience[{idx}]",
                                excerpt=role_summary,
                            )
                        )
                        break
            return _suggested(" ".join(parts), ev_refs)
        # Queried skill NOT in authoritative evidence -> NEVER say "No", return needs_input!
        return _needs_input()

    # 9. General technical skills list
    if re.search(r"\b(technical\s+skills|core\s+skills|key\s+skills|list\s+your\s+skills)\b", prompt_lower):
        if auth_skills:
            names = [name for name, _ in auth_skills.values()]
            refs = [ref for _, ref in auth_skills.values()]
            return _suggested(", ".join(names), refs)
        return _needs_input()

    # 10. Total years of professional experience (only from dated work_experience)
    if re.search(r"\b(how\s+many\s+years|total\s+years|years\s+of\s+(?:professional\s+|relevant\s+)?experience)\b", prompt_lower):
        if candidate.total_experience_years is not None:
            yrs = candidate.total_experience_years
            yrs_str = str(int(yrs)) if yrs.is_integer() else str(yrs)
            return _suggested(
                f"{yrs_str} years",
                [
                    AnswerEvidenceRef(
                        kind=AnswerEvidenceKind.profile_field,
                        field_path="profile.work_experience",
                        excerpt=f"Derived from {len(candidate.work_experience)} dated work experience entries",
                    )
                ],
            )
        return _needs_input()

    # 11. Non-sensitive workplace mode / employment type preferences (Section 13)
    if re.search(r"\b(remote|hybrid|workplace\s+mode|work\s+arrangement)\b", prompt_lower):
        modes = candidate.preferences.get("workplace_modes") or []
        clean_modes = [str(m).strip() for m in modes if isinstance(m, str) and m.strip()]
        if clean_modes:
            val = ", ".join(clean_modes)
            return _suggested(
                val,
                [
                    AnswerEvidenceRef(
                        kind=AnswerEvidenceKind.profile_field,
                        field_path="preferences.workplace_modes",
                        excerpt=val,
                    )
                ],
            )
        return _needs_input()

    if re.search(r"\b(employment\s+type|full[- ]time|part[- ]time|contract\s+type)\b", prompt_lower):
        etypes = candidate.preferences.get("employment_types") or []
        clean_types = [str(t).strip() for t in etypes if isinstance(t, str) and t.strip()]
        if clean_types:
            val = ", ".join(clean_types)
            return _suggested(
                val,
                [
                    AnswerEvidenceRef(
                        kind=AnswerEvidenceKind.profile_field,
                        field_path="preferences.employment_types",
                        excerpt=val,
                    )
                ],
            )
        return _needs_input()

    # 12. Motivation / relevant experience prose (Section 15)
    # Job title & company used ONLY as targeting context; zero unsupported company facts.
    if re.search(
        r"\b(why\s+do\s+you\s+want\s+to\s+work|why\s+are\s+you\s+interested|why\s+this\s+role|"
        r"tell\s+us\s+about\s+your\s+relevant\s+experience|relevant\s+background)\b",
        prompt_lower,
    ):
        ev_refs: list[AnswerEvidenceRef] = []
        clauses: list[str] = []

        if candidate.headline:
            clauses.append(
                f"I am interested in the {job_context.title} role at {job_context.company} "
                f"given my background as {candidate.headline}."
            )
            ev_refs.append(
                AnswerEvidenceRef(
                    kind=AnswerEvidenceKind.profile_field,
                    field_path="profile.headline",
                    excerpt=candidate.headline,
                )
            )

        # Cite verified overlapping skills (if any) or top authoritative skills
        matched_verified: list[tuple[str, AnswerEvidenceRef]] = []
        for ms in job_context.matched_skills:
            norm = ms.strip().casefold()
            if norm in auth_skills:
                matched_verified.append(auth_skills[norm])
        chosen_skills = matched_verified[:5] if matched_verified else list(auth_skills.values())[:5]
        if chosen_skills:
            skill_list = ", ".join(name for name, _ in chosen_skills)
            if not clauses:
                clauses.append(
                    f"I am interested in the {job_context.title} role at {job_context.company}."
                )
            clauses.append(f"My verified skills include {skill_list}.")
            ev_refs.extend(ref for _, ref in chosen_skills)

        if candidate.work_experience:
            first_exp = candidate.work_experience[0]
            exp_title = _clean_optional_str(first_exp.get("title"))
            exp_emp = _clean_optional_str(first_exp.get("employer"))
            if exp_title and exp_emp:
                clauses.append(f"Most recently, I worked as {exp_title} at {exp_emp}.")
                ev_refs.append(
                    AnswerEvidenceRef(
                        kind=AnswerEvidenceKind.profile_field,
                        field_path="profile.work_experience[0]",
                        excerpt=f"{exp_title} at {exp_emp}",
                    )
                )

        if ev_refs and clauses:
            return _suggested(" ".join(clauses), ev_refs)
        return _needs_input()

    # 13. Anything unknown or lacking authoritative evidence -> needs_input
    return _needs_input()
