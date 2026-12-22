from __future__ import annotations

import re
import smtplib
import ssl
from dataclasses import dataclass
from email.message import EmailMessage

import anyio
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import EmailSmtpSettings
from app.services.mx import deliver_mx

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
SMTP_SECURITY_MODES = ("starttls", "ssl", "none")
DEFAULT_SMTP_PORT = 587


class MailUnavailable(Exception):
    def __init__(self, missing: list[str]):
        self.missing = missing
        super().__init__("Mail is not configured: " + ", ".join(missing))


class MailSendError(Exception):
    pass


class MailSettingsError(Exception):
    pass


@dataclass(frozen=True)
class SmtpConfig:
    host: str = ""
    port: int = DEFAULT_SMTP_PORT
    security: str = "starttls"
    username: str = ""
    password: str = ""
    direct_mx: bool = False


def clean_email(value: str) -> str:
    return value.strip().lower()


def valid_email(value: str) -> bool:
    return bool(value and len(value) <= 512 and _EMAIL_RE.match(value))


def validate_subject(value: str) -> str | None:
    value = value.strip()
    if not value:
        return "Subject cannot be empty"
    if len(value) > 300:
        return "Subject cannot exceed 300 characters"
    if "\r" in value or "\n" in value:
        return "Subject cannot contain line breaks"
    return None


def config_from_row(row: EmailSmtpSettings | None) -> SmtpConfig:
    if row is None:
        return SmtpConfig()
    if row.direct_mx:
        return SmtpConfig(direct_mx=True)
    return SmtpConfig(
        host=row.host,
        port=row.port,
        security=row.security,
        username=row.username,
        password=row.password,
    )


async def load_smtp_config(session: AsyncSession) -> SmtpConfig:
    return config_from_row(await session.get(EmailSmtpSettings, 1))


def missing_smtp_settings(config: SmtpConfig) -> list[str]:
    if config.direct_mx:
        return []
    missing: list[str] = []
    if not config.host:
        missing.append("SMTP host")
    if not 1 <= config.port <= 65535:
        missing.append("SMTP port")
    if config.security not in SMTP_SECURITY_MODES:
        missing.append("security mode")
    return missing


def validate_smtp_settings(
    *,
    host: str,
    port: str,
    security: str,
    username: str,
    password: str,
    clear_password: bool = False,
    existing_password: str = "",
) -> SmtpConfig:
    clean_host = host.strip()
    if not clean_host:
        raise MailSettingsError("SMTP host is required")
    if len(clean_host) > 255 or any(char.isspace() for char in clean_host):
        raise MailSettingsError("SMTP host cannot contain spaces or exceed 255 characters")

    try:
        clean_port = int(port.strip())
    except (ValueError, AttributeError):
        raise MailSettingsError("SMTP port must be an integer between 1 and 65535") from None
    if not 1 <= clean_port <= 65535:
        raise MailSettingsError("SMTP port must be an integer between 1 and 65535")

    clean_security = security.strip().lower()
    if clean_security not in SMTP_SECURITY_MODES:
        raise MailSettingsError("Security mode must be starttls, ssl, or none")

    clean_username = username.strip()
    if len(clean_username) > 512 or "\r" in clean_username or "\n" in clean_username:
        raise MailSettingsError("SMTP username cannot contain line breaks or exceed 512 characters")

    if len(password) > 512 or "\r" in password or "\n" in password:
        raise MailSettingsError("SMTP password cannot contain line breaks or exceed 512 characters")

    if not clean_username:
        clean_password = ""
    elif password:
        clean_password = password
    elif clear_password:
        clean_password = ""
    else:
        clean_password = existing_password

    return SmtpConfig(
        host=clean_host,
        port=clean_port,
        security=clean_security,
        username=clean_username,
        password=clean_password,
    )


class SmtpMailer:
    def _send_sync(
        self,
        *,
        config: SmtpConfig,
        sender: str,
        recipient: str,
        subject: str,
        body: str,
        attachment: bytes,
        filename: str,
    ) -> None:
        message = EmailMessage()
        message["Subject"] = subject
        message["From"] = sender
        message["To"] = recipient
        message.set_content(body)
        message.add_attachment(
            attachment,
            maintype="text",
            subtype="html",
            filename=filename,
        )

        context = ssl.create_default_context()
        try:
            if config.direct_mx:
                return deliver_mx(message, recipient, context)
            if config.security == "ssl":
                client = smtplib.SMTP_SSL(
                    config.host, config.port, timeout=20, context=context
                )
            else:
                client = smtplib.SMTP(config.host, config.port, timeout=20)
            with client:
                if config.security == "starttls":
                    client.ehlo()
                    client.starttls(context=context)
                    client.ehlo()
                if config.username:
                    client.login(config.username, config.password)
                client.send_message(message)
        except Exception as exc:  # smtplib raises several unrelated types
            raise MailSendError(f"{type(exc).__name__}: {exc}") from exc

    async def send(
        self,
        *,
        config: SmtpConfig,
        sender: str,
        recipient: str,
        subject: str,
        body: str,
        attachment: bytes,
        filename: str,
    ) -> None:
        missing = missing_smtp_settings(config)
        if missing:
            raise MailUnavailable(missing)
        await anyio.to_thread.run_sync(
            lambda: self._send_sync(
                config=config,
                sender=sender,
                recipient=recipient,
                subject=subject,
                body=body,
                attachment=attachment,
                filename=filename,
            )
        )
