"""
Validation, merging, and fallback orchestration for optional local Qwen document assistance.

Invariants:
- Deterministic baseline is always built first and remains the authoritative fallback.
- Every LLM-proposed evidence ID must exist in the exact supplied evidence set and resolve
  in `CandidateEvidenceSnapshot`.
- Authoritative identifiers (identity/header, employer, title, dates, education,
  certifications, languages) cannot be rewritten by Qwen.
- Omissions must be explicit via `DiffOperation.OMIT` (no silent content loss).
- All assisted proposals pass both anti-hallucination prose auditing and the existing
  `DocumentValidator.validate_document` before acceptance.
"""

import copy
from dataclasses import dataclass, field
from typing import Any, Literal

from .document_evidence import (
    AllowedClaimSet,
    CandidateEvidenceSnapshot,
    JobRequirementsSnapshot,
    skill_slug,
)
from .document_generator import GeneratedDocumentOutput, deterministic_id
from .document_models import (
    ClaimValidationState,
    DiffOperation,
    DocumentClaim,
    DocumentDiff,
    DocumentDraft,
    DocumentType,
    EvidenceReference,
    GenerationMode,
)
from .document_validation import (
    YEAR_PATTERN,
    DocumentValidationResult,
    DocumentValidator,
)
from .local_document_client import (
    AssistedCoverLetterProposal,
    AssistedResumeProposal,
)

AssistedStatus = Literal["assisted_success", "deterministic_fallback"]


class AssistedProposalRejectedError(RuntimeError):
    """Raised when an LLM proposal fails provenance, integrity, or validation checks."""

    def __init__(
        self,
        message: str,
        *,
        reason_code: str,
        errors: list[str] | None = None,
    ):
        super().__init__(message)
        self.reason_code = reason_code
        self.errors = errors or [message]


@dataclass
class AssistedGenerationResult:
    """In-memory result of optional assisted document generation with truthful fallback metadata."""

    output: GeneratedDocumentOutput
    candidate_snapshot: CandidateEvidenceSnapshot
    job_snapshot: JobRequirementsSnapshot
    validation_result: DocumentValidationResult
    generation_mode: GenerationMode
    status: AssistedStatus
    fallback_reason: str | None = None
    model_name: str | None = None
    validation_errors: list[str] = field(default_factory=list)


@dataclass
class AssistedDraftSaveResult:
    """Persisted result of optional assisted draft generation."""

    draft: DocumentDraft
    generation_mode: GenerationMode
    status: AssistedStatus
    fallback_reason: str | None = None
    model_name: str | None = None
    validation_errors: list[str] = field(default_factory=list)


def extract_baseline_professional_content(
    document_type: DocumentType, baseline: GeneratedDocumentOutput
) -> dict[str, Any]:
    """
    Strip identity/contact PII (`header`, `contact_header`, `signoff`) from the
    deterministic baseline before constructing the local Qwen prompt.
    """
    src = baseline.content_json if isinstance(baseline.content_json, dict) else {}
    if document_type == DocumentType.resume:
        return {
            "headline": src.get("headline"),
            "summary": src.get("summary"),
            "skills": list(src.get("skills") or []),
            "experience": [
                {
                    "index": idx,
                    "title": exp.get("title"),
                    "employer": exp.get("employer"),
                    "start_date": exp.get("start_date"),
                    "end_date": exp.get("end_date"),
                    "description": exp.get("description"),
                }
                for idx, exp in enumerate(src.get("experience") or [])
            ],
            "projects": [
                {
                    "index": idx,
                    "name": proj.get("name"),
                    "description": proj.get("description"),
                }
                for idx, proj in enumerate(src.get("projects") or [])
            ],
        }
    return {
        "opening": src.get("opening"),
        "experience": src.get("experience"),
        "skills_alignment": src.get("skills_alignment"),
        "closing": src.get("closing"),
    }


