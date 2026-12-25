"""Mockable IMAP/SMTP and OAuth2 adapters with TLS enforcement for MISSION-18."""

from __future__ import annotations

import email
import imaplib
import smtplib
import ssl
from dataclasses import dataclass
from email.header import decode_header, make_header
from email.message import EmailMessage
from typing import Protocol

import httpx

from .communications_models import MAX_BODY_LENGTH, MAX_SUBJECT_LENGTH, SYNC_MESSAGE_LIMIT
from .communications_sanitize import (
    CommunicationsTransportError,
    CommunicationsValidationError,
    sanitize_untrusted_email_text,
    validate_mail_host,
    validate_oauth_https_url,
    validate_tls_required,
)

IMAP_TIMEOUT_SECONDS = 15
SMTP_TIMEOUT_SECONDS = 15
OAUTH_TIMEOUT_SECONDS = 10


@dataclass(frozen=True)
class InboundMail:
    message_uid: str
    thread_key: str | None
    from_address: str
    to_addresses: str
    subject: str
    body_text: str
    received_at: str | None


@dataclass(frozen=True)
class MailAccountSecrets:
    username: str | None
    password: str | None
    access_token: str | None


@dataclass(frozen=True)
class MailAccountEndpoint:
    imap_host: str
    imap_port: int
    smtp_host: str
    smtp_port: int
    email_address: str
    imap_use_tls: bool = True
    smtp_use_tls: bool = True


class EmailTransport(Protocol):
    def fetch_inbox(
        self,
        endpoint: MailAccountEndpoint,
        secrets: MailAccountSecrets,
        *,
        limit: int = SYNC_MESSAGE_LIMIT,
    ) -> list[InboundMail]: ...

    def send_message(
        self,
        endpoint: MailAccountEndpoint,
        secrets: MailAccountSecrets,
        *,
        to_addresses: str,
        subject: str,
        body_text: str,
    ) -> None: ...


class OAuthTokenAdapter(Protocol):
    def refresh_access_token(
        self,
        *,
        token_url: str,
        client_id: str,
        client_secret: str | None,
        refresh_token: str,
    ) -> dict[str, str]: ...


def _decode_header_value(value: str | None) -> str:
    if not value:
        return ""
    try:
        return str(make_header(decode_header(value)))
    except (LookupError, UnicodeError, ValueError):
        return value


def _extract_text(message: email.message.Message) -> str:
    if message.is_multipart():
        plain_parts: list[str] = []
        html_parts: list[str] = []
        for part in message.walk():
            content_type = part.get_content_type()
            disposition = str(part.get("Content-Disposition") or "")
            if "attachment" in disposition.lower():
                continue
            payload = part.get_payload(decode=True)
            if payload is None:
                continue
            charset = part.get_content_charset() or "utf-8"
            try:
                decoded = payload.decode(charset, errors="replace")
            except LookupError:
                decoded = payload.decode("utf-8", errors="replace")
            if content_type == "text/plain":
                plain_parts.append(decoded)
            elif content_type == "text/html":
                html_parts.append(decoded)
        if plain_parts:
            return "\n".join(plain_parts)
        return "\n".join(html_parts)
    payload = message.get_payload(decode=True)
    if payload is None:
        raw = message.get_payload()
        return raw if isinstance(raw, str) else ""
    charset = message.get_content_charset() or "utf-8"
    try:
        return payload.decode(charset, errors="replace")
    except LookupError:
        return payload.decode("utf-8", errors="replace")


