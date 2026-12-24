from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import RedirectResponse, Response
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import require_user
from app.db import get_session
from app.models import EmailRecipient, EmailSender, EmailSmtpSettings, utcnow
from app.services.contacts import ContactError, validate_contact
from app.services.mail import (
    DEFAULT_SMTP_PORT,
    SMTP_SECURITY_MODES,
    MailSettingsError,
    config_from_row,
    missing_smtp_settings,
    validate_smtp_settings,
)
from app.templating import templates

router = APIRouter(dependencies=[Depends(require_user)])

_NOTICES = {
    "smtp_saved": ("success", "SMTP settings saved."),
    "sender_added": ("success", "Sender added."),
    "sender_updated": ("success", "Sender updated."),
    "sender_deleted": ("success", "Sender deleted."),
    "sender_default": ("success", "Default sender updated."),
    "recipient_added": ("success", "Recipient added."),
    "recipient_updated": ("success", "Recipient updated."),
    "recipient_deleted": ("success", "Recipient deleted."),
    "recipient_default": ("success", "Default recipient updated."),
}


def _is_htmx(request: Request) -> bool:
    return request.headers.get("HX-Request", "").lower() == "true"


def _redirect(request: Request, url: str) -> Response:
    if _is_htmx(request):
        return Response(status_code=200, headers={"HX-Redirect": url})
    return RedirectResponse(url, status_code=303)


async def _smtp_view(
    session: AsyncSession,
    *,
    override: dict | None = None,
) -> dict:
    row = await session.get(EmailSmtpSettings, 1)
    view = {
        "direct_mx": bool(row and row.direct_mx),
        "configured": row is not None,
        "host": row.host if row else "",
        "port": row.port if row else DEFAULT_SMTP_PORT,
        "security": row.security if row else "starttls",
        "security_modes": SMTP_SECURITY_MODES,
        "username": row.username if row else "",
        "has_password": bool(row and row.password),
        "missing": missing_smtp_settings(config_from_row(row)),
    }
    if override:
        view.update(override)
    return view


async def _smtp_modal(
    request: Request,
    session: AsyncSession,
    *,
    error: str | None = None,
    override: dict | None = None,
):
    smtp = await _smtp_view(session, override=override)
    return templates.TemplateResponse(
        request,
        "partials/email_smtp_modal.html",
        {"smtp": smtp, "error": error},
    )


def _contact_modal(
    request: Request,
    *,
    kind: str,
    action: str,
    name: str = "",
    email: str = "",
    make_default: bool = False,
    is_edit: bool = False,
    error: str | None = None,
):
    if kind == "sender":
        title = "Sender Configuration"
        subtitle = (
            "Update this sender's display name and address."
            if is_edit
            else "Add a sender address. Reports are sent from the default sender."
        )
    else:
        title = "Recipient Configuration"
        subtitle = (
            "Update this recipient's display name and address."
            if is_edit
            else "Add a recipient address to choose from when sending a report."
        )
    if kind == "sender":
        default_label = "Set as default sender"
        default_hint = "Reports are sent from the default sender. Selecting this replaces the current default."
    else:
        default_label = "Set as default recipient"
        default_hint = "The default recipient is preselected when sending a report. Selecting this replaces the current default."
    return templates.TemplateResponse(
        request,
        "partials/email_contact_modal.html",
        {
            "kind": kind,
            "title": title,
            "subtitle": subtitle,
            "action": action,
            "name_value": name,
            "email_value": email,
            "make_default": make_default,
            "default_label": default_label,
            "default_hint": default_hint,
            "is_edit": is_edit,
            "error": error,
        },
    )


async def _render_page(
    request: Request,
    session: AsyncSession,
    *,
    notice: tuple[str, str] | None = None,
    smtp_override: dict | None = None,
):
    senders = (
        await session.scalars(
            select(EmailSender).order_by(EmailSender.is_default.desc(), EmailSender.id)
        )
    ).all()
    recipients = (
        await session.scalars(
            select(EmailRecipient).order_by(
                EmailRecipient.is_default.desc(),
                EmailRecipient.name,
                EmailRecipient.email,
                EmailRecipient.id,
            )
        )
    ).all()
    if notice is None:
        notice = _NOTICES.get(request.query_params.get("notice") or "")
    return templates.TemplateResponse(
        request,
        "email/manage.html",
        {
            "smtp": await _smtp_view(session, override=smtp_override),
            "senders": senders,
            "recipients": recipients,
            "notice": notice,
        },
    )


