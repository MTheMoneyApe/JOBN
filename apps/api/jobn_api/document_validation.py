import re

from pydantic import BaseModel, Field

from .document_evidence import (
    AllowedClaimSet,
    CandidateEvidenceSnapshot,
    extract_metrics,
)
from .document_models import (
    ClaimValidationState,
    DiffOperation,
    DocumentClaim,
    DocumentDiff,
    EvidenceKind,
    EvidenceReference,
)


class ValidationErrorCode:
    UNKNOWN_SKILL = "UNKNOWN_SKILL"
    UNKNOWN_EMPLOYER = "UNKNOWN_EMPLOYER"
    UNKNOWN_TITLE = "UNKNOWN_TITLE"
    UNKNOWN_CERTIFICATION = "UNKNOWN_CERTIFICATION"
    UNKNOWN_EDUCATION = "UNKNOWN_EDUCATION"
    UNSUPPORTED_METRIC = "UNSUPPORTED_METRIC"
    DATE_MISMATCH = "DATE_MISMATCH"
    EXPERIENCE_INFLATION = "EXPERIENCE_INFLATION"
    UNSUPPORTED_SENIORITY = "UNSUPPORTED_SENIORITY"
    UNSUPPORTED_COMPANY_CLAIM = "UNSUPPORTED_COMPANY_CLAIM"
    MISSING_EVIDENCE = "MISSING_EVIDENCE"
    INVALID_EVIDENCE = "INVALID_EVIDENCE"
    UNAUTHORIZED_DIFF_OP = "UNAUTHORIZED_DIFF_OP"


class ClaimValidationResult(BaseModel):
    claim_id: str
    is_valid: bool
    validation_state: ClaimValidationState
    error_code: str | None = None
    message: str | None = None


class DocumentValidationResult(BaseModel):
    is_valid: bool
    claim_results: list[ClaimValidationResult] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class DocumentValidationError(Exception):
    """Raised when document validation fails before persistence."""

    def __init__(self, message: str, result: DocumentValidationResult | None = None):
        super().__init__(message)
        self.message = message
        self.result = result


SENIORITY_KEYWORDS = {
    "lead",
    "principal",
    "staff",
    "director",
    "vp",
    "vice president",
    "head",
    "chief",
    "cto",
    "cio",
    "architect",
}


YEAR_PATTERN = re.compile(r"\b(19\d\d|20\d\d)\b")
PERCENT_PATTERN = re.compile(r"\b\d+(?:\.\d+)?%")
CURRENCY_PATTERN = re.compile(r"\$\s*\d+(?:,\d{3})*(?:\.\d+)?(?:\s*[kKmMbB])?")
MULTIPLIER_PATTERN = re.compile(r"\b\d+x\b")


