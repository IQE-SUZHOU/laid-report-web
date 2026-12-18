from __future__ import annotations

import re
from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    EmailDelivery,
    EmailRecipient,
    Report,
    ReportVersion,
    utcnow,
)
from app.services.contacts import format_sender, get_default_sender
from app.services.html_artifacts import decompress_html
from app.services.mail import (
    MailSendError,
    MailUnavailable,
    load_smtp_config,
    missing_smtp_settings,
)

_FILENAME_RE = re.compile(r"[^A-Za-z0-9._-]+")


class DeliveryError(Exception):
    pass


def attachment_filename(build_id: str, version_no: int) -> str:
    stem = _FILENAME_RE.sub("-", f"{build_id}-v{version_no}").strip("-.")
    return f"report-{stem or 'version'}.html"


@dataclass
class SendOutcome:
    delivery: EmailDelivery
    sent: bool


async def send_version(
    session: AsyncSession,
    *,
    report_id: int,
    version_no: int,
    recipient_id: int,
    subject: str,
    message: str,
    mailer,
) -> SendOutcome:
    smtp_config = await load_smtp_config(session)
    missing = missing_smtp_settings(smtp_config)
    if missing:
        raise MailUnavailable(missing)
    recipient_row = await session.get(EmailRecipient, recipient_id)
    if recipient_row is None:
        raise DeliveryError("The selected recipient does not exist; please choose again")
    sender_row = await get_default_sender(session)
    if sender_row is None:
        raise MailUnavailable(["sender"])
    recipient = recipient_row.email
    sender_email = sender_row.email
    sender = format_sender(sender_row)
    if session.in_transaction():
        await session.rollback()

    subject = subject.strip()
    message = message.strip()
    pending_id: int | None = None
    last_error: Exception | None = None
    for _ in range(5):
        try:
            async with session.begin():
                report = await session.get(Report, report_id)
                if report is None:
                    raise DeliveryError("Report not found")
                version = await session.scalar(
                    select(ReportVersion).where(
                        ReportVersion.report_id == report.id,
                        ReportVersion.version_no == version_no,
                    )
                )
                if version is None:
                    raise DeliveryError("Version not found")
                html_bytes = decompress_html(
                    version.html, version.html_codec
                ).encode("utf-8")
                filename = attachment_filename(report.build_id, version.version_no)
                source_lines = ""
                if report.jenkins:
                    source_lines += f"Jenkins: {report.jenkins}\n"
                if report.pipeline:
                    source_lines += f"Pipeline: {report.pipeline}\n"
                body = (
                    f"{report.build_id} · {version.report_date} · {report.branch}\n"
                    f"{source_lines}"
                    f"Version v{version.version_no} · Conclusion {version.conclusion}\n"
                    f"Executed {version.total_executed} / Passed {version.total_passed} / "
                    f"Failed {version.total_failed} · Open issues {version.issue_count}\n\n"
                    "The report is sent as a single-file HTML attachment. "
                    "Download and open it to view.\n"
                )
                if message:
                    body += f"\nNote: {message}\n"
                attempt_no = (
                    await session.scalar(
                        select(func.coalesce(func.max(EmailDelivery.attempt_no), 0)).where(
                            EmailDelivery.version_id == version.id,
                            EmailDelivery.recipient == recipient,
                        )
                    )
                ) + 1
                delivery = EmailDelivery(
                    report_ref=report.id,
                    version_id=version.id,
                    report_type=report.report_type,
                    build_id=report.build_id,
                    branch=report.branch,
                    jenkins=report.jenkins,
                    pipeline=report.pipeline,
                    version_no=version.version_no,
                    report_date=version.report_date,
                    html_sha256=version.html_sha256,
                    sender_email=sender_email,
                    recipient=recipient,
                    subject=subject,
                    message=message,
                    attempt_no=attempt_no,
                    status="pending",
                    created_at=utcnow(),
                )
                session.add(delivery)
                await session.flush()
                pending_id = delivery.id
                break
        except IntegrityError as exc:
            last_error = exc
            continue
    if pending_id is None:
        raise RuntimeError("Could not allocate an email attempt number") from last_error

    error: str | None = None
    try:
        await mailer.send(
            config=smtp_config,
            sender=sender,
            recipient=recipient,
            subject=subject,
            body=body,
            attachment=html_bytes,
            filename=filename,
        )
    except MailUnavailable:
        error = "Email service is not configured"
    except MailSendError as exc:
        error = str(exc)
    except Exception as exc:
        error = f"{type(exc).__name__}: {exc}"

    async with session.begin():
        stored = await session.get(EmailDelivery, pending_id)
        stored.finished_at = utcnow()
        stored.status = "sent" if error is None else "failed"
        stored.error = error[:2000] if error else None
        await session.flush()
        await session.refresh(stored)
        return SendOutcome(delivery=stored, sent=error is None)