async def _email_error(
    request: Request,
    session: AsyncSession,
    message: str,
):
    await session.rollback()
    return await _render_page(request, session, notice=("error", message))


@router.get("/email")
async def email_page(
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
):
    return await _render_page(request, session)


@router.get("/email/smtp/modal")
async def smtp_modal(
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
):
    return await _smtp_modal(request, session)


@router.post("/email/smtp")
async def smtp_update(
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
    direct_mx: Annotated[bool, Form()] = False,
    host: Annotated[str, Form()] = "",
    port: Annotated[str, Form()] = str(DEFAULT_SMTP_PORT),
    security: Annotated[str, Form()] = "starttls",
    username: Annotated[str, Form()] = "",
    password: Annotated[str, Form()] = "",
    clear_password: Annotated[str, Form()] = "",
):
    row = await session.get(EmailSmtpSettings, 1)
    if direct_mx:
        if row is None:
            row = EmailSmtpSettings(id=1)
            session.add(row)
        row.direct_mx = True
        row.updated_at = utcnow()
        await session.commit()
        return _redirect(request, "/email?notice=smtp_saved")
    existing_password = row.password if row is not None else ""
    override = {
        "direct_mx": False,
        "configured": row is not None,
        "host": host.strip(),
        "port": port.strip(),
        "security": security.strip().lower(),
        "username": username.strip(),
        "has_password": bool(existing_password),
        "missing": missing_smtp_settings(
            config_from_row(row)
        )
        if row is not None
        else ["SMTP host"],
    }
    try:
        config = validate_smtp_settings(
            host=host,
            port=port,
            security=security,
            username=username,
            password=password,
            clear_password=bool(clear_password),
            existing_password=existing_password,
        )
    except MailSettingsError as exc:
        if _is_htmx(request):
            await session.rollback()
            return await _smtp_modal(
                request,
                session,
                error=str(exc),
                override=override,
            )
        return await _render_page(
            request,
            session,
            notice=("error", str(exc)),
            smtp_override=override,
        )
    if row is None:
        row = EmailSmtpSettings(id=1)
        session.add(row)
    row.direct_mx = False
    row.host = config.host
    row.port = config.port
    row.security = config.security
    row.username = config.username
    row.password = config.password
    row.updated_at = utcnow()
    await session.commit()
    return _redirect(request, "/email?notice=smtp_saved")


@router.get("/email/senders/modal")
async def sender_modal_new(request: Request):
    return _contact_modal(
        request,
        kind="sender",
        action="/email/senders",
        make_default=True,
    )


@router.get("/email/senders/{sender_id}/modal")
async def sender_modal_edit(
    request: Request,
    sender_id: int,
    session: Annotated[AsyncSession, Depends(get_session)],
):
    sender = await session.get(EmailSender, sender_id)
    if sender is None:
        raise HTTPException(status_code=404, detail="Sender not found")
    return _contact_modal(
        request,
        kind="sender",
        action=f"/email/senders/{sender.id}",
        name=sender.name,
        email=sender.email,
        make_default=sender.is_default,
        is_edit=True,
    )


@router.post("/email/senders")
async def sender_create(
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
    name: Annotated[str, Form()] = "",
    email: Annotated[str, Form()] = "",
    make_default: Annotated[str, Form()] = "",
):
    modal = {
        "kind": "sender",
        "action": "/email/senders",
        "name": name,
        "email": email,
        "make_default": bool(make_default),
    }

    async def fail(message: str):
        if _is_htmx(request):
            await session.rollback()
            return _contact_modal(request, error=message, **modal)
        return await _email_error(request, session, message)

    try:
        clean_name, clean_email = validate_contact(name, email)
    except ContactError as exc:
        return await fail(str(exc))
    existing = await session.scalar(
        select(EmailSender).where(EmailSender.email == clean_email)
    )
    if existing is not None:
        return await fail("A sender with this email address already exists")
    count = await session.scalar(select(func.count()).select_from(EmailSender)) or 0
    is_default = bool(make_default) or count == 0
    if is_default:
        await session.execute(update(EmailSender).values(is_default=False))
    now = utcnow()
    session.add(
        EmailSender(
            name=clean_name,
            email=clean_email,
            is_default=is_default,
            created_at=now,
            updated_at=now,
        )
    )
    try:
        await session.commit()
    except IntegrityError:
        return await fail("A sender with this email address already exists")
    return _redirect(request, "/email?notice=sender_added")


