import hashlib
import json
import re
from datetime import date
from typing import Any

from pydantic import BaseModel, Field

from .document_models import EvidenceKind, EvidenceReference
from .matching_models import CandidateSnapshot
from .matching_representation import experience_years
from .repository import NotFoundError
from .requirement_analysis import deterministic_requirements
from .storage import EncryptedStorage


def canonical_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def compute_sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def skill_slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", name.strip().lower()).strip("_")


METRIC_PATTERN = re.compile(
    r"(?:\$\s*\d+(?:,\d{3})*(?:\.\d+)?(?:\s*[kKmMbB])?|\b\d+(?:\.\d+)?%|\b\d+x\b|\b\d+(?:,\d{3})*(?:\.\d+)?\b)"
)


def extract_metrics(text: str) -> set[str]:
    return {m.strip().lower() for m in METRIC_PATTERN.findall(text)}


class EvidenceItem(BaseModel):
    id: str
    kind: EvidenceKind
    source_id: str | None = None
    field_name: str | None = None
    canonical_value: str
    raw_value: Any = None
    excerpt: str | None = None

    def to_reference(self) -> EvidenceReference:
        return EvidenceReference(
            kind=self.kind,
            source_id=self.source_id,
            field_name=self.field_name,
            excerpt=self.excerpt,
            metadata={"evidence_id": self.id},
        )


class CandidateIdentity(BaseModel):
    name: str | None = None
    email: str | None = None
    phone: str | None = None
    location: str | None = None


class CandidateEvidenceSnapshot(BaseModel):
    profile_id: str
    identity: CandidateIdentity
    headline: str | None = None
    summary: str | None = None
    technical_skills: list[str] = Field(default_factory=list)
    nontechnical_skills: list[str] = Field(default_factory=list)
    work_experience: list[dict[str, Any]] = Field(default_factory=list)
    education: list[dict[str, Any]] = Field(default_factory=list)
    certifications: list[dict[str, Any]] = Field(default_factory=list)
    languages: list[dict[str, Any]] = Field(default_factory=list)
    projects: list[dict[str, Any]] = Field(default_factory=list)
    freelance_experience: str | None = None
    web3_experience: str | None = None
    confirmed_facts: list[dict[str, Any]] = Field(default_factory=list)
    evidence_items: dict[str, EvidenceItem] = Field(default_factory=dict)
    unresolved_conflicts: list[str] = Field(default_factory=list)
    source_profile_hash: str

    @property
    def all_skills(self) -> list[str]:
        seen: set[str] = set()
        result: list[str] = []
        for s in self.technical_skills + self.nontechnical_skills:
            norm = s.strip().casefold()
            if norm and norm not in seen:
                seen.add(norm)
                result.append(s.strip())
        for f in self.confirmed_facts:
            if f.get("fact_type") == "skill":
                val = f.get("value", {})
                name = (
                    val.get("name") or val.get("text")
                    if isinstance(val, dict)
                    else str(val)
                )
                if name:
                    norm = name.strip().casefold()
                    if norm and norm not in seen:
                        seen.add(norm)
                        result.append(name.strip())
        return result

    @property
    def total_experience_years(self) -> float | None:
        candidate_obj = CandidateSnapshot(
            profile_id=self.profile_id,
            work_experience=self.work_experience,
            technical_skills=self.technical_skills,
            nontechnical_skills=self.nontechnical_skills,
            confirmed_facts=self.confirmed_facts,
        )
        return experience_years(candidate_obj, today=date.today())


class AllowedClaimSet(BaseModel):
    skills: dict[str, str] = Field(default_factory=dict)  # normalized -> evidence_id
    employers: dict[str, str] = Field(default_factory=dict)  # normalized -> evidence_id
    titles: dict[str, str] = Field(default_factory=dict)  # normalized -> evidence_id
    certifications: dict[str, str] = Field(default_factory=dict)  # normalized -> evidence_id
    education_institutions: dict[str, str] = Field(default_factory=dict)
    education_credentials: dict[str, str] = Field(default_factory=dict)
    dates: set[str] = Field(default_factory=set)
    languages: dict[str, str] = Field(default_factory=dict)
    projects: dict[str, str] = Field(default_factory=dict)
    metrics: set[str] = Field(default_factory=set)
    verified_statements: list[str] = Field(default_factory=list)


