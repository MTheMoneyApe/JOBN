"""
Read-only voice briefing orchestration service for MISSION-07A (Checkpoint C).

Core architectural, privacy, consent, and cost-control guarantees:
- Strictly read-only against local encrypted SQLCipher storage: ZERO database writes,
  ZERO application state mutations, ZERO automatic submissions, ZERO LLM calls.
- Resolves authoritative M04 match evidence and M06 application metadata directly from
  local storage; never trusts client-supplied scores, evidence, states, or transcripts.
- Never reads raw question prompts (`application_questions.prompt`) or raw answer text
  (`application_answers.answer_text`), including sensitive/legal/EEO answers.
- Reuses deterministic briefing builders from `voice_briefing.py` (EN / ES / ZH) with
  ZERO external provider calls during service initialization or transcript generation.
- Binds external audio synthesis authorization to a deterministic SHA-256 content digest
  of the exact reviewed `(kind, resource_ids, language, transcript)` tuple. Before any
  provider call, re-resolves authoritative evidence, rebuilds the briefing, and rejects
  stale or mismatched digests (`VoiceBriefingStaleDigestError`).
- Enforces process-local duplicate suppression and bounded concurrency for in-flight
  ElevenLabs synthesis requests (no automatic retries, no persistent audio caching, no
  background tasks/polling, no new infrastructure dependencies).
  Limitation: concurrency and duplicate guards are process-local per service instance
  and do not coordinate across multiple OS worker processes.
- Gracefully degrades when ElevenLabs is unconfigured, unavailable, unauthorized,
  rate-limited, timed out, or returns an invalid response: preserves the authoritative
  deterministic transcript and returns an explicit sanitized fallback status without
  fabricating audio generation or interrupting core JOBN workflows.
"""

import base64
import hashlib
import json
import secrets
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from .application_models import (
    AnswerEvidenceKind,
    AnswerStatus,
    ApplicationState,
    QuestionSensitivity,
)
from .document_models import DocumentState
from .elevenlabs_client import ElevenLabsClient, ElevenLabsClientError
from .matching_models import ConstraintState, EligibilityState
from .storage import EncryptedStorage
from .voice_briefing import (
    MAX_TRANSCRIPT_CHARS,
    ApplicationBriefingData,
    BriefingKind,
    BriefingLanguage,
    MatchBriefingData,
    VoiceBriefing,
    VoiceBriefingMetadata,
    build_application_briefing,
    build_match_briefing,
)

DEFAULT_MAX_CONCURRENT_SYNTHESES = 2
MAX_ALLOWED_CONCURRENT_SYNTHESES = 10

EXTERNAL_SYNTHESIS_DISCLOSURE = (
    "Generating audio transfers this minimized briefing transcript to ElevenLabs over HTTPS. "
    "JOBN minimizes text before transfer, but cannot guarantee external anonymization, "
    "zero retention, or zero external processing by the third-party provider."
)

VOICE_BRIEFING_HUMAN_BOUNDARY_NOTICE = (
    "JOBN prepares. The user decides and submits. Voice briefings are read-only summaries "
    "and never approve documents, approve applications, or submit applications."
)


class VoiceBriefingServiceError(RuntimeError):
    """Base sanitized exception for voice briefing service errors."""

    def __init__(self, message: str, *, code: str) -> None:
        super().__init__(message)
        self.code = code


class VoiceBriefingNotFoundError(VoiceBriefingServiceError):
    """Raised when the requested profile, match, or application does not exist."""


class VoiceBriefingOwnershipError(VoiceBriefingServiceError):
    """Raised when a resource exists but does not belong to the requested profile."""


class VoiceBriefingConsentError(VoiceBriefingServiceError):
    """Raised when external audio synthesis is requested without explicit user authorization."""


class VoiceBriefingStaleDigestError(VoiceBriefingServiceError):
    """Raised when the reviewed transcript digest no longer matches authoritative evidence."""


class VoiceBriefingDuplicateRequestError(VoiceBriefingServiceError):
    """Raised when an identical briefing synthesis request is already in flight."""


