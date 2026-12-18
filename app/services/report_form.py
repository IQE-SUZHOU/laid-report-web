from __future__ import annotations

import math
import re
from dataclasses import dataclass, field

from app.services.diagnostics import Issue

ISSUE_COLUMNS: list[tuple[str, str]] = [
    ("Key", "key"),
    ("Summary", "summary"),
    ("Affected Test Cases", "affected_test_cases"),
    ("ASIC", "asic"),
    ("Priority", "priority"),
    ("Triage Assignment", "triage_assignment"),
    ("Assignee", "assignee"),
    ("Reporter", "reporter"),
    ("Open Days", "open_days"),
]

_ROW_RE = re.compile(r"^(os_vendor|family|failed_case|issue)\.(\d+)\.([a-z_]+)$")
_COLUMN_RE = re.compile(r"^columns\.([a-z_]+)\.(selected|order)$")


@dataclass
class FormResult:
    data: dict
    issues: list[Issue] = field(default_factory=list)
    note: str = ""
    raw: dict[str, str] = field(default_factory=dict)


def _lines(value: str) -> list[str]:
    return [line.strip() for line in value.splitlines() if line.strip()]


def _int(value: str, path: str, issues: list[Issue], default: int = 0) -> int:
    try:
        return int(value.strip())
    except (ValueError, AttributeError):
        issues.append(Issue(path, "Must be an integer"))
        return default


def _number(value: str, path: str, issues: list[Issue], default: float = 0) -> float:
    text = value.strip() if isinstance(value, str) else ""
    try:
        number = float(text)
    except (ValueError, AttributeError):
        issues.append(Issue(path, "Must be a number"))
        return default
    if not math.isfinite(number):
        issues.append(Issue(path, "Must be a finite number"))
        return default
    integral_spelling = not any(marker in text.lower() for marker in (".", "e"))
    return int(number) if number.is_integer() and integral_spelling else number


