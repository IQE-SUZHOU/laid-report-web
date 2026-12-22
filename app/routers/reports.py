from __future__ import annotations

import math
from datetime import datetime, timezone
from typing import Annotated

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import JSONResponse, RedirectResponse, Response
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import require_user
from app.db import get_session
from app.models import (
    EmailDelivery,
    EmailRecipient,
    Report,
    ReportVersion,
    utcnow,
)
from app.services import report_engine
from app.services.contacts import get_default_sender
from app.services.deliveries import DeliveryError, attachment_filename, send_version
from app.services.diagnostics import Issue
from app.services.html_artifacts import decompress_html
from app.services.mail import (
    MailUnavailable,
    load_smtp_config,
    missing_smtp_settings,
    validate_subject,
)
from app.services.report_form import parse_form, to_form_view
from app.services.versioning import ReportNotFound, append_version
from app.templating import templates

router = APIRouter(dependencies=[Depends(require_user)])

_REPORT_CSP = (
    "sandbox allow-scripts allow-popups; "
    "default-src 'none'; img-src data:; style-src 'unsafe-inline'; "
    "script-src 'unsafe-inline'; connect-src 'none'; form-action 'none'; "
    "base-uri 'none'; frame-ancestors 'self'"
)
_NOTICES = {
    "saved": ("success", "Saved as a new version."),
    "nochange": (
        "info",
        "The JSON matches the latest version; no duplicate version was created.",
    ),
}


def _is_htmx(request: Request) -> bool:
    return request.headers.get("HX-Request", "").lower() == "true"


def _redirect(request: Request, url: str) -> Response:
    if _is_htmx(request):
        return Response(status_code=200, headers={"HX-Redirect": url})
    return RedirectResponse(url, status_code=303)


async def _get_report(session: AsyncSession, report_id: int) -> Report:
    report = await session.get(Report, report_id)
    if report is None:
        raise HTTPException(status_code=404, detail="Report not found")
    return report


async def _get_version(
    session: AsyncSession, report: Report, version_no: int
) -> ReportVersion:
    version = await session.scalar(
        select(ReportVersion).where(
            ReportVersion.report_id == report.id,
            ReportVersion.version_no == version_no,
        )
    )
    if version is None:
        raise HTTPException(status_code=404, detail="Version not found")
    return version


def _parse_version_no(value: str | None, report: Report) -> int:
    if not value:
        return report.latest_version_no
    try:
        return int(value)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail="Version not found") from exc


def _escaped_like(term: str) -> str:
    return term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _exact_filter(request: Request, name: str, limit: int = 200) -> str | None:
    if name not in request.query_params:
        return None
    return (request.query_params.get(name) or "").strip()[:limit]