def _resolve_supplied_evidence_ids(
    evidence_ids: list[str],
    supplied_ids: set[str],
    snapshot: CandidateEvidenceSnapshot,
    *,
    section: str,
) -> list[EvidenceReference]:
    if not evidence_ids:
        raise AssistedProposalRejectedError(
            f"Assisted section '{section}' declared no evidence IDs",
            reason_code="missing_evidence",
        )
    refs: list[EvidenceReference] = []
    for ev_id in evidence_ids:
        clean_id = ev_id.strip()
        if clean_id not in supplied_ids or clean_id not in snapshot.evidence_items:
            raise AssistedProposalRejectedError(
                f"Assisted section '{section}' cited unknown or unsupplied evidence_id '{clean_id}'",
                reason_code="invalid_evidence_id",
            )
        refs.append(snapshot.evidence_items[clean_id].to_reference())
    return refs


def _assemble_resume_plain_text(content_json: dict[str, Any]) -> str:
    plain_sections: list[str] = []

    header = content_json.get("header") or {}
    contact_parts: list[str] = []
    if header.get("name"):
        contact_parts.append(header["name"])
    sub_contacts = [
        header[k] for k in ("email", "phone", "location") if header.get(k)
    ]
    if sub_contacts:
        contact_parts.append(" | ".join(sub_contacts))
    header_text = "\n".join(contact_parts)

    if header_text:
        plain_sections.append(header_text)
    if content_json.get("headline"):
        plain_sections.append(str(content_json["headline"]).upper())
    if content_json.get("summary"):
        plain_sections.append(f"PROFESSIONAL SUMMARY\n{content_json['summary']}")

    skills = content_json.get("skills") or []
    if skills:
        plain_sections.append("TECHNICAL & PROFESSIONAL SKILLS\n" + ", ".join(skills))

    experiences = content_json.get("experience") or []
    if experiences:
        exp_blocks: list[str] = []
        for exp in experiences:
            block = (
                f"{exp['title']} | {exp['employer']} | "
                f"{exp['start_date']} - {exp['end_date']}"
            )
            if exp.get("location"):
                block += f" | {exp['location']}"
            if exp.get("description"):
                block += f"\n- {exp['description']}"
            exp_blocks.append(block)
        plain_sections.append("WORK EXPERIENCE\n" + "\n\n".join(exp_blocks))

    education = content_json.get("education") or []
    if education:
        edu_blocks = [
            f"{edu['credential']} in {edu['field_of_study']} | "
            f"{edu['institution']} | {edu['start_date']} - {edu['end_date']}"
            for edu in education
        ]
        plain_sections.append("EDUCATION\n" + "\n".join(edu_blocks))

    certifications = content_json.get("certifications") or []
    if certifications:
        cert_blocks = [
            f"{c['name']} - {c.get('issuer', '')}" for c in certifications
        ]
        plain_sections.append("CERTIFICATIONS\n" + "\n".join(cert_blocks))

    projects = content_json.get("projects") or []
    if projects:
        proj_blocks = [
            f"{p['name']}: {p.get('description', '')}" for p in projects
        ]
        plain_sections.append("KEY PROJECTS\n" + "\n".join(proj_blocks))

    return "\n\n".join(plain_sections)


def _assemble_cover_letter_plain_text(content_json: dict[str, Any]) -> str:
    blocks: list[str] = []
    for key in (
        "contact_header",
        "salutation",
        "opening",
        "experience",
        "skills_alignment",
        "closing",
        "signoff",
    ):
        val = content_json.get(key)
        if isinstance(val, str) and val.strip():
            blocks.append(val.strip())
    return "\n\n".join(blocks)


