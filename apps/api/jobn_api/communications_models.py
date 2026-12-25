"""Domain models for MISSION-18 HITL email and optional BYOK voice/comms."""

from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field, SecretStr


class EmailAuthType(StrEnum):
    imap_smtp = "imap_smtp"
    oauth2 = "oauth2"


class ProviderStatus(StrEnum):
    not_configured = "not_configured"
    configured = "configured"
    error = "error"


class DraftStatus(StrEnum):
    draft = "draft"
    approved = "approved"
    sent = "sent"
    failed = "failed"
    canceled = "canceled"


class CommsProvider(StrEnum):
    elevenlabs = "elevenlabs"
    vonage = "vonage"


class VoiceSessionKind(StrEnum):
    interview_prep = "interview_prep"
    tts = "tts"
    voice_alert_prep = "voice_alert_prep"
    sms_alert_prep = "sms_alert_prep"


class VoiceFallbackMode(StrEnum):
    offline_text = "offline_text"
    provider = "provider"


MAX_DISPLAY_NAME = 120
MAX_EMAIL_ADDRESS = 254
MAX_HOST_LENGTH = 253
MAX_USERNAME_LENGTH = 254
MAX_SECRET_LENGTH = 4096
MAX_OAUTH_URL_LENGTH = 500
MAX_SUBJECT_LENGTH = 300
MAX_BODY_LENGTH = 20000
MAX_ADDRESS_LIST_LENGTH = 1000
MAX_VOICE_PROMPT_LENGTH = 2000
MAX_VOICE_TRANSCRIPT_LENGTH = 4000
DEFAULT_IMAP_PORT = 993
DEFAULT_SMTP_PORT = 587
SYNC_MESSAGE_LIMIT = 40

PRIVACY_NOTICE = (
    "Las cuentas de correo, tokens OAuth y claves BYOK de ElevenLabs/Vonage viven "
    "cifrados en SQLCipher en este equipo (127.0.0.1). JOBN nunca devuelve secretos "
    "en texto plano y no incluye voz o comunicaciones cloud ilimitadas en la licencia."
)
HITL_NOTICE = (
    "JOBN nunca envía correos, SMS ni llamadas de forma autónoma. Cada envío exige "
    "un borrador y una confirmación explícita tuya. La sincronización de bandeja "
    "nunca despacha mensajes."
)
BYOK_NOTICE = (
    "ElevenLabs y Vonage son opcionales y BYOK: tú aportas tus propias claves. "
    "Sin claves, JOBN usa un modo de texto offline determinista."
)
STORAGE_BADGE = "SQLCipher local · 127.0.0.1"


