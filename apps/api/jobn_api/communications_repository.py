"""Encrypted SQLCipher repository for MISSION-18 email and BYOK comms."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from .communications_models import (
    CommsProvider,
    CommsProviderPublic,
    DraftStatus,
    EmailAccountPublic,
    EmailAuthType,
    EmailDraftPublic,
    EmailMessagePublic,
    ProviderStatus,
    VoiceFallbackMode,
    VoiceSessionKind,
    VoiceSessionPublic,
)
from .communications_sanitize import mask_secret
from .repository import NotFoundError
from .storage import EncryptedStorage


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


class EmailAccountNotFoundError(NotFoundError):
    pass


class EmailMessageNotFoundError(NotFoundError):
    pass


class EmailDraftNotFoundError(NotFoundError):
    pass


class VoiceSessionNotFoundError(NotFoundError):
    pass


class CommunicationsRepository:
    def __init__(self, storage: EncryptedStorage):
        self.storage = storage

    def _conn(self):
        return self.storage.unlock()

    def require_profile(self, profile_id: str) -> None:
        row = self._conn().execute(
            "SELECT 1 FROM profiles WHERE profile_uuid=?",
            (profile_id,),
        ).fetchone()
        if row is None:
            raise NotFoundError("Profile not found.")

    def _account_public(self, row: Any) -> EmailAccountPublic:
        return EmailAccountPublic(
            id=row["id"],
            profile_id=row["profile_id"],
            display_name=row["display_name"],
            email_address=row["email_address"],
            auth_type=EmailAuthType(row["auth_type"]),
            imap_host=row["imap_host"],
            imap_port=row["imap_port"],
            imap_use_tls=bool(row["imap_use_tls"]),
            smtp_host=row["smtp_host"],
            smtp_port=row["smtp_port"],
            smtp_use_tls=bool(row["smtp_use_tls"]),
            username=row["username"],
            password_masked=mask_secret(row["password_secret"]),
            oauth_provider=row["oauth_provider"],
            oauth_client_id=row["oauth_client_id"],
            oauth_client_secret_masked=mask_secret(row["oauth_client_secret"]),
            oauth_access_token_masked=mask_secret(row["oauth_access_token"]),
            oauth_refresh_token_masked=mask_secret(row["oauth_refresh_token"]),
            oauth_token_expires_at=row["oauth_token_expires_at"],
            oauth_authorize_url=row["oauth_authorize_url"],
            oauth_token_url=row["oauth_token_url"],
            status=ProviderStatus(row["status"]),
            last_sync_at=row["last_sync_at"],
            last_error=row["last_error"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    def list_accounts(self, profile_id: str) -> list[EmailAccountPublic]:
        self.require_profile(profile_id)
        rows = self._conn().execute(
            "SELECT * FROM email_accounts WHERE profile_id=? ORDER BY updated_at DESC",
            (profile_id,),
        ).fetchall()
        return [self._account_public(row) for row in rows]

    def get_account_row(self, account_id: str) -> Any:
        row = self._conn().execute(
            "SELECT * FROM email_accounts WHERE id=?",
            (account_id,),
        ).fetchone()
        if row is None:
            raise EmailAccountNotFoundError("Email account not found.")
        return row

    def get_account(self, account_id: str) -> EmailAccountPublic:
        return self._account_public(self.get_account_row(account_id))

    def insert_account(self, payload: dict[str, Any]) -> EmailAccountPublic:
        conn = self._conn()
        conn.execute(
            "INSERT INTO email_accounts("
            "id, profile_id, display_name, email_address, auth_type, imap_host, imap_port, "
            "imap_use_tls, smtp_host, smtp_port, smtp_use_tls, username, password_secret, "
            "oauth_provider, oauth_client_id, oauth_client_secret, oauth_access_token, "
            "oauth_refresh_token, oauth_token_expires_at, oauth_authorize_url, oauth_token_url, "
            "status, last_sync_at, last_error, created_at, updated_at) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                payload["id"],
                payload["profile_id"],
                payload["display_name"],
                payload["email_address"],
                payload["auth_type"],
                payload["imap_host"],
                payload["imap_port"],
                1,
                payload["smtp_host"],
                payload["smtp_port"],
                1,
                payload.get("username"),
                payload.get("password_secret"),
                payload.get("oauth_provider"),
                payload.get("oauth_client_id"),
                payload.get("oauth_client_secret"),
                payload.get("oauth_access_token"),
                payload.get("oauth_refresh_token"),
                payload.get("oauth_token_expires_at"),
                payload.get("oauth_authorize_url"),
                payload.get("oauth_token_url"),
                payload.get("status", "configured"),
                None,
                None,
                payload["created_at"],
                payload["updated_at"],
            ),
        )
        conn.commit()
        return self.get_account(payload["id"])

    def update_account(self, account_id: str, fields: dict[str, Any]) -> EmailAccountPublic:
        if not fields:
            return self.get_account(account_id)
        assignments = ", ".join(f"{key}=?" for key in fields)
        values = list(fields.values()) + [_now_iso(), account_id]
        conn = self._conn()
        conn.execute(
            f"UPDATE email_accounts SET {assignments}, updated_at=? WHERE id=?",
            values,
        )
        conn.commit()
        return self.get_account(account_id)

    def delete_account(self, account_id: str) -> None:
        self.get_account_row(account_id)
        conn = self._conn()
        conn.execute("DELETE FROM email_accounts WHERE id=?", (account_id,))
        conn.commit()

    def upsert_message(self, payload: dict[str, Any]) -> EmailMessagePublic:
        conn = self._conn()
        existing = conn.execute(
            "SELECT id FROM email_messages WHERE account_id=? AND message_uid=?",
            (payload["account_id"], payload["message_uid"]),
        ).fetchone()
        if existing:
            conn.execute(
                "UPDATE email_messages SET thread_key=?, from_address=?, to_addresses=?, "
                "subject=?, body_text=?, received_at=?, suggested_application_id=?, "
                "suggestion_reason=? WHERE id=?",
                (
                    payload.get("thread_key"),
                    payload["from_address"],
                    payload["to_addresses"],
                    payload["subject"],
                    payload["body_text"],
                    payload.get("received_at"),
                    payload.get("suggested_application_id"),
                    payload.get("suggestion_reason"),
                    existing["id"],
                ),
            )
            conn.commit()
            return self.get_message(existing["id"])
        message_id = payload.get("id") or str(uuid.uuid4())
        conn.execute(
            "INSERT INTO email_messages("
            "id, account_id, profile_id, message_uid, thread_key, from_address, to_addresses, "
            "subject, body_text, received_at, application_id, suggested_application_id, "
            "suggestion_reason, created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                message_id,
                payload["account_id"],
                payload["profile_id"],
                payload["message_uid"],
                payload.get("thread_key"),
                payload["from_address"],
                payload["to_addresses"],
                payload["subject"],
                payload["body_text"],
                payload.get("received_at"),
                None,
                payload.get("suggested_application_id"),
                payload.get("suggestion_reason"),
                payload.get("created_at") or _now_iso(),
            ),
        )
        conn.commit()
        return self.get_message(message_id)

    def _message_public(self, row: Any) -> EmailMessagePublic:
        return EmailMessagePublic(
            id=row["id"],
            account_id=row["account_id"],
            profile_id=row["profile_id"],
            message_uid=row["message_uid"],
            thread_key=row["thread_key"],
            from_address=row["from_address"],
            to_addresses=row["to_addresses"],
            subject=row["subject"],
            body_text=row["body_text"],
            received_at=row["received_at"],
            application_id=row["application_id"],
            suggested_application_id=row["suggested_application_id"],
            suggestion_reason=row["suggestion_reason"],
            created_at=row["created_at"],
        )

    def list_messages(self, profile_id: str) -> list[EmailMessagePublic]:
        self.require_profile(profile_id)
        rows = self._conn().execute(
            "SELECT * FROM email_messages WHERE profile_id=? "
            "ORDER BY COALESCE(received_at, created_at) DESC",
            (profile_id,),
        ).fetchall()
        return [self._message_public(row) for row in rows]

    def get_message(self, message_id: str) -> EmailMessagePublic:
        row = self._conn().execute(
            "SELECT * FROM email_messages WHERE id=?",
            (message_id,),
        ).fetchone()
        if row is None:
            raise EmailMessageNotFoundError("Email message not found.")
        return self._message_public(row)

    def link_message(self, message_id: str, application_id: str) -> EmailMessagePublic:
        self.get_message(message_id)
        conn = self._conn()
        conn.execute(
            "UPDATE email_messages SET application_id=? WHERE id=?",
            (application_id, message_id),
        )
        conn.commit()
        return self.get_message(message_id)

    def application_belongs_to_profile(self, application_id: str, profile_id: str) -> bool:
        row = self._conn().execute(
            "SELECT 1 FROM applications WHERE id=? AND profile_id=?",
            (application_id, profile_id),
        ).fetchone()
        return row is not None

    def list_application_candidates(self, profile_id: str) -> list[dict[str, str]]:
        rows = self._conn().execute(
            "SELECT a.id AS application_id, j.title AS job_title, j.company AS company "
            "FROM applications a JOIN jobs j ON j.id = a.job_id "
            "WHERE a.profile_id=? ORDER BY a.updated_at DESC",
            (profile_id,),
        ).fetchall()
        return [
            {
                "application_id": row["application_id"],
                "job_title": row["job_title"],
                "company": row["company"],
            }
            for row in rows
        ]

    def _draft_public(self, row: Any) -> EmailDraftPublic:
        return EmailDraftPublic(
            id=row["id"],
            profile_id=row["profile_id"],
            account_id=row["account_id"],
            application_id=row["application_id"],
            to_addresses=row["to_addresses"],
            subject=row["subject"],
            body_text=row["body_text"],
            status=DraftStatus(row["status"]),
            approved_at=row["approved_at"],
            sent_at=row["sent_at"],
            last_error=row["last_error"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    def list_drafts(self, profile_id: str) -> list[EmailDraftPublic]:
        self.require_profile(profile_id)
        rows = self._conn().execute(
            "SELECT * FROM email_drafts WHERE profile_id=? ORDER BY updated_at DESC",
            (profile_id,),
        ).fetchall()
        return [self._draft_public(row) for row in rows]

    def get_draft_row(self, draft_id: str) -> Any:
        row = self._conn().execute(
            "SELECT * FROM email_drafts WHERE id=?",
            (draft_id,),
        ).fetchone()
        if row is None:
            raise EmailDraftNotFoundError("Email draft not found.")
        return row

    def get_draft(self, draft_id: str) -> EmailDraftPublic:
        return self._draft_public(self.get_draft_row(draft_id))

    def insert_draft(self, payload: dict[str, Any]) -> EmailDraftPublic:
        conn = self._conn()
        conn.execute(
            "INSERT INTO email_drafts("
            "id, profile_id, account_id, application_id, to_addresses, subject, body_text, "
            "status, approved_at, sent_at, last_error, created_at, updated_at) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                payload["id"],
                payload["profile_id"],
                payload["account_id"],
                payload.get("application_id"),
                payload["to_addresses"],
                payload["subject"],
                payload["body_text"],
                "draft",
                None,
                None,
                None,
                payload["created_at"],
                payload["updated_at"],
            ),
        )
        conn.commit()
        return self.get_draft(payload["id"])

    def update_draft(self, draft_id: str, fields: dict[str, Any]) -> EmailDraftPublic:
        assignments = ", ".join(f"{key}=?" for key in fields)
        values = list(fields.values()) + [_now_iso(), draft_id]
        conn = self._conn()
        conn.execute(
            f"UPDATE email_drafts SET {assignments}, updated_at=? WHERE id=?",
            values,
        )
        conn.commit()
        return self.get_draft(draft_id)

    def _provider_public(self, profile_id: str, provider: CommsProvider, row: Any | None) -> CommsProviderPublic:
        if row is None:
            return CommsProviderPublic(
                profile_id=profile_id,
                provider=provider,
                status=ProviderStatus.not_configured,
            )
        return CommsProviderPublic(
            id=row["id"],
            profile_id=row["profile_id"],
            provider=CommsProvider(row["provider"]),
            api_key_masked=mask_secret(row["api_key_secret"]),
            api_secret_masked=mask_secret(row["api_secret"]),
            voice_id=row["voice_id"],
            application_id=row["application_id"],
            private_key_masked=mask_secret(row["private_key_secret"]),
            virtual_number_masked=mask_secret(row["virtual_number"]),
            status=ProviderStatus(row["status"]),
            last_checked_at=row["last_checked_at"],
            last_error=row["last_error"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    def get_provider_row(self, profile_id: str, provider: CommsProvider) -> Any | None:
        return self._conn().execute(
            "SELECT * FROM comms_provider_configs WHERE profile_id=? AND provider=?",
            (profile_id, provider.value),
        ).fetchone()

    def list_providers(self, profile_id: str) -> list[CommsProviderPublic]:
        self.require_profile(profile_id)
        return [
            self._provider_public(profile_id, provider, self.get_provider_row(profile_id, provider))
            for provider in (CommsProvider.elevenlabs, CommsProvider.vonage)
        ]

    def upsert_provider(self, payload: dict[str, Any]) -> CommsProviderPublic:
        conn = self._conn()
        existing = self.get_provider_row(payload["profile_id"], CommsProvider(payload["provider"]))
        now = _now_iso()
        if existing is None:
            conn.execute(
                "INSERT INTO comms_provider_configs("
                "id, profile_id, provider, api_key_secret, api_secret, voice_id, application_id, "
                "private_key_secret, virtual_number, status, last_checked_at, last_error, "
                "created_at, updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    payload["id"],
                    payload["profile_id"],
                    payload["provider"],
                    payload.get("api_key_secret"),
                    payload.get("api_secret"),
                    payload.get("voice_id"),
                    payload.get("application_id"),
                    payload.get("private_key_secret"),
                    payload.get("virtual_number"),
                    payload.get("status", "configured"),
                    None,
                    None,
                    now,
                    now,
                ),
            )
        else:
            fields = {
                key: payload[key]
                for key in (
                    "api_key_secret",
                    "api_secret",
                    "voice_id",
                    "application_id",
                    "private_key_secret",
                    "virtual_number",
                    "status",
                )
                if key in payload and payload[key] is not None
            }
            if fields:
                assignments = ", ".join(f"{key}=?" for key in fields)
                conn.execute(
                    f"UPDATE comms_provider_configs SET {assignments}, last_error=NULL, updated_at=? "
                    "WHERE id=?",
                    list(fields.values()) + [now, existing["id"]],
                )
        conn.commit()
        return self._provider_public(
            payload["profile_id"],
            CommsProvider(payload["provider"]),
            self.get_provider_row(payload["profile_id"], CommsProvider(payload["provider"])),
        )

    def update_provider_status(
        self,
        profile_id: str,
        provider: CommsProvider,
        *,
        status: ProviderStatus,
        last_error: str | None,
    ) -> CommsProviderPublic:
        row = self.get_provider_row(profile_id, provider)
        if row is None:
            return self._provider_public(profile_id, provider, None)
        conn = self._conn()
        conn.execute(
            "UPDATE comms_provider_configs SET status=?, last_error=?, last_checked_at=?, updated_at=? "
            "WHERE id=?",
            (status.value, last_error, _now_iso(), _now_iso(), row["id"]),
        )
        conn.commit()
        return self._provider_public(profile_id, provider, self.get_provider_row(profile_id, provider))

    def delete_provider(self, profile_id: str, provider: CommsProvider) -> None:
        conn = self._conn()
        conn.execute(
            "DELETE FROM comms_provider_configs WHERE profile_id=? AND provider=?",
            (profile_id, provider.value),
        )
        conn.commit()

    def insert_voice_session(self, payload: dict[str, Any]) -> VoiceSessionPublic:
        conn = self._conn()
        conn.execute(
            "INSERT INTO voice_sessions("
            "id, profile_id, provider, session_kind, language, prompt_text, transcript, "
            "fallback_mode, status, audio_available, created_at) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?)",
            (
                payload["id"],
                payload["profile_id"],
                payload["provider"],
                payload["session_kind"],
                payload["language"],
                payload["prompt_text"],
                payload["transcript"],
                payload["fallback_mode"],
                payload["status"],
                1 if payload.get("audio_available") else 0,
                payload["created_at"],
            ),
        )
        conn.commit()
        return self.get_voice_session(payload["id"])

    def _session_public(self, row: Any) -> VoiceSessionPublic:
        return VoiceSessionPublic(
            id=row["id"],
            profile_id=row["profile_id"],
            provider=row["provider"],
            session_kind=VoiceSessionKind(row["session_kind"]),
            language=row["language"],
            prompt_text=row["prompt_text"],
            transcript=row["transcript"],
            fallback_mode=VoiceFallbackMode(row["fallback_mode"]),
            status=row["status"],
            audio_available=bool(row["audio_available"]),
            created_at=row["created_at"],
        )

    def list_voice_sessions(self, profile_id: str) -> list[VoiceSessionPublic]:
        self.require_profile(profile_id)
        rows = self._conn().execute(
            "SELECT * FROM voice_sessions WHERE profile_id=? ORDER BY created_at DESC",
            (profile_id,),
        ).fetchall()
        return [self._session_public(row) for row in rows]

    def get_voice_session(self, session_id: str) -> VoiceSessionPublic:
        row = self._conn().execute(
            "SELECT * FROM voice_sessions WHERE id=?",
            (session_id,),
        ).fetchone()
        if row is None:
            raise VoiceSessionNotFoundError("Voice session not found.")
        return self._session_public(row)
