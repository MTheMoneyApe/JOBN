"""HITL email accounts/messages/drafts and optional BYOK voice/comms configs."""

from alembic import op

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "CREATE TABLE email_accounts("
        "id TEXT PRIMARY KEY,"
        "profile_id TEXT NOT NULL,"
        "display_name TEXT NOT NULL,"
        "email_address TEXT NOT NULL,"
        "auth_type TEXT NOT NULL CHECK(auth_type IN ('imap_smtp','oauth2')),"
        "imap_host TEXT NOT NULL,"
        "imap_port INTEGER NOT NULL,"
        "imap_use_tls INTEGER NOT NULL DEFAULT 1 CHECK(imap_use_tls = 1),"
        "smtp_host TEXT NOT NULL,"
        "smtp_port INTEGER NOT NULL,"
        "smtp_use_tls INTEGER NOT NULL DEFAULT 1 CHECK(smtp_use_tls = 1),"
        "username TEXT,"
        "password_secret TEXT,"
        "oauth_provider TEXT,"
        "oauth_client_id TEXT,"
        "oauth_client_secret TEXT,"
        "oauth_access_token TEXT,"
        "oauth_refresh_token TEXT,"
        "oauth_token_expires_at TEXT,"
        "oauth_authorize_url TEXT,"
        "oauth_token_url TEXT,"
        "status TEXT NOT NULL DEFAULT 'configured' CHECK(status IN ("
        "'not_configured','configured','error')),"
        "last_sync_at TEXT,"
        "last_error TEXT,"
        "created_at TEXT NOT NULL,"
        "updated_at TEXT NOT NULL,"
        "FOREIGN KEY(profile_id) REFERENCES profiles(profile_uuid) ON DELETE CASCADE)"
    )
    op.execute(
        "CREATE TABLE email_messages("
        "id TEXT PRIMARY KEY,"
        "account_id TEXT NOT NULL,"
        "profile_id TEXT NOT NULL,"
        "message_uid TEXT NOT NULL,"
        "thread_key TEXT,"
        "from_address TEXT NOT NULL,"
        "to_addresses TEXT NOT NULL DEFAULT '',"
        "subject TEXT NOT NULL DEFAULT '',"
        "body_text TEXT NOT NULL DEFAULT '',"
        "received_at TEXT,"
        "application_id TEXT,"
        "suggested_application_id TEXT,"
        "suggestion_reason TEXT,"
        "created_at TEXT NOT NULL,"
        "FOREIGN KEY(account_id) REFERENCES email_accounts(id) ON DELETE CASCADE,"
        "FOREIGN KEY(profile_id) REFERENCES profiles(profile_uuid) ON DELETE CASCADE,"
        "FOREIGN KEY(application_id) REFERENCES applications(id) ON DELETE SET NULL,"
        "FOREIGN KEY(suggested_application_id) REFERENCES applications(id) ON DELETE SET NULL,"
        "UNIQUE(account_id, message_uid))"
    )
    op.execute(
        "CREATE TABLE email_drafts("
        "id TEXT PRIMARY KEY,"
        "profile_id TEXT NOT NULL,"
        "account_id TEXT NOT NULL,"
        "application_id TEXT,"
        "to_addresses TEXT NOT NULL,"
        "subject TEXT NOT NULL,"
        "body_text TEXT NOT NULL,"
        "status TEXT NOT NULL DEFAULT 'draft' CHECK(status IN ("
        "'draft','approved','sent','failed','canceled')),"
        "approved_at TEXT,"
        "sent_at TEXT,"
        "last_error TEXT,"
        "created_at TEXT NOT NULL,"
        "updated_at TEXT NOT NULL,"
        "FOREIGN KEY(profile_id) REFERENCES profiles(profile_uuid) ON DELETE CASCADE,"
        "FOREIGN KEY(account_id) REFERENCES email_accounts(id) ON DELETE CASCADE,"
        "FOREIGN KEY(application_id) REFERENCES applications(id) ON DELETE SET NULL)"
    )
    op.execute(
        "CREATE TABLE comms_provider_configs("
        "id TEXT PRIMARY KEY,"
        "profile_id TEXT NOT NULL,"
        "provider TEXT NOT NULL CHECK(provider IN ('elevenlabs','vonage')),"
        "api_key_secret TEXT,"
        "api_secret TEXT,"
        "voice_id TEXT,"
        "application_id TEXT,"
        "private_key_secret TEXT,"
        "virtual_number TEXT,"
        "status TEXT NOT NULL DEFAULT 'not_configured' CHECK(status IN ("
        "'not_configured','configured','error')),"
        "last_checked_at TEXT,"
        "last_error TEXT,"
        "created_at TEXT NOT NULL,"
        "updated_at TEXT NOT NULL,"
        "FOREIGN KEY(profile_id) REFERENCES profiles(profile_uuid) ON DELETE CASCADE,"
        "UNIQUE(profile_id, provider))"
    )
    op.execute(
        "CREATE TABLE voice_sessions("
        "id TEXT PRIMARY KEY,"
        "profile_id TEXT NOT NULL,"
        "provider TEXT NOT NULL CHECK(provider IN ('elevenlabs','vonage','offline')),"
        "session_kind TEXT NOT NULL CHECK(session_kind IN ("
        "'interview_prep','tts','voice_alert_prep','sms_alert_prep')),"
        "language TEXT NOT NULL DEFAULT 'es',"
        "prompt_text TEXT NOT NULL,"
        "transcript TEXT NOT NULL,"
        "fallback_mode TEXT NOT NULL CHECK(fallback_mode IN ('offline_text','provider')),"
        "status TEXT NOT NULL CHECK(status IN ('completed','failed')),"
        "audio_available INTEGER NOT NULL DEFAULT 0 CHECK(audio_available IN (0,1)),"
        "created_at TEXT NOT NULL,"
        "FOREIGN KEY(profile_id) REFERENCES profiles(profile_uuid) ON DELETE CASCADE)"
    )
    op.execute(
        "CREATE INDEX ix_email_accounts_profile "
        "ON email_accounts(profile_id, updated_at DESC)"
    )
    op.execute(
        "CREATE INDEX ix_email_messages_profile "
        "ON email_messages(profile_id, received_at DESC)"
    )
    op.execute(
        "CREATE INDEX ix_email_drafts_profile "
        "ON email_drafts(profile_id, updated_at DESC)"
    )
    op.execute(
        "CREATE INDEX ix_comms_provider_configs_profile "
        "ON comms_provider_configs(profile_id, provider)"
    )
    op.execute(
        "CREATE INDEX ix_voice_sessions_profile "
        "ON voice_sessions(profile_id, created_at DESC)"
    )
    op.execute("INSERT OR IGNORE INTO schema_migrations(version) VALUES(11)")


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_voice_sessions_profile")
    op.execute("DROP INDEX IF EXISTS ix_comms_provider_configs_profile")
    op.execute("DROP INDEX IF EXISTS ix_email_drafts_profile")
    op.execute("DROP INDEX IF EXISTS ix_email_messages_profile")
    op.execute("DROP INDEX IF EXISTS ix_email_accounts_profile")
    op.execute("DROP TABLE IF EXISTS voice_sessions")
    op.execute("DROP TABLE IF EXISTS comms_provider_configs")
    op.execute("DROP TABLE IF EXISTS email_drafts")
    op.execute("DROP TABLE IF EXISTS email_messages")
    op.execute("DROP TABLE IF EXISTS email_accounts")
    op.execute("DELETE FROM schema_migrations WHERE version=11")