@router.post("/email/senders/{sender_id}")
async def sender_update(
    request: Request,
    sender_id: int,
    session: Annotated[AsyncSession, Depends(get_session)],
    name: Annotated[str, Form()] = "",
    email: Annotated[str, Form()] = "",
    make_default: Annotated[str, Form()] = "",
):
    sender = await session.get(EmailSender, sender_id)
    if sender is None:
        raise HTTPException(status_code=404, detail="Sender not found")
    modal = {
        "kind": "sender",
        "action": f"/email/senders/{sender_id}",
        "name": name,
        "email": email,
        "make_default": bool(make_default) or sender.is_default,
        "is_edit": True,
    }

    async def fail(message: str):
        if _is_htmx(request):
            await session.rollback()
            return _contact_modal(request, error=message, **modal)
        return await _email_error(request, session, message)

    try:
        clean_name, clean_email = validate_contact(name, email)
    except ContactError as exc:
        return await fail(str(exc))
    duplicate = await session.scalar(
        select(EmailSender).where(
            EmailSender.email == clean_email, EmailSender.id != sender_id
        )
    )
    if duplicate is not None:
        return await fail("A sender with this email address already exists")
    sender.name = clean_name
    sender.email = clean_email
    if make_default and not sender.is_default:
        await session.execute(update(EmailSender).values(is_default=False))
        sender.is_default = True
    sender.updated_at = utcnow()
    try:
        await session.commit()
    except IntegrityError:
        return await fail("A sender with this email address already exists")
    return _redirect(request, "/email?notice=sender_updated")


@router.post("/email/senders/{sender_id}/default")
async def sender_set_default(
    request: Request,
    sender_id: int,
    session: Annotated[AsyncSession, Depends(get_session)],
):
    sender = await session.get(EmailSender, sender_id)
    if sender is None:
        raise HTTPException(status_code=404, detail="Sender not found")
    await session.execute(update(EmailSender).values(is_default=False))
    sender.is_default = True
    sender.updated_at = utcnow()
    await session.commit()
    return RedirectResponse("/email?notice=sender_default", status_code=303)


@router.post("/email/senders/{sender_id}/delete")
async def sender_delete(
    request: Request,
    sender_id: int,
    session: Annotated[AsyncSession, Depends(get_session)],
):
    sender = await session.get(EmailSender, sender_id)
    if sender is None:
        raise HTTPException(status_code=404, detail="Sender not found")
    was_default = sender.is_default
    await session.delete(sender)
    await session.flush()
    if was_default:
        replacement = await session.scalar(
            select(EmailSender)
            .where(EmailSender.id != sender_id)
            .order_by(EmailSender.id)
            .limit(1)
        )
        if replacement is not None:
            replacement.is_default = True
            replacement.updated_at = utcnow()
    await session.commit()
    return RedirectResponse("/email?notice=sender_deleted", status_code=303)


@router.get("/email/recipients/modal")
async def recipient_modal_new(request: Request):
    return _contact_modal(
        request,
        kind="recipient",
        action="/email/recipients",
        make_default=True,
    )


@router.get("/email/recipients/{recipient_id}/modal")
async def recipient_modal_edit(
    request: Request,
    recipient_id: int,
    session: Annotated[AsyncSession, Depends(get_session)],
):
    recipient = await session.get(EmailRecipient, recipient_id)
    if recipient is None:
        raise HTTPException(status_code=404, detail="Recipient not found")
    return _contact_modal(
        request,
        kind="recipient",
        action=f"/email/recipients/{recipient.id}",
        name=recipient.name,
        email=recipient.email,
        make_default=recipient.is_default,
        is_edit=True,
    )