class JobRequirementsSnapshot(BaseModel):
    job_id: str
    title: str
    company: str
    description: str
    location: str | None = None
    country: str | None = None
    workplace_type: str | None = "unknown"
    employment_type: str | None = None
    department: str | None = None
    content_hash: str
    source_job_hash: str
    required_skills: list[str] = Field(default_factory=list)
    preferred_skills: list[str] = Field(default_factory=list)
    minimum_experience_years: float | None = None
    matched_skills: list[str] = Field(default_factory=list)
    skill_gaps: list[str] = Field(default_factory=list)
    match_id: str | None = None
    match_score: float | None = None
    evidence_coverage: float | None = None
    provenance_state: str = "verified"


def collect_candidate_evidence(
    storage: EncryptedStorage, profile_id: str
) -> CandidateEvidenceSnapshot:
    with storage.transaction() as conn:
        prof_row = conn.execute(
            "SELECT profile_uuid, data_json FROM profiles WHERE profile_uuid=?",
            (profile_id,),
        ).fetchone()
        if not prof_row:
            raise NotFoundError(f"Profile {profile_id} not found")

        fact_rows = conn.execute(
            "SELECT id, fact_type, value_json, source_excerpt, review_state FROM resume_facts "
            "WHERE profile_id=? ORDER BY id",
            (profile_id,),
        ).fetchall()

        # Query active master resume if present
        resume_row = conn.execute(
            "SELECT id, file_name, extracted_text FROM master_resumes "
            "WHERE profile_id=? AND is_active=1 LIMIT 1",
            (profile_id,),
        ).fetchone()

    data = json.loads(prof_row["data_json"])
    name_val = data.get("name")
    email_val = data.get("email")
    phone_val = data.get("phone")
    loc_val = data.get("location")
    identity = CandidateIdentity(
        name=name_val.strip() if isinstance(name_val, str) and name_val.strip() else None,
        email=email_val.strip() if isinstance(email_val, str) and email_val.strip() else None,
        phone=phone_val.strip() if isinstance(phone_val, str) and phone_val.strip() else None,
        location=loc_val.strip() if isinstance(loc_val, str) and loc_val.strip() else None,
    )

    evidence_items: dict[str, EvidenceItem] = {}

    # 1. Profile fields
    headline = data.get("headline")
    if headline:
        ev_id = "profile:headline"
        evidence_items[ev_id] = EvidenceItem(
            id=ev_id,
            kind=EvidenceKind.profile_field,
            field_name="headline",
            canonical_value=headline.strip(),
            raw_value=headline,
            excerpt=headline[:200],
        )

    summary = data.get("summary")
    if summary:
        ev_id = "profile:summary"
        evidence_items[ev_id] = EvidenceItem(
            id=ev_id,
            kind=EvidenceKind.profile_field,
            field_name="summary",
            canonical_value=summary.strip(),
            raw_value=summary,
            excerpt=summary[:200],
        )

    tech_skills = data.get("technical_skills") or []
    for skill in tech_skills:
        slug = skill_slug(skill)
        ev_id = f"profile:technical_skills:{slug}"
        evidence_items[ev_id] = EvidenceItem(
            id=ev_id,
            kind=EvidenceKind.profile_field,
            field_name="technical_skills",
            canonical_value=skill.strip(),
            raw_value=skill,
            excerpt=skill,
        )

    nontech_skills = data.get("nontechnical_skills") or []
    for skill in nontech_skills:
        slug = skill_slug(skill)
        ev_id = f"profile:nontechnical_skills:{slug}"
        evidence_items[ev_id] = EvidenceItem(
            id=ev_id,
            kind=EvidenceKind.profile_field,
            field_name="nontechnical_skills",
            canonical_value=skill.strip(),
            raw_value=skill,
            excerpt=skill,
        )

    work_exp = data.get("work_experience") or []
    for idx, exp in enumerate(work_exp):
        ev_id = f"profile:work_experience:{idx}"
        desc = exp.get("description") or ""
        evidence_items[ev_id] = EvidenceItem(
            id=ev_id,
            kind=EvidenceKind.profile_field,
            field_name=f"work_experience:{idx}",
            canonical_value=f"{exp.get('title')} at {exp.get('employer')}",
            raw_value=exp,
            excerpt=desc[:300] if desc else None,
        )

    education = data.get("education") or []
    for idx, edu in enumerate(education):
        ev_id = f"profile:education:{idx}"
        evidence_items[ev_id] = EvidenceItem(
            id=ev_id,
            kind=EvidenceKind.profile_field,
            field_name=f"education:{idx}",
            canonical_value=f"{edu.get('credential')} in {edu.get('field_of_study')} at {edu.get('institution')}",
            raw_value=edu,
            excerpt=edu.get("institution"),
        )

    certifications = data.get("certifications") or []
    for idx, cert in enumerate(certifications):
        ev_id = f"profile:certifications:{idx}"
        evidence_items[ev_id] = EvidenceItem(
            id=ev_id,
            kind=EvidenceKind.profile_field,
            field_name=f"certifications:{idx}",
            canonical_value=f"{cert.get('name')} by {cert.get('issuer')}",
            raw_value=cert,
            excerpt=cert.get("name"),
        )

    languages = data.get("languages") or []
    for idx, lang in enumerate(languages):
        ev_id = f"profile:languages:{idx}"
        evidence_items[ev_id] = EvidenceItem(
            id=ev_id,
            kind=EvidenceKind.profile_field,
            field_name=f"languages:{idx}",
            canonical_value=f"{lang.get('name')} ({lang.get('proficiency')})",
            raw_value=lang,
            excerpt=lang.get("name"),
        )

    projects = data.get("projects") or []
    for idx, proj in enumerate(projects):
        ev_id = f"profile:projects:{idx}"
        evidence_items[ev_id] = EvidenceItem(
            id=ev_id,
            kind=EvidenceKind.profile_field,
            field_name=f"projects:{idx}",
            canonical_value=proj.get("name", ""),
            raw_value=proj,
            excerpt=(proj.get("description") or "")[:300],
        )

    # 2. Confirmed Facts (Only review_state == 'confirmed')
    confirmed_facts: list[dict[str, Any]] = []
    rejected_fact_values: set[str] = set()

    for r in fact_rows:
        val = json.loads(r["value_json"])
        if r["review_state"] == "confirmed":
            fact_obj = {
                "id": r["id"],
                "fact_type": r["fact_type"],
                "value": val,
                "source_excerpt": r["source_excerpt"],
            }
            confirmed_facts.append(fact_obj)
            ev_id = f"fact:{r['id']}"
            canonical_val = (
                (val.get("name") or val.get("text"))
                if isinstance(val, dict) and (val.get("name") or val.get("text"))
                else canonical_json(val)
            )
            evidence_items[ev_id] = EvidenceItem(
                id=ev_id,
                kind=EvidenceKind.confirmed_fact,
                source_id=r["id"],
                field_name=r["fact_type"],
                canonical_value=str(canonical_val),
                raw_value=val,
                excerpt=r["source_excerpt"],
            )
        elif r["review_state"] == "rejected":
            canon = (
                (val.get("name") or val.get("text"))
                if isinstance(val, dict) and (val.get("name") or val.get("text"))
                else canonical_json(val)
            )
            if canon:
                rejected_fact_values.add(str(canon).casefold())

    # 3. Master Resume Supporting Evidence
    unresolved_conflicts: list[str] = []
    if resume_row:
        resume_id = resume_row["id"]
        res_text = resume_row["extracted_text"] or ""
        # Check if master resume contains text contradicting rejected facts
        for rej in rejected_fact_values:
            if rej in res_text.casefold():
                unresolved_conflicts.append(
                    f"Master resume contains rejected claim '{rej}'; rejected fact takes precedence."
                )

        ev_id = f"resume:{resume_id}:text"
        evidence_items[ev_id] = EvidenceItem(
            id=ev_id,
            kind=EvidenceKind.master_resume,
            source_id=resume_id,
            field_name="master_resume_text",
            canonical_value=resume_row["file_name"],
            raw_value={"file_name": resume_row["file_name"]},
            excerpt=res_text[:500],
        )

    # Compute deterministic source_profile_hash from authoritative content
    authoritative_payload = {
        "identity": identity.model_dump(mode="json"),
        "headline": headline,
        "summary": summary,
        "technical_skills": sorted([s.strip().casefold() for s in tech_skills]),
        "nontechnical_skills": sorted([s.strip().casefold() for s in nontech_skills]),
        "work_experience": work_exp,
        "education": education,
        "certifications": certifications,
        "languages": languages,
        "projects": projects,
        "freelance_experience": data.get("freelance_experience"),
        "web3_experience": data.get("web3_experience"),
        "confirmed_facts": sorted(
            [
                {"fact_type": f["fact_type"], "value": f["value"]}
                for f in confirmed_facts
            ],
            key=lambda x: canonical_json(x),
        ),
    }
    source_profile_hash = compute_sha256(canonical_json(authoritative_payload))

    return CandidateEvidenceSnapshot(
        profile_id=profile_id,
        identity=identity,
        headline=headline,
        summary=summary,
        technical_skills=tech_skills,
        nontechnical_skills=nontech_skills,
        work_experience=work_exp,
        education=education,
        certifications=certifications,
        languages=languages,
        projects=projects,
        freelance_experience=data.get("freelance_experience"),
        web3_experience=data.get("web3_experience"),
        confirmed_facts=confirmed_facts,
        evidence_items=evidence_items,
        unresolved_conflicts=unresolved_conflicts,
        source_profile_hash=source_profile_hash,
    )


