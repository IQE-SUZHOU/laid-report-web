from __future__ import annotations

import asyncio
import copy
import hashlib
import json
import random
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import select, update

from app.config import get_settings
from app.db import create_engine, create_session_factory
from app.models import Report, ReportVersion
from app.services import report_engine
from app.services.html_artifacts import sha256_hex, validate_html
from app.services.versioning import ingest_report

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE_PATH = ROOT / "skills" / "offline-report-html" / "assets" / "data.1.example.json"

COUNT = 75
LEGACY_COUNT = 50
ANCHOR_DATE = date(2026, 12, 18)
SEED = 20261218

JENKINS_PIPELINES: list[tuple[str, list[str]]] = [
    ("jenkins-nightly", ["dkms-nightly", "rocm-smoke"]),
    ("jenkins-release", ["dkms-release-gate", "dkms-backport"]),
    ("jenkins-ci", ["pr-validation", "weekly-regression"]),
]
PIPELINE_SLOTS: list[tuple[str, str]] = [
    (jenkins, pipeline)
    for jenkins, pipelines in JENKINS_PIPELINES
    for pipeline in pipelines
]

BRANCHES = [
    "dev/dkms-x.y",
    "release/dkms-6.8",
    "release/dkms-6.11",
    "feature/rocm-7.0",
    "main",
]
CONCLUSIONS = ["PROMOTABLE"] * 24 + ["CONDITIONAL"] * 16 + ["BLOCKED"] * 10
EXTRA_CONCLUSIONS = ["PROMOTABLE"] * 12 + ["CONDITIONAL"] * 8 + ["BLOCKED"] * 5

BASE_EXECUTED = {
    "Navi1x": 21,
    "Navi2x": 22,
    "Navi3x": 48,
    "Navi4x": 64,
    "MI100": 22,
    "MI200": 18,
    "MI3xx": 53,
}
ISSUE_SUMMARIES = [
    "Test reports success but returns incorrect data",
    "GPU reload fails because firmware does not load",
    "Timestamp subtest fails on runtime test",
    "Regression: shutdown call raises floating-point exception",
    "Sync subcase fails under high load",
    "Profiler fails on some subcases",
    "Cooperative kernel launch test hangs until timeout",
    "Debugger watchpoint is not triggered",
    "FP16 reduction wrong-code regression",
    "Debugger test exits normally instead of stopping on signal",
    "Framework unit tests fail on new image",
    "Benchmark memory access fault",
    "Test setup fails due to missing dependency",
    "Debugger subtest fails",
    "Error injection is triggered on both ends of the link",
    "Memory leak in long-running stress test",
    "Intermittent timeout during concurrency test",
    "Perf regression beyond threshold on release branch",
]
TRIAGE_TEAMS = [
    "Kernel",
    "Firmware",
    "Runtime",
    "Library",
    "Tools - Profiler",
    "Tools - Debugger",
    "Compiler",
    "ROCm",
    "Script issue",
    "BKC Release",
]
ENGINEERS = [f"Engineer {letter}" for letter in "ABCDEFGHJKLMNPQRST"]
DEFAULT_COLUMNS = [
    "Key",
    "Summary",
    "Priority",
    "Triage Assignment",
    "Assignee",
    "reporter",
    "Open Days",
]


def _shuffled_conclusions() -> list[str]:
    legacy = list(CONCLUSIONS)
    random.Random(SEED).shuffle(legacy)
    extra = list(EXTRA_CONCLUSIONS)
    random.Random(SEED + 1).shuffle(extra)
    return legacy + extra


def _source_for(seq: int) -> tuple[str, str]:
    return PIPELINE_SLOTS[(seq - 1) % len(PIPELINE_SLOTS)]


