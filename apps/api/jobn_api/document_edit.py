"""
Manual ATS document editing with strict evidence revalidation.

Edits never mutate the master profile, confirmed facts, or original resume.
Every save rebuilds claims from the edited content, re-runs DocumentValidator
and EXPERIENCE_INFLATION / anti-hallucination prose checks, and records findings.
"""

from __future__ import annotations

import re
import uuid
from typing import Any

from .document_evidence import (
    AllowedClaimSet,
    CandidateEvidenceSnapshot,
    JobRequirementsSnapshot,
    build_allowed_claims,
)
from .document_models import (
    ClaimValidationState,
    DiffOperation,
    DocumentClaim,
    DocumentDiff,
    DocumentDraft,
    DocumentType,
    EvidenceKind,
)
from .document_validation import (
    EXPERIENCE_YEARS_PATTERNS,
    DocumentValidationResult,
    DocumentValidator,
    ValidationErrorCode,
)

RESUME_EDITABLE_KEYS = (
    "headline",
    "summary",
    "skills",
    "experience",
    "education",
    "certifications",
    "projects",
    "languages",
)
COVER_LETTER_EDITABLE_KEYS = (
    "salutation",
    "opening",
    "experience",
    "skills_alignment",
    "closing",
    "signoff",
)
STRUCTURAL_LINES = {
    "professional summary",
    "technical & professional skills",
    "work experience",
    "education",
    "certifications",
    "key projects",
    "projects",
    "languages",
    "skills",
}


def _clean(value: Any) -> str:
    if value is None:
        return ""
    return str(value).strip()


def merge_edited_content(
    document: DocumentDraft, incoming: dict[str, Any] | None
) -> dict[str, Any]:
    """Merge caller-supplied editable fields onto the persisted content_json."""
    merged = dict(document.content_json or {})
    if not incoming:
        return merged

    allowed = (
        RESUME_EDITABLE_KEYS
        if document.document_type == DocumentType.resume
        else COVER_LETTER_EDITABLE_KEYS
    )
    for key in allowed:
        if key in incoming:
            merged[key] = incoming[key]
    return merged


def render_plain_text_from_content(document_type: DocumentType, content: dict[str, Any]) -> str:
    if document_type == DocumentType.cover_letter:
        return _render_cover_letter_plain_text(content)
    return _render_resume_plain_text(content)