def resolve_evidence_reference(
    ref: EvidenceReference, snapshot: CandidateEvidenceSnapshot
) -> tuple[bool, str | None, str | None]:
    """
    Deterministically resolves an evidence reference against the authoritative CandidateEvidenceSnapshot.
    Returns (is_valid, error_code, error_message).
    """
    if ref.kind == EvidenceKind.profile_field:
        ev_id = ref.metadata.get("evidence_id")
        if not ev_id or not str(ev_id).strip():
            return (
                False,
                ValidationErrorCode.MISSING_EVIDENCE,
                "Profile evidence reference missing required metadata.evidence_id",
            )
        clean_ev_id = str(ev_id).strip()
        ev_item = snapshot.evidence_items.get(clean_ev_id)
        if not ev_item:
            return (
                False,
                ValidationErrorCode.INVALID_EVIDENCE,
                f"Profile evidence ID '{clean_ev_id}' not found in candidate snapshot",
            )
        if ev_item.kind != EvidenceKind.profile_field:
            return (
                False,
                ValidationErrorCode.INVALID_EVIDENCE,
                f"Evidence kind mismatch for '{clean_ev_id}': expected profile_field, found {ev_item.kind}",
            )
        if ref.field_name and ev_item.field_name and ref.field_name != ev_item.field_name:
            return (
                False,
                ValidationErrorCode.INVALID_EVIDENCE,
                f"Evidence field mismatch for '{clean_ev_id}': {ref.field_name} != {ev_item.field_name}",
            )
        return True, None, None

    elif ref.kind == EvidenceKind.confirmed_fact:
        if not ref.source_id or not str(ref.source_id).strip():
            return (
                False,
                ValidationErrorCode.MISSING_EVIDENCE,
                "Confirmed fact evidence missing source_id",
            )
        fact_id = str(ref.source_id).strip()
        found_fact = any(f.get("id") == fact_id for f in snapshot.confirmed_facts)
        if not found_fact:
            return (
                False,
                ValidationErrorCode.INVALID_EVIDENCE,
                f"Referenced fact '{fact_id}' does not exist or is not confirmed in candidate snapshot",
            )
        ev_id = f"fact:{fact_id}"
        ev_item = snapshot.evidence_items.get(ev_id)
        if not ev_item or ev_item.kind != EvidenceKind.confirmed_fact:
            return (
                False,
                ValidationErrorCode.INVALID_EVIDENCE,
                f"Evidence item for fact '{fact_id}' not resolvable in snapshot",
            )
        return True, None, None

    elif ref.kind == EvidenceKind.master_resume:
        ev_id = ref.metadata.get("evidence_id") or (f"resume:{ref.source_id}:text" if ref.source_id else None)
        if not ev_id:
            return (
                False,
                ValidationErrorCode.MISSING_EVIDENCE,
                "Master resume evidence missing source_id or evidence_id",
            )
        ev_item = snapshot.evidence_items.get(ev_id)
        if not ev_item:
            matching = [
                item for item in snapshot.evidence_items.values()
                if item.kind == EvidenceKind.master_resume and item.source_id == ref.source_id
            ]
            if not matching:
                return (
                    False,
                    ValidationErrorCode.INVALID_EVIDENCE,
                    f"Master resume evidence '{ref.source_id}' not found in candidate snapshot",
                )
            ev_item = matching[0]

        if ev_item.kind != EvidenceKind.master_resume:
            return (
                False,
                ValidationErrorCode.INVALID_EVIDENCE,
                f"Evidence kind mismatch: expected master_resume, found {ev_item.kind}",
            )
        return True, None, None

    else:
        return (
            False,
            ValidationErrorCode.INVALID_EVIDENCE,
            f"Unsupported evidence kind '{ref.kind}'",
        )


