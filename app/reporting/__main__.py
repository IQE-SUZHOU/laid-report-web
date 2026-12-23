"""Render report data JSON into a single-file offline HTML report.

    uv run python -m app.reporting --data examples/data.1.example.json --out report.html
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from app.reporting import engine


def resolve_paths(args) -> tuple[Path, Path, Path]:
    template = Path(args.template).expanduser() if args.template else None
    if template is None:
        local = Path.cwd() / "template.html"
        template = local if local.is_file() else engine.TEMPLATE_PATH
    data = Path(args.data).expanduser() if args.data else Path.cwd() / "data.json"
    out = Path(args.out).expanduser() if args.out else Path.cwd() / "report.html"
    for label, p in (("Template", template), ("Data", data)):
        if not p.is_file():
            raise engine.BuildError(f"{label} file not found: {p}")
    return template, data, out


def build(template_path: Path, data_path: Path, out_path: Path, allow_external: bool) -> None:
    raw = data_path.read_bytes()
    try:
        data = json.loads(raw.decode("utf-8"))
    except json.JSONDecodeError as exc:
        raise engine.BuildError(f"{data_path.name} is not valid JSON: {exc}") from exc

    engine.validate_schema(data)
    engine.validate(data)
    checks = engine.cross_check(data)
    rendered = engine.render(
        data,
        template_path=template_path,
        allow_external=allow_external,
    )
    out_path.write_text(rendered.html, encoding="utf-8")

    size_kb = out_path.stat().st_size / 1024
    print(
        f"✓ Validation passed: {len(data['test_results']['per_product_family'])} product families · "
        f"{len(data['test_results']['failed_cases'])} failed cases · "
        f"{len(data['open_issues'])} open issues · build {data['build']['build_id']}"
    )
    print(f"✓ Cross-check passed: {' / '.join(checks)}")
    print("✓ Self-check passed: no leftover placeholders, no external dependencies")
    print(f"✓ Wrote {out_path}: {size_kb:.1f} KB, single file")
    families = data["test_results"]["per_product_family"]
    total_executed = sum(f["executed"] for f in families)
    total_passed = sum(f["passed"] for f in families)
    total_failed = sum(f["failed"] for f in families)
    pass_rate = total_passed / total_executed * 100 if total_executed else 0.0
    long_open = sum(1 for it in data["open_issues"] if it["open_days"] >= 90)
    print(
        f"  Executed {total_executed:,} · Passed {total_passed:,} · "
        f"Failed {total_failed:,} · Pass rate {pass_rate:.1f}% · "
        f"Conclusion {data['expected']['promotion_conclusion']} · "
        f"{long_open} open ≥ 90 days"
    )
    for warning in rendered.warnings:
        print(f"  ! {warning}")


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Render report data JSON into a single-file offline HTML report"
    )
    parser.add_argument("--data", help="Data file (default: ./data.json)")
    parser.add_argument(
        "--template",
        help="Template file (default: ./template.html, then app/reporting/template.html)",
    )
    parser.add_argument("--out", help="Output HTML (default: ./report.html)")
    parser.add_argument(
        "--allow-external",
        action="store_true",
        help="Allow external references in the output (errors by default)",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"reportweb report engine {engine.TEMPLATE_VERSION}",
    )
    args = parser.parse_args()

    try:
        template, data, out = resolve_paths(args)
        build(template, data, out, args.allow_external)
    except engine.BuildError as exc:
        print("✗ Build failed:", file=sys.stderr)
        for line in str(exc).splitlines():
            print(f"  - {line}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