def _render_resume_plain_text(content: dict[str, Any]) -> str:
    sections: list[str] = []
    header = content.get("header") if isinstance(content.get("header"), dict) else {}
    header_lines = [
        _clean(header.get("name")),
        " | ".join(
            part
            for part in (
                _clean(header.get("email")),
                _clean(header.get("phone")),
                _clean(header.get("location")),
            )
            if part
        ),
    ]
    header_text = "\n".join(line for line in header_lines if line)
    if header_text:
        sections.append(header_text)

    headline = _clean(content.get("headline"))
    if headline:
        sections.append(headline.upper())

    summary = _clean(content.get("summary"))
    if summary:
        sections.append(f"PROFESSIONAL SUMMARY\n{summary}")

    raw_skills = content.get("skills")
    if isinstance(raw_skills, list):
        skills = [_clean(item) for item in raw_skills if _clean(item)]
        if skills:
            sections.append("TECHNICAL & PROFESSIONAL SKILLS\n" + ", ".join(skills))

    raw_experience = content.get("experience")
    if isinstance(raw_experience, list):
        exp_blocks: list[str] = []
        for exp in raw_experience:
            if not isinstance(exp, dict):
                continue
            title = _clean(exp.get("title"))
            employer = _clean(exp.get("employer"))
            start_date = _clean(exp.get("start_date"))
            end_date = _clean(exp.get("end_date"))
            location = _clean(exp.get("location"))
            block = f"{title} | {employer} | {start_date} - {end_date}".strip(" |")
            if location:
                block += f" | {location}"
            description = _clean(exp.get("description"))
            if description:
                block += f"\n- {description}"
            if block.strip(" |-"):
                exp_blocks.append(block)
        if exp_blocks:
            sections.append("WORK EXPERIENCE\n" + "\n\n".join(exp_blocks))

    raw_education = content.get("education")
    if isinstance(raw_education, list):
        edu_blocks: list[str] = []
        for edu in raw_education:
            if not isinstance(edu, dict):
                continue
            cred = _clean(edu.get("credential"))
            field = _clean(edu.get("field_of_study"))
            inst = _clean(edu.get("institution"))
            start_date = _clean(edu.get("start_date"))
            end_date = _clean(edu.get("end_date"))
            block = f"{cred} in {field} | {inst} | {start_date} - {end_date}".strip(" |")
            if block.strip(" |-"):
                edu_blocks.append(block)
        if edu_blocks:
            sections.append("EDUCATION\n" + "\n".join(edu_blocks))

    raw_certs = content.get("certifications")
    if isinstance(raw_certs, list):
        cert_blocks = []
        for cert in raw_certs:
            if isinstance(cert, dict):
                name = _clean(cert.get("name"))
                issuer = _clean(cert.get("issuer"))
                line = f"{name} - {issuer}".strip(" -")
                if line:
                    cert_blocks.append(line)
            else:
                line = _clean(cert)
                if line:
                    cert_blocks.append(line)
        if cert_blocks:
            sections.append("CERTIFICATIONS\n" + "\n".join(cert_blocks))

    raw_projects = content.get("projects")
    if isinstance(raw_projects, list):
        proj_blocks = []
        for proj in raw_projects:
            if isinstance(proj, dict):
                name = _clean(proj.get("name"))
                desc = _clean(proj.get("description"))
                line = f"{name}: {desc}".strip(": ")
                if line:
                    proj_blocks.append(line)
            else:
                line = _clean(proj)
                if line:
                    proj_blocks.append(line)
        if proj_blocks:
            sections.append("KEY PROJECTS\n" + "\n".join(proj_blocks))

    return "\n\n".join(sections)


def _render_cover_letter_plain_text(content: dict[str, Any]) -> str:
    blocks: list[str] = []
    contact_header = _clean(content.get("contact_header"))
    if contact_header:
        blocks.append(contact_header)
    for key in COVER_LETTER_EDITABLE_KEYS:
        text = _clean(content.get(key))
        if text:
            blocks.append(text)
    return "\n\n".join(blocks)


def _evidence_ref(snapshot: CandidateEvidenceSnapshot, evidence_id: str | None):
    if evidence_id and evidence_id in snapshot.evidence_items:
        return snapshot.evidence_items[evidence_id].to_reference()
    if snapshot.evidence_items:
        first = next(iter(snapshot.evidence_items.values()))
        return first.to_reference()
    return None


def _claim(
    *,
    document_id: str,
    text: str,
    transformation_type: str,
    evidence_id: str | None,
    snapshot: CandidateEvidenceSnapshot,
    timestamp: str,
    metadata: dict[str, Any] | None = None,
    validation_state: ClaimValidationState = ClaimValidationState.unverified,
) -> DocumentClaim:
    ref = _evidence_ref(snapshot, evidence_id)
    evidence = [ref] if ref is not None else []
    if not evidence:
        validation_state = ClaimValidationState.unsupported
    return DocumentClaim(
        id=str(uuid.uuid4()),
        document_id=document_id,
        generated_text=text,
        transformation_type=transformation_type,
        evidence=evidence,
        validation_state=validation_state,
        created_at=timestamp,
        metadata=metadata or {},
    )


