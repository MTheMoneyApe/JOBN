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
        contact_parts = [identity.name]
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
        # Safe title: use verified headline if present, or job title with candidate's verified field
        headline_text = candidate.headline or f"Professional {job.title}"
        if candidate.headline:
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
        # Construct summary strictly from verified facts or profile summary
        summary_lines: list[str] = []
        summary_ev_refs: list[EvidenceReference] = []

        if candidate.summary:
            summary_lines.append(candidate.summary.strip())
            ev_item = candidate.evidence_items.get("profile:summary")
            if ev_item:
                summary_ev_refs.append(ev_item.to_reference())
        else:
            exp_yrs = candidate.total_experience_years
            exp_prefix = (
                f"Experienced professional with over {int(exp_yrs)} years of experience"
                if exp_yrs and exp_yrs >= 1
                else "Dedicated professional"
            )
            matched_names = job.matched_skills[:4]
            if matched_names:
                summary_lines.append(
                    f"{exp_prefix} specializing in {', '.join(matched_names)}."
                )
                for ms in matched_names:
                    ev_id = allowed_claims.skills.get(ms.casefold())
                    if ev_id and ev_id in candidate.evidence_items:
                        summary_ev_refs.append(
                            candidate.evidence_items[ev_id].to_reference()
                        )
            else:
                summary_lines.append(f"{exp_prefix}.")

        summary_text = " ".join(summary_lines)
        if summary_text:
            c_id = deterministic_id(doc_id, "claim:summary")
            claims.append(
                DocumentClaim(
                    id=c_id,
                    document_id=doc_id,
                    generated_text=summary_text,
                    transformation_type="rephrase" if not candidate.summary else "direct_copy",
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
                        if candidate.summary
                        else DiffOperation.ADD_FROM_VERIFIED_SOURCE
                    ),
                    before_text=candidate.summary,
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
            emp = exp.get("employer", "")
            ttl = exp.get("title", "")
            s_date = exp.get("start_date", "")
            e_date = exp.get("end_date") or "Present"
            desc = exp.get("description", "")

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

            diffs.append(
                DocumentDiff(
                    id=deterministic_id(doc_id, f"diff:exp:{idx}"),
                    document_id=doc_id,
                    section=f"work_experience:{idx}",
                    operation=DiffOperation.KEEP,
                    before_text=f"{ttl} at {emp} ({s_date} - {e_date})",
                    after_text=f"{ttl} at {emp} ({s_date} - {e_date})",
                    reason="Preserved verified employment history and dates",
                    evidence=ev_refs,
                    created_at=self.timestamp,
                )
            )

        # 6. Education
        education_json: list[dict[str, Any]] = []
        for idx, edu in enumerate(candidate.education):
            inst = edu.get("institution", "")
            cred = edu.get("credential", "")
            field = edu.get("field_of_study", "")
            s_date = edu.get("start_date", "")
            e_date = edu.get("end_date") or "Present"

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
                block = f"{exp['title']} | {exp['employer']} | {exp['start_date']} - {exp['end_date']}"
                if exp.get("location"):
                    block += f" | {exp['location']}"
                if exp.get("description"):
                    block += f"\n- {exp['description']}"
                exp_blocks.append(block)
            plain_sections.append("WORK EXPERIENCE\n" + "\n\n".join(exp_blocks))

        # Education
        if education_json:
            edu_blocks = []
            for edu in education_json:
                block = f"{edu['credential']} in {edu['field_of_study']} | {edu['institution']} | {edu['start_date']} - {edu['end_date']}"
                edu_blocks.append(block)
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

        title = f"Resume - {identity.name} for {job.title} at {job.company}"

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
        contact_header = f"{identity.name}\n{identity.email}"
        if identity.phone:
            contact_header += f" | {identity.phone}"
        if identity.location:
            contact_header += f" | {identity.location}"

        salutation = f"Dear Hiring Team at {job.company},"

        # Paragraph 1: Opening
        exp_yrs = candidate.total_experience_years
        if exp_yrs and exp_yrs >= 1:
            opening_body = (
                f"I am writing to express my strong interest in the {job.title} position at {job.company}. "
                f"With over {int(exp_yrs)} years of proven professional experience, "
                f"I am confident in my ability to deliver meaningful results for your team."
            )
        else:
            opening_body = (
                f"I am writing to express my strong interest in the {job.title} position at {job.company}. "
                f"I am eager to contribute my skills and background to help your team achieve its goals."
            )

        c1_id = deterministic_id(doc_id, "claim:opening")
        claims.append(
            DocumentClaim(
                id=c1_id,
                document_id=doc_id,
                generated_text=opening_body,
                transformation_type="rephrase",
                evidence=[
                    candidate.evidence_items[allowed_claims.titles[t]].to_reference()
                    for t in list(allowed_claims.titles.keys())[:1]
                    if t in allowed_claims.titles
                    and allowed_claims.titles[t] in candidate.evidence_items
                ],
                validation_state=ClaimValidationState.verified,
                created_at=self.timestamp,
            )
        )

        # Paragraph 2: Experience / Background
        exp_lines: list[str] = []
        exp_ev_refs: list[EvidenceReference] = []

        if candidate.work_experience:
            top_exp = candidate.work_experience[0]
            top_title = top_exp.get("title", "")
            top_emp = top_exp.get("employer", "")
            top_desc = top_exp.get("description", "")
            exp_lines.append(f"Most recently, as {top_title} at {top_emp},")
            if top_desc:
                exp_lines.append(f"I was responsible for {top_desc.strip()}.")
            else:
                exp_lines.append("I contributed to key projects and collaborative initiatives.")

            top_ev_id = "profile:work_experience:0"
            if top_ev_id in candidate.evidence_items:
                exp_ev_refs.append(candidate.evidence_items[top_ev_id].to_reference())

        if candidate.summary:
            exp_lines.append(candidate.summary.strip())
            sum_ev = candidate.evidence_items.get("profile:summary")
            if sum_ev:
                exp_ev_refs.append(sum_ev.to_reference())

        experience_body = " ".join(exp_lines)
        if experience_body:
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
        skills_lines: list[str] = []
        skills_ev_refs: list[EvidenceReference] = []

        if job.matched_skills:
            matched_subset = job.matched_skills[:5]
            skills_lines.append(
                f"My core competencies directly align with your requirements, particularly in {', '.join(matched_subset)}."
            )
            for ms in matched_subset:
                ev_id = allowed_claims.skills.get(ms.casefold())
                if ev_id and ev_id in candidate.evidence_items:
                    skills_ev_refs.append(
                        candidate.evidence_items[ev_id].to_reference()
                    )
        elif candidate.technical_skills:
            cand_subset = candidate.technical_skills[:4]
            skills_lines.append(
                f"My technical background includes practical experience in {', '.join(cand_subset)}."
            )
            for cs in cand_subset:
                ev_id = allowed_claims.skills.get(cs.casefold())
                if ev_id and ev_id in candidate.evidence_items:
                    skills_ev_refs.append(
                        candidate.evidence_items[ev_id].to_reference()
                    )

        skills_body = " ".join(skills_lines)
        if skills_body:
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

        signoff = f"Sincerely,\n{identity.name}"

        # Combine diffs
        diffs.append(
            DocumentDiff(
                id=deterministic_id(doc_id, "diff:cover_letter"),
                document_id=doc_id,
                section="cover_letter_body",
                operation=DiffOperation.ADD_FROM_VERIFIED_SOURCE,
                before_text=None,
                after_text=f"{opening_body}\n\n{experience_body}\n\n{skills_body}\n\n{closing_body}",
                reason="Generated tailored cover letter grounded in verified candidate profile",
                evidence=exp_ev_refs + skills_ev_refs,
                created_at=self.timestamp,
            )
        )

        plain_text = (
            f"{contact_header}\n\n"
            f"{salutation}\n\n"
            f"{opening_body}\n\n"
            f"{experience_body}\n\n"
            f"{skills_body}\n\n"
            f"{closing_body}\n\n"
            f"{signoff}"
        )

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

        title = f"Cover Letter - {identity.name} for {job.title} at {job.company}"

        return GeneratedDocumentOutput(
            document_type=DocumentType.cover_letter,
            title=title,
            content_json=content_json,
            plain_text=plain_text,
            claims=claims,
            diffs=diffs,
        )
