from __future__ import annotations

from datetime import datetime, timedelta
from typing import Annotated
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, Request
from sqlalchemy import case, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import require_user
from app.db import get_session
from app.models import EmailDelivery, Report, ReportVersion, utcnow
from app.services.report_engine import report_title
from app.templating import templates

router = APIRouter(dependencies=[Depends(require_user)])


def _reports_url(**params: str) -> str:
    return "/reports?" + urlencode(params)


def _sort_time(value: datetime | None) -> datetime:
    return value or datetime.min


@router.get("/")
async def home(
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
):
    total_reports = await session.scalar(select(func.count()).select_from(Report)) or 0
    total_versions = (
        await session.scalar(select(func.count()).select_from(ReportVersion)) or 0
    )
    branch_count = (
        await session.scalar(select(func.count(func.distinct(Report.branch)))) or 0
    )
    updated_recent = (
        await session.scalar(
            select(func.count())
            .select_from(Report)
            .where(Report.updated_at >= utcnow() - timedelta(days=7))
        )
        or 0
    )

    totals = (
        await session.execute(
            select(
                func.coalesce(func.sum(Report.total_executed), 0),
                func.coalesce(func.sum(Report.total_passed), 0),
                func.coalesce(func.sum(Report.total_failed), 0),
                func.coalesce(func.sum(Report.failed_case_count), 0),
                func.coalesce(func.sum(Report.issue_count), 0),
            )
        )
    ).one()
    total_executed = int(totals[0])
    total_passed = int(totals[1])
    total_failed = int(totals[2])
    failed_case_count = int(totals[3])
    issue_count = int(totals[4])
    pass_rate = (
        round(total_passed * 100 / total_executed, 1) if total_executed else None
    )

    delivery_rows = (
        await session.execute(
            select(EmailDelivery.status, func.count()).group_by(EmailDelivery.status)
        )
    ).all()
    delivery_counts = {str(status): int(count) for status, count in delivery_rows}
    delivery_total = sum(delivery_counts.values())

    group_rows = (
        await session.execute(
            select(
                Report.jenkins,
                Report.pipeline,
                Report.report_type,
                func.count(Report.id),
                func.max(Report.updated_at),
                func.coalesce(
                    func.sum(case((Report.conclusion == "PROMOTABLE", 1), else_=0)), 0
                ),
                func.coalesce(
                    func.sum(case((Report.conclusion == "CONDITIONAL", 1), else_=0)), 0
                ),
                func.coalesce(
                    func.sum(case((Report.conclusion == "BLOCKED", 1), else_=0)), 0
                ),
            )
            .group_by(Report.jenkins, Report.pipeline, Report.report_type)
            .order_by(
                func.max(Report.updated_at).desc(),
                Report.jenkins,
                Report.pipeline,
                Report.report_type,
            )
        )
    ).all()

    pipeline_map: dict[tuple[str, str, str], dict] = {}
    jenkins_map: dict[str, dict] = {}
    for (
        jenkins,
        pipeline_name,
        report_type,
        report_count,
        latest_updated,
        promotable,
        conditional,
        blocked,
    ) in group_rows:
        jenkins = jenkins or ""
        pipeline_name = pipeline_name or ""
        report_type = report_type or ""
        pipeline = {
            "jenkins": jenkins,
            "pipeline": pipeline_name,
            "report_type": report_type,
            "name": pipeline_name or "Default pipeline",
            "type_label": report_title(report_type),
            "report_count": int(report_count),
            "promotable": int(promotable),
            "conditional": int(conditional),
            "blocked": int(blocked),
            "updated_at": latest_updated,
            "reports_url": _reports_url(
                jenkins=jenkins,
                pipeline=pipeline_name,
                report_type=report_type,
            ),
            "recent": [],
        }
        pipeline_map[(jenkins, pipeline_name, report_type)] = pipeline
        group = jenkins_map.get(jenkins)
        if group is None:
            group = {
                "jenkins": jenkins,
                "name": jenkins or "Default Jenkins",
                "report_count": 0,
                "pipelines": [],
                "reports_url": _reports_url(jenkins=jenkins),
            }
            jenkins_map[jenkins] = group
        group["pipelines"].append(pipeline)
        group["report_count"] += pipeline["report_count"]

    ranked = (
        select(
            Report.id.label("report_id"),
            func.row_number()
            .over(
                partition_by=(Report.jenkins, Report.pipeline, Report.report_type),
                order_by=(Report.updated_at.desc(), Report.id.desc()),
            )
            .label("rn"),
        )
        .subquery()
    )
    recent_rows = (
        await session.execute(
            select(Report, ranked.c.rn)
            .join(ranked, Report.id == ranked.c.report_id)
            .where(ranked.c.rn <= 4)
            .order_by(Report.updated_at.desc(), Report.id.desc())
        )
    ).all()
    for report, _rank in recent_rows:
        pipeline = pipeline_map.get(
            (report.jenkins, report.pipeline, report.report_type)
        )
        if pipeline is not None:
            pipeline["recent"].append(report)

    for group in jenkins_map.values():
        group["pipelines"].sort(
            key=lambda item: (
                _sort_time(item["updated_at"]),
                item["name"],
            ),
            reverse=True,
        )
    jenkins_groups = sorted(
        jenkins_map.values(),
        key=lambda group: (
            max(
                (_sort_time(item["updated_at"]) for item in group["pipelines"]),
                default=datetime.min,
            ),
            group["name"],
        ),
        reverse=True,
    )

    return templates.TemplateResponse(
        request,
        "home.html",
        {
            "total_reports": total_reports,
            "total_versions": total_versions,
            "branch_count": branch_count,
            "updated_recent": updated_recent,
            "total_executed": total_executed,
            "total_passed": total_passed,
            "total_failed": total_failed,
            "failed_case_count": failed_case_count,
            "issue_count": issue_count,
            "pass_rate": pass_rate,
            "delivery_total": delivery_total,
            "delivery_sent": delivery_counts.get("sent", 0),
            "delivery_failed": delivery_counts.get("failed", 0),
            "delivery_pending": delivery_counts.get("pending", 0),
            "jenkins_groups": jenkins_groups,
        },
    )