def parse_form(pairs) -> FormResult:
    values: dict[str, list[str]] = {}
    rows: dict[str, dict[int, dict[str, str]]] = {
        "os_vendor": {},
        "family": {},
        "failed_case": {},
        "issue": {},
    }
    column_inputs: dict[str, dict[str, str]] = {}

    for key, value in pairs:
        if not isinstance(value, str):
            continue
        values.setdefault(key, []).append(value)
        match = _ROW_RE.match(key)
        if match:
            kind, index, field_name = match.groups()
            rows[kind].setdefault(int(index), {})[field_name] = value
            continue
        cmatch = _COLUMN_RE.match(key)
        if cmatch:
            column_inputs.setdefault(cmatch.group(1), {})[cmatch.group(2)] = value

    def get(name: str) -> str:
        vals = values.get(name)
        return vals[-1].strip() if vals else ""

    def checked(name: str) -> bool:
        return bool(values.get(name))

    issues: list[Issue] = []
    raw = {name: get(name) for name in values if name == "change_note"}

    build: dict[str, str] = {
        "build_id": get("build.build_id"),
        "commit": get("build.commit"),
        "report_date": get("build.report_date"),
        "branch": get("build.branch"),
    }
    for optional in ("commit_url", "jenkins_job_url"):
        value = get(f"build.{optional}")
        if value:
            build[optional] = value

    standard_os: dict[str, list[str]] = {}
    for index in sorted(rows["os_vendor"]):
        row = rows["os_vendor"][index]
        key = row.get("key", "").strip()
        versions = _lines(row.get("versions", ""))
        if not key and not versions:
            continue
        if key in standard_os:
            issues.append(
                Issue("test_scope.standard_os", f"Duplicate distribution key: {key or '(empty)'}")
            )
        standard_os[key] = versions

    families: list[dict] = []
    for index in sorted(rows["family"]):
        row = rows["family"][index]
        if not any(value.strip() for value in row.values()):
            continue
        base = f"test_results.per_product_family[{len(families)}]"
        families.append(
            {
                "product_family": row.get("name", "").strip(),
                "executed": _int(row.get("executed", ""), f"{base}.executed", issues),
                "passed": _int(row.get("passed", ""), f"{base}.passed", issues),
                "failed": _int(row.get("failed", ""), f"{base}.failed", issues),
            }
        )

    failed_cases: list[dict] = []
    mapping: dict[str, str] = {}
    for index in sorted(rows["failed_case"]):
        row = rows["failed_case"][index]
        if not any(value.strip() for value in row.values()):
            continue
        number = len(failed_cases)
        case: dict[str, str] = {
            "id": row.get("id", "").strip(),
            "test_case": row.get("test_case", "").strip(),
            "product_family": row.get("product_family", "").strip(),
            "asic": row.get("asic", "").strip(),
            "os": row.get("os", "").strip(),
            "error_summary": row.get("error_summary", "").strip(),
        }
        log_url = row.get("log_url", "").strip()
        if log_url:
            case["log_url"] = log_url
        issue_key = row.get("issue_key", "").strip()
        if case["id"] and issue_key:
            mapping[case["id"]] = issue_key
        failed_cases.append(case)

    issues_data: list[dict] = []
    for index in sorted(rows["issue"]):
        row = rows["issue"][index]
        business_fields = (
            "key",
            "url",
            "summary",
            "affected_test_cases",
            "asic",
            "priority",
            "triage_assignment",
            "assignee",
            "reporter",
            "created",
            "open_days",
        )
        if not any(row.get(name, "").strip() for name in business_fields):
            continue
        number = len(issues_data)
        base = f"open_issues[{number}]"
        triage = row.get("triage_assignment", "").strip()
        item: dict = {
            "key": row.get("key", "").strip(),
            "tracker": row.get("tracker", "").strip(),
            "summary": row.get("summary", "").strip(),
            "affected_test_cases": row.get("affected_test_cases", "").strip(),
            "asic": row.get("asic", "").strip(),
            "priority": row.get("priority", "").strip(),
            "triage_assignment": triage if triage else None,
            "assignee": row.get("assignee", "").strip(),
            "reporter": row.get("reporter", "").strip(),
            "created": row.get("created", "").strip(),
            "open_days": _number(
                row.get("open_days", ""), f"{base}.open_days", issues
            ),
        }
        url = row.get("url", "").strip()
        if url:
            item["url"] = url
        issues_data.append(item)

    selected_columns: list[tuple[int, int, str]] = []
    for position, (name, slug) in enumerate(ISSUE_COLUMNS):
        inputs = column_inputs.get(slug, {})
        if "selected" not in inputs:
            continue
        order_text = inputs.get("order", str(position + 1)).strip()
        try:
            order = int(order_text)
        except ValueError:
            issues.append(
                Issue("report_config.open_issue_columns", f"Column order must be an integer: {name}")
            )
            order = position + 1
        selected_columns.append((order, position, name))
    selected_columns.sort()
    open_issue_columns = [name for _, _, name in selected_columns]

    config: dict = {
        "promotion_rules": {
            "known_issue_is_blocking": checked("rule.known_issue_is_blocking"),
            "unmatched_failure_requires_review": checked(
                "rule.unmatched_failure_requires_review"
            ),
            "blocking_conditions": _lines(get("blocking_conditions")),
        },
        "open_issue_columns": open_issue_columns,
        "notes": _lines(get("notes")),
    }
    contact = get("contact")
    if contact:
        config["contact"] = contact

    test_scope: dict = {"standard_os": standard_os}
    if get("customer_os") or checked("present.customer_os"):
        test_scope["customer_os"] = _lines(get("customer_os"))
    test_scope["product_families"] = [f["product_family"] for f in families]

    data: dict = {
        "schema_version": "1.0",
        "report_type": get("report_type"),
        "sanitized": checked("sanitized"),
        "build": build,
        "test_scope": test_scope,
        "test_results": {
            "per_product_family": families,
            "failed_cases": failed_cases,
        },
        "open_issues": issues_data,
        "report_config": config,
        "expected": {
            "totals": {
                "executed": sum(f["executed"] for f in families),
                "passed": sum(f["passed"] for f in families),
                "failed": sum(f["failed"] for f in families),
            },
            "promotion_conclusion": get("conclusion"),
            "failure_issue_mapping": mapping,
        },
    }
    if get("sanitization_note") or checked("present.sanitization_note"):
        data["sanitization_note"] = get("sanitization_note")
    return FormResult(data=data, issues=issues, note=get("change_note"))


def to_form_view(data: dict) -> dict:
    config = data["report_config"]
    mapping = data["expected"]["failure_issue_mapping"]
    selected_order = {
        name: position + 1 for position, name in enumerate(config["open_issue_columns"])
    }
    return {
        "data": data,
        "report_type": data["report_type"],
        "build": data["build"],
        "sanitized": data.get("sanitized", False),
        "sanitization_note": data.get("sanitization_note", ""),
        "has_sanitization_note": "sanitization_note" in data,
        "has_customer_os": "customer_os" in data["test_scope"],
        "standard_os": [
            {"key": key, "versions": "\n".join(versions)}
            for key, versions in data["test_scope"]["standard_os"].items()
        ],
        "customer_os": "\n".join(data["test_scope"].get("customer_os", [])),
        "families": list(enumerate(data["test_results"]["per_product_family"])),
        "failed_cases": [
            {
                "index": index,
                "case": case,
                "issue_key": mapping.get(case["id"], ""),
            }
            for index, case in enumerate(data["test_results"]["failed_cases"])
        ],
        "issues": list(enumerate(data["open_issues"])),
        "rules": config["promotion_rules"],
        "conclusion": data["expected"]["promotion_conclusion"],
        "blocking_conditions": "\n".join(config["promotion_rules"]["blocking_conditions"]),
        "columns": [
            {
                "name": name,
                "slug": slug,
                "selected": name in selected_order,
                "order": selected_order.get(name, position + 1),
            }
            for position, (name, slug) in enumerate(ISSUE_COLUMNS)
        ],
        "notes": "\n".join(config["notes"]),
        "contact": config.get("contact", ""),
    }