class VoiceBriefingConcurrencyLimitError(VoiceBriefingServiceError):
    """Raised when the process-local concurrent synthesis limit has been reached."""


class PreparedVoiceBriefing(BaseModel):
    """Authoritative deterministic voice briefing bound to its canonical content digest."""

    model_config = ConfigDict(extra="forbid")

    kind: BriefingKind
    language: BriefingLanguage
    profile_id: str
    job_id: str | None = None
    application_id: str | None = None
    transcript: str = Field(max_length=MAX_TRANSCRIPT_CHARS)
    character_count: int = Field(ge=0, le=MAX_TRANSCRIPT_CHARS)
    transcript_digest: str = Field(min_length=64, max_length=64)
    contains_sensitive_data: Literal[False] = False
    metadata: VoiceBriefingMetadata
    external_tts_available: bool
    external_synthesis_disclosure: str = EXTERNAL_SYNTHESIS_DISCLOSURE
    human_boundary_notice: str = VOICE_BRIEFING_HUMAN_BOUNDARY_NOTICE


class SynthesizedAudioPayload(BaseModel):
    """In-memory base64-encoded synthesized MP3 audio with safe metadata (never cached on disk)."""

    model_config = ConfigDict(extra="forbid")

    content_type: str
    encoding: Literal["base64"] = "base64"
    audio_base64: str = Field(repr=False)
    byte_length: int = Field(gt=0)
    model_id: str
    output_format: str
    request_id: str | None = None


class VoiceBriefingSynthesisResult(BaseModel):
    """Truthful external synthesis outcome distinguishing audio success vs transcript fallback."""

    model_config = ConfigDict(extra="forbid")

    status: Literal["audio_generated", "transcript_fallback"]
    audio_generated: bool
    provider: Literal["elevenlabs"] = "elevenlabs"
    fallback_reason: str | None = None
    fallback_message: str | None = None
    briefing: PreparedVoiceBriefing
    audio: SynthesizedAudioPayload | None = None


_FALLBACK_SUFFIX = "Showing the local deterministic transcript instead."

_PROVIDER_FALLBACK_MAP: dict[str, tuple[str, str]] = {
    "missing_credentials": (
        "provider_unconfigured",
        f"ElevenLabs is not configured. {_FALLBACK_SUFFIX}",
    ),
    "provider_auth_failed": (
        "provider_auth_failed",
        f"ElevenLabs rejected the configured credentials. {_FALLBACK_SUFFIX}",
    ),
    "provider_forbidden": (
        "provider_forbidden",
        f"ElevenLabs denied access for this request. {_FALLBACK_SUFFIX}",
    ),
    "voice_or_resource_not_found": (
        "voice_or_resource_not_found",
        f"The configured ElevenLabs voice was not found. {_FALLBACK_SUFFIX}",
    ),
    "provider_validation_error": (
        "provider_validation_error",
        f"ElevenLabs rejected the synthesis request. {_FALLBACK_SUFFIX}",
    ),
    "provider_rate_limited": (
        "provider_rate_limited",
        f"ElevenLabs rate limit or quota was exceeded. {_FALLBACK_SUFFIX}",
    ),
    "provider_timeout": (
        "provider_timeout",
        f"ElevenLabs timed out before returning audio. {_FALLBACK_SUFFIX}",
    ),
    "provider_connection_error": (
        "provider_connection_error",
        f"Could not connect to ElevenLabs. {_FALLBACK_SUFFIX}",
    ),
    "provider_unavailable": (
        "provider_unavailable",
        f"ElevenLabs is temporarily unavailable. {_FALLBACK_SUFFIX}",
    ),
    "redirect_blocked": (
        "provider_unavailable",
        f"ElevenLabs returned a blocked redirect. {_FALLBACK_SUFFIX}",
    ),
    "provider_unexpected_status": (
        "provider_unavailable",
        f"ElevenLabs returned an unexpected error status. {_FALLBACK_SUFFIX}",
    ),
    "invalid_content_type": (
        "invalid_provider_response",
        f"ElevenLabs returned an invalid audio response. {_FALLBACK_SUFFIX}",
    ),
    "empty_audio_response": (
        "invalid_provider_response",
        f"ElevenLabs returned an empty audio response. {_FALLBACK_SUFFIX}",
    ),
    "audio_response_too_large": (
        "invalid_provider_response",
        f"ElevenLabs audio response exceeded the configured size limit. {_FALLBACK_SUFFIX}",
    ),
}