def apply_assisted_resume_proposal(
    *,
    proposal: AssistedResumeProposal,
    baseline: GeneratedDocumentOutput,
    snapshot: CandidateEvidenceSnapshot,
    job: JobRequirementsSnapshot,
    allowed_claims: AllowedClaimSet,
    supplied_evidence_ids: set[str],
    validator: DocumentValidator,
    doc_id: str,
    timestamp: str = "2026-01-01T00:00:00Z",
) -> tuple[GeneratedDocumentOutput, DocumentValidationResult]:
    """
    Apply a Pydantic-validated `AssistedResumeProposal` onto the deterministic baseline,
    strictly preserving authoritative fields, auditing all prose for hallucinations,
    and verifying through `DocumentValidator`.
    """
    content_json = copy.deepcopy(baseline.content_json)
    claims = copy.deepcopy(baseline.claims)
    diffs = copy.deepcopy(baseline.diffs)
    prose_errors: list[str] = []

    explicit_omit_sections = {
        ch.section.casefold()
        for ch in proposal.changes
        if ch.operation == DiffOperation.OMIT
    }

    # 1. Summary refinement (optional)
    if proposal.summary is not None:
        summary_refs = _resolve_supplied_evidence_ids(
            proposal.summary.evidence_ids,
            supplied_evidence_ids,
            snapshot,
            section="summary",
        )
        if proposal.summary.operation == DiffOperation.OMIT:
            old_summary = content_json.get("summary")
            content_json["summary"] = None
            diffs = [d for d in diffs if d.section != "summary"]
            claims = [
                c for c in claims if c.id != deterministic_id(doc_id, "claim:summary")
            ]
            diffs.append(
                DocumentDiff(
                    id=deterministic_id(doc_id, "diff:assisted:summary:omit"),
                    document_id=doc_id,
                    section="summary",
                    operation=DiffOperation.OMIT,
                    before_text=old_summary,
                    after_text=None,
                    reason=proposal.summary.reason,
                    evidence=summary_refs,
                    created_at=timestamp,
                )
            )
        else:
            prose_errors.extend(
                validator.validate_assisted_prose(
                    text=proposal.summary.text,
                    section="summary",
                    allowed_claims=allowed_claims,
                    snapshot=snapshot,
                    skill_gaps=job.skill_gaps,
                    job_title=job.title,
                    job_company=job.company,
                    job_description=job.description,
                    is_cover_letter=False,
                )
            )
            old_summary = content_json.get("summary")
            content_json["summary"] = proposal.summary.text
            claims = [
                c for c in claims if c.id != deterministic_id(doc_id, "claim:summary")
            ]
            claims.append(
                DocumentClaim(
                    id=deterministic_id(doc_id, "claim:assisted:summary"),
                    document_id=doc_id,
                    generated_text=proposal.summary.text,
                    transformation_type=proposal.summary.operation.value.lower(),
                    evidence=summary_refs,
                    validation_state=ClaimValidationState.verified,
                    created_at=timestamp,
                )
            )
            diffs = [d for d in diffs if d.section != "summary"]
            diffs.append(
                DocumentDiff(
                    id=deterministic_id(doc_id, "diff:assisted:summary"),
                    document_id=doc_id,
                    section="summary",
                    operation=proposal.summary.operation,
                    before_text=old_summary,
                    after_text=proposal.summary.text,
                    reason=proposal.summary.reason,
                    evidence=summary_refs,
                    created_at=timestamp,
                )
            )

    # 2. Skills reordering (strictly subset/permutation of baseline verified skills; no new skills)
    if proposal.skills_order is not None:
        baseline_skills: list[str] = list(content_json.get("skills") or [])
        baseline_by_norm = {s.strip().casefold(): s for s in baseline_skills}
        reordered_skills: list[str] = []
        seen_norms: set[str] = set()

        for proposed_skill in proposal.skills_order:
            norm = proposed_skill.strip().casefold()
            if not norm:
                continue
            if norm not in baseline_by_norm or norm not in allowed_claims.skills:
                raise AssistedProposalRejectedError(
                    f"Assisted skills_order attempted to introduce unverified skill '{proposed_skill}'",
                    reason_code="validation_failed",
                )
            if norm not in seen_norms:
                seen_norms.add(norm)
                reordered_skills.append(baseline_by_norm[norm])

        if not reordered_skills and baseline_skills:
            raise AssistedProposalRejectedError(
                "Assisted skills_order cannot silently remove all verified skills",
                reason_code="silent_omission",
            )

        omitted_skills = [
            s for s in baseline_skills if s.strip().casefold() not in seen_norms
        ]
        if omitted_skills and "skills" not in explicit_omit_sections:
            raise AssistedProposalRejectedError(
                f"Assisted skills_order silently omitted verified skills without explicit OMIT diff: {omitted_skills}",
                reason_code="silent_omission",
            )

        content_json["skills"] = reordered_skills
        # Rebuild skill claims matching retained skills
        skill_ev_refs = [
            snapshot.evidence_items[allowed_claims.skills[s.casefold()]].to_reference()
            for s in reordered_skills
            if s.casefold() in allowed_claims.skills
            and allowed_claims.skills[s.casefold()] in snapshot.evidence_items
        ]
        old_skill_ids = {
            deterministic_id(doc_id, f"claim:skill:{skill_slug(s)}")
            for s in baseline_skills
        }
        claims = [c for c in claims if c.id not in old_skill_ids]
        for s in reordered_skills:
            ev_id = allowed_claims.skills.get(s.casefold())
            ev_refs = (
                [snapshot.evidence_items[ev_id].to_reference()]
                if ev_id and ev_id in snapshot.evidence_items
                else []
            )
            claims.append(
                DocumentClaim(
                    id=deterministic_id(doc_id, f"claim:skill:{skill_slug(s)}"),
                    document_id=doc_id,
                    generated_text=s,
                    transformation_type="reorder",
                    evidence=ev_refs,
                    validation_state=ClaimValidationState.verified,
                    created_at=timestamp,
                    metadata={"claim_type": "skill", "skill_name": s},
                )
            )
        diffs = [d for d in diffs if d.section != "skills"]
        diffs.append(
            DocumentDiff(
                id=deterministic_id(doc_id, "diff:assisted:skills"),
                document_id=doc_id,
                section="skills",
                operation=DiffOperation.REORDER,
                before_text=", ".join(baseline_skills),
                after_text=", ".join(reordered_skills),
                reason="Reordered verified skills for target role relevance",
                evidence=skill_ev_refs,
                created_at=timestamp,
            )
        )

    # 3. Work Experience description updates (employer/title/dates/location strictly immutable)
    baseline_experiences: list[dict[str, Any]] = list(content_json.get("experience") or [])
    for exp_upd in proposal.experience_updates:
        if exp_upd.index < 0 or exp_upd.index >= len(baseline_experiences):
            raise AssistedProposalRejectedError(
                f"Assisted experience update references invalid index {exp_upd.index}",
                reason_code="invalid_schema",
            )
        exp_refs = _resolve_supplied_evidence_ids(
            exp_upd.evidence_ids,
            supplied_evidence_ids,
            snapshot,
            section=f"work_experience:{exp_upd.index}",
        )
        orig_exp = baseline_experiences[exp_upd.index]
        # Allowed years strictly scoped to this experience entry's verified dates/description
        exp_allowed_years: set[str] = set()
        for date_field in ("start_date", "end_date", "description"):
            val = orig_exp.get(date_field)
            if isinstance(val, str):
                exp_allowed_years.update(YEAR_PATTERN.findall(val))

        prose_errors.extend(
            validator.validate_assisted_prose(
                text=exp_upd.description,
                section=f"work_experience:{exp_upd.index}",
                allowed_claims=allowed_claims,
                snapshot=snapshot,
                skill_gaps=job.skill_gaps,
                job_title=job.title,
                job_company=job.company,
                job_description=job.description,
                is_cover_letter=False,
                allowed_years_override=exp_allowed_years,
            )
        )
        old_desc = orig_exp.get("description")
        baseline_experiences[exp_upd.index]["description"] = exp_upd.description

        old_desc_claim_id = deterministic_id(doc_id, f"claim:exp:{exp_upd.index}:desc")
        claims = [c for c in claims if c.id != old_desc_claim_id]
        claims.append(
            DocumentClaim(
                id=deterministic_id(doc_id, f"claim:assisted:exp:{exp_upd.index}:desc"),
                document_id=doc_id,
                generated_text=exp_upd.description,
                transformation_type=exp_upd.operation.value.lower(),
                evidence=exp_refs,
                validation_state=ClaimValidationState.verified,
                created_at=timestamp,
            )
        )
        diffs.append(
            DocumentDiff(
                id=deterministic_id(doc_id, f"diff:assisted:exp:{exp_upd.index}"),
                document_id=doc_id,
                section=f"work_experience:{exp_upd.index}",
                operation=exp_upd.operation,
                before_text=old_desc,
                after_text=exp_upd.description,
                reason=exp_upd.reason,
                evidence=exp_refs,
                created_at=timestamp,
            )
        )

    # 4. Work Experience ordering (permutation of existing indices; no silent drops)
    if proposal.experience_order is not None:
        if not baseline_experiences:
            if proposal.experience_order:
                raise AssistedProposalRejectedError(
                    "Assisted experience_order supplied for candidate with no work experience",
                    reason_code="invalid_schema",
                )
        else:
            seen_idx: set[int] = set()
            ordered_indices: list[int] = []
            for idx in proposal.experience_order:
                if idx < 0 or idx >= len(baseline_experiences) or idx in seen_idx:
                    raise AssistedProposalRejectedError(
                        f"Invalid or duplicate experience index {idx} in experience_order",
                        reason_code="invalid_schema",
                    )
                seen_idx.add(idx)
                ordered_indices.append(idx)

            if not ordered_indices:
                raise AssistedProposalRejectedError(
                    "Assisted experience_order cannot remove all work experiences",
                    reason_code="silent_omission",
                )

            omitted_indices = [
                i for i in range(len(baseline_experiences)) if i not in seen_idx
            ]
            for om_idx in omitted_indices:
                if (
                    f"work_experience:{om_idx}" not in explicit_omit_sections
                    and "work_experience" not in explicit_omit_sections
                ):
                    raise AssistedProposalRejectedError(
                        f"Assisted experience_order silently omitted work_experience:{om_idx} "
                        "without an explicit OMIT diff",
                        reason_code="silent_omission",
                    )

            baseline_experiences = [baseline_experiences[i] for i in ordered_indices]
            ev_refs = [
                snapshot.evidence_items[f"profile:work_experience:{i}"].to_reference()
                for i in ordered_indices
                if f"profile:work_experience:{i}" in snapshot.evidence_items
            ]
            diffs.append(
                DocumentDiff(
                    id=deterministic_id(doc_id, "diff:assisted:experience_order"),
                    document_id=doc_id,
                    section="work_experience",
                    operation=DiffOperation.REORDER,
                    before_text=",".join(str(i) for i in range(len(content_json.get("experience") or []))),
                    after_text=",".join(str(i) for i in ordered_indices),
                    reason="Reordered verified work experience for target role relevance",
                    evidence=ev_refs,
                    created_at=timestamp,
                )
            )

    content_json["experience"] = baseline_experiences

    # 5. Project description updates (name & url strictly immutable)
    baseline_projects: list[dict[str, Any]] = list(content_json.get("projects") or [])
    for proj_upd in proposal.project_updates:
        if proj_upd.index < 0 or proj_upd.index >= len(baseline_projects):
            raise AssistedProposalRejectedError(
                f"Assisted project update references invalid index {proj_upd.index}",
                reason_code="invalid_schema",
            )
        proj_refs = _resolve_supplied_evidence_ids(
            proj_upd.evidence_ids,
            supplied_evidence_ids,
            snapshot,
            section=f"projects:{proj_upd.index}",
        )
        prose_errors.extend(
            validator.validate_assisted_prose(
                text=proj_upd.description,
                section=f"projects:{proj_upd.index}",
                allowed_claims=allowed_claims,
                snapshot=snapshot,
                skill_gaps=job.skill_gaps,
                job_title=job.title,
                job_company=job.company,
                job_description=job.description,
                is_cover_letter=False,
            )
        )
        old_p_desc = baseline_projects[proj_upd.index].get("description")
        baseline_projects[proj_upd.index]["description"] = proj_upd.description
        p_name = baseline_projects[proj_upd.index].get("name", "")

        old_proj_claim_id = deterministic_id(doc_id, f"claim:proj:{proj_upd.index}")
        claims = [c for c in claims if c.id != old_proj_claim_id]
        claims.append(
            DocumentClaim(
                id=deterministic_id(doc_id, f"claim:assisted:proj:{proj_upd.index}"),
                document_id=doc_id,
                generated_text=f"{p_name}: {proj_upd.description}",
                transformation_type=proj_upd.operation.value.lower(),
                evidence=proj_refs,
                validation_state=ClaimValidationState.verified,
                created_at=timestamp,
            )
        )
        diffs.append(
            DocumentDiff(
                id=deterministic_id(doc_id, f"diff:assisted:proj:{proj_upd.index}"),
                document_id=doc_id,
                section=f"projects:{proj_upd.index}",
                operation=proj_upd.operation,
                before_text=old_p_desc,
                after_text=proj_upd.description,
                reason=proj_upd.reason,
                evidence=proj_refs,
                created_at=timestamp,
            )
        )
    content_json["projects"] = baseline_projects

    # 6. Validate and record explicit change entries from Qwen
    for idx, ch in enumerate(proposal.changes):
        if ch.operation == DiffOperation.OMIT:
            ch_refs = (
                _resolve_supplied_evidence_ids(
                    ch.evidence_ids,
                    supplied_evidence_ids,
                    snapshot,
                    section=ch.section,
                )
                if ch.evidence_ids
                else []
            )
        else:
            ch_refs = _resolve_supplied_evidence_ids(
                ch.evidence_ids,
                supplied_evidence_ids,
                snapshot,
                section=ch.section,
            )
        diffs.append(
            DocumentDiff(
                id=deterministic_id(doc_id, f"diff:assisted:change:{idx}:{ch.section}"),
                document_id=doc_id,
                section=ch.section,
                operation=ch.operation,
                before_text=ch.before_text,
                after_text=ch.after_text,
                reason=ch.reason,
                evidence=ch_refs,
                created_at=timestamp,
            )
        )

    if prose_errors:
        raise AssistedProposalRejectedError(
            "Assisted resume wording failed anti-hallucination audit: " + "; ".join(prose_errors),
            reason_code="validation_failed",
            errors=prose_errors,
        )

    plain_text = _assemble_resume_plain_text(content_json)
    val_result = validator.validate_document(
        claims=claims,
        diffs=diffs,
        allowed_claims=allowed_claims,
        snapshot=snapshot,
        plain_text=plain_text,
    )
    if not val_result.is_valid:
        raise AssistedProposalRejectedError(
            "Assisted resume failed authoritative DocumentValidator: "
            + "; ".join(val_result.errors),
            reason_code="validation_failed",
            errors=val_result.errors,
        )

    assisted_output = GeneratedDocumentOutput(
        document_type=DocumentType.resume,
        title=baseline.title,
        content_json=content_json,
        plain_text=plain_text,
        claims=claims,
        diffs=diffs,
    )
    return assisted_output, val_result