@router.post("/email/recipients")
async def recipient_create(
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
    name: Annotated[str, Form()] = "",
    email: Annotated[str, Form()] = "",
    make_default: Annotated[str, Form()] = "",
):
    modal = {
        "kind": "recipient",
        "action": "/email/recipients",
        "name": name,
        "email": email,
        "make_default": bool(make_default),
    }

    async def fail(message: str):
        if _is_htmx(request):
            await session.rollback()
            return _contact_modal(request, error=message, **modal)
        return await _email_error(request, session, message)

    try:
        clean_name, clean_email = validate_contact(name, email)
    except ContactError as exc:
        return await fail(str(exc))
    existing = await session.scalar(
        select(EmailRecipient).where(EmailRecipient.email == clean_email)
    )
    if existing is not None:
        return await fail("A recipient with this email address already exists")
    count = await session.scalar(select(func.count()).select_from(EmailRecipient)) or 0
    is_default = bool(make_default) or count == 0
    if is_default:
        await session.execute(update(EmailRecipient).values(is_default=False))
    now = utcnow()
    session.add(
        EmailRecipient(
            name=clean_name,
            email=clean_email,
            is_default=is_default,
            created_at=now,
            updated_at=now,
        )
    )
    try:
        await session.commit()
    except IntegrityError:
        return await fail("A recipient with this email address already exists")
    return _redirect(request, "/email?notice=recipient_added")


@router.post("/email/recipients/{recipient_id}")
async def recipient_update(
    request: Request,
    recipient_id: int,
    session: Annotated[AsyncSession, Depends(get_session)],
    name: Annotated[str, Form()] = "",
    email: Annotated[str, Form()] = "",
    make_default: Annotated[str, Form()] = "",
):
    recipient = await session.get(EmailRecipient, recipient_id)
    if recipient is None:
        raise HTTPException(status_code=404, detail="Recipient not found")
    modal = {
        "kind": "recipient",
        "action": f"/email/recipients/{recipient_id}",
        "name": name,
        "email": email,
        "make_default": bool(make_default) or recipient.is_default,
        "is_edit": True,
    }

    async def fail(message: str):
        if _is_htmx(request):
            await session.rollback()
            return _contact_modal(request, error=message, **modal)
        return await _email_error(request, session, message)

    try:
        clean_name, clean_email = validate_contact(name, email)
    except ContactError as exc:
        return await fail(str(exc))
    duplicate = await session.scalar(
        select(EmailRecipient).where(
            EmailRecipient.email == clean_email, EmailRecipient.id != recipient_id
        )
    )
    if duplicate is not None:
        return await fail("A recipient with this email address already exists")
    recipient.name = clean_name
    recipient.email = clean_email
    if make_default and not recipient.is_default:
        await session.execute(update(EmailRecipient).values(is_default=False))
        recipient.is_default = True
    recipient.updated_at = utcnow()
    try:
        await session.commit()
    except IntegrityError:
        return await fail("A recipient with this email address already exists")
    return _redirect(request, "/email?notice=recipient_updated")


@router.post("/email/recipients/{recipient_id}/default")
async def recipient_set_default(
    request: Request,
    recipient_id: int,
    session: Annotated[AsyncSession, Depends(get_session)],
):
    recipient = await session.get(EmailRecipient, recipient_id)
    if recipient is None:
        raise HTTPException(status_code=404, detail="Recipient not found")
    await session.execute(update(EmailRecipient).values(is_default=False))
    recipient.is_default = True
    recipient.updated_at = utcnow()
    await session.commit()
    return RedirectResponse("/email?notice=recipient_default", status_code=303)


@router.post("/email/recipients/{recipient_id}/delete")
async def recipient_delete(
    request: Request,
    recipient_id: int,
    session: Annotated[AsyncSession, Depends(get_session)],
):
    recipient = await session.get(EmailRecipient, recipient_id)
    if recipient is None:
        raise HTTPException(status_code=404, detail="Recipient not found")
    was_default = recipient.is_default
    await session.delete(recipient)
    await session.flush()
    if was_default:
        replacement = await session.scalar(
            select(EmailRecipient)
            .where(EmailRecipient.id != recipient_id)
            .order_by(EmailRecipient.id)
            .limit(1)
        )
        if replacement is not None:
            replacement.is_default = True
            replacement.updated_at = utcnow()
    await session.commit()
    return RedirectResponse("/email?notice=recipient_deleted", status_code=303)