def _canonical_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def compute_briefing_digest(
    *,
    kind: BriefingKind,
    profile_id: str,
    job_id: str | None,
    application_id: str | None,
    language: BriefingLanguage,
    transcript: str,
) -> str:
    """
    Compute a deterministic SHA-256 digest binding explicit synthesis consent to the exact
    briefing kind, authoritative resource identifiers, language, and reviewed transcript text.
    """
    payload = {
        "version": "m07a-v1",
        "kind": kind,
        "profile_id": profile_id,
        "job_id": job_id,
        "application_id": application_id,
        "language": language,
        "transcript": transcript,
    }
    return _sha256_text(_canonical_json(payload))


def _map_provider_fallback(exc: ElevenLabsClientError) -> tuple[str, str]:
    return _PROVIDER_FALLBACK_MAP.get(
        exc.code,
        (
            "provider_unavailable",
            f"External audio synthesis is currently unavailable. {_FALLBACK_SUFFIX}",
        ),
    )


def _extract_excluded_candidate_terms(profile_data: dict[str, Any]) -> tuple[str, ...]:
    """
    Extract candidate display name strictly in memory for defense-in-depth redaction if it
    ever appears in an untrusted employer/job title. Never stored, logged, or returned.
    """
    name = profile_data.get("name")
    if isinstance(name, str) and name.strip():
        return (name.strip(),)
    return ()


def _compute_m06_profile_hash(conn: Any, profile_id: str, profile_data: dict[str, Any]) -> str:
    fact_rows = conn.execute(
        "SELECT fact_type, value_json, source_excerpt FROM resume_facts "
        "WHERE profile_id=? AND review_state='confirmed' ORDER BY id",
        (profile_id,),
    ).fetchall()
    confirmed_facts = [
        {
            "fact_type": item["fact_type"],
            "value": json.loads(item["value_json"]),
            "source_excerpt": item["source_excerpt"],
        }
        for item in fact_rows
    ]
    payload = {**profile_data, "confirmed_facts": confirmed_facts}
    return _sha256_text(_canonical_json(payload))


def _compute_m05_document_profile_hash(
    conn: Any,
    profile_id: str,
    profile_data: dict[str, Any],
) -> str:
    fact_rows = conn.execute(
        "SELECT fact_type, value_json FROM resume_facts "
        "WHERE profile_id=? AND review_state='confirmed' ORDER BY id",
        (profile_id,),
    ).fetchall()

    def _clean(val: Any) -> str | None:
        return val.strip() if isinstance(val, str) and val.strip() else None

    identity = {
        "name": _clean(profile_data.get("name")),
        "email": _clean(profile_data.get("email")),
        "phone": _clean(profile_data.get("phone")),
        "location": _clean(profile_data.get("location")),
    }
    tech_skills = profile_data.get("technical_skills") or []
    nontech_skills = profile_data.get("nontechnical_skills") or []
    confirmed_facts = [
        {
            "fact_type": item["fact_type"],
            "value": json.loads(item["value_json"]),
        }
        for item in fact_rows
    ]
    authoritative_payload = {
        "identity": identity,
        "headline": profile_data.get("headline"),
        "summary": profile_data.get("summary"),
        "technical_skills": sorted([s.strip().casefold() for s in tech_skills]),
        "nontechnical_skills": sorted([s.strip().casefold() for s in nontech_skills]),
        "work_experience": profile_data.get("work_experience") or [],
        "education": profile_data.get("education") or [],
        "certifications": profile_data.get("certifications") or [],
        "languages": profile_data.get("languages") or [],
        "projects": profile_data.get("projects") or [],
        "freelance_experience": profile_data.get("freelance_experience"),
        "web3_experience": profile_data.get("web3_experience"),
        "confirmed_facts": sorted(
            confirmed_facts,
            key=lambda x: _canonical_json(x),
        ),
    }
    return _sha256_text(_canonical_json(authoritative_payload))