class EmailAccountPublic(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    id: str
    profile_id: str
    display_name: str
    email_address: str
    auth_type: EmailAuthType
    imap_host: str
    imap_port: int
    imap_use_tls: bool = True
    smtp_host: str
    smtp_port: int
    smtp_use_tls: bool = True
    username: str | None = None
    password_masked: str | None = None
    oauth_provider: str | None = None
    oauth_client_id: str | None = None
    oauth_client_secret_masked: str | None = None
    oauth_access_token_masked: str | None = None
    oauth_refresh_token_masked: str | None = None
    oauth_token_expires_at: str | None = None
    oauth_authorize_url: str | None = None
    oauth_token_url: str | None = None
    status: ProviderStatus
    last_sync_at: str | None = None
    last_error: str | None = None
    created_at: str
    updated_at: str
    storage_badge: str = STORAGE_BADGE


class EmailMessagePublic(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    id: str
    account_id: str
    profile_id: str
    message_uid: str
    thread_key: str | None = None
    from_address: str
    to_addresses: str
    subject: str
    body_text: str
    received_at: str | None = None
    application_id: str | None = None
    suggested_application_id: str | None = None
    suggestion_reason: str | None = None
    created_at: str
    untrusted: bool = True


class EmailDraftPublic(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    id: str
    profile_id: str
    account_id: str
    application_id: str | None = None
    to_addresses: str
    subject: str
    body_text: str
    status: DraftStatus
    approved_at: str | None = None
    sent_at: str | None = None
    last_error: str | None = None
    created_at: str
    updated_at: str


class ApplicationLinkSuggestion(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    application_id: str
    job_title: str
    company: str
    reason: str
    score: int = Field(ge=0, le=100)


class CommsProviderPublic(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    id: str | None = None
    profile_id: str
    provider: CommsProvider
    api_key_masked: str | None = None
    api_secret_masked: str | None = None
    voice_id: str | None = None
    application_id: str | None = None
    private_key_masked: str | None = None
    virtual_number_masked: str | None = None
    status: ProviderStatus
    last_checked_at: str | None = None
    last_error: str | None = None
    optional_byok: bool = True
    created_at: str | None = None
    updated_at: str | None = None
    storage_badge: str = STORAGE_BADGE


class VoiceSessionPublic(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    id: str
    profile_id: str
    provider: str
    session_kind: VoiceSessionKind
    language: str
    prompt_text: str
    transcript: str
    fallback_mode: VoiceFallbackMode
    status: str
    audio_available: bool = False
    created_at: str
    license_notice: str = (
        "La síntesis de voz usa tu clave BYOK opcional. La licencia de JOBN no "
        "incluye uso ilimitado de ElevenLabs ni Vonage."
    )


class CommunicationsStatus(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    profile_id: str
    email_accounts: int
    email_configured: bool
    elevenlabs_status: ProviderStatus
    vonage_status: ProviderStatus
    offline_mode: bool
    privacy_notice: str = PRIVACY_NOTICE
    hitl_notice: str = HITL_NOTICE
    byok_notice: str = BYOK_NOTICE
    storage_badge: str = STORAGE_BADGE


class CreateEmailAccountRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    display_name: str = Field(min_length=1, max_length=MAX_DISPLAY_NAME)
    email_address: str = Field(min_length=3, max_length=MAX_EMAIL_ADDRESS)
    auth_type: EmailAuthType = EmailAuthType.imap_smtp
    imap_host: str = Field(min_length=1, max_length=MAX_HOST_LENGTH)
    imap_port: int = Field(default=DEFAULT_IMAP_PORT, ge=1, le=65535)
    imap_use_tls: bool = True
    smtp_host: str = Field(min_length=1, max_length=MAX_HOST_LENGTH)
    smtp_port: int = Field(default=DEFAULT_SMTP_PORT, ge=1, le=65535)
    smtp_use_tls: bool = True
    username: str | None = Field(default=None, max_length=MAX_USERNAME_LENGTH)
    password: SecretStr | None = None
    oauth_provider: str | None = Field(default=None, max_length=40)
    oauth_client_id: str | None = Field(default=None, max_length=200)
    oauth_client_secret: SecretStr | None = None
    oauth_access_token: SecretStr | None = None
    oauth_refresh_token: SecretStr | None = None
    oauth_authorize_url: str | None = Field(default=None, max_length=MAX_OAUTH_URL_LENGTH)
    oauth_token_url: str | None = Field(default=None, max_length=MAX_OAUTH_URL_LENGTH)


class UpdateEmailAccountRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    display_name: str | None = Field(default=None, min_length=1, max_length=MAX_DISPLAY_NAME)
    email_address: str | None = Field(default=None, min_length=3, max_length=MAX_EMAIL_ADDRESS)
    imap_host: str | None = Field(default=None, min_length=1, max_length=MAX_HOST_LENGTH)
    imap_port: int | None = Field(default=None, ge=1, le=65535)
    imap_use_tls: bool | None = None
    smtp_host: str | None = Field(default=None, min_length=1, max_length=MAX_HOST_LENGTH)
    smtp_port: int | None = Field(default=None, ge=1, le=65535)
    smtp_use_tls: bool | None = None
    username: str | None = Field(default=None, max_length=MAX_USERNAME_LENGTH)
    password: SecretStr | None = None
    oauth_provider: str | None = Field(default=None, max_length=40)
    oauth_client_id: str | None = Field(default=None, max_length=200)
    oauth_client_secret: SecretStr | None = None
    oauth_access_token: SecretStr | None = None
    oauth_refresh_token: SecretStr | None = None
    oauth_authorize_url: str | None = Field(default=None, max_length=MAX_OAUTH_URL_LENGTH)
    oauth_token_url: str | None = Field(default=None, max_length=MAX_OAUTH_URL_LENGTH)


class SyncEmailRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    explicit_sync: bool = False


class LinkApplicationRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    application_id: str = Field(min_length=1, max_length=80)


class CreateEmailDraftRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    account_id: str = Field(min_length=1, max_length=80)
    to_addresses: str = Field(min_length=3, max_length=MAX_ADDRESS_LIST_LENGTH)
    subject: str = Field(min_length=1, max_length=MAX_SUBJECT_LENGTH)
    body_text: str = Field(min_length=1, max_length=MAX_BODY_LENGTH)
    application_id: str | None = Field(default=None, max_length=80)


class UpdateEmailDraftRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    to_addresses: str | None = Field(default=None, min_length=3, max_length=MAX_ADDRESS_LIST_LENGTH)
    subject: str | None = Field(default=None, min_length=1, max_length=MAX_SUBJECT_LENGTH)
    body_text: str | None = Field(default=None, min_length=1, max_length=MAX_BODY_LENGTH)
    application_id: str | None = Field(default=None, max_length=80)


class ApproveAndSendRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    explicit_confirmation: bool = False


class UpsertCommsProviderRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    api_key: SecretStr | None = None
    api_secret: SecretStr | None = None
    voice_id: str | None = Field(default=None, max_length=80)
    application_id: str | None = Field(default=None, max_length=80)
    private_key: SecretStr | None = None
    virtual_number: str | None = Field(default=None, max_length=20)


class CreateVoiceSessionRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    session_kind: VoiceSessionKind
    language: str = Field(default="es", min_length=2, max_length=8)
    prompt_text: str = Field(min_length=1, max_length=MAX_VOICE_PROMPT_LENGTH)
    explicit_user_authorization: bool = False