def rebuild_claims_from_content(
    *,
    document: DocumentDraft,
    content: dict[str, Any],
    snapshot: CandidateEvidenceSnapshot,
    allowed: AllowedClaimSet,
    timestamp: str,
) -> list[DocumentClaim]:
    claims: list[DocumentClaim] = []
    doc_id = document.id

    if document.document_type == DocumentType.resume:
        summary = _clean(content.get("summary"))
        if summary:
            claims.append(
                _claim(
                    document_id=doc_id,
                    text=summary,
                    transformation_type="rephrase",
                    evidence_id="profile:summary" if snapshot.summary else None,
                    snapshot=snapshot,
                    timestamp=timestamp,
                    metadata={"claim_type": "summary"},
                )
            )
        raw_skills = content.get("skills")
        if isinstance(raw_skills, list):
            for skill in raw_skills:
                skill_name = _clean(skill)
                if not skill_name:
                    continue
                ev_id = allowed.skills.get(skill_name.casefold())
                claims.append(
                    _claim(
                        document_id=doc_id,
                        text=skill_name,
                        transformation_type="keep",
                        evidence_id=ev_id,
                        snapshot=snapshot,
                        timestamp=timestamp,
                        metadata={"claim_type": "skill", "skill_name": skill_name},
                    )
                )
        raw_experience = content.get("experience")
        if isinstance(raw_experience, list):
            for idx, exp in enumerate(raw_experience):
                if not isinstance(exp, dict):
                    continue
                employer = _clean(exp.get("employer"))
                title = _clean(exp.get("title"))
                description = _clean(exp.get("description"))
                ev_id = allowed.employers.get(employer.casefold()) if employer else None
                if employer:
                    claims.append(
                        _claim(
                            document_id=doc_id,
                            text=employer,
                            transformation_type="keep",
                            evidence_id=ev_id,
                            snapshot=snapshot,
                            timestamp=timestamp,
                            metadata={"claim_type": "employer", "employer_name": employer},
                        )
                    )
                if title:
                    claims.append(
                        _claim(
                            document_id=doc_id,
                            text=title,
                            transformation_type="keep",
                            evidence_id=allowed.titles.get(title.casefold()) or ev_id,
                            snapshot=snapshot,
                            timestamp=timestamp,
                            metadata={"claim_type": "title", "title_name": title},
                        )
                    )
                if description:
                    claims.append(
                        _claim(
                            document_id=doc_id,
                            text=description,
                            transformation_type="rephrase",
                            evidence_id=ev_id or f"profile:work_experience:{idx}",
                            snapshot=snapshot,
                            timestamp=timestamp,
                            metadata={"claim_type": "experience"},
                        )
                    )
        raw_education = content.get("education")
        if isinstance(raw_education, list):
            for edu in raw_education:
                if not isinstance(edu, dict):
                    continue
                inst = _clean(edu.get("institution"))
                cred = _clean(edu.get("credential"))
                label = inst or cred
                if not label:
                    continue
                ev_id = allowed.education_institutions.get(inst.casefold()) or allowed.education_credentials.get(
                    cred.casefold()
                )
                claims.append(
                    _claim(
                        document_id=doc_id,
                        text=label,
                        transformation_type="keep",
                        evidence_id=ev_id,
                        snapshot=snapshot,
                        timestamp=timestamp,
                        metadata={"claim_type": "education", "education_name": label},
                    )
                )
        raw_certs = content.get("certifications")
        if isinstance(raw_certs, list):
            for cert in raw_certs:
                name = _clean(cert.get("name") if isinstance(cert, dict) else cert)
                if not name:
                    continue
                claims.append(
                    _claim(
                        document_id=doc_id,
                        text=name,
                        transformation_type="keep",
                        evidence_id=allowed.certifications.get(name.casefold()),
                        snapshot=snapshot,
                        timestamp=timestamp,
                        metadata={"claim_type": "certification", "cert_name": name},
                    )
                )
    else:
        for key in ("opening", "experience", "skills_alignment", "closing"):
            text = _clean(content.get(key))
            if not text:
                continue
            claims.append(
                _claim(
                    document_id=doc_id,
                    text=text,
                    transformation_type="rephrase",
                    evidence_id="profile:summary" if snapshot.summary else None,
                    snapshot=snapshot,
                    timestamp=timestamp,
                    metadata={"claim_type": "cover_letter", "section": key},
                )
            )

    if not claims:
        claims.append(
            _claim(
                document_id=doc_id,
                text=document.plain_text or "Edited document",
                transformation_type="rephrase",
                evidence_id="profile:summary" if snapshot.summary else None,
                snapshot=snapshot,
                timestamp=timestamp,
            )
        )
    return claims