def build_allowed_claims(snapshot: CandidateEvidenceSnapshot) -> AllowedClaimSet:
    skills: dict[str, str] = {}
    employers: dict[str, str] = {}
    titles: dict[str, str] = {}
    certifications: dict[str, str] = {}
    education_institutions: dict[str, str] = {}
    education_credentials: dict[str, str] = {}
    dates: set[str] = set()
    languages: dict[str, str] = {}
    projects: dict[str, str] = {}
    metrics: set[str] = set()
    verified_statements: list[str] = []

    # Process technical skills
    for s in snapshot.technical_skills:
        norm = s.strip().casefold()
        if norm:
            skills[norm] = f"profile:technical_skills:{skill_slug(s)}"

    # Process nontechnical skills
    for s in snapshot.nontechnical_skills:
        norm = s.strip().casefold()
        if norm:
            skills[norm] = f"profile:nontechnical_skills:{skill_slug(s)}"

    # Process work experience
    for idx, exp in enumerate(snapshot.work_experience):
        ev_id = f"profile:work_experience:{idx}"
        emp = exp.get("employer")
        if emp:
            employers[emp.strip().casefold()] = ev_id
        ttl = exp.get("title")
        if ttl:
            titles[ttl.strip().casefold()] = ev_id

        s_date = exp.get("start_date")
        if s_date:
            dates.add(s_date.strip())
        e_date = exp.get("end_date")
        if e_date:
            dates.add(e_date.strip())

        desc = exp.get("description") or ""
        if desc:
            verified_statements.append(desc.strip())
            metrics.update(extract_metrics(desc))

    # Process education
    for idx, edu in enumerate(snapshot.education):
        ev_id = f"profile:education:{idx}"
        inst = edu.get("institution")
        if inst:
            education_institutions[inst.strip().casefold()] = ev_id
        cred = edu.get("credential")
        if cred:
            education_credentials[cred.strip().casefold()] = ev_id
        field = edu.get("field_of_study")
        if field:
            education_credentials[field.strip().casefold()] = ev_id

        s_date = edu.get("start_date")
        if s_date:
            dates.add(s_date.strip())
        e_date = edu.get("end_date")
        if e_date:
            dates.add(e_date.strip())

    # Process certifications
    for idx, cert in enumerate(snapshot.certifications):
        ev_id = f"profile:certifications:{idx}"
        c_name = cert.get("name")
        if c_name:
            certifications[c_name.strip().casefold()] = ev_id

    # Process languages
    for idx, lang in enumerate(snapshot.languages):
        ev_id = f"profile:languages:{idx}"
        l_name = lang.get("name")
        if l_name:
            languages[l_name.strip().casefold()] = ev_id

    # Process projects
    for idx, proj in enumerate(snapshot.projects):
        ev_id = f"profile:projects:{idx}"
        p_name = proj.get("name")
        if p_name:
            projects[p_name.strip().casefold()] = ev_id
        p_desc = proj.get("description") or ""
        if p_desc:
            verified_statements.append(p_desc.strip())
            metrics.update(extract_metrics(p_desc))

    # Process summary
    if snapshot.summary:
        verified_statements.append(snapshot.summary.strip())
        metrics.update(extract_metrics(snapshot.summary))

    # Process headline
    if snapshot.headline:
        verified_statements.append(snapshot.headline.strip())

    # Process confirmed facts
    for f in snapshot.confirmed_facts:
        f_id = f"fact:{f['id']}"
        val = f.get("value", {})
        if f.get("fact_type") == "skill":
            name = val.get("name") if isinstance(val, dict) else str(val)
            if name:
                skills[name.strip().casefold()] = f_id
        elif f.get("fact_type") == "experience" and isinstance(val, dict):
            emp = val.get("employer")
            if emp:
                employers[emp.strip().casefold()] = f_id
            ttl = val.get("title")
            if ttl:
                titles[ttl.strip().casefold()] = f_id

        excerpt = f.get("source_excerpt")
        if excerpt:
            verified_statements.append(excerpt.strip())
            metrics.update(extract_metrics(excerpt))

    # Note: Dynamic experience years calculated from date.today() are NOT added to metrics,
    # avoiding date-dependent metric synthesis without explicit authoritative claims.
    return AllowedClaimSet(
        skills=skills,
        employers=employers,
        titles=titles,
        certifications=certifications,
        education_institutions=education_institutions,
        education_credentials=education_credentials,
        dates=dates,
        languages=languages,
        projects=projects,
        metrics=metrics,
        verified_statements=verified_statements,
    )


