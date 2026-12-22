---
name: offline-report-html
description: Build a single-file, fully offline HTML report from JSON data — a Linux DKMS Staging Daily Test Report (build summary, promotion conclusion, per-product-family pass/fail table, open issue list; schema 1.0 also renders failed cases with issue mapping). Content is baked at build time with Jinja2, CSS and vanilla JS are inlined, print-ready A4 output. Use when the user asks for an offline HTML test report or report template, a data-driven self-contained document, or HTML that converts cleanly to PDF.
---

# Offline HTML Report (Linux DKMS Staging Daily Test Report)

Renders JSON data (schema_version `1.0` or `1.1`; canonical 1.1 sample `assets/data.1.example.json`, legacy 1.0 sample `assets/data.1.0.example.json`) into a single `report.html`: double-click to open, zero external requests, prints directly to A4 PDF. All content (build metadata, statistics, table rows) is baked into the DOM at build time; inline JS only adds enhancements such as search, sorting, and filtering, so the report remains fully readable with JS disabled.

## Report structure

1. Title bar (report title from `report_title` in 1.1 or `report_type` in 1.0 + report date) and an optional sanitization notice
2. Build Summary: Build ID / Commit / Jenkins Job / Report Date / Branch / OS (Standard OS grouped by distribution + Customer OS) / Product Family / Executed · Passed · Failed
3. Promotion Conclusion: PROMOTABLE / CONDITIONAL / BLOCKED banner; 1.0 also shows the promotion-rules caption
4. Failed Cases (1.0 only): sortable detail table (ID, Test Case, Product Family, ASIC, OS, Error Summary, Mapped Issue, Log); omitted for 1.1
5. Per-Product Family Results: sortable detail table (Executed / Passed / Failed / Pass Rate, with totals)
6. Open Issue List: configurable columns (1.1 default Key / Summary / Priority / Triage Assignment / Assignee / reporter / Open Days; 1.0 can also include Affected Test Cases / ASIC / Reporter) with search, priority filter, column sorting, and aging highlights; 1.0 also has an ASIC filter
7. Reading This Report: notes, contact, and follow-up analysis remark

## When to use

- The user asks for an "offline HTML test report / daily report / report template / render data into a report / single-file HTML / report that converts to PDF"
- The user has JSON (or structured data exported from JIRA/Azure DevOps, CI, or test results) matching the v1.0 or v1.1 contract and wants a finished document that can be archived and shared
- Not suitable for: dashboards that need a backend API, live refresh, or multi-user collaborative editing (that is a web app, not a report)

## Environment

```bash
uv sync --extra verify     # jinja2 + jsonschema are required; the verify extra includes playwright
uv run python scripts/build.py --data data.json --out report.html
uv run python scripts/verify.py report.html --chromium /usr/bin/chromium --pdf report.pdf
```

- Required runtime dependencies: `jinja2` and `jsonschema` (Python 3.9+); `build.py` validates `data.json` against `references/data.schema.json` (draft 2020-12) before `validate()` and `cross_check()`
- Optional: `playwright` + local Chromium (`/usr/bin/chromium`) for browser verification and PDF export
- Builds without Node or network access

## Workflow

