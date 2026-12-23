from __future__ import annotations

import secrets
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.reporting import engine as report_engine
from app.services.html_artifacts import validate_html
from app.services.versioning import ingest_report

router = APIRouter(prefix="/api/v1", tags=["ingest"])


class ReportSubmission(BaseModel):
    data: dict[str, Any]
    html: str
    note: str = Field(default="", max_length=2000)
    jenkins: str = Field(min_length=1, max_length=200)
    pipeline: str = Field(min_length=1, max_length=200)

    @field_validator("jenkins", "pipeline", mode="before")
    @classmethod
    def strip_required_text(cls, value: Any) -> Any:
        return value.strip() if isinstance(value, str) else value


def require_token(
    request: Request,
    authorization: Annotated[str | None, Header()] = None,
) -> None:
    configured = request.app.state.settings.api_token
    if not configured:
        raise HTTPException(
            status_code=503, detail="Write API is disabled: API_TOKEN is not configured"
        )
    expected = f"Bearer {configured}"
    if not authorization or not secrets.compare_digest(authorization, expected):
        raise HTTPException(
            status_code=401,
            detail="Invalid API token",
            headers={"WWW-Authenticate": "Bearer"},
        )


def _invalid(errors: list[dict[str, str]]) -> JSONResponse:
    return JSONResponse(
        status_code=422,
        content={"detail": "Report validation failed", "errors": errors},
    )


@router.post(
    "/reports",
    status_code=201,
    dependencies=[Depends(require_token)],
    summary="Submit report JSON and pre-rendered HTML",
)
async def submit_report(
    body: ReportSubmission,
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> JSONResponse:
    settings = request.app.state.settings

    if len(body.html.encode("utf-8")) > settings.max_html_bytes:
        raise HTTPException(status_code=413, detail="HTML exceeds the size limit")

    data_issues = report_engine.validate_report(body.data)
    html_issues = validate_html(body.html, max_bytes=settings.max_html_bytes)
    if data_issues or html_issues:
        return _invalid(
            [
                {"path": issue.path, "message": issue.message}
                for issue in [*data_issues, *html_issues]
            ]
        )

    facts = report_engine.extract_facts(body.data)
    result = await ingest_report(
        session,
        data=body.data,
        html=body.html,
        note=body.note,
        jenkins=body.jenkins,
        pipeline=body.pipeline,
        facts=facts,
    )

    location = f"/reports/{result.report_id}?v={result.version_no}"
    payload = {
        "status": "created",
        "report_id": result.report_id,
        "version_no": result.version_no,
        "data_digest": report_engine.canonical_digest(body.data),
        "links": {
            "view": location,
            "download": f"/reports/{result.report_id}/versions/{result.version_no}/download",
        },
    }
    return JSONResponse(
        status_code=201,
        content=payload,
        headers={"Location": location},
    )
