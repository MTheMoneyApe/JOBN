import hashlib
import json
import uuid
from datetime import UTC, datetime
from typing import Any

from .document_models import (
    ClaimValidationState,
    CreateDocumentDraftRequest,
    DiffOperation,
    DocumentClaim,
    DocumentDiff,
    DocumentDraft,
    DocumentExportMetadata,
    DocumentState,
    DocumentType,
    EvidenceKind,
    EvidenceReference,
    ExportType,
    GenerationMode,
    StalenessCheckResult,
)
from .repository import NotFoundError
from .storage import EncryptedStorage


def now() -> str:
    return datetime.now(UTC).isoformat()


def _canonical_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


class DocumentNotFoundError(NotFoundError):
    pass


class DocumentRepository:
    def __init__(self, storage: EncryptedStorage):
        self.storage = storage

    def create_document_draft(
        self,
        request: CreateDocumentDraftRequest | dict[str, Any],
        draft_id: str | None = None,
    ) -> DocumentDraft:
        if isinstance(request, dict):
            request = CreateDocumentDraftRequest(**request)

        doc_id = draft_id or str(uuid.uuid4())
        timestamp = now()

        with self.storage.transaction() as conn:
            profile_row = conn.execute(
                "SELECT profile_uuid FROM profiles WHERE profile_uuid=?",
                (request.profile_id,),
            ).fetchone()
            if not profile_row:
                raise NotFoundError(f"Profile {request.profile_id} not found")

            job_row = conn.execute(
                "SELECT id, content_hash FROM jobs WHERE id=?",
                (request.job_id,),
            ).fetchone()
            if not job_row:
                raise NotFoundError(f"Job {request.job_id} not found")

            if request.match_id:
                match_row = conn.execute(
                    "SELECT id, profile_id, job_id FROM job_matches WHERE id=?",
                    (request.match_id,),
                ).fetchone()
                if not match_row:
                    raise NotFoundError(f"Match {request.match_id} not found")
                if (
                    match_row["profile_id"] != request.profile_id
                    or match_row["job_id"] != request.job_id
                ):
                    raise ValueError(
                        f"Match {request.match_id} belongs to profile '{match_row['profile_id']}' "
                        f"and job '{match_row['job_id']}', which does not match document "
                        f"profile '{request.profile_id}' and job '{request.job_id}'."
                    )

            if request.supersedes_document_id:
                sup_row = conn.execute(
                    "SELECT id, profile_id, job_id, document_type, state FROM document_drafts WHERE id=?",
                    (request.supersedes_document_id,),
                ).fetchone()
                if not sup_row:
                    raise NotFoundError(
                        f"Document to supersede {request.supersedes_document_id} not found"
                    )
                if (
                    sup_row["profile_id"] != request.profile_id
                    or sup_row["job_id"] != request.job_id
                    or sup_row["document_type"] != request.document_type.value
                ):
                    raise ValueError(
                        f"Cannot supersede document {request.supersedes_document_id}: "
                        f"lineage mismatch (expected profile '{request.profile_id}', job '{request.job_id}', "
                        f"type '{request.document_type.value}'; got profile '{sup_row['profile_id']}', "
                        f"job '{sup_row['job_id']}', type '{sup_row['document_type']}')."
                    )

            conn.execute(
                "INSERT INTO document_drafts("
                "id, profile_id, job_id, match_id, document_type, state, generation_mode, "
                "source_profile_hash, source_job_hash, algorithm_version, title, content_json, "
                "plain_text, supersedes_document_id, created_at, updated_at, approved_at) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    doc_id,
                    request.profile_id,
                    request.job_id,
                    request.match_id,
                    request.document_type.value,
                    DocumentState.draft.value,
                    request.generation_mode.value,
                    request.source_profile_hash,
                    request.source_job_hash,
                    request.algorithm_version,
                    request.title,
                    _canonical_json(request.content_json),
                    request.plain_text,
                    request.supersedes_document_id,
                    timestamp,
                    timestamp,
                    None,
                ),
            )

            stored_claims: list[DocumentClaim] = []
            if request.claims:
                stored_claims = self._store_claims_with_conn(
                    conn, doc_id, request.claims, timestamp, profile_id=request.profile_id
                )

            stored_diffs: list[DocumentDiff] = []
            if request.diffs:
                stored_diffs = self._store_diffs_with_conn(
                    conn, doc_id, request.diffs, timestamp
                )

            if request.supersedes_document_id:
                conn.execute(
                    "UPDATE document_drafts SET state='superseded', updated_at=? WHERE id=?",
                    (timestamp, request.supersedes_document_id),
                )

        return DocumentDraft(
            id=doc_id,
            profile_id=request.profile_id,
            job_id=request.job_id,
            match_id=request.match_id,
            document_type=request.document_type,
            state=DocumentState.draft,
            generation_mode=request.generation_mode,
            source_profile_hash=request.source_profile_hash,
            source_job_hash=request.source_job_hash,
            algorithm_version=request.algorithm_version,
            title=request.title,
            content_json=request.content_json,
            plain_text=request.plain_text,
            supersedes_document_id=request.supersedes_document_id,
            created_at=timestamp,
            updated_at=timestamp,
            approved_at=None,
            claims=stored_claims,
            diffs=stored_diffs,
            exports=[],
        )

    def _store_claims_with_conn(
        self,
        conn: Any,
        document_id: str,
        claims: list[DocumentClaim | dict[str, Any]],
        timestamp: str,
        profile_id: str,
    ) -> list[DocumentClaim]:
        stored: list[DocumentClaim] = []
        for claim_item in claims:
            if isinstance(claim_item, dict):
                claim_id = claim_item.get("id") or str(uuid.uuid4())
                gen_text = claim_item["generated_text"]
                trans_type = claim_item["transformation_type"]
                raw_ev = claim_item.get("evidence", [])
                val_state = ClaimValidationState(
                    claim_item.get(
                        "validation_state", ClaimValidationState.unverified.value
                    )
                )
            else:
                claim_id = claim_item.id
                gen_text = claim_item.generated_text
                trans_type = claim_item.transformation_type
                raw_ev = claim_item.evidence
                val_state = claim_item.validation_state

            ev_refs: list[EvidenceReference] = [
                e if isinstance(e, EvidenceReference) else EvidenceReference(**e)
                for e in raw_ev
            ]

            for ref in ev_refs:
                if ref.kind == EvidenceKind.confirmed_fact:
                    if not ref.source_id or not ref.source_id.strip():
                        if val_state == ClaimValidationState.verified:
                            raise ValueError(
                                "Verified claim citing confirmed_fact must provide a non-empty source_id."
                            )
                        continue
                    fact_id = ref.source_id.strip()
                    fact_row = conn.execute(
                        "SELECT profile_id, review_state FROM resume_facts WHERE id=?",
                        (fact_id,),
                    ).fetchone()
                    if not fact_row:
                        if val_state == ClaimValidationState.verified:
                            raise ValueError(
                                f"Referenced fact '{fact_id}' does not exist and cannot support a verified claim."
                            )
                        continue
                    if fact_row["profile_id"] != profile_id:
                        if val_state == ClaimValidationState.verified:
                            raise ValueError(
                                f"Referenced fact '{fact_id}' belongs to profile '{fact_row['profile_id']}', "
                                f"which does not match document profile '{profile_id}', and cannot support a verified claim."
                            )
                        continue
                    review_state = fact_row["review_state"]
                    # Database state is authoritative; never trust caller-provided review_state
                    ref.metadata["review_state"] = review_state
                    if (
                        review_state != "confirmed"
                        and val_state == ClaimValidationState.verified
                    ):
                        raise ValueError(
                            f"Referenced fact '{fact_id}' has review_state '{review_state}' "
                            "and cannot be used as authoritative evidence for a verified claim."
                        )
                elif (
                    val_state == ClaimValidationState.verified
                    and not ref.is_authoritative()
                ):
                    raise ValueError(
                        f"Non-authoritative evidence cannot support a verified claim: {ref.source_id}"
                    )

            ev_json = json.dumps([r.model_dump(mode="json") for r in ev_refs])
            conn.execute(
                "INSERT INTO document_claims("
                "id, document_id, generated_text, transformation_type, evidence_json, validation_state, created_at) "
                "VALUES(?,?,?,?,?,?,?)",
                (
                    claim_id,
                    document_id,
                    gen_text,
                    trans_type,
                    ev_json,
                    val_state.value,
                    timestamp,
                ),
            )
            stored.append(
                DocumentClaim(
                    id=claim_id,
                    document_id=document_id,
                    generated_text=gen_text,
                    transformation_type=trans_type,
                    evidence=ev_refs,
                    validation_state=val_state,
                    created_at=timestamp,
                )
            )
        return stored

    def _store_diffs_with_conn(
        self,
        conn: Any,
        document_id: str,
        diffs: list[DocumentDiff | dict[str, Any]],
        timestamp: str,
    ) -> list[DocumentDiff]:
        stored: list[DocumentDiff] = []
        for diff_item in diffs:
            if isinstance(diff_item, dict):
                diff_id = diff_item.get("id") or str(uuid.uuid4())
                section = diff_item["section"]
                raw_op = diff_item["operation"]
                if raw_op not in DiffOperation._value2member_map_:
                    raise ValueError(
                        f"Diff operation '{raw_op}' is not allowed. INVENT is strictly prohibited."
                    )
                op = DiffOperation(raw_op)
                before_text = diff_item.get("before_text")
                after_text = diff_item.get("after_text")
                reason = diff_item["reason"]
                raw_ev = diff_item.get("evidence", [])
            else:
                diff_id = diff_item.id
                section = diff_item.section
                op = diff_item.operation
                before_text = diff_item.before_text
                after_text = diff_item.after_text
                reason = diff_item.reason
                raw_ev = diff_item.evidence

            ev_refs = [
                e if isinstance(e, EvidenceReference) else EvidenceReference(**e)
                for e in raw_ev
            ]
            ev_json = json.dumps([r.model_dump(mode="json") for r in ev_refs])

            conn.execute(
                "INSERT INTO document_diffs("
                "id, document_id, section, operation, before_text, after_text, reason, evidence_json, created_at) "
                "VALUES(?,?,?,?,?,?,?,?,?)",
                (
                    diff_id,
                    document_id,
                    section,
                    op.value,
                    before_text,
                    after_text,
                    reason,
                    ev_json,
                    timestamp,
                ),
            )
            stored.append(
                DocumentDiff(
                    id=diff_id,
                    document_id=document_id,
                    section=section,
                    operation=op,
                    before_text=before_text,
                    after_text=after_text,
                    reason=reason,
                    evidence=ev_refs,
                    created_at=timestamp,
                )
            )
        return stored

    def store_structured_claims(
        self, document_id: str, claims: list[DocumentClaim | dict[str, Any]]
    ) -> list[DocumentClaim]:
        timestamp = now()
        with self.storage.transaction() as conn:
            doc_row = conn.execute(
                "SELECT id, profile_id FROM document_drafts WHERE id=?", (document_id,)
            ).fetchone()
            if not doc_row:
                raise DocumentNotFoundError(f"Document {document_id} not found")
            return self._store_claims_with_conn(
                conn, document_id, claims, timestamp, profile_id=doc_row["profile_id"]
            )

    def store_structured_diffs(
        self, document_id: str, diffs: list[DocumentDiff | dict[str, Any]]
    ) -> list[DocumentDiff]:
        timestamp = now()
        with self.storage.transaction() as conn:
            doc_row = conn.execute(
                "SELECT id FROM document_drafts WHERE id=?", (document_id,)
            ).fetchone()
            if not doc_row:
                raise DocumentNotFoundError(f"Document {document_id} not found")
            return self._store_diffs_with_conn(conn, document_id, diffs, timestamp)

    def get_document(self, document_id: str) -> DocumentDraft:
        with self.storage.transaction() as conn:
            doc_row = conn.execute(
                "SELECT * FROM document_drafts WHERE id=?", (document_id,)
            ).fetchone()
            if not doc_row:
                raise DocumentNotFoundError(f"Document {document_id} not found")

            claim_rows = conn.execute(
                "SELECT * FROM document_claims WHERE document_id=? ORDER BY created_at",
                (document_id,),
            ).fetchall()
            diff_rows = conn.execute(
                "SELECT * FROM document_diffs WHERE document_id=? ORDER BY created_at",
                (document_id,),
            ).fetchall()
            export_rows = conn.execute(
                "SELECT * FROM document_exports WHERE document_id=? ORDER BY generated_at",
                (document_id,),
            ).fetchall()

        claims = [
            DocumentClaim(
                id=r["id"],
                document_id=r["document_id"],
                generated_text=r["generated_text"],
                transformation_type=r["transformation_type"],
                evidence=[
                    EvidenceReference(**e) for e in json.loads(r["evidence_json"])
                ],
                validation_state=ClaimValidationState(r["validation_state"]),
                created_at=r["created_at"],
            )
            for r in claim_rows
        ]
        diffs = [
            DocumentDiff(
                id=r["id"],
                document_id=r["document_id"],
                section=r["section"],
                operation=DiffOperation(r["operation"]),
                before_text=r["before_text"],
                after_text=r["after_text"],
                reason=r["reason"],
                evidence=[
                    EvidenceReference(**e) for e in json.loads(r["evidence_json"])
                ],
                created_at=r["created_at"],
            )
            for r in diff_rows
        ]
        exports = [
            DocumentExportMetadata(
                id=r["id"],
                document_id=r["document_id"],
                export_type=ExportType(r["export_type"]),
                content_hash=r["content_hash"],
                generated_at=r["generated_at"],
            )
            for r in export_rows
        ]

        return DocumentDraft(
            id=doc_row["id"],
            profile_id=doc_row["profile_id"],
            job_id=doc_row["job_id"],
            match_id=doc_row["match_id"],
            document_type=DocumentType(doc_row["document_type"]),
            state=DocumentState(doc_row["state"]),
            generation_mode=GenerationMode(doc_row["generation_mode"]),
            source_profile_hash=doc_row["source_profile_hash"],
            source_job_hash=doc_row["source_job_hash"],
            algorithm_version=doc_row["algorithm_version"],
            title=doc_row["title"],
            content_json=json.loads(doc_row["content_json"]),
            plain_text=doc_row["plain_text"],
            supersedes_document_id=doc_row["supersedes_document_id"],
            created_at=doc_row["created_at"],
            updated_at=doc_row["updated_at"],
            approved_at=doc_row["approved_at"],
            claims=claims,
            diffs=diffs,
            exports=exports,
        )

    def list_documents_for_profile(
        self,
        profile_id: str,
        *,
        job_id: str | None = None,
        document_type: str | DocumentType | None = None,
        state: str | DocumentState | None = None,
    ) -> list[DocumentDraft]:
        clauses = ["profile_id=?"]
        params: list[Any] = [profile_id]

        if job_id:
            clauses.append("job_id=?")
            params.append(job_id)
        if document_type:
            dt = (
                document_type.value
                if isinstance(document_type, DocumentType)
                else document_type
            )
            clauses.append("document_type=?")
            params.append(dt)
        if state:
            st = state.value if isinstance(state, DocumentState) else state
            clauses.append("state=?")
            params.append(st)

        query = (
            f"SELECT id FROM document_drafts WHERE {' AND '.join(clauses)} "
            "ORDER BY created_at DESC, rowid DESC"
        )
        with self.storage.transaction() as conn:
            profile_row = conn.execute(
                "SELECT profile_uuid FROM profiles WHERE profile_uuid=?",
                (profile_id,),
            ).fetchone()
            if not profile_row:
                raise NotFoundError(f"Profile {profile_id} not found")
            rows = conn.execute(query, tuple(params)).fetchall()

        return [self.get_document(row["id"]) for row in rows]

    def approve_document(self, document_id: str) -> DocumentDraft:
        """
        Approve an ATS document draft.

        IMPORTANT: Approval represents candidate approval of the tailored ATS document
        content only. It does NOT represent job application submission, external authorization,
        or hiring approval.
        """
        timestamp = now()
        with self.storage.transaction() as conn:
            doc_row = conn.execute(
                "SELECT id, state FROM document_drafts WHERE id=?", (document_id,)
            ).fetchone()
            if not doc_row:
                raise DocumentNotFoundError(f"Document {document_id} not found")
            conn.execute(
                "UPDATE document_drafts SET state='approved', approved_at=?, updated_at=? WHERE id=?",
                (timestamp, timestamp, document_id),
            )
        return self.get_document(document_id)

    def supersede_document(self, old_document_id: str, new_document_id: str) -> None:
        timestamp = now()
        with self.storage.transaction() as conn:
            old_row = conn.execute(
                "SELECT id, profile_id, job_id, document_type FROM document_drafts WHERE id=?",
                (old_document_id,),
            ).fetchone()
            if not old_row:
                raise DocumentNotFoundError(f"Document {old_document_id} not found")
            new_row = conn.execute(
                "SELECT id, profile_id, job_id, document_type FROM document_drafts WHERE id=?",
                (new_document_id,),
            ).fetchone()
            if not new_row:
                raise DocumentNotFoundError(f"Document {new_document_id} not found")

            if (
                old_row["profile_id"] != new_row["profile_id"]
                or old_row["job_id"] != new_row["job_id"]
                or old_row["document_type"] != new_row["document_type"]
            ):
                raise ValueError(
                    f"Cannot supersede document {old_document_id} with {new_document_id}: "
                    f"lineage mismatch (expected profile '{old_row['profile_id']}', job '{old_row['job_id']}', "
                    f"type '{old_row['document_type']}'; got profile '{new_row['profile_id']}', "
                    f"job '{new_row['job_id']}', type '{new_row['document_type']}')."
                )

            conn.execute(
                "UPDATE document_drafts SET state='superseded', updated_at=? WHERE id=?",
                (timestamp, old_document_id),
            )
            conn.execute(
                "UPDATE document_drafts SET supersedes_document_id=?, updated_at=? WHERE id=?",
                (old_document_id, timestamp, new_document_id),
            )

    def replace_document_after_edit(
        self,
        document_id: str,
        *,
        title: str,
        content_json: dict[str, Any],
        plain_text: str,
        claims: list[DocumentClaim | dict[str, Any]],
        diffs: list[DocumentDiff | dict[str, Any]],
    ) -> DocumentDraft:
        """
        Persist a human edit of tailored document wording.

        Resets approval, marks the draft as manually edited, replaces claims with
        the revalidated set, and appends edit diffs. Master profile, facts, jobs,
        and original resumes are never modified.
        """
        timestamp = now()
        with self.storage.transaction() as conn:
            doc_row = conn.execute(
                "SELECT id, profile_id, state FROM document_drafts WHERE id=?",
                (document_id,),
            ).fetchone()
            if not doc_row:
                raise DocumentNotFoundError(f"Document {document_id} not found")

            conn.execute(
                "UPDATE document_drafts SET title=?, content_json=?, plain_text=?, "
                "state=?, generation_mode=?, approved_at=NULL, updated_at=? WHERE id=?",
                (
                    title,
                    _canonical_json(content_json),
                    plain_text,
                    DocumentState.draft.value,
                    GenerationMode.manual.value,
                    timestamp,
                    document_id,
                ),
            )
            conn.execute("DELETE FROM document_claims WHERE document_id=?", (document_id,))
            if claims:
                self._store_claims_with_conn(
                    conn,
                    document_id,
                    claims,
                    timestamp,
                    profile_id=doc_row["profile_id"],
                )
            if diffs:
                self._store_diffs_with_conn(conn, document_id, diffs, timestamp)

        return self.get_document(document_id)

    def delete_document(self, document_id: str) -> bool:
        """
        Delete a document draft.
        Deletes the document draft and its associated claims, diffs, and exports via cascade.
        Upstream master records (profile, master resume, facts, job, match) remain strictly unchanged.
        """
        with self.storage.transaction() as conn:
            doc_row = conn.execute(
                "SELECT id FROM document_drafts WHERE id=?", (document_id,)
            ).fetchone()
            if not doc_row:
                return False
            conn.execute("DELETE FROM document_drafts WHERE id=?", (document_id,))
            return True

    def record_export_metadata(
        self,
        document_id: str,
        export_type: str | ExportType,
        content_hash: str,
        export_id: str | None = None,
    ) -> DocumentExportMetadata:
        exp_id = export_id or str(uuid.uuid4())
        exp_t = (
            export_type
            if isinstance(export_type, ExportType)
            else ExportType(export_type)
        )
        timestamp = now()

        with self.storage.transaction() as conn:
            doc_row = conn.execute(
                "SELECT id FROM document_drafts WHERE id=?", (document_id,)
            ).fetchone()
            if not doc_row:
                raise DocumentNotFoundError(f"Document {document_id} not found")

            conn.execute(
                "INSERT INTO document_exports(id, document_id, export_type, content_hash, generated_at) "
                "VALUES(?,?,?,?,?)",
                (exp_id, document_id, exp_t.value, content_hash, timestamp),
            )

        return DocumentExportMetadata(
            id=exp_id,
            document_id=document_id,
            export_type=exp_t,
            content_hash=content_hash,
            generated_at=timestamp,
        )

    def detect_stale_source_hashes(
        self,
        document_id: str,
        current_profile_hash: str | None = None,
        current_job_hash: str | None = None,
    ) -> StalenessCheckResult:
        with self.storage.transaction() as conn:
            doc_row = conn.execute(
                "SELECT id, profile_id, job_id, source_profile_hash, source_job_hash, state "
                "FROM document_drafts WHERE id=?",
                (document_id,),
            ).fetchone()
            if not doc_row:
                raise DocumentNotFoundError(f"Document {document_id} not found")

            if current_job_hash is None:
                job_row = conn.execute(
                    "SELECT content_hash FROM jobs WHERE id=?", (doc_row["job_id"],)
                ).fetchone()
                if job_row:
                    current_job_hash = job_row["content_hash"]

            if current_profile_hash is None:
                prof_row = conn.execute(
                    "SELECT data_json FROM profiles WHERE profile_uuid=?",
                    (doc_row["profile_id"],),
                ).fetchone()
                if prof_row:
                    facts = conn.execute(
                        "SELECT fact_type, value_json, source_excerpt FROM resume_facts "
                        "WHERE profile_id=? AND review_state='confirmed' ORDER BY id",
                        (doc_row["profile_id"],),
                    ).fetchall()
                    data = json.loads(prof_row["data_json"])
                    confirmed_facts = [
                        {
                            "fact_type": item["fact_type"],
                            "value": json.loads(item["value_json"]),
                            "source_excerpt": item["source_excerpt"],
                        }
                        for item in facts
                    ]
                    payload = {**data, "confirmed_facts": confirmed_facts}
                    current_profile_hash = hashlib.sha256(
                        _canonical_json(payload).encode()
                    ).hexdigest()

            source_p_hash = doc_row["source_profile_hash"]
            source_j_hash = doc_row["source_job_hash"]
            profile_stale = (
                current_profile_hash is not None
                and current_profile_hash != source_p_hash
            )
            job_stale = (
                current_job_hash is not None and current_job_hash != source_j_hash
            )
            is_stale = profile_stale or job_stale

            if is_stale and doc_row["state"] in (
                DocumentState.draft.value,
                DocumentState.reviewed.value,
                DocumentState.approved.value,
            ):
                conn.execute(
                    "UPDATE document_drafts SET state='stale', updated_at=? WHERE id=?",
                    (now(), document_id),
                )

        return StalenessCheckResult(
            document_id=document_id,
            is_stale=is_stale,
            profile_stale=profile_stale,
            job_stale=job_stale,
            source_profile_hash=source_p_hash,
            current_profile_hash=current_profile_hash,
            source_job_hash=source_j_hash,
            current_job_hash=current_job_hash,
        )