class DocumentValidator:
    """
    Deterministic validator that verifies all claims, diffs, and content against
    the authoritative CandidateEvidenceSnapshot and AllowedClaimSet.
    """

    def __init__(self) -> None:
        pass

    def validate_document(
        self,
        claims: list[DocumentClaim],
        diffs: list[DocumentDiff],
        allowed_claims: AllowedClaimSet,
        snapshot: CandidateEvidenceSnapshot,
        plain_text: str | None = None,
    ) -> DocumentValidationResult:
        claim_results: list[ClaimValidationResult] = []
        errors: list[str] = []
        warnings: list[str] = []

        # 1. Validate diff operations and diff evidence
        for diff in diffs:
            if diff.operation not in DiffOperation:
                errors.append(
                    f"Unauthorized diff operation '{diff.operation}' in section '{diff.section}'"
                )
            if diff.operation in (
                DiffOperation.REPHRASE,
                DiffOperation.ADD_FROM_VERIFIED_SOURCE,
            ) and not diff.evidence:
                errors.append(
                    f"Diff operation '{diff.operation}' in section '{diff.section}' requires evidence"
                )
            for ref in diff.evidence:
                is_ok, err_code, err_msg = resolve_evidence_reference(ref, snapshot)
                if not is_ok:
                    errors.append(
                        f"Diff [{diff.section}] invalid evidence [{err_code}]: {err_msg}"
                    )

        # 2. Validate individual claims
        for claim in claims:
            res = self.validate_claim(claim, allowed_claims, snapshot)
            claim_results.append(res)
            if not res.is_valid:
                errors.append(
                    f"Claim validation failed [{res.error_code}]: {res.message}"
                )

        # 3. If plain_text provided, check for invented high-impact metrics ($, %, x) not in evidence
        if plain_text:
            text_metrics = extract_metrics(plain_text)
            # Allowed numbers and dates
            allowed_dates_years = set()
            for d in allowed_claims.dates:
                allowed_dates_years.update(YEAR_PATTERN.findall(d))
            for s in allowed_claims.verified_statements:
                allowed_dates_years.update(YEAR_PATTERN.findall(s))

            # Identity numbers like phone, street
            id_text = f"{snapshot.identity.phone or ''} {snapshot.identity.location or ''}"
            allowed_id_metrics = extract_metrics(id_text)

            for m in text_metrics:
                # Is it allowed?
                if (
                    m in allowed_claims.metrics
                    or m in allowed_id_metrics
                    or m in allowed_dates_years
                ):
                    continue
                # If it's a percent, currency, or multiplier, it MUST be supported
                if (
                    PERCENT_PATTERN.search(m)
                    or CURRENCY_PATTERN.search(m)
                    or MULTIPLIER_PATTERN.search(m)
                ):
                    errors.append(
                        f"Unsupported metric '{m}' found in generated document without supporting evidence [{ValidationErrorCode.UNSUPPORTED_METRIC}]"
                    )

        is_valid = len(errors) == 0
        return DocumentValidationResult(
            is_valid=is_valid,
            claim_results=claim_results,
            errors=errors,
            warnings=warnings,
        )

    def validate_claim(
        self,
        claim: DocumentClaim,
        allowed_claims: AllowedClaimSet,
        snapshot: CandidateEvidenceSnapshot,
    ) -> ClaimValidationResult:
        # Check evidence references existence
        if not claim.evidence:
            return ClaimValidationResult(
                claim_id=claim.id,
                is_valid=False,
                validation_state=ClaimValidationState.unsupported,
                error_code=ValidationErrorCode.MISSING_EVIDENCE,
                message="Claim has no supporting evidence references",
            )

        # Validate each evidence reference using shared deterministic resolver
        for ref in claim.evidence:
            is_ok, err_code, err_msg = resolve_evidence_reference(ref, snapshot)
            if not is_ok:
                return ClaimValidationResult(
                    claim_id=claim.id,
                    is_valid=False,
                    validation_state=ClaimValidationState.rejected,
                    error_code=err_code,
                    message=err_msg,
                )

        # Inspect claim text and metadata for specific domain entities
        metadata = getattr(claim, "metadata", {}) if hasattr(claim, "metadata") else {}
        claim_type = metadata.get("claim_type")

        # 1. Skill check
        if claim_type == "skill":
            skill_name = metadata.get("skill_name") or claim.generated_text
            norm_skill = skill_name.strip().casefold()
            if norm_skill not in allowed_claims.skills:
                return ClaimValidationResult(
                    claim_id=claim.id,
                    is_valid=False,
                    validation_state=ClaimValidationState.unsupported,
                    error_code=ValidationErrorCode.UNKNOWN_SKILL,
                    message=f"Skill '{skill_name}' is not in candidate verified skills",
                )

        # 2. Employer check
        if claim_type == "employer":
            employer_name = metadata.get("employer_name") or claim.generated_text
            norm_emp = employer_name.strip().casefold()
            if norm_emp not in allowed_claims.employers:
                return ClaimValidationResult(
                    claim_id=claim.id,
                    is_valid=False,
                    validation_state=ClaimValidationState.unsupported,
                    error_code=ValidationErrorCode.UNKNOWN_EMPLOYER,
                    message=f"Employer '{employer_name}' is not in candidate verified employers",
                )

        # 3. Title check
        if claim_type == "title":
            title_name = metadata.get("title_name") or claim.generated_text
            norm_ttl = title_name.strip().casefold()
            if norm_ttl not in allowed_claims.titles:
                return ClaimValidationResult(
                    claim_id=claim.id,
                    is_valid=False,
                    validation_state=ClaimValidationState.unsupported,
                    error_code=ValidationErrorCode.UNKNOWN_TITLE,
                    message=f"Title '{title_name}' is not in candidate verified titles",
                )

        # 4. Certification check
        if claim_type == "certification":
            cert_name = metadata.get("cert_name") or claim.generated_text
            norm_cert = cert_name.strip().casefold()
            if norm_cert not in allowed_claims.certifications:
                return ClaimValidationResult(
                    claim_id=claim.id,
                    is_valid=False,
                    validation_state=ClaimValidationState.unsupported,
                    error_code=ValidationErrorCode.UNKNOWN_CERTIFICATION,
                    message=f"Certification '{cert_name}' is not in candidate verified certifications",
                )

        # 5. Education check
        if claim_type == "education":
            edu_name = metadata.get("education_name") or claim.generated_text
            norm_edu = edu_name.strip().casefold()
            if (
                norm_edu not in allowed_claims.education_institutions
                and norm_edu not in allowed_claims.education_credentials
            ):
                return ClaimValidationResult(
                    claim_id=claim.id,
                    is_valid=False,
                    validation_state=ClaimValidationState.unsupported,
                    error_code=ValidationErrorCode.UNKNOWN_EDUCATION,
                    message=f"Education '{edu_name}' is not in candidate verified education",
                )

        # 6. Metrics in claim text
        claim_metrics = extract_metrics(claim.generated_text)
        for m in claim_metrics:
            # Check if this metric is in allowed metrics or allowed dates
            if (
                m in allowed_claims.metrics
                or m in allowed_claims.dates
                or any(m in d for d in allowed_claims.dates)
            ):
                continue
            # If it's a percent, currency, or multiplier, it's definitely unsupported
            if (
                PERCENT_PATTERN.search(m)
                or CURRENCY_PATTERN.search(m)
                or MULTIPLIER_PATTERN.search(m)
            ):
                return ClaimValidationResult(
                    claim_id=claim.id,
                    is_valid=False,
                    validation_state=ClaimValidationState.unsupported,
                    error_code=ValidationErrorCode.UNSUPPORTED_METRIC,
                    message=f"Unsupported metric '{m}' in claim",
                )

        # 7. Seniority inflation check
        # If candidate titles don't have senior keywords but claim introduces them
        has_allowed_seniority = any(
            any(kw in t for kw in SENIORITY_KEYWORDS)
            for t in allowed_claims.titles
        )
        if not has_allowed_seniority:
            # Check if claim asserts an unsupported seniority
            lower_text = claim.generated_text.casefold()
            words = set(re.findall(r"\b[a-z]+\b", lower_text))
            found_seniority = words.intersection(SENIORITY_KEYWORDS)
            # Only trigger if this is a title/role claim or experience claim
            if claim_type in ("title", "role") and found_seniority:
                return ClaimValidationResult(
                    claim_id=claim.id,
                    is_valid=False,
                    validation_state=ClaimValidationState.unsupported,
                    error_code=ValidationErrorCode.UNSUPPORTED_SENIORITY,
                    message=f"Unsupported seniority '{','.join(found_seniority)}' in claim",
                )

        # 8. Experience inflation check
        exp_match = re.search(r"\b(\d+)\+?\s*years?(?:\s+of)?\s+experience\b", claim.generated_text, re.IGNORECASE)
        if exp_match:
            claimed_years = float(exp_match.group(1))
            total_cand_years = snapshot.total_experience_years or 0.0
            # Allow at most total_cand_years rounded up to nearest integer
            if claimed_years > (total_cand_years + 0.5):
                return ClaimValidationResult(
                    claim_id=claim.id,
                    is_valid=False,
                    validation_state=ClaimValidationState.unsupported,
                    error_code=ValidationErrorCode.EXPERIENCE_INFLATION,
                    message=f"Claimed {claimed_years} years of experience exceeds verified {total_cand_years:.1f} years",
                )

        return ClaimValidationResult(
            claim_id=claim.id,
            is_valid=True,
            validation_state=ClaimValidationState.verified,
        )

    def validate_assisted_prose(
        self,
        *,
        text: str,
        section: str,
        allowed_claims: AllowedClaimSet,
        snapshot: CandidateEvidenceSnapshot,
        skill_gaps: list[str] | None = None,
        job_title: str | None = None,
        job_company: str | None = None,
        job_description: str | None = None,
        is_cover_letter: bool = False,
        allowed_years_override: set[str] | None = None,
    ) -> list[str]:
        """
        Deterministically audit LLM-proposed wording for hallucinated skills,
        employers, seniority, years of experience, certifications, metrics,
        altered dates, or unverified company claims.

        Returns a list of error strings (empty list means prose passed).
        """
        errors: list[str] = []
        if not text or not text.strip():
            return errors

        # Build authoritative candidate corpus (casefolded) from verified evidence only
        corpus_parts: list[str] = [
            snapshot.headline or "",
            snapshot.summary or "",
            *snapshot.technical_skills,
            *snapshot.nontechnical_skills,
            *allowed_claims.verified_statements,
            *allowed_claims.employers.keys(),
            *allowed_claims.titles.keys(),
            *allowed_claims.certifications.keys(),
            *allowed_claims.education_institutions.keys(),
            *allowed_claims.education_credentials.keys(),
            *allowed_claims.projects.keys(),
            *allowed_claims.languages.keys(),
        ]
        for cert in snapshot.certifications:
            corpus_parts.append(str(cert.get("name") or ""))
            corpus_parts.append(str(cert.get("issuer") or ""))
        for exp in snapshot.work_experience:
            corpus_parts.append(str(exp.get("employer") or ""))
            corpus_parts.append(str(exp.get("title") or ""))
            corpus_parts.append(str(exp.get("description") or ""))
        for proj in snapshot.projects:
            corpus_parts.append(str(proj.get("name") or ""))
            corpus_parts.append(str(proj.get("description") or ""))

        allowed_corpus = " ".join(corpus_parts).casefold()
        lower_text = text.casefold()

        # For cover letters, strip exact targeting context (target job title & company)
        # before auditing candidate seniority / employer claims so addressing the target
        # role is allowed while claiming fake candidate seniority/employers is still caught.
        candidate_audit_text = text
        if is_cover_letter:
            if job_title:
                candidate_audit_text = re.sub(
                    re.escape(job_title), "", candidate_audit_text, flags=re.IGNORECASE
                )
            if job_company:
                candidate_audit_text = re.sub(
                    re.escape(job_company), "", candidate_audit_text, flags=re.IGNORECASE
                )
        audit_lower = candidate_audit_text.casefold()

        # 1. Skill-gap injection check (strictly forbidden)
        for gap in skill_gaps or []:
            gap_clean = gap.strip()
            if not gap_clean:
                continue
            gap_pattern = rf"(?<![A-Za-z0-9_+#]){re.escape(gap_clean.casefold())}(?![A-Za-z0-9_+#])"
            if re.search(gap_pattern, audit_lower):
                errors.append(
                    f"[{ValidationErrorCode.UNKNOWN_SKILL}] Assisted section '{section}' "
                    f"introduced unverified skill gap '{gap_clean}'"
                )

        # 2. High-risk unverified technology/platform terms
        for tech_term in ASSISTED_TRACKED_TECH_TERMS:
            term_pattern = rf"(?<![A-Za-z0-9_+#]){re.escape(tech_term)}(?![A-Za-z0-9_+#])"
            if (
                re.search(term_pattern, audit_lower)
                and tech_term not in allowed_claims.skills
                and not re.search(term_pattern, allowed_corpus)
            ):
                errors.append(
                    f"[{ValidationErrorCode.UNKNOWN_SKILL}] Assisted section '{section}' "
                    f"introduced unverified technology '{tech_term}'"
                )

        # 3. Invented employer check (major employers + employment assertion patterns)
        allowed_employer_set = set(allowed_claims.employers.keys())
        for employer in ASSISTED_TRACKED_EMPLOYERS:
            emp_pattern = rf"\b{re.escape(employer)}\b"
            if (
                re.search(emp_pattern, audit_lower)
                and employer not in allowed_employer_set
                and not re.search(emp_pattern, allowed_corpus)
            ):
                errors.append(
                    f"[{ValidationErrorCode.UNKNOWN_EMPLOYER}] Assisted section '{section}' "
                    f"introduced unverified employer '{employer}'"
                )

        for match in EMPLOYER_ASSERTION_PATTERN.finditer(candidate_audit_text):
            claimed_org = match.group(1).strip()
            norm_org = claimed_org.casefold()
            if norm_org in _NON_EMPLOYER_STOPWORDS:
                continue
            if (
                norm_org not in allowed_employer_set
                and norm_org not in allowed_corpus
            ):
                errors.append(
                    f"[{ValidationErrorCode.UNKNOWN_EMPLOYER}] Assisted section '{section}' "
                    f"asserted unverified employer '{claimed_org}'"
                )

        # 4. Seniority inflation check (applies to summary, experience, and cover letter)
        audit_words = set(re.findall(r"\b[a-z]+\b", audit_lower))
        for kw in SENIORITY_KEYWORDS:
            if " " in kw:
                present_in_audit = kw in audit_lower
                present_in_corpus = kw in allowed_corpus
            else:
                present_in_audit = kw in audit_words
                present_in_corpus = bool(re.search(rf"\b{re.escape(kw)}\b", allowed_corpus))
            if present_in_audit and not present_in_corpus:
                errors.append(
                    f"[{ValidationErrorCode.UNSUPPORTED_SENIORITY}] Assisted section '{section}' "
                    f"introduced unsupported seniority '{kw}'"
                )

        # 5. Experience-year inflation / synthesized numeric years check
        for pattern in EXPERIENCE_YEARS_PATTERNS:
            for m in pattern.finditer(text):
                phrase = m.group(0).strip().casefold()
                if not any(phrase in stmt.casefold() for stmt in allowed_claims.verified_statements):
                    errors.append(
                        f"[{ValidationErrorCode.EXPERIENCE_INFLATION}] Assisted section '{section}' "
                        f"introduced unverified experience duration '{m.group(0).strip()}'"
                    )

        # 6. Fake certification check
        cert_matches = list(CERTIFICATION_ASSERTION_PATTERN.finditer(candidate_audit_text))
        if cert_matches:
            verified_cert_names = {
                str(c.get("name") or "").strip().casefold()
                for c in snapshot.certifications
                if c.get("name")
            }
            for cm in cert_matches:
                phrase = cm.group(0).strip().casefold()
                if not verified_cert_names or (
                    phrase not in allowed_corpus
                    and not any(
                        phrase in cname or cname in lower_text
                        for cname in verified_cert_names
                    )
                ):
                    errors.append(
                        f"[{ValidationErrorCode.UNKNOWN_CERTIFICATION}] Assisted section '{section}' "
                        f"introduced unverified certification '{cm.group(0).strip()}'"
                    )

        # 7. Altered or invented 4-digit years / dates check
        if allowed_years_override is not None:
            allowed_years = set(allowed_years_override)
        else:
            allowed_years = set()
            for d in allowed_claims.dates:
                allowed_years.update(YEAR_PATTERN.findall(d))
            for stmt in allowed_claims.verified_statements:
                allowed_years.update(YEAR_PATTERN.findall(stmt))
            for cert in snapshot.certifications:
                for val in cert.values():
                    if isinstance(val, str):
                        allowed_years.update(YEAR_PATTERN.findall(val))

        for yr in YEAR_PATTERN.findall(text):
            if yr not in allowed_years:
                errors.append(
                    f"[{ValidationErrorCode.DATE_MISMATCH}] Assisted section '{section}' "
                    f"introduced unverified year '{yr}'"
                )

        # 8. Unsupported high-impact metrics ($, %, x)
        for m in extract_metrics(text):
            if m in allowed_claims.metrics or m in allowed_years:
                continue
            if (
                PERCENT_PATTERN.search(m)
                or CURRENCY_PATTERN.search(m)
                or MULTIPLIER_PATTERN.search(m)
            ):
                errors.append(
                    f"[{ValidationErrorCode.UNSUPPORTED_METRIC}] Assisted section '{section}' "
                    f"introduced unsupported metric '{m}'"
                )

        # 9. Cover-letter invented company claims (funding, mission, products not in job text)
        if is_cover_letter:
            job_desc_lower = (job_description or "").casefold()
            for comp_pat in UNVERIFIED_COMPANY_CLAIM_PATTERNS:
                cm = comp_pat.search(text)
                if cm and cm.group(0).strip().casefold() not in job_desc_lower:
                    errors.append(
                        f"[{ValidationErrorCode.UNSUPPORTED_COMPANY_CLAIM}] Assisted section "
                        f"'{section}' introduced unverified company claim '{cm.group(0).strip()}'"
                    )

        return errors