class ImapSmtpTransport:
    """Live IMAP/SMTP transport. TLS is mandatory; errors are sanitized."""

    def fetch_inbox(
        self,
        endpoint: MailAccountEndpoint,
        secrets: MailAccountSecrets,
        *,
        limit: int = SYNC_MESSAGE_LIMIT,
    ) -> list[InboundMail]:
        validate_tls_required(endpoint.imap_use_tls, field="imap_use_tls")
        host = validate_mail_host(endpoint.imap_host, field="imap_host")
        context = ssl.create_default_context()
        try:
            client = imaplib.IMAP4_SSL(
                host,
                endpoint.imap_port,
                ssl_context=context,
                timeout=IMAP_TIMEOUT_SECONDS,
            )
        except Exception as exc:
            raise CommunicationsTransportError(
                "IMAP connection failed.",
                code="imap_connect_failed",
            ) from exc
        try:
            self._authenticate_imap(client, secrets)
            typ, _ = client.select("INBOX", readonly=True)
            if typ != "OK":
                raise CommunicationsTransportError("IMAP inbox is unavailable.", code="imap_select_failed")
            typ, data = client.uid("search", None, "ALL")
            if typ != "OK" or not data or data[0] is None:
                return []
            uids = [item for item in data[0].split() if item][-limit:]
            messages: list[InboundMail] = []
            for uid in reversed(uids):
                typ, fetched = client.uid("fetch", uid, "(RFC822)")
                if typ != "OK" or not fetched:
                    continue
                raw = None
                for item in fetched:
                    if isinstance(item, tuple) and len(item) >= 2:
                        raw = item[1]
                        break
                if not isinstance(raw, (bytes, bytearray)):
                    continue
                parsed = email.message_from_bytes(bytes(raw))
                uid_text = uid.decode("ascii", errors="replace") if isinstance(uid, bytes) else str(uid)
                messages.append(
                    InboundMail(
                        message_uid=uid_text,
                        thread_key=_decode_header_value(parsed.get("Message-ID")) or uid_text,
                        from_address=sanitize_untrusted_email_text(
                            _decode_header_value(parsed.get("From")),
                            max_length=254,
                        )
                        or "unknown",
                        to_addresses=sanitize_untrusted_email_text(
                            _decode_header_value(parsed.get("To")),
                            max_length=1000,
                        ),
                        subject=sanitize_untrusted_email_text(
                            _decode_header_value(parsed.get("Subject")),
                            max_length=MAX_SUBJECT_LENGTH,
                        )
                        or "(sin asunto)",
                        body_text=sanitize_untrusted_email_text(
                            _extract_text(parsed),
                            max_length=MAX_BODY_LENGTH,
                        ),
                        received_at=_decode_header_value(parsed.get("Date")) or None,
                    )
                )
            return messages
        except CommunicationsTransportError:
            raise
        except Exception as exc:
            raise CommunicationsTransportError("IMAP sync failed.", code="imap_sync_failed") from exc
        finally:
            try:
                client.logout()
            except (imaplib.IMAP4.error, OSError):
                client.shutdown()

    def send_message(
        self,
        endpoint: MailAccountEndpoint,
        secrets: MailAccountSecrets,
        *,
        to_addresses: str,
        subject: str,
        body_text: str,
    ) -> None:
        validate_tls_required(endpoint.smtp_use_tls, field="smtp_use_tls")
        host = validate_mail_host(endpoint.smtp_host, field="smtp_host")
        message = EmailMessage()
        message["From"] = endpoint.email_address
        message["To"] = to_addresses
        message["Subject"] = subject
        message.set_content(body_text)
        context = ssl.create_default_context()
        try:
            if endpoint.smtp_port == 465:
                smtp: smtplib.SMTP = smtplib.SMTP_SSL(
                    host,
                    endpoint.smtp_port,
                    timeout=SMTP_TIMEOUT_SECONDS,
                    context=context,
                )
            else:
                smtp = smtplib.SMTP(host, endpoint.smtp_port, timeout=SMTP_TIMEOUT_SECONDS)
                smtp.ehlo()
                smtp.starttls(context=context)
                smtp.ehlo()
            try:
                self._authenticate_smtp(smtp, secrets)
                smtp.send_message(message)
            finally:
                try:
                    smtp.quit()
                except (smtplib.SMTPException, OSError):
                    smtp.close()
        except CommunicationsTransportError:
            raise
        except Exception as exc:
            raise CommunicationsTransportError("SMTP send failed.", code="smtp_send_failed") from exc

    def _authenticate_imap(self, client: imaplib.IMAP4_SSL, secrets: MailAccountSecrets) -> None:
        if secrets.access_token:
            auth = f"user={secrets.username or ''}\x01auth=Bearer {secrets.access_token}\x01\x01"
            client.authenticate("XOAUTH2", lambda _: auth.encode("utf-8"))
            return
        if not secrets.username or not secrets.password:
            raise CommunicationsTransportError("IMAP credentials are missing.", code="imap_auth_missing")
        client.login(secrets.username, secrets.password)

    def _authenticate_smtp(self, client: smtplib.SMTP, secrets: MailAccountSecrets) -> None:
        if secrets.access_token:
            auth = f"user={secrets.username or ''}\x01auth=Bearer {secrets.access_token}\x01\x01"
            client.auth("XOAUTH2", lambda _: auth)
            return
        if not secrets.username or not secrets.password:
            raise CommunicationsTransportError("SMTP credentials are missing.", code="smtp_auth_missing")
        client.login(secrets.username, secrets.password)


class HttpOAuthTokenAdapter:
    """OAuth2 refresh adapter. HTTPS-only, no redirects, sanitized errors."""

    def __init__(self, transport: httpx.BaseTransport | None = None) -> None:
        self._transport = transport

    def refresh_access_token(
        self,
        *,
        token_url: str,
        client_id: str,
        client_secret: str | None,
        refresh_token: str,
    ) -> dict[str, str]:
        url = validate_oauth_https_url(token_url, field="oauth_token_url")
        if not url:
            raise CommunicationsValidationError("oauth_token_url is required.")
        payload = {
            "grant_type": "refresh_token",
            "refresh_token": refresh_token,
            "client_id": client_id,
        }
        if client_secret:
            payload["client_secret"] = client_secret
        try:
            with httpx.Client(
                transport=self._transport,
                timeout=OAUTH_TIMEOUT_SECONDS,
                follow_redirects=False,
            ) as client:
                response = client.post(url, data=payload)
        except Exception as exc:
            raise CommunicationsTransportError(
                "OAuth token refresh failed.",
                code="oauth_refresh_failed",
            ) from exc
        if response.status_code >= 400:
            raise CommunicationsTransportError(
                "OAuth token refresh was rejected.",
                code="oauth_refresh_rejected",
            )
        try:
            body = response.json()
        except Exception as exc:
            raise CommunicationsTransportError(
                "OAuth token response was invalid.",
                code="oauth_refresh_invalid",
            ) from exc
        access = body.get("access_token") if isinstance(body, dict) else None
        if not isinstance(access, str) or not access.strip():
            raise CommunicationsTransportError(
                "OAuth token response was invalid.",
                code="oauth_refresh_invalid",
            )
        result = {"access_token": access.strip()}
        refresh = body.get("refresh_token")
        if isinstance(refresh, str) and refresh.strip():
            result["refresh_token"] = refresh.strip()
        expires = body.get("expires_in")
        if isinstance(expires, int):
            result["expires_in"] = str(expires)
        return result
