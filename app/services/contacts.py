from __future__ import annotations

from email.utils import formataddr

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import EmailSender
from app.services.mail import clean_email, valid_email


class ContactError(Exception):
    pass


def validate_contact(name: str, email: str) -> tuple[str, str]:
    clean_name = name.strip()
    if len(clean_name) > 200:
        raise ContactError("Name cannot exceed 200 characters")
    if "\r" in clean_name or "\n" in clean_name:
        raise ContactError("Name cannot contain line breaks")
    clean_address = clean_email(email or "")
    if not valid_email(clean_address):
        raise ContactError("Invalid email address")
    return clean_name, clean_address


def format_sender(sender: EmailSender) -> str:
    return formataddr((sender.name, sender.email)) if sender.name else sender.email


async def get_default_sender(session: AsyncSession) -> EmailSender | None:
    sender = await session.scalar(
        select(EmailSender)
        .where(EmailSender.is_default.is_(True))
        .order_by(EmailSender.id)
        .limit(1)
    )
    if sender is not None:
        return sender
    return await session.scalar(
        select(EmailSender).order_by(EmailSender.id).limit(1)
    )
