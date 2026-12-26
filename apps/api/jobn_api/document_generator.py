import re
import uuid
from typing import Any

from .document_evidence import (
    AllowedClaimSet,
    CandidateEvidenceSnapshot,
    JobRequirementsSnapshot,
    skill_slug,
)
from .document_models import (
    ClaimValidationState,
    DiffOperation,
    DocumentClaim,
    DocumentDiff,
    DocumentType,
    EvidenceReference,
)

_EXPERIENCE_YEARS_CLAIM_RE = re.compile(
    r"\b(\d+)\+?\s*years?(?:\s+of)?\s+experience\b",
    re.IGNORECASE,
)


def _summary_has_unverified_experience_years(
    summary: str | None, verified_years: float | None
) -> bool:
    if not summary or not summary.strip():
        return False
    verified = verified_years or 0.0
    for match in _EXPERIENCE_YEARS_CLAIM_RE.finditer(summary):
        if float(match.group(1)) > (verified + 0.5):
            return True
    return False


def deterministic_id(namespace_seed: str, key: str) -> str:
    """Generate a deterministic UUID string based on namespace seed and key."""
    ns = uuid.uuid5(uuid.NAMESPACE_URL, f"jobn:generator:{namespace_seed}")
    return str(uuid.uuid5(ns, key))


class GeneratedDocumentOutput:
    def __init__(
        self,
        document_type: DocumentType,
        title: str,
        content_json: dict[str, Any],
        plain_text: str,
        claims: list[DocumentClaim],
        diffs: list[DocumentDiff],
    ):
        self.document_type = document_type
        self.title = title
        self.content_json = content_json
        self.plain_text = plain_text
        self.claims = claims
        self.diffs = diffs