ASSISTED_TRACKED_TECH_TERMS: tuple[str, ...] = (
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
)

ASSISTED_TRACKED_EMPLOYERS: tuple[str, ...] = (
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

EMPLOYER_ASSERTION_PATTERN = re.compile(
    r"\b(?:worked at|employed at|employed by|previously at|formerly at|joined|founded)\s+"
    r"([A-Z][A-Za-z0-9&.-]*(?:\s+[A-Z][A-Za-z0-9&.-]*)?)"
)

_NON_EMPLOYER_STOPWORDS: frozenset[str] = frozenset(
    {"the", "a", "an", "my", "our", "your", "this", "that"}
)

EXPERIENCE_YEARS_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(
        r"\b\d+\+?\s*years?(?:\s+of)?\s+(?:experience|building|developing|working|leading|engineering)\b",
        re.IGNORECASE,
    ),
    re.compile(r"\bover\s+\d+\s+years?\b", re.IGNORECASE),
    re.compile(r"\b\d+\+\s*years?\b", re.IGNORECASE),
)

CERTIFICATION_ASSERTION_PATTERN = re.compile(
    r"\b(?:(?:aws|gcp|google cloud|azure|kubernetes|cisco|oracle|comptia)\s+certified(?:\s+[A-Za-z0-9-]+){0,4}"
    r"|certified\s+[A-Z][A-Za-z0-9-]+(?:\s+[A-Z][A-Za-z0-9-]+){0,3}"
    r"|cka|ckad|cks|cissp|pmp|ccna|aws\s+saa)\b",
    re.IGNORECASE,
)

UNVERIFIED_COMPANY_CLAIM_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\bseries\s+[a-f]\b", re.IGNORECASE),
    re.compile(r"\braised\s+\$\s*\d+", re.IGNORECASE),
    re.compile(r"\b(?:funding round|valuation|ipo|backed by)\b", re.IGNORECASE),
    re.compile(r"\byour\s+(?:mission|flagship\s+product|recent\s+acquisition)\b", re.IGNORECASE),
)