1. **Read the data**: Map fields against the tables in `references/data-schema.md` (canonical 1.1 example: `assets/data.1.example.json`; legacy 1.0 example: `assets/data.1.0.example.json`); ask when a field is missing instead of guessing.
2. **Prepare inputs**: Put `data.json` in the working directory. For the template, choose one: use `assets/template.html` directly, or copy it into the project and edit it (`--template`, or place it as `./template.html`).
3. **Build**: `uv run python scripts/build.py --data data.json --out report.html`
   - Defaults when paths are omitted: `./data.json`, `./template.html` (falls back to the skill's bundled template if absent), `./report.html`
4. **Review output**: The script prints product-family, failed-case (1.0), and open-issue counts, cross-check results, and output size. Fix any `✗` until everything passes.
5. **Verify (optional)**: `uv run python scripts/verify.py report.html --chromium /usr/bin/chromium` (skips automatically without playwright); add `--pdf report.pdf` to export a PDF.
6. **Restyle**: Follow the recipes in `references/customization.md`, then rerun step 3.

## Hard constraints

1. **Content lives in the DOM; JS only enhances.** Render all new content at build time; any new interaction must keep body text, numbers, and tables present when JS is off.
2. **Zero external requests.** All CSS, JS, fonts, and images are inline; `<script src>`, `<link href>`, `@import`, remote `url()`, and remote images are blocked by the self-check. `<a href="https://…">` only navigates on user click and never loads automatically, so it is allowed (used for issue, commit, Jenkins, and log links). Keep the CSP meta; it is what makes "offline" verifiable.
3. **Numbers are computed in `build.py`.** Templates only display: no hardcoded numbers, no arithmetic, no `round`. Add new derived values (pass rate, ASIC text, aging tiers, promotion status, etc.) to `build_context`.
4. **Formatting goes through filters only**: `int_fmt` / `pct`. Add a filter for any new format instead of concatenating strings in templates.
5. **Keep `autoescape` on.** Only use `Markup` / `|safe` for trusted HTML if you add any; link URLs are restricted to `http://` / `https://` by the schema.
6. **When validation fails, fix the data or the rules**—never bypass the JSON Schema check, `validate`, or `cross_check`. A `passed + failed ≠ executed` mismatch, duplicate keys, failed-case count mismatch, or expected-total mismatch is far worse than ugly layout.
7. **Color semantics**: Passed green, Failed red; Promotion `promotable` green / `conditional` amber / `blocked` red; Open Days 30–89 amber, ≥90 red.
8. **Printing is designed separately**: `@page` A4, `thead` repeats across pages, `break-inside: avoid`, hide `.no-print` when printing, and responsive media queries must be written as `@media screen and (...)`, otherwise printing falsely triggers the mobile single-column layout.

## File map

| Path | Purpose |
|---|---|
| `scripts/build.py` | JSON Schema validation → validate → cross-check → aggregate → render → output self-check → write single file |
| `scripts/verify.py` | Optional browser verification: JS-disabled fallback, zero external requests, search/filter/sort, PDF |
| `assets/template.html` | Report template: structure + CSS + inline JS |
| `assets/data.1.example.json` | Canonical v1.1 sample input (totals, promotion conclusion, open issues, report config) |
| `assets/data.1.0.example.json` | Legacy v1.0 sample input with failed-case details, promotion rules, and expected values |
| `assets/data.example.json` | Bundled sample data (schema_version 1.1, mirrors `data.1.example.json`) |
| `assets/example-report.html` | Sample output for reference when restyling |
| `references/data-schema.md` | Field contract, derived values, filters, CSS hooks, table DOM conventions |
| `references/data.schema.json` | Machine-readable JSON Schema (draft 2020-12) validating `data.json` at build time |
| `references/customization.md` | Add columns / filters / adjust thresholds / fonts / pagination / colors |
| `pyproject.toml` / `uv.lock` | uv dependency declaration and lock file |

## Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| `Schema validation failed: ...` | data violates `references/data.schema.json` (missing required field, unknown key, wrong type, bad URL/email/date shape) | Fix per `data.schema.json` / `data-schema.md`; `additionalProperties: false` also catches misspelled field names |
| `open_issues[0].created is not a valid calendar date: 2026-02-30` | (1.0) `created` matches `YYYY-MM-DD` but is not a real date | Fix the date in the data |
| `open_issues[0].asic: ASIC string contains an empty segment` | (1.0) shorthand ASIC string has an empty `/` segment | Fix the shorthand, e.g. `Navi2x/3x/4x` |
| `Inconsistent counts: Navi1x passed 19 + failed 1 != executed 21` | product family counts do not add up | Fix the data, or correct counts from actual execution records |
| `Failed case count mismatch: ...` | (1.0) `failed_cases` does not list exactly `failed` entries for a family | Align `failed_cases` with `per_product_family[].failed` |
| `Reported totals mismatch: test_results.totals.passed is ... but computed ...` | (1.1) `test_results.totals` is stale or inconsistent | Fix `test_results.totals` or the per-family counts |
| `Expected totals mismatch: expected.totals.passed is ... but computed ...` | (1.0) `expected.totals` is stale or inconsistent | Fix `expected.totals` or the per-family counts |
| `failure_issue_mapping references unknown ...` | (1.0) mapping points to a missing failed case id or open issue key | Fix `expected.failure_issue_mapping` |
| `Unmatched failures require review per promotion_rules, so expected.promotion_conclusion cannot be PROMOTABLE` | (1.0) a failed case has no mapped issue while review is required | Map every failed case, or change the conclusion / rules |
| `Duplicate issue keys: JIRA-1001` | two issues share the same key | Keep `open_issues[].key` unique |
| `Duplicate failed case ids: F01` | (1.0) two failed cases share the same id | Keep `test_results.failed_cases[].id` unique |
| `open_issues[0].url: ... does not match '^https?://'` | link scheme not allowed | Use only http(s) links, or omit the optional URL |
| `Output self-check failed: ... Detected external script <script src>` | template contains `<script src>` | Make it inline; add `--allow-external` only if an external reference is truly required |
| `UndefinedError: 'xxx' is undefined` | typo in a template field name | Fix the template against `data-schema.md`; do not disable `StrictUndefined` |
| `Output still contains unrendered placeholders` | an inline library/JS contains `{{` or `{%`, or template syntax is broken | Escape them in the inlined library (e.g. `<\/`), or check the template |
| Clicking a column header does nothing | `<th>` lacks `data-type` or `<td>` lacks `data-v` | Add the sort key as described in section 5 of `data-schema.md` |
| Printing triggers the mobile single-column layout | media query is not scoped to `screen` | Change to `@media screen and (max-width:…)` |
| Issue table scrolls horizontally on desktop | `.report` is too narrow or cell padding is too large | Adjust `max-width`, or set `white-space:normal` on a column |

## Pre-delivery checklist

- [ ] `build.py` exits 0; JSON Schema validation, `validate()`, cross-check, placeholder, and external-dependency self-checks pass
- [ ] `verify.py` reports all PASS, or explicitly state that playwright is not installed in this environment
- [ ] Tested with edge-case data: `open_issues: []`, `customer_os: []`, a product family with `executed: 0`, very long summaries, a thousand-row issue list; for 1.0 also `failed_cases: []` and unmapped failed cases with a non-PROMOTABLE conclusion
- [ ] Print preview confirms: table headers repeat across pages, banners/cards are not split, no horizontal clipping, no half-empty pages
- [ ] Output header comment carries the template version and data digest for later tracing

## Installation (for users)

```bash
tar -xzf offline-report-html.tar.gz -C ~/.codex/skills/     # extracts to ~/.codex/skills/offline-report-html/SKILL.md
```

Enable it in `~/.codex/config.toml` (off by default):

```toml
[features]
skills = true
```

Restart Codex and trigger it with `$offline-report-html`, or select it from `/skills` in the TUI. After extraction the directory name must remain `offline-report-html`; keeping `name` identical to the directory name is the safest option.
