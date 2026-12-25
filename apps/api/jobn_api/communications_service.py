"""MISSION-18 HITL email service and optional BYOK voice/comms orchestration."""

from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime

from .comms_providers import (
    CommsProviderClient,
    HttpCommsProviderClient,
    build_offline_transcript,
)
from .communications_models import (
    SYNC_MESSAGE_LIMIT,
    ApplicationLinkSuggestion,
    ApproveAndSendRequest,
    CommsProvider,
    CommsProviderPublic,
    CommunicationsStatus,
    CreateEmailAccountRequest,
    CreateEmailDraftRequest,
    CreateVoiceSessionRequest,
    DraftStatus,
    EmailAccountPublic,
    EmailAuthType,
    EmailDraftPublic,
    EmailMessagePublic,
    LinkApplicationRequest,
    ProviderStatus,
    SyncEmailRequest,
    UpdateEmailAccountRequest,
    UpdateEmailDraftRequest,
    UpsertCommsProviderRequest,
    VoiceFallbackMode,
    VoiceSessionPublic,
)
from .communications_repository import CommunicationsRepository
from .communications_sanitize import (
    OAUTH_PROVIDER_AUTHORIZE_URLS,
    OAUTH_PROVIDER_TOKEN_URLS,
    CommunicationsConflictError,
    CommunicationsTransportError,
    CommunicationsValidationError,
    sanitize_address_list,
    sanitize_body,
    sanitize_display_name,
    sanitize_draft_body,
    sanitize_draft_subject,
    sanitize_email_address,
    sanitize_secret,
    sanitize_subject,
    sanitize_untrusted_email_text,
    sanitize_username,
    sanitize_voice_prompt,
    secret_value,
    validate_mail_host,
    validate_oauth_https_url,
    validate_tls_required,
)
from .email_transport import (
    EmailTransport,
    HttpOAuthTokenAdapter,
    ImapSmtpTransport,
    MailAccountEndpoint,
    MailAccountSecrets,
    OAuthTokenAdapter,
)
from .repository import NotFoundError

logger = logging.getLogger("jobn.communications")


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


