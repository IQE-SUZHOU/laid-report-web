"""Report engine: report data JSON + template -> single-file offline HTML.

Built for the Linux DKMS Staging Daily Test Report (schema_version 1.1).
Library entry point:
    from app.reporting import engine
    rendered = engine.render(data, built_at=...)

Command line (see app/reporting/__main__.py):
    uv run python -m app.reporting --data data.json --out report.html
    uv run python -m app.reporting --data data.json --template ./my-template.html

Path resolution order:
    template: --template -> ./template.html -> app/reporting/template.html
    data:     --data     -> ./data.json
    out:      --out      -> ./report.html
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import anyio
from jinja2 import Environment, FileSystemLoader, StrictUndefined
from jsonschema import Draft202012Validator

from app.services.diagnostics import Issue

REPORT_DIR = Path(__file__).resolve().parent
SCHEMA_PATH = REPORT_DIR / "data.schema.json"
TEMPLATE_PATH = REPORT_DIR / "template.html"

TEMPLATE_VERSION = "3.2.0"

REPORT_TITLES = {
    "dkms_staging_daily_test": "Linux DKMS Staging Daily Test Report",
}
OS_VENDOR_LABELS = {
    "ubuntu": "Ubuntu",
    "rhel": "RHEL",
    "debian": "Debian",
    "sles": "SLES",
}
PROMOTION_STATUS_BY_CONCLUSION = {
    "PROMOTABLE": "promotable",
    "REVIEW_REQUIRED": "review-required",
    "BLOCKED": "blocked",
}
ISSUE_COLUMN_TYPES = {
    "Key": "text",
    "Summary": "text",
    "Affected Test Cases": "text",
    "ASIC": "text",
    "Priority": "text",
    "Triage Assignment": "text",
    "Assignee": "text",
    "Reporter": "text",
    "Open Days": "num",
}
ISSUE_COLUMN_FIELDS = {
    "Key": "key",
    "Summary": "summary",
    "Affected Test Cases": "affected_test_cases",
    "ASIC": "asic",
    "Priority": "priority",
    "Triage Assignment": "triage_text",
    "Assignee": "assignee",
    "Reporter": "reporter_text",
    "Open Days": "open_days",
}

# Output self-check: the floor for an offline report is "no external dependency
# that loads automatically + no unrendered placeholders". A plain <a href> only
# navigates on user click and does not fire a request when the report opens, so
# it is not banned.
PLACEHOLDER_RE = re.compile(r"\{\{|\{%")
EXTERNAL_PATTERNS = [
    (re.compile(r"<script[^>]+\bsrc\s*=", re.I), "external script <script src>"),
    (re.compile(r"<link[^>]+\bhref\s*=", re.I), "external resource <link href>"),
    (re.compile(r"@import\b", re.I), "CSS @import"),
    (re.compile(r"url\(\s*['\"]?https?:", re.I), "remote CSS url()"),
    (re.compile(r"<(?:img|iframe|source|video|audio|embed|object)[^>]+\bsrc\s*=\s*['\"]https?:", re.I),
     "remote resource src"),
    (re.compile(r"\bsrcset\s*=\s*['\"]https?:", re.I), "remote srcset"),
]


class BuildError(Exception):
    """Raised when data or template violates a constraint."""


@dataclass(frozen=True)
class Diagnostic:
    """A validation problem tied to a data path (empty for document-level)."""

    path: str
    message: str


class ReportValidationError(BuildError):
    """Raised by render() when data fails validation."""

    def __init__(self, diagnostics: list[Diagnostic]):
        self.diagnostics = list(diagnostics)
        super().__init__("\n".join(d.message for d in self.diagnostics))


@dataclass(frozen=True)
class Rendered:
    html: str
    data_digest: str
    template_version: str
    built_at: str
    warnings: tuple[str, ...] = ()


# --------------------------------------------------------------------------- #
# Normalization helpers
# --------------------------------------------------------------------------- #
def vendor_label(key: str) -> str:
    return OS_VENDOR_LABELS.get(key, key[:1].upper() + key[1:])


# --------------------------------------------------------------------------- #
# Validation: fail the build rather than render blanks or undefined values
# --------------------------------------------------------------------------- #
def _path_text(parts) -> str:
    loc = ""
    for part in parts:
        loc += f"[{part}]" if isinstance(part, int) else (f".{part}" if loc else str(part))
    return loc


def _schema_diagnostics(data: Any) -> list[Diagnostic]:
    try:
        schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise BuildError(f"Unable to load JSON Schema {SCHEMA_PATH}: {exc}") from exc
    validator = Draft202012Validator(schema)
    errors = sorted(validator.iter_errors(data), key=lambda e: [str(p) for p in e.absolute_path])
    return [Diagnostic(_path_text(err.absolute_path), err.message) for err in errors]


def validate_schema(data) -> None:
    """Validate data against the bundled JSON Schema before cross_check()."""
    diagnostics = _schema_diagnostics(data)
    if diagnostics:
        lines = [f"{d.path or '<root>'}: {d.message}" for d in diagnostics]
        raise BuildError("Schema validation failed:\n" + "\n".join(lines))


def _cross_diagnostics(data: dict) -> list[Diagnostic]:
    """Cross-field consistency checks, each tied to the field that should change."""
    errors: list[Diagnostic] = []

    def add(path: str, message: str) -> None:
        errors.append(Diagnostic(path, message))

    families = data["test_results"]["per_product_family"]
    scope_names = data["test_scope"]["product_families"]
    result_names = [fam["product_family"] for fam in families]

    for i, fam in enumerate(families):
        if fam["passed"] + fam["failed"] != fam["executed"]:
            add(
                f"test_results.per_product_family[{i}].passed",
                f"Inconsistent counts: {fam['product_family']} passed {fam['passed']} + "
                f"failed {fam['failed']} != executed {fam['executed']}",
            )

    dup_families = sorted({n for n in result_names if result_names.count(n) > 1})
    if dup_families:
        add(
            "test_results.per_product_family",
            "Duplicate product families in test_results.per_product_family: " + ", ".join(dup_families),
        )
    missing_results = [n for n in scope_names if n not in result_names]
    extra_results = [n for n in result_names if n not in scope_names]
    if missing_results or extra_results:
        parts = []
        if missing_results:
            parts.append("missing results for " + ", ".join(missing_results))
        if extra_results:
            parts.append("results not in test_scope " + ", ".join(extra_results))
        add("test_results.per_product_family", "Product family scope mismatch: " + "; ".join(parts))

    issue_keys = [issue["key"] for issue in data["open_issues"]]
    dup_keys = sorted({k for k in issue_keys if issue_keys.count(k) > 1})
    if dup_keys:
        add("open_issues", f"Duplicate issue keys: {', '.join(dup_keys)}")

    computed_totals = {
        "executed": sum(f["executed"] for f in families),
        "passed": sum(f["passed"] for f in families),
        "failed": sum(f["failed"] for f in families),
    }
    reported_totals = data["test_results"]["totals"]
    for key in ("executed", "passed", "failed"):
        got = reported_totals[key]
        if got != computed_totals[key]:
            add(
                f"test_results.totals.{key}",
                f"Totals mismatch: test_results.totals.{key} is {got} "
                f"but product families sum to {computed_totals[key]}",
            )
    return errors


def validate_report_data(data: Any) -> list[Diagnostic]:
    """Return every structural and cross-field problem with a value."""
    schema_errors = _schema_diagnostics(data)
    if schema_errors:
        return schema_errors
    return _cross_diagnostics(data)


def _cross_summary(data: dict) -> list[str]:
    families = data["test_results"]["per_product_family"]
    totals = data["test_results"]["totals"]
    return [
        f"Product family totals: Executed {totals['executed']:,} / Passed {totals['passed']:,} / "
        f"Failed {totals['failed']:,}; every family satisfies passed + failed = executed",
        "test_results.totals matches the sums of per_product_family",
        f"{len(data['open_issues'])} open issues, all keys unique; "
        f"promotion conclusion {data['test_results']['promotion_conclusion']}",
    ]


def cross_check(data: dict) -> list[str]:
    """Cross-field consistency check: raise with all problems, else return summary."""
    diagnostics = _cross_diagnostics(data)
    if diagnostics:
        raise BuildError("\n".join(d.message for d in diagnostics))
    return _cross_summary(data)


# --------------------------------------------------------------------------- #
# Template filters: formatting is defined in one place; templates do no math
# --------------------------------------------------------------------------- #
def int_fmt(v) -> str:
    return f"{v:,.0f}"


def pct(v, digits: int = 1) -> str:
    return f"{v:.{digits}f}%"


# --------------------------------------------------------------------------- #
# Aggregation: templates only receive precomputed values
# --------------------------------------------------------------------------- #
def build_context(data: dict, digest: str, built_at: str) -> dict:
    report_title = data["report_title"]
    notice = data.get("sanitization_note", "")

    scope = data["test_scope"]
    os_standard = [
        {"vendor": vendor_label(key), "versions": versions}
        for key, versions in scope["standard_os"].items()
    ]
    os_customer = scope.get("customer_os", [])

    families = []
    for fam in data["test_results"]["per_product_family"]:
        rate = fam["passed"] / fam["executed"] * 100 if fam["executed"] else 0.0
        families.append({
            **fam,
            "pass_rate": rate,
            "pass_rate_text": pct(rate) if fam["executed"] else "—",
        })

    totals = data["test_results"]["totals"]
    total_executed = totals["executed"]
    total_passed = totals["passed"]
    total_failed = totals["failed"]
    pass_rate = total_passed / total_executed * 100 if total_executed else 0.0
    pass_rate_text = pct(pass_rate) if total_executed else "—"

    issues = []
    for issue in data["open_issues"]:
        triage_text = issue["triage_assignment"] if issue["triage_assignment"] is not None else "-"
        search_parts = [
            issue["key"], issue["tracker"], issue["summary"], issue["priority"],
            triage_text, *(["unassigned"] if issue["triage_assignment"] is None else []),
            issue["assignee"], issue["asic"], issue["asic_raw"], issue["affected_test_cases"],
        ]
        search_text = " ".join(search_parts).lower()
        if issue["open_days"] >= 90:
            aging = "age-critical"
        elif issue["open_days"] >= 30:
            aging = "age-warn"
        else:
            aging = ""
        issues.append({
            **issue,
            "triage_text": triage_text,
            "reporter_text": "-",
            "search_text": search_text,
            "aging": aging,
        })

    issue_count = len(issues)
    long_open_count = sum(1 for it in issues if it["open_days"] >= 90)

    aging_defs = [
        ("0-7d", 0, 7, "#2bb39a"),
        ("8-30d", 8, 30, "#2f6fed"),
        ("31-89d", 31, 89, "#f0a92e"),
        ("90d+", 90, None, "#d92d20"),
    ]
    aging_buckets = [
        {
            "label": label,
            "color": color,
            "value": sum(
                1 for it in issues
                if it["open_days"] >= lo and (hi is None or it["open_days"] <= hi)
            ),
        }
        for label, lo, hi, color in aging_defs
    ]

    priorities = sorted({it["priority"] for it in issues})
    config = data["report_config"]
    issue_columns = [
        {
            "name": name,
            "field": ISSUE_COLUMN_FIELDS[name],
            "type": ISSUE_COLUMN_TYPES[name],
        }
        for name in config["open_issue_columns"]
    ]

    issue_urls = {issue["key"]: issue.get("url", "") for issue in data["open_issues"]}
    ticket_summary = data["ticket_summary"]
    ticket_items = [
        {**item, "url": issue_urls.get(item["key"], "")}
        for item in ticket_summary["items"]
    ]

    conclusion = data["test_results"]["promotion_conclusion"]
    promotion = {
        "conclusion": conclusion,
        "status": PROMOTION_STATUS_BY_CONCLUSION[conclusion],
    }

    raw_build = data["build"]
    build = {
        **raw_build,
        "commit_url": raw_build.get("commit_url", ""),
        "jenkins_job_url": list(raw_build.get("jenkins_job_url", [])),
    }

    return {
        "report_title": report_title,
        "notice": notice,
        "build": build,
        "os_standard": os_standard,
        "os_customer": os_customer,
        "families": families,
        "product_family_names": scope["product_families"],
        "total_executed": total_executed,
        "total_passed": total_passed,
        "total_failed": total_failed,
        "pass_rate": pass_rate,
        "pass_rate_text": pass_rate_text,
        "promotion": promotion,
        "issues": issues,
        "issue_count": issue_count,
        "long_open_count": long_open_count,
        "issue_columns": issue_columns,
        "ticket_lead": ticket_summary["lead"],
        "ticket_items": ticket_items,
        "aging_buckets": aging_buckets,
        "priorities": priorities,
        "footer_notes": config["notes"],
        "contact": config.get("contact", ""),
        "template_version": TEMPLATE_VERSION,
        "data_digest": digest,
        "built_at": built_at,
    }


# --------------------------------------------------------------------------- #
# Output self-check
# --------------------------------------------------------------------------- #
def self_check(html: str, allow_external: bool) -> tuple[list[str], list[str]]:
    errors: list[str] = []
    warnings: list[str] = []

    if PLACEHOLDER_RE.search(html):
        errors.append("Output still contains unrendered placeholders ({{ or {%); "
                      "check template syntax or whether StrictUndefined was bypassed")
    if "Content-Security-Policy" not in html:
        warnings.append("Missing CSP meta; offline behavior cannot be verified "
                        "(default-src 'none' recommended)")
    if "</html>" not in html.rstrip()[-40:].lower():
        errors.append("Output does not end with </html>; it may be truncated")
    for pattern, label in EXTERNAL_PATTERNS:
        if pattern.search(html):
            (warnings if allow_external else errors).append(
                f"Detected {label}; output would depend on external resources")
    size_kb = len(html.encode("utf-8")) / 1024
    if size_kb > 3072:
        warnings.append(f"Output is {size_kb:.0f} KB, which is large; consider compressing "
                        "inline fonts/images or using external references (if allowed)")
    return errors, warnings


# --------------------------------------------------------------------------- #
# Public render API and build
# --------------------------------------------------------------------------- #
def canonical_json(data: Any) -> str:
    """Stable JSON used for content identity, independent of formatting."""
    return json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def data_digest(data: Any) -> str:
    return hashlib.sha256(canonical_json(data).encode("utf-8")).hexdigest()


def _resolve_built_at(value) -> dt.datetime:
    if isinstance(value, dt.datetime):
        return value
    if isinstance(value, str):
        for fmt in ("%Y-%m-%d %H:%M",):
            try:
                return dt.datetime.strptime(value, fmt)
            except ValueError:
                pass
        return dt.datetime.fromisoformat(value)
    epoch = os.environ.get("SOURCE_DATE_EPOCH")
    return dt.datetime.fromtimestamp(int(epoch)) if epoch else dt.datetime.now()


def _render_html(
    data: dict,
    template_path: Path | None,
    built_at,
    allow_external: bool,
) -> Rendered:
    template = template_path or TEMPLATE_PATH
    raw_template = Path(template).expanduser()
    if not raw_template.is_file():
        raise BuildError(f"Template file not found: {raw_template}")
    template_path = raw_template.resolve()

    stamp = _resolve_built_at(built_at)
    built_at_text = stamp.strftime("%Y-%m-%d %H:%M")
    digest = data_digest(data)

    env = Environment(
        loader=FileSystemLoader(str(template_path.parent)),
        undefined=StrictUndefined,   # a typo in a template field fails the build instead of rendering blank
        autoescape=True,             # < & " in data are always escaped so they cannot break the document
        trim_blocks=True,
        lstrip_blocks=True,
    )
    env.filters.update(int_fmt=int_fmt, pct=pct)
    ctx = build_context(data, digest, built_at_text)
    html = env.get_template(template_path.name).render(**ctx)

    errors, warnings = self_check(html, allow_external)
    if errors:
        raise BuildError("Output self-check failed:\n" + "\n".join(errors))

    header = f"<!-- build: template v{TEMPLATE_VERSION} | data sha256:{digest[:10]} | {built_at_text} -->\n"
    return Rendered(
        html=header + html,
        data_digest=digest,
        template_version=TEMPLATE_VERSION,
        built_at=built_at_text,
        warnings=tuple(warnings),
    )


def render(
    data: dict,
    *,
    built_at: dt.datetime | None = None,
    template_path: Path | None = None,
    allow_external: bool = False,
) -> Rendered:
    """Validate data, render it, and return the HTML plus provenance.

    Raises ReportValidationError (with path-bearing diagnostics) when the data is
    invalid, and BuildError for template/output failures.
    """
    diagnostics = validate_report_data(data)
    if diagnostics:
        raise ReportValidationError(diagnostics)
    return _render_html(data, template_path, built_at, allow_external)


def report_title(report_type: str) -> str:
    return REPORT_TITLES.get(report_type, report_type)


def _issues(diagnostics: list[Diagnostic]) -> list[Issue]:
    return [Issue(path=d.path, message=d.message) for d in diagnostics]


def validate_report(data: Any) -> list[Issue]:
    return _issues(validate_report_data(data))


def canonical_digest(data: dict) -> str:
    return data_digest(data)


class Renderer:
    def __init__(self, concurrency: int = 2):
        self._semaphore = anyio.Semaphore(max(1, concurrency))

    async def render(self, data: dict, *, built_at: dt.datetime | None = None) -> Rendered:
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
    ctx = build_context(data, "", "")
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
    for issue in ctx["issues"]:
        parts.extend(
            [
                issue["search_text"],
                str(issue["open_days"]),
            ]
        )
    parts.append(ctx["ticket_lead"])
    for item in ctx["ticket_items"]:
        parts.extend([item["key"], item["text"], item["meta"]])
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
        failed_case_count=ctx["total_failed"],
        issue_count=ctx["issue_count"],
        search_text=" ".join(part for part in parts if part).lower(),
    )