def _identity_tokens(snapshot: CandidateEvidenceSnapshot) -> set[str]:
    tokens: set[str] = set()
    for value in (
        snapshot.identity.name,
        snapshot.identity.email,
        snapshot.identity.phone,
        snapshot.identity.location,
        snapshot.headline,
    ):
        if value:
            tokens.add(value.strip().casefold())
    return tokens


def _audit_plain_text_lines(
    *,
    plain_text: str,
    snapshot: CandidateEvidenceSnapshot,
    allowed: AllowedClaimSet,
    job: JobRequirementsSnapshot,
    document_type: DocumentType,
    validator: DocumentValidator,
) -> list[str]:
    errors: list[str] = []
    identity = _identity_tokens(snapshot)
    is_cover_letter = document_type == DocumentType.cover_letter

    for raw_line in plain_text.splitlines():
        line = raw_line.strip().lstrip("- ").strip()
        if not line:
            continue
        if line.casefold() in STRUCTURAL_LINES:
            continue
        if line.casefold() in identity:
            continue
        section_errors = validator.validate_assisted_prose(
            text=line,
            section="manual_edit",
            allowed_claims=allowed,
            snapshot=snapshot,
            skill_gaps=list(job.skill_gaps),
            job_title=job.title,
            job_company=job.company,
            job_description=job.description,
            is_cover_letter=is_cover_letter,
        )
        errors.extend(section_errors)

    for pattern in EXPERIENCE_YEARS_PATTERNS:
        for match in pattern.finditer(plain_text):
            phrase = match.group(0).strip()
            if not any(phrase.casefold() in stmt.casefold() for stmt in allowed.verified_statements):
                finding = (
                    f"[{ValidationErrorCode.EXPERIENCE_INFLATION}] Edited document introduced "
                    f"unverified experience duration '{phrase}'"
                )
                if finding not in errors:
                    errors.append(finding)

    claimed_years_match = re.search(
        r"\b(\d+)\+?\s*years?(?:\s+of)?\s+experience\b", plain_text, re.IGNORECASE
    )
    if claimed_years_match:
        claimed_years = float(claimed_years_match.group(1))
        total_cand_years = snapshot.total_experience_years or 0.0
        if claimed_years > (total_cand_years + 0.5):
            finding = (
                f"[{ValidationErrorCode.EXPERIENCE_INFLATION}] Claimed {claimed_years} years of "
                f"experience exceeds verified {total_cand_years:.1f} years"
            )
            if finding not in errors:
                errors.append(finding)

    # Deduplicate while preserving order
    unique: list[str] = []
    for error in errors:
        if error not in unique:
            unique.append(error)
    return unique