class CommunicationsService:
    def __init__(
        self,
        storage,
        *,
        email_transport: EmailTransport | None = None,
        oauth_adapter: OAuthTokenAdapter | None = None,
        comms_client: CommsProviderClient | None = None,
    ) -> None:
        self.storage = storage
        self.repository = CommunicationsRepository(storage)
        self.email_transport = email_transport or ImapSmtpTransport()
        self.oauth_adapter = oauth_adapter or HttpOAuthTokenAdapter()
        self.comms_client = comms_client or HttpCommsProviderClient()

    def get_status(self, profile_id: str) -> CommunicationsStatus:
        accounts = self.repository.list_accounts(profile_id)
        providers = {item.provider: item for item in self.repository.list_providers(profile_id)}
        eleven = providers[CommsProvider.elevenlabs].status
        vonage = providers[CommsProvider.vonage].status
        email_configured = any(account.status == ProviderStatus.configured for account in accounts)
        return CommunicationsStatus(
            profile_id=profile_id,
            email_accounts=len(accounts),
            email_configured=email_configured,
            elevenlabs_status=eleven,
            vonage_status=vonage,
            offline_mode=not email_configured
            and eleven == ProviderStatus.not_configured
            and vonage == ProviderStatus.not_configured,
        )

    def list_accounts(self, profile_id: str) -> list[EmailAccountPublic]:
        return self.repository.list_accounts(profile_id)

    def get_account(self, account_id: str) -> EmailAccountPublic:
        return self.repository.get_account(account_id)

    def _oauth_urls(self, provider: str | None, authorize: str | None, token: str | None) -> tuple[str | None, str | None]:
        authorize_url = validate_oauth_https_url(authorize, field="oauth_authorize_url")
        token_url = validate_oauth_https_url(token, field="oauth_token_url")
        if provider:
            key = provider.strip().lower()
            authorize_url = authorize_url or OAUTH_PROVIDER_AUTHORIZE_URLS.get(key)
            token_url = token_url or OAUTH_PROVIDER_TOKEN_URLS.get(key)
        return authorize_url, token_url

    def create_account(self, profile_id: str, request: CreateEmailAccountRequest) -> EmailAccountPublic:
        self.repository.require_profile(profile_id)
        validate_tls_required(request.imap_use_tls, field="imap_use_tls")
        validate_tls_required(request.smtp_use_tls, field="smtp_use_tls")
        password = sanitize_secret(secret_value(request.password), field="password")
        client_secret = sanitize_secret(secret_value(request.oauth_client_secret), field="oauth_client_secret")
        access_token = sanitize_secret(secret_value(request.oauth_access_token), field="oauth_access_token")
        refresh_token = sanitize_secret(secret_value(request.oauth_refresh_token), field="oauth_refresh_token")
        if request.auth_type == EmailAuthType.imap_smtp and not password:
            raise CommunicationsValidationError("password is required for IMAP/SMTP.")
        if request.auth_type == EmailAuthType.oauth2 and not (access_token or refresh_token):
            raise CommunicationsValidationError("OAuth tokens are required.")
        authorize_url, token_url = self._oauth_urls(
            request.oauth_provider,
            request.oauth_authorize_url,
            request.oauth_token_url,
        )
        now = _now_iso()
        account = self.repository.insert_account(
            {
                "id": str(uuid.uuid4()),
                "profile_id": profile_id,
                "display_name": sanitize_display_name(request.display_name),
                "email_address": sanitize_email_address(request.email_address),
                "auth_type": request.auth_type.value,
                "imap_host": validate_mail_host(request.imap_host, field="imap_host"),
                "imap_port": request.imap_port,
                "smtp_host": validate_mail_host(request.smtp_host, field="smtp_host"),
                "smtp_port": request.smtp_port,
                "username": sanitize_username(request.username) or sanitize_email_address(request.email_address),
                "password_secret": password,
                "oauth_provider": (request.oauth_provider or "").strip().lower() or None,
                "oauth_client_id": (request.oauth_client_id or "").strip() or None,
                "oauth_client_secret": client_secret,
                "oauth_access_token": access_token,
                "oauth_refresh_token": refresh_token,
                "oauth_authorize_url": authorize_url,
                "oauth_token_url": token_url,
                "status": "configured",
                "created_at": now,
                "updated_at": now,
            }
        )
        logger.info("email account stored id=%s profile=%s", account.id, profile_id)
        return account

    def update_account(self, account_id: str, request: UpdateEmailAccountRequest) -> EmailAccountPublic:
        current = self.repository.get_account_row(account_id)
        fields: dict[str, object] = {}
        if request.display_name is not None:
            fields["display_name"] = sanitize_display_name(request.display_name)
        if request.email_address is not None:
            fields["email_address"] = sanitize_email_address(request.email_address)
        if request.imap_host is not None:
            fields["imap_host"] = validate_mail_host(request.imap_host, field="imap_host")
        if request.imap_port is not None:
            fields["imap_port"] = request.imap_port
        if request.imap_use_tls is not None:
            validate_tls_required(request.imap_use_tls, field="imap_use_tls")
        if request.smtp_host is not None:
            fields["smtp_host"] = validate_mail_host(request.smtp_host, field="smtp_host")
        if request.smtp_port is not None:
            fields["smtp_port"] = request.smtp_port
        if request.smtp_use_tls is not None:
            validate_tls_required(request.smtp_use_tls, field="smtp_use_tls")
        if request.username is not None:
            fields["username"] = sanitize_username(request.username)
        password = sanitize_secret(secret_value(request.password), field="password")
        if password:
            fields["password_secret"] = password
        if request.oauth_provider is not None:
            fields["oauth_provider"] = request.oauth_provider.strip().lower() or None
        if request.oauth_client_id is not None:
            fields["oauth_client_id"] = request.oauth_client_id.strip() or None
        client_secret = sanitize_secret(secret_value(request.oauth_client_secret), field="oauth_client_secret")
        if client_secret:
            fields["oauth_client_secret"] = client_secret
        access_token = sanitize_secret(secret_value(request.oauth_access_token), field="oauth_access_token")
        if access_token:
            fields["oauth_access_token"] = access_token
        refresh_token = sanitize_secret(secret_value(request.oauth_refresh_token), field="oauth_refresh_token")
        if refresh_token:
            fields["oauth_refresh_token"] = refresh_token
        if request.oauth_authorize_url is not None or request.oauth_token_url is not None or request.oauth_provider:
            authorize_url, token_url = self._oauth_urls(
                request.oauth_provider or current["oauth_provider"],
                request.oauth_authorize_url
                if request.oauth_authorize_url is not None
                else current["oauth_authorize_url"],
                request.oauth_token_url if request.oauth_token_url is not None else current["oauth_token_url"],
            )
            fields["oauth_authorize_url"] = authorize_url
            fields["oauth_token_url"] = token_url
        fields["status"] = "configured"
        fields["last_error"] = None
        return self.repository.update_account(account_id, fields)

    def delete_account(self, account_id: str) -> None:
        self.repository.delete_account(account_id)

    def _endpoint(self, row) -> MailAccountEndpoint:
        return MailAccountEndpoint(
            imap_host=row["imap_host"],
            imap_port=row["imap_port"],
            smtp_host=row["smtp_host"],
            smtp_port=row["smtp_port"],
            email_address=row["email_address"],
            imap_use_tls=bool(row["imap_use_tls"]),
            smtp_use_tls=bool(row["smtp_use_tls"]),
        )

    def _secrets(self, row) -> MailAccountSecrets:
        access_token = row["oauth_access_token"]
        if row["auth_type"] == "oauth2" and row["oauth_refresh_token"] and row["oauth_token_url"] and row["oauth_client_id"]:
            try:
                refreshed = self.oauth_adapter.refresh_access_token(
                    token_url=row["oauth_token_url"],
                    client_id=row["oauth_client_id"],
                    client_secret=row["oauth_client_secret"],
                    refresh_token=row["oauth_refresh_token"],
                )
                access_token = refreshed["access_token"]
                updates = {"oauth_access_token": access_token, "status": "configured", "last_error": None}
                if refreshed.get("refresh_token"):
                    updates["oauth_refresh_token"] = refreshed["refresh_token"]
                self.repository.update_account(row["id"], updates)
            except (CommunicationsTransportError, CommunicationsValidationError):
                if not access_token:
                    raise
        return MailAccountSecrets(
            username=row["username"] or row["email_address"],
            password=row["password_secret"],
            access_token=access_token,
        )

    def _suggest_for_message(self, profile_id: str, subject: str, from_address: str, body: str) -> tuple[str | None, str | None]:
        haystack = f"{subject} {from_address} {body}".casefold()
        best: tuple[int, str, str] | None = None
        for candidate in self.repository.list_application_candidates(profile_id):
            score = 0
            reasons: list[str] = []
            company = candidate["company"].casefold()
            title = candidate["job_title"].casefold()
            if company and company in haystack:
                score += 60
                reasons.append("empresa")
            if title and title in haystack:
                score += 30
                reasons.append("puesto")
            if score and (best is None or score > best[0]):
                best = (score, candidate["application_id"], "Coincide por " + " y ".join(reasons))
        if best is None:
            return None, None
        return best[1], best[2]

    def sync_account(self, account_id: str, request: SyncEmailRequest) -> list[EmailMessagePublic]:
        if request.explicit_sync is not True:
            raise CommunicationsValidationError("explicit_sync is required.")
        row = self.repository.get_account_row(account_id)
        try:
            inbound = self.email_transport.fetch_inbox(
                self._endpoint(row),
                self._secrets(row),
                limit=SYNC_MESSAGE_LIMIT,
            )
        except (CommunicationsTransportError, CommunicationsValidationError) as exc:
            self.repository.update_account(
                account_id,
                {"status": "error", "last_error": "sync_failed"},
            )
            logger.info("email sync failed account=%s code=%s", account_id, getattr(exc, "code", "validation"))
            raise
        stored: list[EmailMessagePublic] = []
        for item in inbound:
            subject = sanitize_subject(item.subject)
            body = sanitize_body(item.body_text)
            from_address = sanitize_untrusted_email_text(item.from_address, max_length=254) or "unknown"
            suggested_id, reason = self._suggest_for_message(row["profile_id"], subject, from_address, body)
            stored.append(
                self.repository.upsert_message(
                    {
                        "account_id": account_id,
                        "profile_id": row["profile_id"],
                        "message_uid": item.message_uid,
                        "thread_key": item.thread_key,
                        "from_address": from_address,
                        "to_addresses": sanitize_untrusted_email_text(item.to_addresses, max_length=1000),
                        "subject": subject,
                        "body_text": body,
                        "received_at": item.received_at,
                        "suggested_application_id": suggested_id,
                        "suggestion_reason": reason,
                    }
                )
            )
        self.repository.update_account(
            account_id,
            {"status": "configured", "last_error": None, "last_sync_at": _now_iso()},
        )
        logger.info("email sync completed account=%s count=%s", account_id, len(stored))
        return stored

    def list_messages(self, profile_id: str) -> list[EmailMessagePublic]:
        return self.repository.list_messages(profile_id)

    def get_message(self, message_id: str) -> EmailMessagePublic:
        return self.repository.get_message(message_id)

    def suggest_applications(self, message_id: str) -> list[ApplicationLinkSuggestion]:
        message = self.repository.get_message(message_id)
        haystack = f"{message.subject} {message.from_address} {message.body_text}".casefold()
        suggestions: list[ApplicationLinkSuggestion] = []
        for candidate in self.repository.list_application_candidates(message.profile_id):
            score = 0
            reasons: list[str] = []
            if candidate["company"] and candidate["company"].casefold() in haystack:
                score += 60
                reasons.append("empresa")
            if candidate["job_title"] and candidate["job_title"].casefold() in haystack:
                score += 30
                reasons.append("puesto")
            if score:
                suggestions.append(
                    ApplicationLinkSuggestion(
                        application_id=candidate["application_id"],
                        job_title=candidate["job_title"],
                        company=candidate["company"],
                        reason="Coincide por " + " y ".join(reasons),
                        score=min(score, 100),
                    )
                )
        suggestions.sort(key=lambda item: item.score, reverse=True)
        return suggestions

    def link_application(self, message_id: str, request: LinkApplicationRequest) -> EmailMessagePublic:
        message = self.repository.get_message(message_id)
        if not self.repository.application_belongs_to_profile(request.application_id, message.profile_id):
            raise NotFoundError("Application not found.")
        # Linking never mutates application pipeline or submission state.
        return self.repository.link_message(message_id, request.application_id)

    def list_drafts(self, profile_id: str) -> list[EmailDraftPublic]:
        return self.repository.list_drafts(profile_id)

    def get_draft(self, draft_id: str) -> EmailDraftPublic:
        return self.repository.get_draft(draft_id)

    def create_draft(self, profile_id: str, request: CreateEmailDraftRequest) -> EmailDraftPublic:
        self.repository.require_profile(profile_id)
        account = self.repository.get_account_row(request.account_id)
        if account["profile_id"] != profile_id:
            raise NotFoundError("Email account not found.")
        if request.application_id and not self.repository.application_belongs_to_profile(
            request.application_id, profile_id
        ):
            raise NotFoundError("Application not found.")
        now = _now_iso()
        return self.repository.insert_draft(
            {
                "id": str(uuid.uuid4()),
                "profile_id": profile_id,
                "account_id": request.account_id,
                "application_id": request.application_id,
                "to_addresses": sanitize_address_list(request.to_addresses),
                "subject": sanitize_draft_subject(request.subject),
                "body_text": sanitize_draft_body(request.body_text),
                "created_at": now,
                "updated_at": now,
            }
        )

    def update_draft(self, draft_id: str, request: UpdateEmailDraftRequest) -> EmailDraftPublic:
        draft = self.repository.get_draft_row(draft_id)
        if draft["status"] != DraftStatus.draft.value:
            raise CommunicationsConflictError("Only draft messages can be edited.")
        fields: dict[str, object] = {}
        if request.to_addresses is not None:
            fields["to_addresses"] = sanitize_address_list(request.to_addresses)
        if request.subject is not None:
            fields["subject"] = sanitize_draft_subject(request.subject)
        if request.body_text is not None:
            fields["body_text"] = sanitize_draft_body(request.body_text)
        if request.application_id is not None:
            if request.application_id and not self.repository.application_belongs_to_profile(
                request.application_id, draft["profile_id"]
            ):
                raise NotFoundError("Application not found.")
            fields["application_id"] = request.application_id or None
        if not fields:
            return self.repository.get_draft(draft_id)
        return self.repository.update_draft(draft_id, fields)

    def cancel_draft(self, draft_id: str) -> EmailDraftPublic:
        draft = self.repository.get_draft_row(draft_id)
        if draft["status"] in {DraftStatus.sent.value, DraftStatus.canceled.value}:
            raise CommunicationsConflictError("Draft cannot be canceled.")
        return self.repository.update_draft(draft_id, {"status": DraftStatus.canceled.value})

    def approve_and_send(self, draft_id: str, request: ApproveAndSendRequest) -> EmailDraftPublic:
        if request.explicit_confirmation is not True:
            raise CommunicationsValidationError("explicit_confirmation is required.")
        draft = self.repository.get_draft_row(draft_id)
        if draft["status"] not in {DraftStatus.draft.value, DraftStatus.approved.value}:
            raise CommunicationsConflictError("Draft is not awaiting approval.")
        now = _now_iso()
        self.repository.update_draft(
            draft_id,
            {"status": DraftStatus.approved.value, "approved_at": now, "last_error": None},
        )
        account = self.repository.get_account_row(draft["account_id"])
        try:
            self.email_transport.send_message(
                self._endpoint(account),
                self._secrets(account),
                to_addresses=draft["to_addresses"],
                subject=draft["subject"],
                body_text=draft["body_text"],
            )
        except (CommunicationsTransportError, CommunicationsValidationError):
            self.repository.update_draft(
                draft_id,
                {"status": DraftStatus.failed.value, "last_error": "send_failed"},
            )
            logger.info("email send failed draft=%s", draft_id)
            raise CommunicationsTransportError("SMTP send failed.", code="smtp_send_failed")
        logger.info("email send completed draft=%s", draft_id)
        return self.repository.update_draft(
            draft_id,
            {"status": DraftStatus.sent.value, "sent_at": _now_iso(), "last_error": None},
        )

    def list_providers(self, profile_id: str) -> list[CommsProviderPublic]:
        return self.repository.list_providers(profile_id)

    def upsert_provider(
        self,
        profile_id: str,
        provider: CommsProvider,
        request: UpsertCommsProviderRequest,
    ) -> CommsProviderPublic:
        self.repository.require_profile(profile_id)
        api_key = sanitize_secret(secret_value(request.api_key), field="api_key")
        api_secret = sanitize_secret(secret_value(request.api_secret), field="api_secret")
        private_key = sanitize_secret(secret_value(request.private_key), field="private_key")
        existing = self.repository.get_provider_row(profile_id, provider)
        if provider == CommsProvider.elevenlabs:
            if not api_key and (existing is None or not existing["api_key_secret"]):
                raise CommunicationsValidationError("ElevenLabs api_key is required.")
            if not (request.voice_id or (existing["voice_id"] if existing else None)):
                raise CommunicationsValidationError("ElevenLabs voice_id is required.")
        if provider == CommsProvider.vonage:
            has_key = api_key or (existing["api_key_secret"] if existing else None)
            has_secret = api_secret or (existing["api_secret"] if existing else None)
            has_app = request.application_id or (existing["application_id"] if existing else None)
            has_private = private_key or (existing["private_key_secret"] if existing else None)
            if not ((has_key and has_secret) or (has_app and has_private)):
                raise CommunicationsValidationError("Vonage BYOK credentials are required.")
        payload = {
            "id": str(uuid.uuid4()),
            "profile_id": profile_id,
            "provider": provider.value,
            "status": "configured",
        }
        if api_key:
            payload["api_key_secret"] = api_key
        if api_secret:
            payload["api_secret"] = api_secret
        if request.voice_id:
            payload["voice_id"] = request.voice_id.strip()
        if request.application_id:
            payload["application_id"] = request.application_id.strip()
        if private_key:
            payload["private_key_secret"] = private_key
        if request.virtual_number:
            payload["virtual_number"] = request.virtual_number.strip()
        saved = self.repository.upsert_provider(payload)
        logger.info("comms provider stored profile=%s provider=%s", profile_id, provider.value)
        return saved

    def check_provider(self, profile_id: str, provider: CommsProvider) -> CommsProviderPublic:
        row = self.repository.get_provider_row(profile_id, provider)
        if row is None:
            return self.repository.list_providers(profile_id)[
                0 if provider == CommsProvider.elevenlabs else 1
            ]
        if provider == CommsProvider.elevenlabs:
            status = (
                self.comms_client.check_elevenlabs(row["api_key_secret"])
                if row["api_key_secret"]
                else ProviderStatus.not_configured
            )
        else:
            if row["api_key_secret"] and row["api_secret"]:
                status = self.comms_client.check_vonage(row["api_key_secret"], row["api_secret"])
            elif row["application_id"] and row["private_key_secret"]:
                status = ProviderStatus.configured
            else:
                status = ProviderStatus.not_configured
        error = None if status != ProviderStatus.error else "provider_check_failed"
        return self.repository.update_provider_status(
            profile_id, provider, status=status, last_error=error
        )

    def delete_provider(self, profile_id: str, provider: CommsProvider) -> None:
        self.repository.require_profile(profile_id)
        self.repository.delete_provider(profile_id, provider)

    def list_voice_sessions(self, profile_id: str) -> list[VoiceSessionPublic]:
        return self.repository.list_voice_sessions(profile_id)

    def get_voice_session(self, session_id: str) -> VoiceSessionPublic:
        return self.repository.get_voice_session(session_id)

    def create_voice_session(
        self, profile_id: str, request: CreateVoiceSessionRequest
    ) -> VoiceSessionPublic:
        self.repository.require_profile(profile_id)
        prompt = sanitize_voice_prompt(request.prompt_text)
        language = request.language.strip().lower()
        kind = request.session_kind.value
        eleven = self.repository.get_provider_row(profile_id, CommsProvider.elevenlabs)
        vonage = self.repository.get_provider_row(profile_id, CommsProvider.vonage)
        provider = "offline"
        fallback = VoiceFallbackMode.offline_text
        audio_available = False
        transcript = build_offline_transcript(
            session_kind=kind, prompt_text=prompt, language=language
        )
        wants_tts = kind in {"interview_prep", "tts"}
        wants_vonage_prep = kind in {"voice_alert_prep", "sms_alert_prep"}
        if wants_tts and eleven and eleven["api_key_secret"] and eleven["voice_id"]:
            if request.explicit_user_authorization is True:
                try:
                    self.comms_client.synthesize_elevenlabs(
                        api_key=eleven["api_key_secret"],
                        voice_id=eleven["voice_id"],
                        text=prompt,
                    )
                    provider = "elevenlabs"
                    fallback = VoiceFallbackMode.provider
                    audio_available = True
                    transcript = prompt
                except CommunicationsTransportError:
                    provider = "offline"
                    fallback = VoiceFallbackMode.offline_text
                    transcript = build_offline_transcript(
                        session_kind=kind, prompt_text=prompt, language=language
                    )
            else:
                transcript = build_offline_transcript(
                    session_kind=kind, prompt_text=prompt, language=language
                )
        elif wants_vonage_prep:
            # Prep only: never place calls or send SMS from this workspace.
            if vonage and (
                (vonage["api_key_secret"] and vonage["api_secret"])
                or (vonage["application_id"] and vonage["private_key_secret"])
            ):
                provider = "vonage"
                fallback = VoiceFallbackMode.offline_text
                transcript = (
                    "Borrador BYOK Vonage preparado. JOBN no envía SMS ni inicia llamadas "
                    f"desde esta sesión.\n\n{prompt}"
                )
            else:
                transcript = build_offline_transcript(
                    session_kind=kind, prompt_text=prompt, language=language
                )
        return self.repository.insert_voice_session(
            {
                "id": str(uuid.uuid4()),
                "profile_id": profile_id,
                "provider": provider,
                "session_kind": kind,
                "language": language,
                "prompt_text": prompt,
                "transcript": transcript,
                "fallback_mode": fallback.value,
                "status": "completed",
                "audio_available": audio_available,
                "created_at": _now_iso(),
            }
        )