def _compute_m05_document_job_hash(conn: Any, job_id: str) -> str | None:
    job_row = conn.execute(
        "SELECT title, company, description, location, workplace_type, "
        "employment_type, department FROM jobs WHERE id=?",
        (job_id,),
    ).fetchone()
    if not job_row:
        return None
    payload = {
        "title": job_row["title"],
        "company": job_row["company"],
        "description": job_row["description"] or "",
        "location": job_row["location"],
        "workplace_type": job_row["workplace_type"] or "unknown",
        "employment_type": job_row["employment_type"],
        "department": job_row["department"],
    }
    return _sha256_text(_canonical_json(payload))


def _check_attached_document_freshness(
    conn: Any,
    *,
    doc_id: str | None,
    expected_doc_hash: str | None,
    m05_profile_hash: str,
    m05_job_hash: str | None,
    label: str,
) -> tuple[bool, list[str]]:
    """
    Read-only verification of an attached M05 document (`resume` or `cover_letter`).
    Returns `(is_approved_and_current, staleness_reasons)`. Never returns document text.
    """
    reasons: list[str] = []
    if doc_id:
        row = conn.execute(
            "SELECT state, plain_text, source_profile_hash, source_job_hash "
            "FROM document_drafts WHERE id=?",
            (doc_id,),
        ).fetchone()
        if not row:
            reasons.append(f"{label}_document_missing")
            return False, reasons
        if row["state"] != DocumentState.approved.value:
            reasons.append(f"{label}_document_state_{row['state']}")
            return False, reasons
        if expected_doc_hash and _sha256_text(row["plain_text"]) != expected_doc_hash:
            reasons.append(f"{label}_content_changed")
            return False, reasons
        if row["source_profile_hash"] != m05_profile_hash or (
            m05_job_hash is not None and row["source_job_hash"] != m05_job_hash
        ):
            reasons.append(f"{label}_source_hashes_stale")
            return False, reasons
        return True, reasons

    if expected_doc_hash:
        reasons.append(f"{label}_document_deleted")
    return False, reasons