def validate_edited_document(
    *,
    document: DocumentDraft,
    content: dict[str, Any],
    plain_text: str,
    snapshot: CandidateEvidenceSnapshot,
    job: JobRequirementsSnapshot,
    validator: DocumentValidator,
    timestamp: str,
) -> tuple[DocumentValidationResult, list[DocumentClaim], list[str]]:
    allowed = build_allowed_claims(snapshot)
    claims = rebuild_claims_from_content(
        document=document,
        content=content,
        snapshot=snapshot,
        allowed=allowed,
        timestamp=timestamp,
    )
    diffs = [
        DocumentDiff(
            id=str(uuid.uuid4()),
            document_id=document.id,
            section="manual_edit",
            operation=DiffOperation.REPHRASE,
            before_text=document.plain_text,
            after_text=plain_text,
            reason="Candidate refined tailored document wording in the local editor",
            evidence=[
                ref
                for claim in claims
                for ref in claim.evidence
                if ref.kind in (EvidenceKind.profile_field, EvidenceKind.confirmed_fact, EvidenceKind.master_resume)
            ][:8],
            created_at=timestamp,
        )
    ]
    base = validator.validate_document(
        claims=claims,
        diffs=diffs,
        allowed_claims=allowed,
        snapshot=snapshot,
        plain_text=plain_text,
    )
    prose_errors = _audit_plain_text_lines(
        plain_text=plain_text,
        snapshot=snapshot,
        allowed=allowed,
        job=job,
        document_type=document.document_type,
        validator=validator,
    )

    # Structured skill/employer/title checks even when claim metadata is later dropped
    extra_errors: list[str] = []
    if document.document_type == DocumentType.resume:
        raw_skills = content.get("skills")
        if isinstance(raw_skills, list):
            for skill in raw_skills:
                skill_name = _clean(skill)
                if skill_name and skill_name.casefold() not in allowed.skills:
                    extra_errors.append(
                        f"[{ValidationErrorCode.UNKNOWN_SKILL}] Skill '{skill_name}' is not in candidate verified skills"
                    )
        raw_experience = content.get("experience")
        if isinstance(raw_experience, list):
            for exp in raw_experience:
                if not isinstance(exp, dict):
                    continue
                employer = _clean(exp.get("employer"))
                title = _clean(exp.get("title"))
                if employer and employer.casefold() not in allowed.employers:
                    extra_errors.append(
                        f"[{ValidationErrorCode.UNKNOWN_EMPLOYER}] Employer '{employer}' is not in candidate verified employers"
                    )
                if title and title.casefold() not in allowed.titles:
                    extra_errors.append(
                        f"[{ValidationErrorCode.UNKNOWN_TITLE}] Title '{title}' is not in candidate verified titles"
                    )

    errors = list(base.errors)
    for error in prose_errors + extra_errors:
        if error not in errors:
            errors.append(error)

    # Mark claims using validator results, then overlay document-level findings
    result_by_id = {item.claim_id: item for item in base.claim_results}
    updated_claims: list[DocumentClaim] = []
    for claim in claims:
        claim_result = result_by_id.get(claim.id)
        state = (
            claim_result.validation_state
            if claim_result is not None
            else ClaimValidationState.unverified
        )
        if errors and state == ClaimValidationState.verified:
            # Keep verified structured claims; document-level findings still block approval.
            pass
        updated_claims.append(claim.model_copy(update={"validation_state": state}))

    if errors:
        finding_evidence = updated_claims[0].evidence if updated_claims else []
        for error in errors:
            updated_claims.append(
                DocumentClaim(
                    id=str(uuid.uuid4()),
                    document_id=document.id,
                    generated_text=error,
                    transformation_type="validation_finding",
                    evidence=finding_evidence,
                    validation_state=ClaimValidationState.unsupported,
                    created_at=timestamp,
                    metadata={"claim_type": "validation_finding"},
                )
            )

    result = DocumentValidationResult(
        is_valid=len(errors) == 0,
        claim_results=base.claim_results,
        errors=errors,
        warnings=base.warnings,
    )
    return result, updated_claims, errors


def findings_from_claims(claims: list[DocumentClaim]) -> list[str]:
    findings: list[str] = []
    for claim in claims:
        if (
            claim.transformation_type == "validation_finding"
            or claim.validation_state
            in (ClaimValidationState.unsupported, ClaimValidationState.rejected)
        ) and claim.generated_text not in findings:
            findings.append(claim.generated_text)
    return findings