class DeterministicResumeGenerator:
    """
    Generates tailored, evidence-backed resumes deterministically.
    Never fabricates skills, metrics, employers, or dates.
    Prioritizes verified matched skills; records skill gaps without injecting them.
    """

    def __init__(self, timestamp: str = "2026-01-01T00:00:00Z"):
        self.timestamp = timestamp

    def generate(
        self,
        candidate: CandidateEvidenceSnapshot,
        job: JobRequirementsSnapshot,
        allowed_claims: AllowedClaimSet,
        document_id: str | None = None,
    ) -> GeneratedDocumentOutput:
        doc_id = document_id or deterministic_id(
            f"{candidate.profile_id}:{job.job_id}", "resume"
        )
        claims: list[DocumentClaim] = []
        diffs: list[DocumentDiff] = []

        # 1. Header / Contact info
        identity = candidate.identity
        contact_parts = []
        if identity.name:
            contact_parts.append(identity.name)
        sub_contacts = []
        if identity.email:
            sub_contacts.append(identity.email)
        if identity.phone:
            sub_contacts.append(identity.phone)
        if identity.location:
            sub_contacts.append(identity.location)
        if sub_contacts:
            contact_parts.append(" | ".join(sub_contacts))
        header_text = "\n".join(contact_parts)

        # 2. Headline / Target Title
        # Only preserve verified candidate headline if present; otherwise omit candidate headline.
        # Never convert the target job title into a candidate qualification.
        headline_text = candidate.headline
        if headline_text:
            ev_item = candidate.evidence_items.get("profile:headline")
            ev_refs = [ev_item.to_reference()] if ev_item else []
            diffs.append(
                DocumentDiff(
                    id=deterministic_id(doc_id, "diff:headline"),
                    document_id=doc_id,
                    section="headline",
                    operation=DiffOperation.KEEP,
                    before_text=candidate.headline,
                    after_text=headline_text,
                    reason="Preserved candidate headline",
                    evidence=ev_refs,
                    created_at=self.timestamp,
                )
            )

        # 3. Summary
        # Construct summary strictly from verified facts or profile summary.
        # Do not synthesize dynamic years-of-experience or unsupported adjectives.
        summary_lines: list[str] = []
        summary_ev_refs: list[EvidenceReference] = []
        summary_omitted = bool(
            candidate.summary
            and _summary_has_unverified_experience_years(
                candidate.summary, candidate.total_experience_years
            )
        )

        if candidate.summary and not summary_omitted:
            summary_lines.append(candidate.summary.strip())
            ev_item = candidate.evidence_items.get("profile:summary")
            if ev_item:
                summary_ev_refs.append(ev_item.to_reference())
        else:
            if summary_omitted:
                omit_ev = (
                    [candidate.evidence_items["profile:summary"].to_reference()]
                    if "profile:summary" in candidate.evidence_items
                    else []
                )
                diffs.append(
                    DocumentDiff(
                        id=deterministic_id(doc_id, "diff:summary_omit"),
                        document_id=doc_id,
                        section="summary",
                        operation=DiffOperation.OMIT,
                        before_text=candidate.summary,
                        after_text=None,
                        reason=(
                            "Excluded unverified quantitative experience claim from summary "
                            "because structured work experience dates are missing or insufficient."
                        ),
                        evidence=omit_ev,
                        created_at=self.timestamp,
                    )
                )
            matched_names = [s for s in job.matched_skills[:4] if s.casefold() in allowed_claims.skills]
            if matched_names:
                summary_lines.append(
                    f"Software engineer with verified skills in {', '.join(matched_names)}."
                )
                for ms in matched_names:
                    ev_id = allowed_claims.skills.get(ms.casefold())
                    if ev_id and ev_id in candidate.evidence_items:
                        summary_ev_refs.append(
                            candidate.evidence_items[ev_id].to_reference()
                        )
            elif candidate.technical_skills:
                subset = [s for s in candidate.technical_skills[:4] if s.casefold() in allowed_claims.skills]
                if subset:
                    summary_lines.append(
                        f"Software engineer with verified skills in {', '.join(subset)}."
                    )
                    for ts in subset:
                        ev_id = allowed_claims.skills.get(ts.casefold())
                        if ev_id and ev_id in candidate.evidence_items:
                            summary_ev_refs.append(
                                candidate.evidence_items[ev_id].to_reference()
                            )

        summary_text = " ".join(summary_lines) if summary_lines else None
        use_copied_summary = bool(candidate.summary and not summary_omitted)
        if summary_text and summary_ev_refs:
            c_id = deterministic_id(doc_id, "claim:summary")
            claims.append(
                DocumentClaim(
                    id=c_id,
                    document_id=doc_id,
                    generated_text=summary_text,
                    transformation_type="direct_copy" if use_copied_summary else "rephrase",
                    evidence=summary_ev_refs,
                    validation_state=ClaimValidationState.verified,
                    created_at=self.timestamp,
                )
            )
            diffs.append(
                DocumentDiff(
                    id=deterministic_id(doc_id, "diff:summary"),
                    document_id=doc_id,
                    section="summary",
                    operation=(
                        DiffOperation.KEEP
                        if use_copied_summary
                        else DiffOperation.ADD_FROM_VERIFIED_SOURCE
                    ),
                    before_text=candidate.summary if use_copied_summary else None,
                    after_text=summary_text,
                    reason="Tailored summary highlighting verified experience",
                    evidence=summary_ev_refs,
                    created_at=self.timestamp,
                )
            )

        # 4. Skills Section
        # Prioritize matched skills, then other verified candidate skills.
        # NEVER include skill gaps in candidate skills!
        prioritized_skills: list[str] = []
        seen_skills: set[str] = set()

        for s in job.matched_skills:
            norm = s.strip().casefold()
            if norm not in seen_skills and norm in allowed_claims.skills:
                seen_skills.add(norm)
                prioritized_skills.append(s.strip())

        for s in candidate.technical_skills + candidate.nontechnical_skills:
            norm = s.strip().casefold()
            if norm not in seen_skills and norm in allowed_claims.skills:
                seen_skills.add(norm)
                prioritized_skills.append(s.strip())

        for skill in prioritized_skills:
            norm = skill.casefold()
            ev_id = allowed_claims.skills.get(norm)
            ev_refs = []
            if ev_id and ev_id in candidate.evidence_items:
                ev_refs.append(candidate.evidence_items[ev_id].to_reference())

            c_id = deterministic_id(doc_id, f"claim:skill:{skill_slug(skill)}")
            claim_obj = DocumentClaim(
                id=c_id,
                document_id=doc_id,
                generated_text=skill,
                transformation_type="reorder",
                evidence=ev_refs,
                validation_state=ClaimValidationState.verified,
                created_at=self.timestamp,
            )
            claims.append(claim_obj)

        diffs.append(
            DocumentDiff(
                id=deterministic_id(doc_id, "diff:skills"),
                document_id=doc_id,
                section="skills",
                operation=DiffOperation.REORDER,
                before_text=", ".join(
                    candidate.technical_skills + candidate.nontechnical_skills
                ),
                after_text=", ".join(prioritized_skills),
                reason="Prioritized verified matched skills relevant to job requirements",
                evidence=[
                    candidate.evidence_items[allowed_claims.skills[s.casefold()]].to_reference()
                    for s in prioritized_skills
                    if s.casefold() in allowed_claims.skills
                    and allowed_claims.skills[s.casefold()] in candidate.evidence_items
                ],
                created_at=self.timestamp,
            )
        )

        # 5. Experience Section
        # Preserve exact employers, titles, dates.
        # Order experience entries: roles that match job keywords prioritized, or stable reverse-chronological.
        experiences_json: list[dict[str, Any]] = []
        for idx, exp in enumerate(candidate.work_experience):
            emp = (exp.get("employer") or "").strip()
            ttl = (exp.get("title") or "").strip()
            s_date = (exp.get("start_date") or "").strip()
            raw_end = (exp.get("end_date") or "").strip()
            e_date = raw_end or ("Present" if s_date else "")
            desc = (exp.get("description") or "").strip()

            exp_ev_id = f"profile:work_experience:{idx}"
            ev_item = candidate.evidence_items.get(exp_ev_id)
            ev_refs = [ev_item.to_reference()] if ev_item else []

            # Claim for employer
            if emp:
                c_id = deterministic_id(doc_id, f"claim:exp:{idx}:employer")
                claims.append(
                    DocumentClaim(
                        id=c_id,
                        document_id=doc_id,
                        generated_text=emp,
                        transformation_type="direct_copy",
                        evidence=ev_refs,
                        validation_state=ClaimValidationState.verified,
                        created_at=self.timestamp,
                    )
                )

            # Claim for title
            if ttl:
                c_id = deterministic_id(doc_id, f"claim:exp:{idx}:title")
                claims.append(
                    DocumentClaim(
                        id=c_id,
                        document_id=doc_id,
                        generated_text=ttl,
                        transformation_type="direct_copy",
                        evidence=ev_refs,
                        validation_state=ClaimValidationState.verified,
                        created_at=self.timestamp,
                    )
                )

            # Claim for description statements
            if desc:
                c_id = deterministic_id(doc_id, f"claim:exp:{idx}:desc")
                claims.append(
                    DocumentClaim(
                        id=c_id,
                        document_id=doc_id,
                        generated_text=desc,
                        transformation_type="direct_copy",
                        evidence=ev_refs,
                        validation_state=ClaimValidationState.verified,
                        created_at=self.timestamp,
                    )
                )

            experiences_json.append(
                {
                    "employer": emp,
                    "title": ttl,
                    "start_date": s_date,
                    "end_date": e_date,
                    "location": exp.get("location"),
                    "description": desc,
                }
            )

            date_label = (
                f"{s_date} - {e_date}"
                if s_date and e_date
                else (s_date or e_date)
            )
            has_distinct_employer = bool(emp) and emp.casefold() != ttl.casefold()
            role_label = f"{ttl} at {emp}" if (ttl and has_distinct_employer) else (ttl or emp)
            diff_summary = f"{role_label} ({date_label})" if date_label else role_label

            diffs.append(
                DocumentDiff(
                    id=deterministic_id(doc_id, f"diff:exp:{idx}"),
                    document_id=doc_id,
                    section=f"work_experience:{idx}",
                    operation=DiffOperation.KEEP,
                    before_text=diff_summary,
                    after_text=diff_summary,
                    reason="Preserved verified employment history and dates",
                    evidence=ev_refs,
                    created_at=self.timestamp,
                )
            )

        # 6. Education
        education_json: list[dict[str, Any]] = []
        for idx, edu in enumerate(candidate.education):
            inst = (edu.get("institution") or "").strip()
            cred = (edu.get("credential") or "").strip()
            field = (edu.get("field_of_study") or "").strip()
            s_date = (edu.get("start_date") or "").strip()
            raw_end = (edu.get("end_date") or "").strip()
            e_date = raw_end or ("Present" if s_date else "")

            edu_ev_id = f"profile:education:{idx}"
            ev_item = candidate.evidence_items.get(edu_ev_id)
            ev_refs = [ev_item.to_reference()] if ev_item else []

            c_id = deterministic_id(doc_id, f"claim:edu:{idx}")
            claims.append(
                DocumentClaim(
                    id=c_id,
                    document_id=doc_id,
                    generated_text=f"{cred} in {field} from {inst}",
                    transformation_type="direct_copy",
                    evidence=ev_refs,
                    validation_state=ClaimValidationState.verified,
                    created_at=self.timestamp,
                )
            )

            education_json.append(
                {
                    "institution": inst,
                    "credential": cred,
                    "field_of_study": field,
                    "start_date": s_date,
                    "end_date": e_date,
                }
            )

            diffs.append(
                DocumentDiff(
                    id=deterministic_id(doc_id, f"diff:edu:{idx}"),
                    document_id=doc_id,
                    section=f"education:{idx}",
                    operation=DiffOperation.KEEP,
                    before_text=f"{cred} in {field} at {inst}",
                    after_text=f"{cred} in {field} at {inst}",
                    reason="Preserved verified education credentials",
                    evidence=ev_refs,
                    created_at=self.timestamp,
                )
            )

        # 7. Certifications
        certifications_json: list[dict[str, Any]] = []
        for idx, cert in enumerate(candidate.certifications):
            c_name = cert.get("name", "")
            issuer = cert.get("issuer", "")
            c_ev_id = f"profile:certifications:{idx}"
            ev_item = candidate.evidence_items.get(c_ev_id)
            ev_refs = [ev_item.to_reference()] if ev_item else []

            c_id = deterministic_id(doc_id, f"claim:cert:{idx}")
            claims.append(
                DocumentClaim(
                    id=c_id,
                    document_id=doc_id,
                    generated_text=f"{c_name} by {issuer}",
                    transformation_type="direct_copy",
                    evidence=ev_refs,
                    validation_state=ClaimValidationState.verified,
                    created_at=self.timestamp,
                )
            )

            certifications_json.append(cert)
            diffs.append(
                DocumentDiff(
                    id=deterministic_id(doc_id, f"diff:cert:{idx}"),
                    document_id=doc_id,
                    section=f"certifications:{idx}",
                    operation=DiffOperation.KEEP,
                    before_text=f"{c_name} by {issuer}",
                    after_text=f"{c_name} by {issuer}",
                    reason="Preserved verified certification",
                    evidence=ev_refs,
                    created_at=self.timestamp,
                )
            )

        # 8. Projects
        projects_json: list[dict[str, Any]] = []
        for idx, proj in enumerate(candidate.projects):
            p_name = proj.get("name", "")
            p_desc = proj.get("description", "")
            p_ev_id = f"profile:projects:{idx}"
            ev_item = candidate.evidence_items.get(p_ev_id)
            ev_refs = [ev_item.to_reference()] if ev_item else []

            c_id = deterministic_id(doc_id, f"claim:proj:{idx}")
            claims.append(
                DocumentClaim(
                    id=c_id,
                    document_id=doc_id,
                    generated_text=f"{p_name}: {p_desc}",
                    transformation_type="direct_copy",
                    evidence=ev_refs,
                    validation_state=ClaimValidationState.verified,
                    created_at=self.timestamp,
                )
            )

            projects_json.append(proj)
            diffs.append(
                DocumentDiff(
                    id=deterministic_id(doc_id, f"diff:proj:{idx}"),
                    document_id=doc_id,
                    section=f"projects:{idx}",
                    operation=DiffOperation.KEEP,
                    before_text=p_name,
                    after_text=p_name,
                    reason="Preserved verified project",
                    evidence=ev_refs,
                    created_at=self.timestamp,
                )
            )

        # Assemble Plain Text ATS Resume
        plain_sections: list[str] = []

        # Header
        if header_text:
            plain_sections.append(header_text)
        if headline_text:
            plain_sections.append(headline_text.upper())

        # Summary
        if summary_text:
            plain_sections.append(f"PROFESSIONAL SUMMARY\n{summary_text}")

        # Skills
        if prioritized_skills:
            plain_sections.append("TECHNICAL & PROFESSIONAL SKILLS\n" + ", ".join(prioritized_skills))

        # Experience
        if experiences_json:
            exp_blocks = []
            for exp in experiences_json:
                ttl = (exp.get("title") or "").strip()
                emp = (exp.get("employer") or "").strip()
                distinct_emp = emp if emp and emp.casefold() != ttl.casefold() else ""
                s_date = (exp.get("start_date") or "").strip()
                e_date = (exp.get("end_date") or "").strip()
                date_part = (
                    f"{s_date} - {e_date}" if s_date and e_date else (s_date or e_date)
                )
                loc = (exp.get("location") or "").strip()
                header_parts = [part for part in (ttl, distinct_emp, date_part, loc) if part]
                block = " | ".join(header_parts)
                if exp.get("description"):
                    block += f"\n- {exp['description']}"
                exp_blocks.append(block)
            plain_sections.append("WORK EXPERIENCE\n" + "\n\n".join(exp_blocks))

        # Education
        if education_json:
            edu_blocks = []
            for edu in education_json:
                cred = (edu.get("credential") or "").strip()
                field = (edu.get("field_of_study") or "").strip()
                inst = (edu.get("institution") or "").strip()
                s_date = (edu.get("start_date") or "").strip()
                e_date = (edu.get("end_date") or "").strip()
                date_part = (
                    f"{s_date} - {e_date}" if s_date and e_date else (s_date or e_date)
                )
                degree = (
                    f"{cred} in {field}"
                    if cred and field
                    else (cred or field)
                )
                edu_parts = [part for part in (degree, inst, date_part) if part]
                edu_blocks.append(" | ".join(edu_parts))
            plain_sections.append("EDUCATION\n" + "\n".join(edu_blocks))

        # Certifications
        if certifications_json:
            cert_blocks = [
                f"{c['name']} - {c.get('issuer', '')}" for c in certifications_json
            ]
            plain_sections.append("CERTIFICATIONS\n" + "\n".join(cert_blocks))

        # Projects
        if projects_json:
            proj_blocks = [
                f"{p['name']}: {p.get('description', '')}" for p in projects_json
            ]
            plain_sections.append("KEY PROJECTS\n" + "\n".join(proj_blocks))

        plain_text = "\n\n".join(plain_sections)

        content_json = {
            "header": {
                "name": identity.name,
                "email": identity.email,
                "phone": identity.phone,
                "location": identity.location,
            },
            "headline": headline_text,
            "summary": summary_text,
            "skills": prioritized_skills,
            "skill_gaps": job.skill_gaps,
            "experience": experiences_json,
            "education": education_json,
            "certifications": certifications_json,
            "projects": projects_json,
            "languages": candidate.languages,
        }

        if identity.name:
            title = f"Resume - {identity.name} for {job.title} at {job.company}"
        else:
            title = f"Resume for {job.title} at {job.company}"

        return GeneratedDocumentOutput(
            document_type=DocumentType.resume,
            title=title,
            content_json=content_json,
            plain_text=plain_text,
            claims=claims,
            diffs=diffs,
        )