class VoiceBriefingService:
    """
    Dependency-injected, strictly read-only voice briefing orchestration service.

    Never writes to SQLCipher, never mutates application state, never invokes external
    providers during initialization or transcript generation, and enforces process-local
    duplicate suppression and concurrency limits on explicit audio synthesis requests.
    """

    def __init__(
        self,
        storage: EncryptedStorage,
        *,
        elevenlabs_client: ElevenLabsClient | None = None,
        max_concurrent_syntheses: int = DEFAULT_MAX_CONCURRENT_SYNTHESES,
    ) -> None:
        if (
            isinstance(max_concurrent_syntheses, bool)
            or not isinstance(max_concurrent_syntheses, int)
            or not 1 <= max_concurrent_syntheses <= MAX_ALLOWED_CONCURRENT_SYNTHESES
        ):
            raise ValueError(
                "max_concurrent_syntheses must be an integer between 1 and "
                f"{MAX_ALLOWED_CONCURRENT_SYNTHESES}."
            )
        self._storage = storage
        self._elevenlabs_client = elevenlabs_client
        self._max_concurrent_syntheses = max_concurrent_syntheses
        # Process-local per-instance guard (does not coordinate across multiple OS processes)
        self._in_flight_digests: set[str] = set()

    @property
    def external_tts_available(self) -> bool:
        """Return True iff an ElevenLabs client is injected and configured (zero network calls)."""
        return (
            self._elevenlabs_client is not None
            and self._elevenlabs_client.is_configured
        )

    @property
    def max_concurrent_syntheses(self) -> int:
        return self._max_concurrent_syntheses

    def _package_briefing(
        self,
        briefing: VoiceBriefing,
        *,
        profile_id: str,
        job_id: str | None,
        application_id: str | None,
    ) -> PreparedVoiceBriefing:
        digest = compute_briefing_digest(
            kind=briefing.kind,
            profile_id=profile_id,
            job_id=job_id,
            application_id=application_id,
            language=briefing.language,
            transcript=briefing.transcript,
        )
        return PreparedVoiceBriefing(
            kind=briefing.kind,
            language=briefing.language,
            profile_id=profile_id,
            job_id=job_id,
            application_id=application_id,
            transcript=briefing.transcript,
            character_count=briefing.character_count,
            transcript_digest=digest,
            contains_sensitive_data=False,
            metadata=briefing.metadata,
            external_tts_available=self.external_tts_available,
        )

    def _resolve_match_briefing(
        self,
        profile_id: str,
        job_id: str,
        *,
        language: BriefingLanguage,
    ) -> tuple[VoiceBriefing, PreparedVoiceBriefing]:
        with self._storage.transaction() as conn:
            profile_row = conn.execute(
                "SELECT data_json FROM profiles WHERE profile_uuid=?",
                (profile_id,),
            ).fetchone()
            if profile_row is None:
                raise VoiceBriefingNotFoundError(
                    "Profile not found.",
                    code="profile_not_found",
                )
            profile_data = json.loads(profile_row["data_json"])
            excluded_terms = _extract_excluded_candidate_terms(profile_data)

            match_row = conn.execute(
                "SELECT m.score, m.evidence_coverage, m.eligibility_state, "
                "m.hard_constraints_json, m.matched_skills_json, m.skill_gaps_json, "
                "m.unknowns_json, j.title, j.company "
                "FROM job_matches m "
                "JOIN jobs j ON j.id = m.job_id "
                "WHERE m.profile_id=? AND m.job_id=? "
                "ORDER BY m.computed_at DESC, m.rowid DESC "
                "LIMIT 1",
                (profile_id, job_id),
            ).fetchone()
            if match_row is None:
                raise VoiceBriefingNotFoundError(
                    "Match not found.",
                    code="match_not_found",
                )

        hard_constraints_raw = json.loads(match_row["hard_constraints_json"])
        conflicts = sorted(
            key
            for key, constraint in hard_constraints_raw.items()
            if isinstance(constraint, dict)
            and constraint.get("state") == ConstraintState.failed.value
        )
        matched_skills = [
            str(s) for s in json.loads(match_row["matched_skills_json"]) if isinstance(s, str)
        ]
        skill_gaps = [
            str(s) for s in json.loads(match_row["skill_gaps_json"]) if isinstance(s, str)
        ]
        unknowns = [
            str(s) for s in json.loads(match_row["unknowns_json"]) if isinstance(s, str)
        ]

        data = MatchBriefingData(
            role_title=match_row["title"],
            company=match_row["company"],
            compatibility_score=float(match_row["score"]),
            evidence_coverage=float(match_row["evidence_coverage"]),
            verified_skills=matched_skills,
            skill_gaps=skill_gaps,
            unknowns=unknowns,
            hard_constraint_conflicts=conflicts,
            eligibility_state=EligibilityState(match_row["eligibility_state"]),
        )
        briefing = build_match_briefing(
            data,
            language=language,
            excluded_terms=excluded_terms,
        )
        prepared = self._package_briefing(
            briefing,
            profile_id=profile_id,
            job_id=job_id,
            application_id=None,
        )
        return briefing, prepared

    def _resolve_application_briefing(
        self,
        profile_id: str,
        application_id: str,
        *,
        language: BriefingLanguage,
    ) -> tuple[VoiceBriefing, PreparedVoiceBriefing]:
        with self._storage.transaction() as conn:
            profile_row = conn.execute(
                "SELECT data_json FROM profiles WHERE profile_uuid=?",
                (profile_id,),
            ).fetchone()
            if profile_row is None:
                raise VoiceBriefingNotFoundError(
                    "Profile not found.",
                    code="profile_not_found",
                )
            profile_data = json.loads(profile_row["data_json"])
            excluded_terms = _extract_excluded_candidate_terms(profile_data)

            app_row = conn.execute(
                "SELECT a.id, a.profile_id, a.job_id, a.resume_document_id, "
                "a.cover_letter_document_id, a.state, a.source_profile_hash, "
                "a.source_job_hash, a.source_resume_hash, a.source_cover_letter_hash, "
                "j.title AS job_title, j.company AS job_company, "
                "j.status AS job_status, j.content_hash AS current_job_hash "
                "FROM applications a "
                "JOIN jobs j ON j.id = a.job_id "
                "WHERE a.id=?",
                (application_id,),
            ).fetchone()
            if app_row is None:
                raise VoiceBriefingNotFoundError(
                    "Application not found.",
                    code="application_not_found",
                )
            if app_row["profile_id"] != profile_id:
                raise VoiceBriefingOwnershipError(
                    "Application does not belong to the specified profile.",
                    code="resource_ownership_mismatch",
                )

            # Read aggregate metadata ONLY — NEVER select `q.prompt` or `a.answer_text`.
            # Also exclude `evidence_json` for `manual_only` sensitive questions.
            q_rows = conn.execute(
                "SELECT q.required, q.sensitivity, a.status AS answer_status, "
                "CASE WHEN a.answer_text IS NOT NULL AND TRIM(a.answer_text) != '' "
                "THEN 1 ELSE 0 END AS has_answer_text, "
                "CASE WHEN q.sensitivity != 'manual_only' THEN a.evidence_json "
                "ELSE '[]' END AS safe_evidence_json "
                "FROM application_questions q "
                "LEFT JOIN application_answers a ON a.question_id = q.id "
                "WHERE q.application_id=? "
                "ORDER BY q.ordinal ASC, q.created_at ASC",
                (application_id,),
            ).fetchall()

            # Read-only staleness evaluation (zero DB writes, zero state mutation)
            staleness_reasons: list[str] = []
            current_profile_hash = _compute_m06_profile_hash(conn, profile_id, profile_data)
            if current_profile_hash != app_row["source_profile_hash"]:
                staleness_reasons.append("source_profile_changed")

            if app_row["current_job_hash"] != app_row["source_job_hash"]:
                staleness_reasons.append("source_job_changed")

            job_is_open = app_row["job_status"] != "closed"
            if not job_is_open:
                staleness_reasons.append("target_job_closed")

            m05_profile_hash = _compute_m05_document_profile_hash(conn, profile_id, profile_data)
            m05_job_hash = _compute_m05_document_job_hash(conn, app_row["job_id"])

            has_approved_resume, res_reasons = _check_attached_document_freshness(
                conn,
                doc_id=app_row["resume_document_id"],
                expected_doc_hash=app_row["source_resume_hash"],
                m05_profile_hash=m05_profile_hash,
                m05_job_hash=m05_job_hash,
                label="resume",
            )
            staleness_reasons.extend(res_reasons)

            cover_letter_attached = bool(app_row["cover_letter_document_id"])
            has_approved_cover_letter, cl_reasons = _check_attached_document_freshness(
                conn,
                doc_id=app_row["cover_letter_document_id"],
                expected_doc_hash=app_row["source_cover_letter_hash"],
                m05_profile_hash=m05_profile_hash,
                m05_job_hash=m05_job_hash,
                label="cover_letter",
            )
            staleness_reasons.extend(cl_reasons)

            # Read-only provenance staleness check (non-manual_only, kind & source_id only)
            for q_row in q_rows:
                ans_status = q_row["answer_status"]
                if ans_status not in (
                    AnswerStatus.suggested.value,
                    AnswerStatus.user_confirmed.value,
                ):
                    continue
                raw_ev = q_row["safe_evidence_json"]
                if not raw_ev:
                    continue
                for item in json.loads(raw_ev):
                    if not isinstance(item, dict):
                        continue
                    kind = item.get("kind")
                    source_id = item.get("source_id")
                    if not source_id:
                        continue
                    if kind == AnswerEvidenceKind.confirmed_fact.value:
                        frow = conn.execute(
                            "SELECT review_state FROM resume_facts WHERE id=?",
                            (source_id,),
                        ).fetchone()
                        if not frow or frow["review_state"] != "confirmed":
                            staleness_reasons.append("fact_provenance_changed")
                    elif kind == AnswerEvidenceKind.approved_document.value:
                        drow = conn.execute(
                            "SELECT state FROM document_drafts WHERE id=?",
                            (source_id,),
                        ).fetchone()
                        if not drow or drow["state"] != DocumentState.approved.value:
                            staleness_reasons.append("document_provenance_changed")

        app_state = ApplicationState(app_row["state"])
        required_count = 0
        confirmed_count = 0
        needing_input_count = 0
        outstanding_sensitive_count = 0

        for q_row in q_rows:
            is_required = bool(q_row["required"])
            sensitivity = QuestionSensitivity(q_row["sensitivity"])
            ans_status = q_row["answer_status"]
            has_text = bool(q_row["has_answer_text"])

            if is_required:
                required_count += 1
            if ans_status == AnswerStatus.user_confirmed.value:
                confirmed_count += 1

            is_sensitive = sensitivity in (
                QuestionSensitivity.manual_only,
                QuestionSensitivity.requires_user_confirmation,
            )
            if is_sensitive and (
                (is_required and ans_status != AnswerStatus.user_confirmed.value)
                or ans_status == AnswerStatus.suggested.value
            ):
                outstanding_sensitive_count += 1

            if is_required and (
                ans_status is None
                or ans_status in (AnswerStatus.needs_input.value, AnswerStatus.manual_only.value)
                or (ans_status != AnswerStatus.not_applicable.value and not has_text)
                or (is_sensitive and ans_status != AnswerStatus.user_confirmed.value)
            ):
                needing_input_count += 1

        is_stale = bool(staleness_reasons) or app_state == ApplicationState.stale
        is_ready = (
            not is_stale
            and job_is_open
            and has_approved_resume
            and (not cover_letter_attached or has_approved_cover_letter)
            and needing_input_count == 0
            and outstanding_sensitive_count == 0
        )

        data = ApplicationBriefingData(
            role_title=app_row["job_title"],
            company=app_row["job_company"],
            state=app_state,
            resume_approved=has_approved_resume,
            cover_letter_attached=cover_letter_attached,
            cover_letter_approved=has_approved_cover_letter,
            required_question_count=required_count,
            confirmed_question_count=confirmed_count,
            questions_needing_input_count=needing_input_count,
            outstanding_sensitive_count=outstanding_sensitive_count,
            is_stale=is_stale,
            is_ready=is_ready,
            staleness_reasons=sorted(set(staleness_reasons)),
        )
        briefing = build_application_briefing(
            data,
            language=language,
            excluded_terms=excluded_terms,
        )
        prepared = self._package_briefing(
            briefing,
            profile_id=profile_id,
            job_id=app_row["job_id"],
            application_id=application_id,
        )
        return briefing, prepared

    def generate_match_briefing(
        self,
        profile_id: str,
        job_id: str,
        *,
        language: BriefingLanguage = "en",
    ) -> PreparedVoiceBriefing:
        """Generate a local, read-only, deterministic match briefing (zero provider calls)."""
        _, prepared = self._resolve_match_briefing(
            profile_id,
            job_id,
            language=language,
        )
        return prepared

    def generate_application_briefing(
        self,
        profile_id: str,
        application_id: str,
        *,
        language: BriefingLanguage = "en",
    ) -> PreparedVoiceBriefing:
        """Generate a local, read-only, deterministic application briefing (zero provider calls)."""
        _, prepared = self._resolve_application_briefing(
            profile_id,
            application_id,
            language=language,
        )
        return prepared

    async def synthesize_reviewed_briefing(
        self,
        *,
        kind: BriefingKind,
        profile_id: str,
        job_id: str | None = None,
        application_id: str | None = None,
        language: BriefingLanguage = "en",
        reviewed_transcript_digest: str,
        explicit_user_authorization: bool = False,
    ) -> VoiceBriefingSynthesisResult:
        """
        Explicitly synthesize audio for a previously reviewed briefing.

        Enforces:
        1. Strict `explicit_user_authorization is True`.
        2. Authoritative read-only re-resolution and deterministic rebuild from SQLCipher.
        3. Constant-time match between `reviewed_transcript_digest` and the rebuilt digest.
        4. Graceful transcript fallback if ElevenLabs is unconfigured or fails.
        5. Process-local duplicate suppression and bounded concurrency (zero auto-retries).
        """
        if explicit_user_authorization is not True:
            raise VoiceBriefingConsentError(
                "Explicit user authorization is required before calling ElevenLabs.",
                code="explicit_authorization_required",
            )

        if kind == "match":
            if not job_id:
                raise VoiceBriefingNotFoundError("Match not found.", code="match_not_found")
            briefing, prepared = self._resolve_match_briefing(
                profile_id,
                job_id,
                language=language,
            )
        else:
            if not application_id:
                raise VoiceBriefingNotFoundError(
                    "Application not found.",
                    code="application_not_found",
                )
            briefing, prepared = self._resolve_application_briefing(
                profile_id,
                application_id,
                language=language,
            )

        if not secrets.compare_digest(reviewed_transcript_digest, prepared.transcript_digest):
            raise VoiceBriefingStaleDigestError(
                "Reviewed transcript digest does not match current authoritative evidence. "
                "Regenerate and review the briefing before requesting audio synthesis.",
                code="stale_briefing_digest",
            )

        if self._elevenlabs_client is None or not self._elevenlabs_client.is_configured:
            return VoiceBriefingSynthesisResult(
                status="transcript_fallback",
                audio_generated=False,
                fallback_reason="provider_unconfigured",
                fallback_message=(
                    "ElevenLabs is not configured. "
                    "Showing the local deterministic transcript instead."
                ),
                briefing=prepared,
                audio=None,
            )

        dedupe_key = prepared.transcript_digest
        if dedupe_key in self._in_flight_digests:
            raise VoiceBriefingDuplicateRequestError(
                "An identical voice briefing synthesis request is already in progress.",
                code="duplicate_synthesis_in_progress",
            )
        if len(self._in_flight_digests) >= self._max_concurrent_syntheses:
            raise VoiceBriefingConcurrencyLimitError(
                "Maximum concurrent voice synthesis requests reached. Please try again shortly.",
                code="synthesis_concurrency_limit_reached",
            )

        self._in_flight_digests.add(dedupe_key)
        try:
            audio_result = await self._elevenlabs_client.synthesize_briefing(
                briefing,
                explicit_user_authorization=True,
            )
        except ElevenLabsClientError as exc:
            reason_code, message = _map_provider_fallback(exc)
            return VoiceBriefingSynthesisResult(
                status="transcript_fallback",
                audio_generated=False,
                fallback_reason=reason_code,
                fallback_message=message,
                briefing=prepared,
                audio=None,
            )
        finally:
            self._in_flight_digests.discard(dedupe_key)

        encoded_audio = base64.b64encode(audio_result.audio_bytes).decode("ascii")
        return VoiceBriefingSynthesisResult(
            status="audio_generated",
            audio_generated=True,
            fallback_reason=None,
            fallback_message=None,
            briefing=prepared,
            audio=SynthesizedAudioPayload(
                content_type=audio_result.content_type,
                encoding="base64",
                audio_base64=encoded_audio,
                byte_length=audio_result.byte_length,
                model_id=audio_result.model_id,
                output_format=audio_result.output_format,
                request_id=audio_result.request_id,
            ),
        )
