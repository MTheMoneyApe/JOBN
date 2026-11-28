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

        # 1. Validate diff operations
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

        # Validate each evidence reference
        for ref in claim.evidence:
            if ref.kind == EvidenceKind.confirmed_fact:
                if not ref.source_id:
                    return ClaimValidationResult(
                        claim_id=claim.id,
                        is_valid=False,
                        validation_state=ClaimValidationState.rejected,
                        error_code=ValidationErrorCode.INVALID_EVIDENCE,
                        message="Confirmed fact evidence missing source_id",
                    )
                # Must be in snapshot.confirmed_facts
                found = any(f["id"] == ref.source_id for f in snapshot.confirmed_facts)
                if not found:
                    return ClaimValidationResult(
                        claim_id=claim.id,
                        is_valid=False,
                        validation_state=ClaimValidationState.rejected,
                        error_code=ValidationErrorCode.INVALID_EVIDENCE,
                        message="Claim references non-existent or unconfirmed fact",
                    )
            elif ref.kind == EvidenceKind.profile_field:
                ev_id = ref.metadata.get("evidence_id")
                if ev_id and ev_id not in snapshot.evidence_items:
                    return ClaimValidationResult(
                        claim_id=claim.id,
                        is_valid=False,
                        validation_state=ClaimValidationState.rejected,
                        error_code=ValidationErrorCode.INVALID_EVIDENCE,
                        message="Claim references non-existent profile evidence",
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
