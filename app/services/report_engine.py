from __future__ import annotations

import importlib.util
import sys
from dataclasses import dataclass
from datetime import datetime
from functools import lru_cache
from pathlib import Path
from typing import Any

import anyio

from app.services.diagnostics import Issue

PROJECT_ROOT = Path(__file__).resolve().parents[2]
SKILL_ROOT = PROJECT_ROOT / "skills" / "offline-report-html"
ENGINE_PATH = SKILL_ROOT / "scripts" / "build.py"


@lru_cache
def _engine():
    spec = importlib.util.spec_from_file_location("offline_report_engine", ENGINE_PATH)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Cannot load report engine from {ENGINE_PATH}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def report_title(report_type: str) -> str:
    return _engine().REPORT_TITLES.get(report_type, report_type)


def _issues(diagnostics) -> list[Issue]:
    return [Issue(path=d.path, message=d.message) for d in diagnostics]


def validate_report(data: Any) -> list[Issue]:
    return _issues(_engine().validate_report_data(data))


def canonical_digest(data: dict) -> str:
    return _engine().data_digest(data)


@dataclass(frozen=True)
class Rendered:
    html: str
    data_digest: str
    template_version: str
    built_at: str


def render(data: dict, *, built_at: datetime | None = None) -> Rendered:
    result = _engine().render_report(data, built_at=built_at)
    return Rendered(
        html=result.html,
        data_digest=result.data_digest,
        template_version=result.template_version,
        built_at=result.built_at,
    )


class Renderer:
    def __init__(self, concurrency: int = 2):
        self._semaphore = anyio.Semaphore(max(1, concurrency))

    async def render(self, data: dict, *, built_at: datetime | None = None) -> Rendered:
        async with self._semaphore:
            return await anyio.to_thread.run_sync(
                lambda: render(data, built_at=built_at)
            )


@dataclass(frozen=True)
class ReportFacts:
    report_type: str
    build_id: str
    branch: str
    report_date: str
    conclusion: str
    total_executed: int
    total_passed: int
    total_failed: int
    failed_case_count: int
    issue_count: int
    search_text: str


def extract_facts(data: dict) -> ReportFacts:
    ctx = _engine().build_context(data, "", "")
    build = data["build"]
    parts: list[str] = [
        ctx["report_title"],
        data["report_type"],
        build["build_id"],
        build.get("commit", ""),
        build["report_date"],
        build["branch"],
        ctx["promotion"]["conclusion"],
        *data["test_scope"]["product_families"],
    ]
    for fc in ctx["failed_cases"]:
        parts.extend(
            [
                fc["id"],
                fc["test_case"],
                fc["product_family"],
                fc["asic"],
                fc["os"],
                fc["error_summary"],
            ]
        )
    for issue in ctx["issues"]:
        parts.extend(
            [
                issue["search_text"],
                str(issue["open_days"]),
            ]
        )
    rules = data["report_config"].get("promotion_rules")
    if rules:
        parts.extend(rules["blocking_conditions"])
    parts.extend(data["report_config"]["notes"])
    if data["report_config"].get("contact"):
        parts.append(data["report_config"]["contact"])

    return ReportFacts(
        report_type=data["report_type"],
        build_id=build["build_id"],
        branch=build["branch"],
        report_date=build["report_date"],
        conclusion=ctx["promotion"]["conclusion"],
        total_executed=ctx["total_executed"],
        total_passed=ctx["total_passed"],
        total_failed=ctx["total_failed"],
        failed_case_count=ctx["failed_case_count"],
        issue_count=ctx["issue_count"],
        search_text=" ".join(part for part in parts if part).lower(),
    )
