from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

import anyio
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Report, ReportVersion, utcnow
from app.reporting import engine as report_engine
from app.services.html_artifacts import compress_html, sha256_hex


class ReportNotFound(Exception):
    pass


@dataclass(frozen=True)
class VersionResult:
    report_id: int
    version_no: int
    outcome: str  # created | unchanged


def _is_retryable(exc: Exception) -> bool:
    if isinstance(exc, IntegrityError):
        return True
    if isinstance(exc, OperationalError):
        code = getattr(getattr(exc, "orig", None), "sqlite_errorcode", None)
        text = str(exc).lower()
        return code in (5, 6) or "locked" in text or "busy" in text or "deadlock" in text
    return False


async def _latest_version(session: AsyncSession, report_id: int) -> ReportVersion | None:
    return await session.scalar(
        select(ReportVersion)
        .where(ReportVersion.report_id == report_id)
        .order_by(ReportVersion.version_no.desc())
        .limit(1)
    )


async def _lock_report(session: AsyncSession, report_id: int) -> None:
    # A no-op UPDATE acquires SQLite's write lock and PostgreSQL's row lock.
    await session.execute(
        update(Report)
        .where(Report.id == report_id)
        .values(updated_at=Report.updated_at)
    )


def _search_text(jenkins: str, pipeline: str, text: str) -> str:
    prefix = " ".join(part for part in (jenkins, pipeline) if part)
    return f"{prefix} {text}".strip() if prefix else text


def _apply_facts(report: Report, version: ReportVersion) -> None:
    report.report_date = version.report_date
    report.latest_version_no = version.version_no
    report.conclusion = version.conclusion
    report.total_executed = version.total_executed
    report.total_passed = version.total_passed
    report.total_failed = version.total_failed
    report.failed_case_count = version.failed_case_count
    report.issue_count = version.issue_count
    report.updated_at = version.created_at


def _build_version(
    *,
    report_id: int,
    version_no: int,
    data: dict,
    data_digest: str,
    html: str,
    source: str,
    template_version: str | None,
    base_version_no: int | None,
    note: str,
    created_at: datetime,
    facts: report_engine.ReportFacts,
    search_text: str | None,
) -> ReportVersion:
    html_blob, codec = compress_html(html)
    return ReportVersion(
        report_id=report_id,
        version_no=version_no,
        data=data,
        data_digest=data_digest,
        html=html_blob,
        html_codec=codec,
        html_sha256=sha256_hex(html),
        source=source,
        template_version=template_version,
        base_version_no=base_version_no,
        note=note,
        report_date=facts.report_date,
        conclusion=facts.conclusion,
        total_executed=facts.total_executed,
        total_passed=facts.total_passed,
        total_failed=facts.total_failed,
        failed_case_count=facts.failed_case_count,
        issue_count=facts.issue_count,
        created_at=created_at,
    )


async def ingest_report(
    session: AsyncSession,
    *,
    data: dict,
    html: str,
    note: str = "",
    jenkins: str,
    pipeline: str,
    facts: report_engine.ReportFacts | None = None,
) -> VersionResult:
    """Create a report if needed and append an API-submitted snapshot."""
    if session.in_transaction():
        await session.rollback()
    jenkins = jenkins.strip()
    pipeline = pipeline.strip()
    if not jenkins or not pipeline:
        raise ValueError("jenkins and pipeline are required")
    facts = facts or report_engine.extract_facts(data)
    data_digest = report_engine.canonical_digest(data)
    search_text = _search_text(jenkins, pipeline, facts.search_text)

    last_error: Exception | None = None
    for attempt in range(8):
        try:
            async with session.begin():
                now = utcnow()
                report = await session.scalar(
                    select(Report).where(
                        Report.jenkins == jenkins,
                        Report.pipeline == pipeline,
                        Report.report_type == facts.report_type,
                        Report.build_id == facts.build_id,
                        Report.branch == facts.branch,
                    )
                )
                if report is None:
                    report = Report(
                        jenkins=jenkins,
                        pipeline=pipeline,
                        report_type=facts.report_type,
                        build_id=facts.build_id,
                        branch=facts.branch,
                        report_date=facts.report_date,
                        search_text=search_text,
                        created_at=now,
                        updated_at=now,
                    )
                    session.add(report)
                    await session.flush()

                await _lock_report(session, report.id)

                latest = await _latest_version(session, report.id)
                version_no = (latest.version_no if latest else 0) + 1
                version = _build_version(
                    report_id=report.id,
                    version_no=version_no,
                    data=data,
                    data_digest=data_digest,
                    html=html,
                    source="api",
                    template_version=None,
                    base_version_no=None,
                    note=note.strip(),
                    created_at=now,
                    facts=facts,
                    search_text=search_text,
                )
                session.add(version)
                await session.flush()
                _apply_facts(report, version)
                if report.search_text != search_text:
                    report.search_text = search_text
                report.updated_at = now
                return VersionResult(report.id, version_no, "created")
        except (IntegrityError, OperationalError) as exc:
            if not _is_retryable(exc):
                raise
            last_error = exc
            await anyio.sleep(0.03 * (attempt + 1))
            continue
    raise RuntimeError("Could not allocate a report version after retries") from last_error


async def append_version(
    session: AsyncSession,
    *,
    report_id: int,
    base_version_no: int | None,
    data: dict,
    html: str,
    template_version: str,
    source: str,
    note: str = "",
    require_change: bool = True,
) -> VersionResult:
    """Append an app-rendered snapshot; identical JSON never gets a duplicate."""
    if session.in_transaction():
        await session.rollback()
    facts = report_engine.extract_facts(data)
    data_digest = report_engine.canonical_digest(data)
    now = utcnow()

    last_error: Exception | None = None
    for attempt in range(8):
        try:
            async with session.begin():
                report = await session.get(Report, report_id)
                if report is None:
                    raise ReportNotFound
                await _lock_report(session, report.id)
                latest = await _latest_version(session, report.id)
                version_no = (latest.version_no if latest else 0) + 1
                version = _build_version(
                    report_id=report.id,
                    version_no=version_no,
                    data=data,
                    data_digest=data_digest,
                    html=html,
                    source=source,
                    template_version=template_version,
                    base_version_no=base_version_no,
                    note=note.strip(),
                    created_at=now,
                    facts=facts,
                    search_text=facts.search_text,
                )
                if require_change and latest is not None and latest.data_digest == data_digest:
                    return VersionResult(report.id, latest.version_no, "unchanged")
                session.add(version)
                await session.flush()
                _apply_facts(report, version)
                report.search_text = _search_text(
                    report.jenkins, report.pipeline, facts.search_text
                )
                report.updated_at = now
                return VersionResult(report.id, version_no, "created")
        except (IntegrityError, OperationalError) as exc:
            if not _is_retryable(exc):
                raise
            last_error = exc
            await anyio.sleep(0.03 * (attempt + 1))
            continue
    raise RuntimeError("Could not allocate a report version after retries") from last_error