@router.get("/reports")
async def report_list(request: Request, session: Annotated[AsyncSession, Depends(get_session)]):
    q = (request.query_params.get("q") or "").strip()[:200]
    conclusion = request.query_params.get("conclusion") or ""
    if conclusion not in ("", "PROMOTABLE", "CONDITIONAL", "BLOCKED"):
        conclusion = ""
    jenkins = _exact_filter(request, "jenkins")
    pipeline = _exact_filter(request, "pipeline")
    report_type = _exact_filter(request, "report_type", limit=100)
    try:
        page = max(1, int(request.query_params.get("page") or 1))
    except ValueError:
        page = 1
    page_size = 25

    conditions = []
    if conclusion:
        conditions.append(Report.conclusion == conclusion)
    if jenkins is not None:
        conditions.append(Report.jenkins == jenkins)
    if pipeline is not None:
        conditions.append(Report.pipeline == pipeline)
    if report_type is not None:
        conditions.append(Report.report_type == report_type)
    for term in q.lower().split()[:8]:
        conditions.append(
            Report.search_text.like(f"%{_escaped_like(term)}%", escape="\\")
        )

    total = await session.scalar(
        select(func.count()).select_from(Report).where(*conditions)
    ) or 0
    pages = max(1, math.ceil(total / page_size))
    page = min(page, pages)
    rows = (
        await session.scalars(
            select(Report)
            .where(*conditions)
            .order_by(Report.updated_at.desc(), Report.id.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
    ).all()

    query_base = {
        "q": q,
        "conclusion": conclusion,
        "jenkins": jenkins,
        "pipeline": pipeline,
        "report_type": report_type,
    }
    return templates.TemplateResponse(
        request,
        "reports/list.html",
        {
            "reports": rows,
            "q": q,
            "conclusion": conclusion,
            "jenkins": jenkins,
            "pipeline": pipeline,
            "report_type": report_type,
            "page": page,
            "pages": pages,
            "total": total,
            "query_base": query_base,
        },
    )


@router.get("/reports/{report_id}")
async def report_view(
    request: Request,
    report_id: int,
    session: Annotated[AsyncSession, Depends(get_session)],
):
    report = await _get_report(session, report_id)
    version_no = _parse_version_no(request.query_params.get("v"), report)
    version = await _get_version(session, report, version_no)
    versions = (
        await session.scalars(
            select(ReportVersion)
            .where(ReportVersion.report_id == report.id)
            .order_by(ReportVersion.version_no.desc())
        )
    ).all()
    view = to_form_view(version.data)
    notice = _NOTICES.get(request.query_params.get("notice") or "")
    return _edit_template(
        request,
        report,
        version,
        view,
        versions=versions,
        readonly=True,
        notice=notice,
    )


@router.get("/reports/{report_id}/history")
async def report_history(
    request: Request,
    report_id: int,
    session: Annotated[AsyncSession, Depends(get_session)],
):
    report = await _get_report(session, report_id)
    versions = (
        await session.scalars(
            select(ReportVersion)
            .where(ReportVersion.report_id == report.id)
            .order_by(ReportVersion.version_no.desc())
        )
    ).all()
    deliveries = (
        await session.scalars(
            select(EmailDelivery)
            .where(EmailDelivery.report_ref == report.id)
            .order_by(EmailDelivery.created_at.desc())
            .limit(50)
        )
    ).all()
    notice = _NOTICES.get(request.query_params.get("notice") or "")
    return templates.TemplateResponse(
        request,
        "reports/history.html",
        {
            "report": report,
            "versions": versions,
            "deliveries": deliveries,
            "notice": notice,
        },
    )


@router.get("/reports/{report_id}/versions/{version_no}/html")
async def report_html(
    report_id: int,
    version_no: int,
    session: Annotated[AsyncSession, Depends(get_session)],
):
    report = await _get_report(session, report_id)
    version = await _get_version(session, report, version_no)
    html = decompress_html(version.html, version.html_codec)
    return Response(
        content=html,
        media_type="text/html; charset=utf-8",
        headers={
            "Content-Security-Policy": _REPORT_CSP,
            "X-Content-Type-Options": "nosniff",
            "Referrer-Policy": "no-referrer",
            "Cache-Control": "private, max-age=60",
        },
    )


@router.get("/reports/{report_id}/versions/{version_no}/download")
async def report_download(
    report_id: int,
    version_no: int,
    session: Annotated[AsyncSession, Depends(get_session)],
):
    report = await _get_report(session, report_id)
    version = await _get_version(session, report, version_no)
    html = decompress_html(version.html, version.html_codec)
    filename = attachment_filename(report.build_id, version.version_no)
    return Response(
        content=html,
        media_type="text/html; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "no-store",
        },
    )


@router.post("/reports/{report_id}/delete")
async def report_delete(
    request: Request,
    report_id: int,
    session: Annotated[AsyncSession, Depends(get_session)],
):
    report = await session.get(Report, report_id)
    if report is not None:
        await session.delete(report)
        await session.commit()
    return _redirect(request, "/reports")


@router.get("/reports/{report_id}/edit")
async def report_edit(
    request: Request,
    report_id: int,
    session: Annotated[AsyncSession, Depends(get_session)],
):
    report = await _get_report(session, report_id)
    version_no = _parse_version_no(request.query_params.get("v"), report)
    version = await _get_version(session, report, version_no)
    versions = (
        await session.scalars(
            select(ReportVersion)
            .where(ReportVersion.report_id == report.id)
            .order_by(ReportVersion.version_no.desc())
        )
    ).all()
    view = to_form_view(version.data)
    return _edit_template(
        request,
        report,
        version,
        view,
        versions=versions,
        readonly=False,
    )


def _form_issues(pairs) -> tuple[dict | None, str, list]:
    parsed = parse_form(pairs)
    if parsed.issues:
        return None, parsed.note, parsed.issues
    return parsed.data, parsed.note, []


def _force_identity(data: dict, report_type: str, build_id: str, branch: str) -> dict:
    data["report_type"] = report_type
    data["build"]["build_id"] = build_id
    data["build"]["branch"] = branch
    if data.get("schema_version") == "1.1":
        data["report_title"] = report_engine.report_title(report_type)
    return data


def _feedback(request: Request, issues) -> Response:
    return templates.TemplateResponse(
        request,
        "partials/editor_feedback.html",
        {"issues": issues},
        status_code=200,
    )


def _edit_template(
    request: Request,
    report: Report,
    base_version: ReportVersion,
    view: dict,
    *,
    versions,
    readonly: bool = False,
    issues=None,
    notice=None,
):
    return templates.TemplateResponse(
        request,
        "reports/edit.html",
        {
            "report": report,
            "base_version": base_version,
            "versions": versions,
            "view": view,
            "readonly": readonly,
            "issues": issues or [],
            "notice": notice,
            "preview_url": f"/reports/{report.id}/preview?v={base_version.version_no}",
            "save_url": f"/reports/{report.id}/save?v={base_version.version_no}",
        },
    )


async def _save_error_response(
    request: Request,
    session: AsyncSession,
    report_id: int,
    base_version_no: int,
    data: dict | None,
    issues,
) -> Response:
    if _is_htmx(request):
        return _feedback(request, issues)
    report = await _get_report(session, report_id)
    try:
        base = await _get_version(session, report, base_version_no)
    except HTTPException:
        base = await _get_version(session, report, report.latest_version_no)
    versions = (
        await session.scalars(
            select(ReportVersion)
            .where(ReportVersion.report_id == report.id)
            .order_by(ReportVersion.version_no.desc())
        )
    ).all()
    view = to_form_view(data if data is not None else base.data)
    return _edit_template(
        request,
        report,
        base,
        view,
        versions=versions,
        readonly=False,
        issues=issues,
    )


@router.post("/reports/{report_id}/preview")
async def report_preview(
    request: Request,
    report_id: int,
    session: Annotated[AsyncSession, Depends(get_session)],
):
    report = await _get_report(session, report_id)
    identity = (report.report_type, report.build_id, report.branch)
    await session.rollback()
    pairs = (await request.form()).multi_items()
    data, _note, issues = _form_issues(pairs)
    if data is None:
        return JSONResponse(
            status_code=422,
            content={"issues": [{"path": i.path, "message": i.message} for i in issues]},
        )
    data = _force_identity(data, *identity)
    issues = report_engine.validate_report(data)
    if issues:
        return JSONResponse(
            status_code=422,
            content={"issues": [{"path": i.path, "message": i.message} for i in issues]},
        )
    try:
        rendered = await request.app.state.renderer.render(
            data, built_at=datetime.now(timezone.utc).replace(tzinfo=None)
        )
    except Exception as exc:
        return JSONResponse(
            status_code=422,
            content={"issues": [{"path": "", "message": f"Unable to render: {exc}"}]},
        )
    return Response(
        content=rendered.html,
        media_type="text/html; charset=utf-8",
        headers={"Cache-Control": "no-store"},
    )


@router.post("/reports/{report_id}/save")
async def report_save(
    request: Request,
    report_id: int,
    session: Annotated[AsyncSession, Depends(get_session)],
):
    report = await _get_report(session, report_id)
    identity = (report.report_type, report.build_id, report.branch)
    try:
        base_version_no = int(request.query_params.get("v") or report.latest_version_no)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Missing base version") from exc
    await session.rollback()

    pairs = (await request.form()).multi_items()
    data, note, issues = _form_issues(pairs)
    if data is None:
        return await _save_error_response(
            request, session, report_id, base_version_no, None, issues
        )
    data = _force_identity(data, *identity)
    issues = report_engine.validate_report(data)
    if issues:
        return await _save_error_response(
            request, session, report_id, base_version_no, data, issues
        )
    try:
        rendered = await request.app.state.renderer.render(
            data, built_at=utcnow()
        )
    except Exception as exc:
        return await _save_error_response(
            request,
            session,
            report_id,
            base_version_no,
            data,
            [Issue("", f"Unable to render: {exc}")],
        )

    try:
        result = await append_version(
            session,
            report_id=report_id,
            base_version_no=base_version_no,
            data=data,
            html=rendered.html,
            template_version=rendered.template_version,
            source="edit",
            note=note,
            require_change=True,
        )
    except ReportNotFound as exc:
        raise HTTPException(status_code=404, detail="Report not found") from exc

    notice = "saved" if result.outcome == "created" else "nochange"
    return _redirect(
        request,
        f"/reports/{report_id}?v={result.version_no}&notice={notice}",
    )


async def _send_context(
    request: Request,
    session: AsyncSession,
    report: Report,
    version: ReportVersion,
    *,
    recipient_id: str = "",
    subject: str | None = None,
    message: str = "",
    errors: list[str] | None = None,
    outcome=None,
    preselect_default: bool = True,
) -> dict:
    missing = missing_smtp_settings(await load_smtp_config(session))
    sender = await get_default_sender(session)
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
    try:
        selected_recipient_id = int(recipient_id) if recipient_id else None
    except ValueError:
        selected_recipient_id = None
    if selected_recipient_id is None and preselect_default:
        selected_recipient_id = next(
            (r.id for r in recipients if r.is_default), None
        )
    if subject is None:
        subject = (
            f"{report_engine.report_title(report.report_type)} · {report.build_id} · "
            f"v{version.version_no} · {version.report_date}"
        )
        prefix = " · ".join(
            part for part in (report.jenkins, report.pipeline) if part
        )
        if prefix:
            subject = f"{prefix} · {subject}"
    return {
        "report": report,
        "version": version,
        "recipient_id": recipient_id,
        "selected_recipient_id": selected_recipient_id,
        "recipients": recipients,
        "sender": sender,
        "subject": subject,
        "message": message,
        "errors": errors or [],
        "missing": missing,
        "outcome": outcome,
        "send_url": f"/reports/{report.id}/versions/{version.version_no}/send",
        "manage_email_url": "/email",
    }


@router.get("/reports/{report_id}/versions/{version_no}/send")
async def send_modal(
    request: Request,
    report_id: int,
    version_no: int,
    session: Annotated[AsyncSession, Depends(get_session)],
):
    report = await _get_report(session, report_id)
    version = await _get_version(session, report, version_no)
    return templates.TemplateResponse(
        request,
        "partials/send_modal.html",
        await _send_context(request, session, report, version),
    )


@router.post("/reports/{report_id}/versions/{version_no}/send")
async def send_submit(
    request: Request,
    report_id: int,
    version_no: int,
    session: Annotated[AsyncSession, Depends(get_session)],
    recipient_id: Annotated[str, Form()] = "",
    subject: Annotated[str, Form()] = "",
    message: Annotated[str, Form()] = "",
):
    report = await _get_report(session, report_id)
    version = await _get_version(session, report, version_no)
    errors: list[str] = []
    subject_error = validate_subject(subject)
    if subject_error:
        errors.append(subject_error)
    if len(message) > 5000:
        errors.append("Message cannot exceed 5000 characters")
    selected_id: int | None = None
    if not recipient_id.strip():
        errors.append("Select a recipient")
    else:
        try:
            selected_id = int(recipient_id)
        except ValueError:
            errors.append("Select a recipient")

    outcome = None
    if not errors and selected_id is not None:
        try:
            outcome = await send_version(
                session,
                report_id=report_id,
                version_no=version_no,
                recipient_id=selected_id,
                subject=subject,
                message=message,
                mailer=request.app.state.mailer,
            )
        except DeliveryError as exc:
            errors.append(str(exc))
        except MailUnavailable as exc:
            if "sender" in exc.missing:
                errors.append(
                    "No default sender is set. Add one in Email Management first."
                )
            else:
                errors.append(
                    "Email service is not configured. Set up SMTP in Email Management."
                )
        except ReportNotFound:
            raise HTTPException(status_code=404, detail="Version not found")

    report = await _get_report(session, report_id)
    version = await _get_version(session, report, version_no)
    context = await _send_context(
        request,
        session,
        report,
        version,
        recipient_id=recipient_id,
        subject=subject,
        message=message,
        errors=errors,
        outcome=outcome,
        preselect_default=False,
    )
    return templates.TemplateResponse(request, "partials/send_modal.html", context)