class DeterministicCoverLetterGenerator:
    """
    Generates tailored, evidence-backed cover letters deterministically.
    Only claims verified experience and skills. Never claims missing skill gaps.
    """

    def __init__(self, timestamp: str = "2026-01-01T00:00:00Z"):
        self.timestamp = timestamp

    def generate(
        self,
        candidate: CandidateEvidenceSnapshot,
        job: JobRequirementsSnapshot,
        allowed_claims: AllowedClaimSet,
        document_id: str | None = None,
    ) -> GeneratedDocumentOutput:
        doc_id = document_id or deterministic_id(
            f"{candidate.profile_id}:{job.job_id}", "cover_letter"
        )
        claims: list[DocumentClaim] = []
        diffs: list[DocumentDiff] = []

        identity = candidate.identity
        contact_parts = []
        if identity.name:
            contact_parts.append(identity.name)
        sub_contacts = []
        if identity.email:
            sub_contacts.append(identity.email)
        if identity.phone:
            sub_contacts.append(identity.phone)
        if identity.location:
            sub_contacts.append(identity.location)
        if sub_contacts:
            contact_parts.append(" | ".join(sub_contacts))
        contact_header = "\n".join(contact_parts)

        salutation = f"Dear Hiring Team at {job.company},"

        # Paragraph 1: Opening
        # State interest and enthusiasm without dynamic experience-year synthesis or unsupported adjectives.
        opening_body = (
            f"I am writing to express my interest in the {job.title} position at {job.company}. "
            f"I am eager to contribute my background and technical capabilities to your team."
        )

        opening_ev_refs: list[EvidenceReference] = []
        if candidate.headline and "profile:headline" in candidate.evidence_items:
            opening_ev_refs.append(candidate.evidence_items["profile:headline"].to_reference())
        elif candidate.work_experience and "profile:work_experience:0" in candidate.evidence_items:
            opening_ev_refs.append(candidate.evidence_items["profile:work_experience:0"].to_reference())
        elif candidate.technical_skills:
            first_s = candidate.technical_skills[0].casefold()
            ev_id = allowed_claims.skills.get(first_s)
            if ev_id and ev_id in candidate.evidence_items:
                opening_ev_refs.append(candidate.evidence_items[ev_id].to_reference())

        c1_id = deterministic_id(doc_id, "claim:opening")
        claims.append(
            DocumentClaim(
                id=c1_id,
                document_id=doc_id,
                generated_text=opening_body,
                transformation_type="rephrase",
                evidence=opening_ev_refs,
                validation_state=ClaimValidationState.verified,
                created_at=self.timestamp,
            )
        )

        # Paragraph 2: Experience / Background
        # Use conservative phrasing that avoids asserting unevidenced responsibility or inflation.
        exp_lines: list[str] = []
        exp_ev_refs: list[EvidenceReference] = []

        if candidate.work_experience:
            top_exp = candidate.work_experience[0]
            top_title = top_exp.get("title", "")
            top_emp = top_exp.get("employer", "")
            top_desc = top_exp.get("description", "")
            if top_title and top_emp:
                exp_lines.append(f"Most recently, as {top_title} at {top_emp},")
            elif top_emp:
                exp_lines.append(f"Most recently, at {top_emp},")
            if top_desc:
                exp_lines.append(f"in that role: {top_desc.strip()}")

            top_ev_id = "profile:work_experience:0"
            if top_ev_id in candidate.evidence_items:
                exp_ev_refs.append(candidate.evidence_items[top_ev_id].to_reference())

        if candidate.summary and not _summary_has_unverified_experience_years(
            candidate.summary, candidate.total_experience_years
        ):
            exp_lines.append(candidate.summary.strip())
            sum_ev = candidate.evidence_items.get("profile:summary")
            if sum_ev:
                exp_ev_refs.append(sum_ev.to_reference())
        elif candidate.summary:
            sum_ev = candidate.evidence_items.get("profile:summary")
            diffs.append(
                DocumentDiff(
                    id=deterministic_id(doc_id, "diff:cover_letter_summary_omit"),
                    document_id=doc_id,
                    section="cover_letter_summary",
                    operation=DiffOperation.OMIT,
                    before_text=candidate.summary,
                    after_text=None,
                    reason=(
                        "Excluded unverified quantitative experience claim from cover letter "
                        "because structured work experience dates are missing or insufficient."
                    ),
                    evidence=[sum_ev.to_reference()] if sum_ev else [],
                    created_at=self.timestamp,
                )
            )

        experience_body = " ".join(exp_lines)
        if experience_body and exp_ev_refs:
            c2_id = deterministic_id(doc_id, "claim:experience")
            claims.append(
                DocumentClaim(
                    id=c2_id,
                    document_id=doc_id,
                    generated_text=experience_body,
                    transformation_type="rephrase",
                    evidence=exp_ev_refs,
                    validation_state=ClaimValidationState.verified,
                    created_at=self.timestamp,
                )
            )

        # Paragraph 3: Skills & Alignment (Strictly matched skills only)
        # Use conservative wording ("My verified skills include X") rather than "practical experience in X".
        skills_lines: list[str] = []
        skills_ev_refs: list[EvidenceReference] = []

        if job.matched_skills:
            matched_subset = [s for s in job.matched_skills[:5] if s.casefold() in allowed_claims.skills]
            if matched_subset:
                skills_lines.append(
                    f"My verified skills include {', '.join(matched_subset)}."
                )
                for ms in matched_subset:
                    ev_id = allowed_claims.skills.get(ms.casefold())
                    if ev_id and ev_id in candidate.evidence_items:
                        skills_ev_refs.append(
                            candidate.evidence_items[ev_id].to_reference()
                        )
        elif candidate.technical_skills:
            cand_subset = [s for s in candidate.technical_skills[:4] if s.casefold() in allowed_claims.skills]
            if cand_subset:
                skills_lines.append(
                    f"My verified technical skills include {', '.join(cand_subset)}."
                )
                for cs in cand_subset:
                    ev_id = allowed_claims.skills.get(cs.casefold())
                    if ev_id and ev_id in candidate.evidence_items:
                        skills_ev_refs.append(
                            candidate.evidence_items[ev_id].to_reference()
                        )

        skills_body = " ".join(skills_lines)
        if skills_body and skills_ev_refs:
            c3_id = deterministic_id(doc_id, "claim:skills")
            claims.append(
                DocumentClaim(
                    id=c3_id,
                    document_id=doc_id,
                    generated_text=skills_body,
                    transformation_type="rephrase",
                    evidence=skills_ev_refs,
                    validation_state=ClaimValidationState.verified,
                    created_at=self.timestamp,
                )
            )

        # Paragraph 4: Closing
        closing_body = (
            f"I would welcome the opportunity to discuss how my verified background and capabilities "
            f"align with the needs of {job.company}. Thank you for your time and consideration."
        )

        if identity.name:
            signoff = f"Sincerely,\n{identity.name}"
            title = f"Cover Letter - {identity.name} for {job.title} at {job.company}"
        else:
            signoff = "Sincerely,"
            title = f"Cover Letter for {job.title} at {job.company}"

        diff_body_parts = [p for p in (opening_body, experience_body, skills_body, closing_body) if p]
        diff_evidence = [ref for ref in (opening_ev_refs + exp_ev_refs + skills_ev_refs) if ref]
        if diff_body_parts and diff_evidence:
            diffs.append(
                DocumentDiff(
                    id=deterministic_id(doc_id, "diff:cover_letter"),
                    document_id=doc_id,
                    section="cover_letter_body",
                    operation=DiffOperation.ADD_FROM_VERIFIED_SOURCE,
                    before_text=None,
                    after_text="\n\n".join(diff_body_parts),
                    reason="Generated tailored cover letter grounded in verified candidate profile",
                    evidence=diff_evidence,
                    created_at=self.timestamp,
                )
            )

        body_blocks = []
        if contact_header:
            body_blocks.append(contact_header)
        body_blocks.append(salutation)
        if opening_body:
            body_blocks.append(opening_body)
        if experience_body:
            body_blocks.append(experience_body)
        if skills_body:
            body_blocks.append(skills_body)
        body_blocks.append(closing_body)
        body_blocks.append(signoff)
        plain_text = "\n\n".join(body_blocks)

        content_json = {
            "contact_header": contact_header,
            "salutation": salutation,
            "opening": opening_body,
            "experience": experience_body,
            "skills_alignment": skills_body,
            "closing": closing_body,
            "signoff": signoff,
            "matched_skills": job.matched_skills,
            "skill_gaps": job.skill_gaps,
        }

        return GeneratedDocumentOutput(
            document_type=DocumentType.cover_letter,
            title=title,
            content_json=content_json,
            plain_text=plain_text,
            claims=claims,
            diffs=diffs,
        )