def collect_job_requirements(
    storage: EncryptedStorage,
    job_id: str,
    candidate_snapshot: CandidateEvidenceSnapshot,
) -> JobRequirementsSnapshot:
    with storage.transaction() as conn:
        job_row = conn.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
        if not job_row:
            raise NotFoundError(f"Job {job_id} not found")

        # Try to find requirement analysis
        analysis_row = conn.execute(
            "SELECT required_skills_json, preferred_skills_json, minimum_experience_years "
            "FROM job_requirement_analyses WHERE job_id=? ORDER BY created_at DESC LIMIT 1",
            (job_id,),
        ).fetchone()

        # Try to find match
        match_row = conn.execute(
            "SELECT id, score, evidence_coverage, matched_skills_json, skill_gaps_json "
            "FROM job_matches WHERE profile_id=? AND job_id=? ORDER BY computed_at DESC LIMIT 1",
            (candidate_snapshot.profile_id, job_id),
        ).fetchone()

    description = job_row["description"] or ""
    req_skills: list[str] = []
    pref_skills: list[str] = []
    min_exp_years: float | None = None

    if analysis_row:
        req_skills = json.loads(analysis_row["required_skills_json"])
        pref_skills = json.loads(analysis_row["preferred_skills_json"])
        min_exp_years = analysis_row["minimum_experience_years"]
    else:
        # Fallback to deterministic extraction from description
        det_req = deterministic_requirements(description)
        req_skills = det_req.required_skills
        pref_skills = det_req.preferred_skills
        min_exp_years = det_req.minimum_experience_years

    # Candidate verified skills set
    cand_skills_norm = {s.casefold() for s in candidate_snapshot.all_skills}

    # Derive matched skills and skill gaps
    matched_skills: list[str] = []
    skill_gaps: list[str] = []

    if match_row:
        match_id = match_row["id"]
        match_score = float(match_row["score"])
        evidence_coverage = float(match_row["evidence_coverage"])
        matched_skills = json.loads(match_row["matched_skills_json"])
        skill_gaps = json.loads(match_row["skill_gaps_json"])
    else:
        match_id = None
        match_score = None
        evidence_coverage = None
        for s in req_skills:
            if s.casefold() in cand_skills_norm:
                if s not in matched_skills:
                    matched_skills.append(s)
            else:
                if s not in skill_gaps:
                    skill_gaps.append(s)

        for s in pref_skills:
            if s.casefold() in cand_skills_norm:
                if s not in matched_skills:
                    matched_skills.append(s)
            else:
                if s not in skill_gaps:
                    skill_gaps.append(s)

    # Job source hash
    job_hash_payload = {
        "title": job_row["title"],
        "company": job_row["company"],
        "description": description,
        "location": job_row["location"],
        "workplace_type": job_row["workplace_type"] or "unknown",
        "employment_type": job_row["employment_type"],
        "department": job_row["department"],
    }
    source_job_hash = compute_sha256(canonical_json(job_hash_payload))

    return JobRequirementsSnapshot(
        job_id=job_id,
        title=job_row["title"],
        company=job_row["company"],
        description=description,
        location=job_row["location"],
        country=job_row["country"],
        workplace_type=job_row["workplace_type"] or "unknown",
        employment_type=job_row["employment_type"],
        department=job_row["department"],
        content_hash=job_row["content_hash"],
        source_job_hash=source_job_hash,
        required_skills=req_skills,
        preferred_skills=pref_skills,
        minimum_experience_years=min_exp_years,
        matched_skills=matched_skills,
        skill_gaps=skill_gaps,
        match_id=match_id,
        match_score=match_score,
        evidence_coverage=evidence_coverage,
        provenance_state=job_row["provenance_state"],
    )
