#!/usr/bin/env python3
"""Offline report builder: data.json + template.html -> single-file report.html.

Built for the Linux DKMS Staging Daily Test Report (schema_version 1.0 and 1.1):
    python3 <skill>/scripts/build.py --data data.json --out report.html
    python3 <skill>/scripts/build.py --data data.json --template ./my-template.html

Path resolution order:
    template: --template -> ./template.html -> <skill>/assets/template.html
    data:     --data     -> ./data.json
    out:      --out      -> ./report.html

Dependencies: jinja2 and jsonschema (pip install jinja2 jsonschema). Everything
else is in the standard library.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import re
import sys
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from jinja2 import Environment, FileSystemLoader, StrictUndefined
from jsonschema import Draft202012Validator

SKILL_ROOT = Path(__file__).resolve().parent.parent
SCHEMA_PATH = SKILL_ROOT / "references" / "data.schema.json"

TEMPLATE_VERSION = "3.1.0"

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
    "CONDITIONAL": "conditional",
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
    "reporter": "text",
    "Open Days": "num",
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
    """Raised when data or template violates a constraint; main prints it."""


@dataclass(frozen=True)
class Diagnostic:
    """A validation problem tied to a data path (empty for document-level)."""

    path: str
    message: str


class ReportValidationError(BuildError):
    """Raised by render_report when data fails validation."""

    def __init__(self, diagnostics: list[Diagnostic]):
        self.diagnostics = list(diagnostics)
        super().__init__("\n".join(d.message for d in self.diagnostics))


@dataclass(frozen=True)
class RenderedReport:
    html: str
    data_digest: str
    template_version: str
    built_at: str
    warnings: tuple[str, ...] = ()


# --------------------------------------------------------------------------- #
# Normalization helpers
# --------------------------------------------------------------------------- #
def expand_asic_tokens(text: str) -> list[str]:
    """Expand shorthand ASIC strings such as 'Navi2x/3x/4x' into full tokens.

    Continuation segments that start with a digit inherit the leading alphabetic
    prefix of the first segment. Other segments (e.g. 'Navi3x passthrough')
    remain single tokens.
    """
    parts = [part.strip() for part in text.split("/")]
    if any(not part for part in parts):
        raise ValueError("ASIC string contains an empty segment")
    match = re.match(r"^([A-Za-z]+)", parts[0])
    prefix = match.group(1) if match else ""
    tokens: list[str] = []
    for index, part in enumerate(parts):
        if index > 0 and re.match(r"^\d", part):
            if not prefix:
                raise ValueError(
                    f"cannot expand ASIC shorthand segment '{part}' without an alphabetic prefix"
                )
            part = prefix + part
        tokens.append(part)
    return tokens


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
    """Validate data against references/data.schema.json before validate()."""
    diagnostics = _schema_diagnostics(data)
    if diagnostics:
        lines = [f"{d.path or '<root>'}: {d.message}" for d in diagnostics]
        raise BuildError("Schema validation failed:\n" + "\n".join(lines))


def _is_v11(data: dict) -> bool:
    return data.get("schema_version") == "1.1"


def _semantic_diagnostics(data: dict) -> list[Diagnostic]:
    if _is_v11(data):
        return []
    errors: list[Diagnostic] = []
    for i, issue in enumerate(data["open_issues"]):
        base = f"open_issues[{i}]"
        try:
            expand_asic_tokens(issue["asic"])
        except ValueError as exc:
            errors.append(Diagnostic(f"{base}.asic", str(exc)))
        created = issue["created"]
        try:
            dt.date.fromisoformat(created)
        except ValueError:
            errors.append(Diagnostic(f"{base}.created", f"is not a valid calendar date: {created}"))
    return errors


def validate(data: dict) -> None:
    """Semantic checks that JSON Schema cannot express (dates, shorthand parsing)."""
    diagnostics = _semantic_diagnostics(data)
    if diagnostics:
        raise BuildError("\n".join(f"{d.path}: {d.message}" for d in diagnostics))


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
    known_issue_keys = set(issue_keys)

    total_executed = sum(f["executed"] for f in families)
    total_passed = sum(f["passed"] for f in families)
    total_failed = sum(f["failed"] for f in families)
    computed_totals = {
        "executed": total_executed,
        "passed": total_passed,
        "failed": total_failed,
    }

    if _is_v11(data):
        totals = data["test_results"]["totals"]
        for key in ("executed", "passed", "failed"):
            got = totals[key]
            if got != computed_totals[key]:
                add(
                    f"test_results.totals.{key}",
                    f"Reported totals mismatch: test_results.totals.{key} is {got} "
                    f"but computed {computed_totals[key]}",
                )
        return errors

    failed_cases = data["test_results"]["failed_cases"]
    failed_ids = [fc["id"] for fc in failed_cases]
    dup_failed = sorted({i for i in failed_ids if failed_ids.count(i) > 1})
    if dup_failed:
        add("test_results.failed_cases", "Duplicate failed case ids: " + ", ".join(dup_failed))
    unknown_failed_families = sorted(
        {fc["product_family"] for fc in failed_cases} - set(scope_names)
    )
    if unknown_failed_families:
        add(
            "test_results.failed_cases",
            "failed_cases references product family not in test_scope: "
            + ", ".join(unknown_failed_families),
        )

    failed_counts = Counter(fc["product_family"] for fc in failed_cases)
    for i, fam in enumerate(families):
        actual = failed_counts.get(fam["product_family"], 0)
        if actual != fam["failed"]:
            add(
                f"test_results.per_product_family[{i}].failed",
                f"Failed case count mismatch: {fam['product_family']} lists {actual} failed case(s) "
                f"but per_product_family.failed is {fam['failed']}",
            )
    total_failed_cases = len(failed_cases)
    total_failed_reported = total_failed
    if total_failed_cases != total_failed_reported:
        add(
            "test_results.failed_cases",
            f"Failed case count mismatch: failed_cases has {total_failed_cases} entry(ies) "
            f"but product families total {total_failed_reported} failed",
        )

    expected = data["expected"]
    for key in ("executed", "passed", "failed"):
        got = expected["totals"][key]
        if got != computed_totals[key]:
            add(
                f"expected.totals.{key}",
                f"Expected totals mismatch: expected.totals.{key} is {got} but computed {computed_totals[key]}",
            )

    mapping = expected["failure_issue_mapping"]
    failed_id_set = set(failed_ids)
    unknown_case_refs = sorted(set(mapping) - failed_id_set)
    if unknown_case_refs:
        add(
            "expected.failure_issue_mapping",
            "failure_issue_mapping references unknown failed case(s): " + ", ".join(unknown_case_refs),
        )
    unknown_issue_refs = sorted({v for v in mapping.values() if v not in known_issue_keys})
    if unknown_issue_refs:
        add(
            "expected.failure_issue_mapping",
            "failure_issue_mapping references unknown open issue(s): " + ", ".join(unknown_issue_refs),
        )

    rules = data["report_config"]["promotion_rules"]
    conclusion = expected["promotion_conclusion"]
    unmatched = sorted(failed_id_set - set(mapping))
    if unmatched and rules["unmatched_failure_requires_review"] and conclusion == "PROMOTABLE":
        add(
            "expected.promotion_conclusion",
            "Unmatched failures require review per promotion_rules, so "
            "expected.promotion_conclusion cannot be PROMOTABLE: " + ", ".join(unmatched),
        )
    if rules["known_issue_is_blocking"] and mapping and conclusion == "PROMOTABLE":
        add(
            "expected.promotion_conclusion",
            "Known issues are blocking per promotion_rules, so "
            "expected.promotion_conclusion cannot be PROMOTABLE",
        )
    return errors


def validate_report_data(data: Any) -> list[Diagnostic]:
    """Return every structural, semantic, and cross-field problem with a value."""
    schema_errors = _schema_diagnostics(data)
    if schema_errors:
        return schema_errors
    diagnostics = _semantic_diagnostics(data)
    diagnostics.extend(_cross_diagnostics(data))
    return diagnostics


def _cross_summary(data: dict) -> list[str]:
    families = data["test_results"]["per_product_family"]
    total_executed = sum(f["executed"] for f in families)
    total_passed = sum(f["passed"] for f in families)
    total_failed = sum(f["failed"] for f in families)
    lines = [
        f"Product family totals: Executed {total_executed:,} / Passed {total_passed:,} / "
        f"Failed {total_failed:,}; every family satisfies passed + failed = executed",
    ]
    if _is_v11(data):
        lines.append(f"{len(data['open_issues'])} open issues, all keys unique")
        lines.append(
            f"Reported totals and promotion conclusion "
            f"{data['test_results']['promotion_conclusion']} are consistent"
        )
        return lines
    failed_cases = data["test_results"]["failed_cases"]
    known_issue_keys = {issue["key"] for issue in data["open_issues"]}
    mapping = data["expected"]["failure_issue_mapping"]
    mapped_count = sum(
        1 for fc in failed_cases
        if fc["id"] in mapping and mapping[fc["id"]] in known_issue_keys
    )
    lines.append(f"{len(failed_cases)} failed cases match per-family failed counts")
    lines.append(f"{len(data['open_issues'])} open issues, all keys unique")
    lines.append(
        f"Expected totals, promotion conclusion {data['expected']['promotion_conclusion']}, and "
        f"{mapped_count}/{len(failed_cases)} failure-issue mappings are consistent"
    )
    return lines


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
    is_v11 = _is_v11(data)
    report_title = data.get("report_title") or REPORT_TITLES[data["report_type"]]
    notice = data.get("sanitization_note", "")

    build = {
        **data["build"],
        "commit_url": data["build"].get("commit_url", ""),
        "jenkins_job_url": data["build"].get("jenkins_job_url", ""),
    }

    scope = data["test_scope"]
    os_standard = [
        {"vendor": vendor_label(key), "versions": versions}
        for key, versions in scope["standard_os"].items()
    ]
    os_customer = scope.get("customer_os", [])

    families = []
    for fam in data["test_results"]["per_product_family"]:
        rate = fam["passed"] / fam["executed"] * 100 if fam["executed"] else 0.0
        families.append({**fam, "pass_rate": rate})

    total_executed = sum(f["executed"] for f in families)
    total_passed = sum(f["passed"] for f in families)
    total_failed = sum(f["failed"] for f in families)
    pass_rate = total_passed / total_executed * 100 if total_executed else 0.0

    issues = []
    for issue in data["open_issues"]:
        asic_raw = issue.get("asic", "")
        tokens = expand_asic_tokens(asic_raw) if asic_raw else []
        triage_text = issue["triage_assignment"] if issue["triage_assignment"] is not None else "-"
        affected = issue.get("affected_test_cases", "")
        reporter = issue.get("reporter", "")
        created = issue.get("created", "")
        search_parts = [issue["key"], issue["tracker"], issue["summary"]]
        if affected:
            search_parts.append(affected)
        if asic_raw:
            search_parts.extend([asic_raw, *tokens])
        search_parts.extend([issue["priority"], triage_text])
        if issue["triage_assignment"] is None:
            search_parts.append("unassigned")
        search_parts.append(issue["assignee"])
        if reporter:
            search_parts.append(reporter)
        if created:
            search_parts.append(created)
        search_text = " ".join(search_parts).lower()
        if issue["open_days"] >= 90:
            aging = "age-critical"
        elif issue["open_days"] >= 30:
            aging = "age-warn"
        else:
            aging = ""
        issues.append({
            **issue,
            "url": issue.get("url", ""),
            "affected_test_cases": affected,
            "asic": asic_raw,
            "reporter": reporter,
            "created": created,
            "asic_tokens": tokens,
            "asic_text": "/".join(tokens),
            "triage_text": triage_text,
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
    asic_options: list[str] = []
    for it in issues:
        for token in it["asic_tokens"]:
            if token not in asic_options:
                asic_options.append(token)

    issue_url_by_key = {issue["key"]: issue.get("url", "") for issue in data["open_issues"]}
    if is_v11:
        failed_cases = []
        failed_case_count = total_failed
        has_failed_case_details = False
    else:
        mapping = data["expected"]["failure_issue_mapping"]
        failed_cases = []
        for fc in data["test_results"]["failed_cases"]:
            issue_key = mapping.get(fc["id"], "")
            failed_cases.append({
                **fc,
                "issue_key": issue_key,
                "issue_url": issue_url_by_key.get(issue_key, ""),
                "mapped": bool(issue_key),
            })
        failed_case_count = len(failed_cases)
        has_failed_case_details = True

    config = data["report_config"]
    issue_columns = [
        {"name": name, "type": ISSUE_COLUMN_TYPES[name]}
        for name in config["open_issue_columns"]
    ]
    if is_v11:
        promotion_rules_text = ""
        conclusion = data["test_results"]["promotion_conclusion"]
    else:
        rules = config["promotion_rules"]
        rule_parts = [
            "Known issues are blocking" if rules["known_issue_is_blocking"] else "Known issues are not blocking",
            "Unmatched failures require review" if rules["unmatched_failure_requires_review"]
            else "Unmatched failures do not require review",
        ]
        promotion_rules_text = "; ".join(rule_parts) + "."
        if rules["blocking_conditions"]:
            promotion_rules_text += " Blocking conditions: " + "; ".join(rules["blocking_conditions"]) + "."
        conclusion = data["expected"]["promotion_conclusion"]
    promotion = {
        "conclusion": conclusion,
        "status": PROMOTION_STATUS_BY_CONCLUSION[conclusion],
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
        "promotion": promotion,
        "promotion_rules_text": promotion_rules_text,
        "failed_cases": failed_cases,
        "failed_case_count": failed_case_count,
        "has_failed_case_details": has_failed_case_details,
        "issues": issues,
        "issue_count": issue_count,
        "long_open_count": long_open_count,
        "issue_columns": issue_columns,
        "aging_buckets": aging_buckets,
        "priorities": priorities,
        "asic_options": asic_options,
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


def _render_html(data: dict, template_path: Path | None, built_at, allow_external: bool) -> RenderedReport:
    template = template_path or (SKILL_ROOT / "assets" / "template.html")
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
    return RenderedReport(
        html=header + html,
        data_digest=digest,
        template_version=TEMPLATE_VERSION,
        built_at=built_at_text,
        warnings=tuple(warnings),
    )


def render_report(data: dict, template_path: Path | None = None, built_at=None,
                  allow_external: bool = False) -> RenderedReport:
    """Validate data, render it, and return the HTML plus provenance.

    Raises ReportValidationError (with path-bearing diagnostics) when the data is
    invalid, and BuildError for template/bundled-output failures.
    """
    diagnostics = validate_report_data(data)
    if diagnostics:
        raise ReportValidationError(diagnostics)
    return _render_html(data, template_path, built_at, allow_external)


def resolve_paths(args) -> tuple[Path, Path, Path]:
    template = Path(args.template).expanduser() if args.template else None
    if template is None:
        local = Path.cwd() / "template.html"
        template = local if local.is_file() else SKILL_ROOT / "assets" / "template.html"
    data = Path(args.data).expanduser() if args.data else Path.cwd() / "data.json"
    out = Path(args.out).expanduser() if args.out else Path.cwd() / "report.html"
    for label, p in (("Template", template), ("Data", data)):
        if not p.is_file():
            raise BuildError(f"{label} file not found: {p}")
    return template, data, out


def render(template_path: Path, data_path: Path, out_path: Path, allow_external: bool) -> None:
    raw = data_path.read_bytes()
    try:
        data = json.loads(raw.decode("utf-8"))
    except json.JSONDecodeError as exc:
        raise BuildError(f"{data_path.name} is not valid JSON: {exc}") from exc

    validate_schema(data)
    validate(data)
    checks = cross_check(data)
    rendered = _render_html(data, template_path, None, allow_external)
    out_path.write_text(rendered.html, encoding="utf-8")

    size_kb = out_path.stat().st_size / 1024
    failed_summary = (
        f"{len(data['test_results']['failed_cases'])} failed cases · "
        if "failed_cases" in data["test_results"]
        else ""
    )
    print(f"✓ Validation passed: {len(data['test_results']['per_product_family'])} product families · "
          f"{failed_summary}"
          f"{len(data['open_issues'])} open issues · build {data['build']['build_id']}")
    print(f"✓ Cross-check passed: {' / '.join(checks)}")
    print(f"✓ Self-check passed: no leftover placeholders, no external dependencies")
    print(f"✓ Wrote {out_path}: {size_kb:.1f} KB, single file")
    families = data["test_results"]["per_product_family"]
    total_executed = sum(f["executed"] for f in families)
    total_passed = sum(f["passed"] for f in families)
    total_failed = sum(f["failed"] for f in families)
    pass_rate = total_passed / total_executed * 100 if total_executed else 0.0
    long_open = sum(1 for it in data["open_issues"] if it["open_days"] >= 90)
    conclusion = (
        data["test_results"]["promotion_conclusion"]
        if _is_v11(data)
        else data["expected"]["promotion_conclusion"]
    )
    print(f"  Executed {total_executed:,} · Passed {total_passed:,} · "
          f"Failed {total_failed:,} · Pass rate {pass_rate:.1f}% · "
          f"Conclusion {conclusion} · "
          f"{long_open} open ≥ 90 days")
    for w in rendered.warnings:
        print(f"  ! {w}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Render data.json into a single-file offline test report")
    parser.add_argument("--data", help="Data file (default: ./data.json)")
    parser.add_argument("--template", help="Template file (default: ./template.html, "
                                           "then <skill>/assets/template.html)")
    parser.add_argument("--out", help="Output HTML (default: ./report.html)")
    parser.add_argument("--allow-external", action="store_true",
                        help="Allow external references in the output (errors by default)")
    parser.add_argument("--version", action="version", version=f"offline-report-html {TEMPLATE_VERSION}")
    args = parser.parse_args()

    try:
        template, data, out = resolve_paths(args)
        render(template, data, out, args.allow_external)
    except BuildError as exc:
        print("✗ Build failed:", file=sys.stderr)
        for line in str(exc).splitlines():
            print(f"  - {line}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