def apply_assisted_cover_letter_proposal(
    *,
    proposal: AssistedCoverLetterProposal,
    baseline: GeneratedDocumentOutput,
    snapshot: CandidateEvidenceSnapshot,
    job: JobRequirementsSnapshot,
    allowed_claims: AllowedClaimSet,
    supplied_evidence_ids: set[str],
    validator: DocumentValidator,
    doc_id: str,
    timestamp: str = "2026-01-01T00:00:00Z",
) -> tuple[GeneratedDocumentOutput, DocumentValidationResult]:
    """
    Apply a Pydantic-validated `AssistedCoverLetterProposal` onto the deterministic baseline,
    strictly preserving contact header/salutation/signoff, auditing all paragraphs for
    hallucinated skills/employers/metrics/company claims, and verifying via `DocumentValidator`.
    """
    content_json = copy.deepcopy(baseline.content_json)
    claims = copy.deepcopy(baseline.claims)
    diffs = copy.deepcopy(baseline.diffs)
    prose_errors: list[str] = []

    section_map = (
        ("opening", proposal.opening, "claim:opening"),
        ("experience", proposal.experience, "claim:experience"),
        ("skills_alignment", proposal.skills_alignment, "claim:skills"),
        ("closing", proposal.closing, None),
    )

    for section_key, statement, baseline_claim_key in section_map:
        if statement is None:
            continue
        refs = _resolve_supplied_evidence_ids(
            statement.evidence_ids,
            supplied_evidence_ids,
            snapshot,
            section=section_key,
        )
        old_text = content_json.get(section_key)
        if statement.operation == DiffOperation.OMIT:
            if section_key in ("opening", "closing"):
                raise AssistedProposalRejectedError(
                    f"Cover letter section '{section_key}' cannot be omitted",
                    reason_code="silent_omission",
                )
            content_json[section_key] = ""
            if baseline_claim_key:
                old_id = deterministic_id(doc_id, baseline_claim_key)
                claims = [c for c in claims if c.id != old_id]
            diffs.append(
                DocumentDiff(
                    id=deterministic_id(doc_id, f"diff:assisted:cl:{section_key}:omit"),
                    document_id=doc_id,
                    section=section_key,
                    operation=DiffOperation.OMIT,
                    before_text=old_text,
                    after_text=None,
                    reason=statement.reason,
                    evidence=refs,
                    created_at=timestamp,
                )
            )
            continue

        prose_errors.extend(
            validator.validate_assisted_prose(
                text=statement.text,
                section=section_key,
                allowed_claims=allowed_claims,
                snapshot=snapshot,
                skill_gaps=job.skill_gaps,
                job_title=job.title,
                job_company=job.company,
                job_description=job.description,
                is_cover_letter=True,
            )
        )
        content_json[section_key] = statement.text
        if baseline_claim_key:
            old_id = deterministic_id(doc_id, baseline_claim_key)
            claims = [c for c in claims if c.id != old_id]
        claims.append(
            DocumentClaim(
                id=deterministic_id(doc_id, f"claim:assisted:cl:{section_key}"),
                document_id=doc_id,
                generated_text=statement.text,
                transformation_type=statement.operation.value.lower(),
                evidence=refs,
                validation_state=ClaimValidationState.verified,
                created_at=timestamp,
            )
        )
        diffs.append(
            DocumentDiff(
                id=deterministic_id(doc_id, f"diff:assisted:cl:{section_key}"),
                document_id=doc_id,
                section=section_key,
                operation=statement.operation,
                before_text=old_text,
                after_text=statement.text,
                reason=statement.reason,
                evidence=refs,
                created_at=timestamp,
            )
        )

    for idx, ch in enumerate(proposal.changes):
        if ch.operation == DiffOperation.OMIT:
            ch_refs = (
                _resolve_supplied_evidence_ids(
                    ch.evidence_ids,
                    supplied_evidence_ids,
                    snapshot,
                    section=ch.section,
                )
                if ch.evidence_ids
                else []
            )
        else:
            ch_refs = _resolve_supplied_evidence_ids(
                ch.evidence_ids,
                supplied_evidence_ids,
                snapshot,
                section=ch.section,
            )
        diffs.append(
            DocumentDiff(
                id=deterministic_id(doc_id, f"diff:assisted:cl:change:{idx}:{ch.section}"),
                document_id=doc_id,
                section=ch.section,
                operation=ch.operation,
                before_text=ch.before_text,
                after_text=ch.after_text,
                reason=ch.reason,
                evidence=ch_refs,
                created_at=timestamp,
            )
        )

    if prose_errors:
        raise AssistedProposalRejectedError(
            "Assisted cover letter failed anti-hallucination audit: " + "; ".join(prose_errors),
            reason_code="validation_failed",
            errors=prose_errors,
        )

    plain_text = _assemble_cover_letter_plain_text(content_json)
    val_result = validator.validate_document(
        claims=claims,
        diffs=diffs,
        allowed_claims=allowed_claims,
        snapshot=snapshot,
        plain_text=plain_text,
    )
    if not val_result.is_valid:
        raise AssistedProposalRejectedError(
            "Assisted cover letter failed authoritative DocumentValidator: "
            + "; ".join(val_result.errors),
            reason_code="validation_failed",
            errors=val_result.errors,
        )

    assisted_output = GeneratedDocumentOutput(
        document_type=DocumentType.cover_letter,
        title=baseline.title,
        content_json=content_json,
        plain_text=plain_text,
        claims=claims,
        diffs=diffs,
    )
    return assisted_output, val_result
