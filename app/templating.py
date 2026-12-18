from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any

from fastapi import Request
from fastapi.templating import Jinja2Templates

from app.services.report_engine import report_title

TEMPLATE_DIR = Path(__file__).parent / "templates"


def _auth_context(request: Request) -> dict[str, Any]:
    return {
        "auth_enabled": bool(getattr(request.app.state, "auth_enabled", False)),
        "current_user": getattr(request.state, "user", None),
    }


templates = Jinja2Templates(
    directory=str(TEMPLATE_DIR), context_processors=[_auth_context]
)


def format_dt(value: datetime | None) -> str:
    if value is None:
        return "—"
    return value.strftime("%Y-%m-%d %H:%M UTC")


def source_label(source: str) -> str:
    return {
        "edit": "App Edit",
        "restore": "Restored",
    }.get(source, source)


def conclusion_class(conclusion: str) -> str:
    return {
        "PROMOTABLE": "badge-success",
        "CONDITIONAL": "badge-warning",
        "BLOCKED": "badge-error",
    }.get(conclusion, "badge-ghost")


def delivery_status_class(status: str) -> str:
    return {
        "sent": "badge-success",
        "failed": "badge-error",
        "pending": "badge-info",
    }.get(status, "badge-ghost")


templates.env.filters["dt"] = format_dt
templates.env.filters["source_label"] = source_label
templates.env.filters["conclusion_class"] = conclusion_class
templates.env.filters["delivery_class"] = delivery_status_class
templates.env.globals["report_title"] = report_title