def _report_date_for(seq: int) -> date:
    if seq <= LEGACY_COUNT:
        return ANCHOR_DATE - timedelta(days=LEGACY_COUNT - seq)
    return ANCHOR_DATE - timedelta(days=(COUNT - seq) // 2)


def _choose_families(rng: random.Random, base_families: list[str]) -> list[str]:
    if rng.random() < 0.25:
        sizes = [len(base_families) - 2, len(base_families) - 3]
        keep = max(1, rng.choice(sizes))
        chosen = rng.sample(base_families, k=keep)
        return [name for name in base_families if name in chosen]
    return list(base_families)


def _failure_count_for(rng: random.Random, conclusion: str) -> int:
    if conclusion == "PROMOTABLE":
        return rng.choices(
            [0, 1, 2, 3, 4, 5, 6, 8, 10, 12],
            weights=[8, 10, 16, 16, 14, 10, 8, 6, 2, 1],
        )[0]
    if conclusion == "CONDITIONAL":
        return rng.randint(2, 10)
    return rng.randint(5, 16)


def _issue_count_for(
    rng: random.Random, conclusion: str, failed_count: int, seq: int
) -> int:
    if conclusion == "PROMOTABLE":
        count = rng.randint(4, 12)
        if failed_count == 0 and seq % 8 == 0:
            return 0
    elif conclusion == "CONDITIONAL":
        count = rng.randint(7, 14)
    else:
        count = rng.randint(10, 17)
    if failed_count:
        count = max(count, 3)
    return count


def _make_issue(
    rng: random.Random,
    seq_no: int,
    conclusion: str,
) -> dict[str, Any]:
    tracker = "jira" if rng.random() < 0.72 else "azure_devops"
    if tracker == "jira":
        key = f"JIRA-{1000 + seq_no}"
        url = f"https://example.com/browse/{key}"
    else:
        key = f"BUG {2000 + seq_no}"
        url = f"https://example.com/workitems/{2000 + seq_no}"
    summary = rng.choice(ISSUE_SUMMARIES)

    if conclusion == "BLOCKED" and rng.random() < 0.35:
        priority = rng.choice(["P0", "P1"])
    else:
        priority = rng.choice(["P1", "P2", "P2", "P2", "P3"])

    if rng.random() < 0.12:
        triage = None
    else:
        triage = rng.choice(TRIAGE_TEAMS)

    bucket = rng.choices(range(4), weights=[20, 30, 25, 25])[0]
    ranges = [(0, 7), (8, 30), (31, 89), (90, 220)]
    open_days = rng.randint(*ranges[bucket])

    issue: dict[str, Any] = {
        "key": key,
        "tracker": tracker,
        "url": url,
        "summary": summary,
        "priority": priority,
        "triage_assignment": triage,
        "assignee": rng.choice(ENGINEERS),
        "reporter": rng.choice(ENGINEERS),
        "open_days": open_days,
    }
    return issue


def _build_report(
    base: dict[str, Any],
    seq: int,
    conclusion: str,
    issue_serial: list[int],
) -> tuple[dict[str, Any], datetime, datetime]:
    rng = random.Random(SEED + seq * 1009)
    report_date = _report_date_for(seq)
    jenkins, pipeline = _source_for(seq)
    build_id = f"BUILD-{seq:04d}"
    branch = BRANCHES[(seq - 1) % len(BRANCHES)]
    commit = hashlib.sha1(f"reportweb-mock-{seq}".encode("utf-8")).hexdigest()[:7]
    job_name = pipeline if seq > LEGACY_COUNT else "dkms-staging"

    data: dict[str, Any] = copy.deepcopy(base)
    data["build"] = {
        "build_id": build_id,
        "commit": commit,
        "commit_url": f"https://example.com/commit/{commit}",
        "report_date": report_date.isoformat(),
        "branch": branch,
        "jenkins_job_url": f"https://example.com/jenkins/job/{job_name}/{seq:04d}/",
    }

    standard_os = {
        vendor: list(versions)
        for vendor, versions in base["test_scope"]["standard_os"].items()
    }
    customer_os = list(base["test_scope"]["customer_os"])
    if seq % 6 == 0:
        customer_os = customer_os[:4]
    elif seq % 13 == 0:
        customer_os = []
    families = _choose_families(rng, list(base["test_scope"]["product_families"]))
    data["test_scope"] = {
        "standard_os": standard_os,
        "customer_os": customer_os,
        "product_families": families,
    }

    executed = {
        family: max(8, BASE_EXECUTED.get(family, 25) + rng.randint(-6, 12))
        for family in families
    }

    target_failed = min(_failure_count_for(rng, conclusion), 4 * len(families))
    failed_per_family = {family: 0 for family in families}
    remaining = target_failed
    order = list(families)
    rng.shuffle(order)
    while remaining > 0:
        progressed = False
        for family in order:
            if remaining <= 0:
                break
            if failed_per_family[family] >= 3:
                continue
            failed_per_family[family] += 1
            remaining -= 1
            progressed = True
        if not progressed:
            for family in order:
                if remaining <= 0:
                    break
                if failed_per_family[family] < 4:
                    failed_per_family[family] += 1
                    remaining -= 1
            if remaining > 0:
                break

    per_product_family = []
    for family in families:
        failed = failed_per_family[family]
        per_product_family.append(
            {
                "product_family": family,
                "executed": executed[family],
                "passed": executed[family] - failed,
                "failed": failed,
            }
        )
    totals = {
        "executed": sum(row["executed"] for row in per_product_family),
        "passed": sum(row["passed"] for row in per_product_family),
        "failed": sum(row["failed"] for row in per_product_family),
    }

    issue_count = _issue_count_for(rng, conclusion, totals["failed"], seq)
    open_issues: list[dict[str, Any]] = []
    for _ in range(issue_count):
        issue_serial[0] += 1
        open_issues.append(_make_issue(rng, issue_serial[0], conclusion))

    data["test_results"] = {
        "totals": totals,
        "promotion_conclusion": conclusion,
        "per_product_family": per_product_family,
    }
    data["open_issues"] = open_issues

    if seq % 5 == 0:
        columns = [c for c in DEFAULT_COLUMNS if c != "Assignee"]
    elif seq % 7 == 0:
        columns = [
            c for c in DEFAULT_COLUMNS if c not in ("Triage Assignment", "Assignee")
        ]
    else:
        columns = list(DEFAULT_COLUMNS)
    config: dict[str, Any] = {
        "open_issue_columns": columns,
        "notes": list(base["report_config"]["notes"]),
    }
    if seq % 4 != 0:
        config["contact"] = "team-dl@example.com"
    data["report_config"] = config

    created_at = datetime.combine(report_date, time(17, 0)) + timedelta(
        minutes=(seq * 13) % 180
    )
    built_at = created_at - timedelta(minutes=3)
    return data, built_at, created_at


def build_mock_reports() -> list[dict[str, Any]]:
    base = json.loads(EXAMPLE_PATH.read_text(encoding="utf-8"))
    conclusions = _shuffled_conclusions()
    issue_serial = [0]
    reports: list[dict[str, Any]] = []
    for seq in range(1, COUNT + 1):
        conclusion = conclusions[seq - 1]
        jenkins, pipeline = _source_for(seq)
        data, built_at, created_at = _build_report(
            base, seq, conclusion, issue_serial
        )
        issues = report_engine.validate_report(data)
        if issues:
            details = "; ".join(f"{issue.path}: {issue.message}" for issue in issues)
            raise RuntimeError(f"Generated invalid mock report {data['build']['build_id']}: {details}")
        rendered = report_engine.render(data, built_at=built_at)
        html_issues = validate_html(
            rendered.html, max_bytes=10 * 1024 * 1024
        )
        if html_issues:
            details = "; ".join(f"{issue.path}: {issue.message}" for issue in html_issues)
            raise RuntimeError(f"Generated invalid HTML for {data['build']['build_id']}: {details}")
        reports.append(
            {
                "seq": seq,
                "jenkins": jenkins,
                "pipeline": pipeline,
                "data": data,
                "html": rendered.html,
                "built_at": built_at,
                "created_at": created_at,
            }
        )
    return reports


async def seed() -> tuple[int, int]:
    settings = get_settings()
    engine = create_engine(settings.database_url)
    session_factory = create_session_factory(engine)
    reports = build_mock_reports()
    created = 0
    existing = 0
    try:
        for item in reports:
            data = item["data"]
            created_at = item["created_at"]
            html = item["html"]
            jenkins = item["jenkins"]
            pipeline = item["pipeline"]
            data_digest = report_engine.canonical_digest(data)
            html_sha = sha256_hex(html)
            async with session_factory() as session:
                report = await session.scalar(
                    select(Report).where(
                        Report.jenkins == jenkins,
                        Report.pipeline == pipeline,
                        Report.report_type == data["report_type"],
                        Report.build_id == data["build"]["build_id"],
                        Report.branch == data["build"]["branch"],
                    )
                )
                if report is None and item["seq"] <= LEGACY_COUNT:
                    legacy = await session.scalar(
                        select(Report).where(
                            Report.jenkins == "",
                            Report.pipeline == "",
                            Report.report_type == data["report_type"],
                            Report.build_id == data["build"]["build_id"],
                            Report.branch == data["build"]["branch"],
                        )
                    )
                    if legacy is not None:
                        legacy.jenkins = jenkins
                        legacy.pipeline = pipeline
                        legacy.search_text = (
                            f"{jenkins} {pipeline} {legacy.search_text}".strip()
                        )
                        await session.commit()
                        existing += 1
                        continue
                latest = None
                if report is not None:
                    latest = await session.scalar(
                        select(ReportVersion)
                        .where(ReportVersion.report_id == report.id)
                        .order_by(ReportVersion.version_no.desc())
                        .limit(1)
                    )
                if (
                    latest is not None
                    and latest.data_digest == data_digest
                    and latest.html_sha256 == html_sha
                ):
                    existing += 1
                    continue
                result = await ingest_report(
                    session,
                    data=data,
                    html=html,
                    note="",
                    jenkins=jenkins,
                    pipeline=pipeline,
                )
            if result.outcome == "created":
                created += 1
                async with session_factory() as session:
                    await session.execute(
                        update(ReportVersion)
                        .where(
                            ReportVersion.report_id == result.report_id,
                            ReportVersion.version_no == result.version_no,
                        )
                        .values(created_at=created_at)
                    )
                    await session.execute(
                        update(Report)
                        .where(Report.id == result.report_id)
                        .values(created_at=created_at, updated_at=created_at)
                    )
                    await session.commit()
            else:
                existing += 1
    finally:
        await engine.dispose()
    return created, existing


def main() -> int:
    created, existing = asyncio.run(seed())
    total = created + existing
    print(f"Mock data ready: {total} reports ({created} created, {existing} already present)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
