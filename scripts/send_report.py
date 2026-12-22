#!/usr/bin/env python3
"""Send a test report to the report-web service via the write API.

Supports offline-report-html schema_version 1.0 (legacy) and 1.1 (current).

Usage examples:

  # 1) Data-only: script builds HTML with the bundled template, then submits.
  uv run python scripts/send_report.py \\
      --data skills/offline-report-html/assets/data.1.example.json \\
      --jenkins jenkins-a \\
      --pipeline nightly-regression \\
      --note "nightly report"

  # 2) Pre-built HTML: skip rendering, submit as-is.
  uv run python scripts/send_report.py \\
      --data data.json --html report.html \\
      --jenkins jenkins-a --pipeline nightly-regression

Environment variables (lowest precedence, overridden by CLI flags):
  REPORTWEB_URL   base URL of the service (default http://127.0.0.1:8000)
  API_TOKEN       required Bearer token for /api/v1/reports
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

PROJECT_ROOT = Path(__file__).resolve().parents[1]
BEIJING_TZ = ZoneInfo("Asia/Shanghai")


# --------------------------------------------------------------------------- #
# Argument parsing
# --------------------------------------------------------------------------- #
def parse_args(argv: list[str]) -> argparse.Namespace:
    p = argparse.ArgumentParser(
        description="Submit a test report (JSON + HTML) to the report-web API.",
    )
    p.add_argument(
        "--data",
        required=True,
        help=(
            "Path to the report JSON (offline-report-html schema_version "
            "1.0 or 1.1; see skills/offline-report-html/references/data-schema.md)."
        ),
    )
    p.add_argument(
        "--html",
        default=None,
        help=(
            "Path to a pre-rendered HTML file. If omitted, the bundled "
            "offline-report-html build script renders one from --data."
        ),
    )
    p.add_argument(
        "--template",
        default=None,
        help="Template file for the built-in renderer (default: skill asset).",
    )
    p.add_argument(
        "--html-out",
        default=None,
        help=(
            "If rendering HTML from --data (i.e. --html was not provided), "
            "also write the rendered HTML to this path before submitting."
        ),
    )
    p.add_argument(
        "--url",
        default=os.environ.get("REPORTWEB_URL", "http://127.0.0.1:8000"),
        help="Service base URL (env REPORTWEB_URL).",
    )
    p.add_argument(
        "--token",
        default=os.environ.get("API_TOKEN", ""),
        help="API Bearer token (env API_TOKEN). Required.",
    )
    p.add_argument("--jenkins", default="", help="Jenkins instance identifier.")
    p.add_argument("--pipeline", default="", help="Pipeline identifier.")
    p.add_argument("--note", default="", help="Optional submission note.")
    p.add_argument(
        "--timeout",
        type=int,
        default=30,
        help="HTTP timeout seconds (default 30).",
    )
    return p.parse_args(argv)


# --------------------------------------------------------------------------- #
# Build HTML from data.json when the caller didn't supply --html
# --------------------------------------------------------------------------- #
def _build_html(data: dict, template_path: Path | None) -> str:
    """Render HTML from report data using the bundled offline-report-html skill.

    Uses the project's own `skills/offline-report-html/scripts/build.py` module
    directly (in-process) so we don't need to spawn a subprocess.
    """
    import importlib.util
    import sys as _sys

    build_path = PROJECT_ROOT / "skills" / "offline-report-html" / "scripts" / "build.py"
    spec = importlib.util.spec_from_file_location("offline_report_build", build_path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Cannot load report builder from {build_path}")
    module = importlib.util.module_from_spec(spec)
    _sys.modules[spec.name] = module
    spec.loader.exec_module(module)

    rendered = module.render_report(
        data,
        template_path=template_path,
        built_at=datetime.now(BEIJING_TZ),
    )
    return rendered.html


# --------------------------------------------------------------------------- #
# HTTP submission
# --------------------------------------------------------------------------- #
def submit(
    *,
    base_url: str,
    token: str,
    data: dict,
    html: str,
    note: str,
    jenkins: str,
    pipeline: str,
    timeout: int,
) -> dict:
    url = base_url.rstrip("/") + "/api/v1/reports"
    body = json.dumps(
        {
            "data": data,
            "html": html,
            "note": note,
            "jenkins": jenkins,
            "pipeline": pipeline,
        },
        ensure_ascii=False,
    ).encode("utf-8")

    request = urllib.request.Request(
        url,
        data=body,
        method="POST",
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        },
    )

    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read().decode("utf-8")
            payload = json.loads(raw) if raw else {}
            payload["_http_status"] = response.status
            payload["_location"] = response.headers.get("Location")
            return payload
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        try:
            payload = json.loads(body) if body else {}
        except json.JSONDecodeError:
            payload = {"detail": body}
        payload["_http_status"] = exc.code
        raise _ApiError(payload) from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"Network error: {exc.reason}") from exc


class _ApiError(Exception):
    """Raised when the API returns a non-2xx response."""

    def __init__(self, payload: dict):
        self.payload = payload
        status = payload.get("_http_status", "?")
        detail = payload.get("detail", "")
        errors = payload.get("errors") or []
        summary = f"HTTP {status}"
        if detail:
            summary += f": {detail}"
        if errors:
            summary += "\n" + "\n".join(
                f"  - [{e.get('path', '')}] {e.get('message', '')}" for e in errors
            )
        super().__init__(summary)


# --------------------------------------------------------------------------- #
# Entry point
# --------------------------------------------------------------------------- #
def _normalize_schema_version(data: dict) -> None:
    original = data.get("schema_version")
    if original not in (None, "1.0"):
        return
    results = data.get("test_results")
    looks_v11 = (
        "report_title" in data
        and "expected" not in data
        and isinstance(results, dict)
        and "totals" in results
        and "promotion_conclusion" in results
        and "failed_cases" not in results
    )
    if looks_v11:
        data["schema_version"] = "1.1"
        print(
            "• Note: payload is schema 1.1 but schema_version was "
            f"{original!r}; treating it as 1.1."
        )


def _report_summary(data: dict) -> str:
    schema_version = str(data.get("schema_version", "1.0"))
    results = data.get("test_results") or {}
    if schema_version == "1.1":
        totals = results.get("totals") or {}
        conclusion = results.get("promotion_conclusion", "?")
    else:
        expected = data.get("expected") or {}
        totals = expected.get("totals") or {}
        conclusion = expected.get("promotion_conclusion", "?")
    return (
        f"schema_version={schema_version} "
        f"executed={totals.get('executed', '?')} "
        f"passed={totals.get('passed', '?')} "
        f"failed={totals.get('failed', '?')} "
        f"conclusion={conclusion}"
    )


def _print_build_error(exc: Exception) -> None:
    diagnostics = getattr(exc, "diagnostics", None)
    if diagnostics:
        print("✗ Data validation failed:", file=sys.stderr)
        for item in diagnostics:
            path = getattr(item, "path", "")
            message = getattr(item, "message", str(item))
            prefix = f"[{path}] " if path else ""
            print(f"  - {prefix}{message}", file=sys.stderr)
        return
    print(f"✗ HTML build failed: {exc}", file=sys.stderr)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv if argv is not None else sys.argv[1:])

    if not args.token:
        print(
            "✗ API token is required. Set --token or the API_TOKEN env var.",
            file=sys.stderr,
        )
        return 2

    data_path = Path(args.data).expanduser()
    if not data_path.is_file():
        print(f"✗ Data file not found: {data_path}", file=sys.stderr)
        return 2

    print(f"• Loading report data from {data_path}")
    try:
        data = json.loads(data_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        print(f"✗ {data_path.name} is not valid JSON: {exc}", file=sys.stderr)
        return 1

    _normalize_schema_version(data)

    html: str
    if args.html:
        html_path = Path(args.html).expanduser()
        if not html_path.is_file():
            print(f"✗ HTML file not found: {html_path}", file=sys.stderr)
            return 2
        html = html_path.read_text(encoding="utf-8")
        print(f"• Using pre-rendered HTML from {html_path} ({len(html.encode('utf-8')) / 1024:.1f} KB)")
    else:
        template_path = Path(args.template).expanduser() if args.template else None
        if template_path and not template_path.is_file():
            print(f"✗ Template file not found: {template_path}", file=sys.stderr)
            return 2
        print("• Building HTML from data.json ...")
        try:
            html = _build_html(data, template_path)
        except Exception as exc:
            _print_build_error(exc)
            return 1
        if args.html_out:
            out_path = Path(args.html_out).expanduser()
            out_path.write_text(html, encoding="utf-8")
            print(f"• Wrote rendered HTML to {out_path}")
        print(f"• Built HTML ({len(html.encode('utf-8')) / 1024:.1f} KB)")

    build_id = data.get("build", {}).get("build_id", "?")
    branch = data.get("build", {}).get("branch", "?")
    report_type = data.get("report_type", "?")
    jenkins = args.jenkins
    pipeline = args.pipeline

    print(f"• Submitting {report_type} / {build_id} ({branch}) to {args.url}")
    print(f"  {_report_summary(data)}")
    if jenkins or pipeline:
        print(f"  source: jenkins={jenkins!r} pipeline={pipeline!r}")

    try:
        result = submit(
            base_url=args.url,
            token=args.token,
            data=data,
            html=html,
            note=args.note,
            jenkins=jenkins,
            pipeline=pipeline,
            timeout=args.timeout,
        )
    except _ApiError as exc:
        print(f"✗ API error:\n{exc}", file=sys.stderr)
        return 1
    except RuntimeError as exc:
        print(f"✗ {exc}", file=sys.stderr)
        return 1

    view_url = args.url.rstrip("/") + (result.get("links", {}).get("view") or "")
    print(f"✓ Created report_id={result['report_id']} version_no={result['version_no']}")
    if view_url:
        print(f"  view:    {view_url}")
    if result.get("_location"):
        print(f"  api_loc: {result['_location']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
