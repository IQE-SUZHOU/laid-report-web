# Report Rendering Engine

`app/reporting/` renders report data JSON (schema_version `1.0`) into a single `report.html`: double-click to open, zero external requests, prints directly to A4 PDF. All content (build metadata, statistics, failed cases, table rows) is baked into the DOM at render time; inline JS only adds enhancements such as search, sorting, and filtering, so the report remains fully readable with JS disabled.

The same engine validates uploads (`POST /api/v1/reports`) and renders new versions when report data is edited in the web UI.

## Report structure

1. Title bar (report title derived from `report_type` + report date) and an optional sanitization notice
2. Build Summary: Build ID / Commit / Jenkins Job / Report Date / Branch / OS (Standard OS grouped by distribution + Customer OS) / Product Family / Executed · Passed · Failed
3. Promotion Conclusion: PROMOTABLE / CONDITIONAL / BLOCKED banner with the promotion-rules caption
4. Failed Cases: sortable detail table (ID, Test Case, Product Family, ASIC, OS, Error Summary, Mapped Issue, Log)
5. Per-Product Family Results: sortable detail table (Executed / Passed / Failed / Pass Rate, with totals)
6. Open Issue List: configurable columns (default Key / Summary / Affected Test Cases / ASIC / Priority / Triage Assignment / Assignee / Reporter / Open Days) with search, priority/ASIC filters, column sorting, and aging highlights
7. Reading This Report: notes, contact, and follow-up analysis remark

## Usage

### Command line

```bash
# Render the bundled example
uv run python -m app.reporting --data examples/data.1.example.json --out report.html

# Custom template or output path
uv run python -m app.reporting --data data.json --template ./my-template.html --out report.html
```

- Defaults when paths are omitted: `./data.json`, `./template.html` (falls back to `app/reporting/template.html`), `./report.html`
- The command validates the data against the bundled JSON Schema, runs semantic and cross-check rules, prints product-family / failed-case / open-issue counts and output size, and fails on any `✗`

### Library API

```python
from app.reporting import engine

issues = engine.validate_report(data)       # [] when valid, else Issue(path, message) list
facts = engine.extract_facts(data)          # summary fields used for indexing/search
rendered = engine.render(data)              # Rendered(html, data_digest, template_version, built_at)
```

`engine.Renderer` wraps `render()` with a concurrency semaphore and runs it in a worker thread for async callers in the web app. `render()` raises `ReportValidationError` (with path-bearing diagnostics) when data is invalid and `BuildError` for template or output self-check failures.

### Verify output (optional)

```bash
uv run python scripts/verify_report.py report.html --chromium /usr/bin/chromium
uv run python scripts/verify_report.py report.html --chromium /usr/bin/chromium --pdf report.pdf
```

The script uses `playwright` when installed (and skips automatically otherwise) to check JS-disabled readability, zero external requests, search/filter/sort, and PDF export.

## Hard constraints

1. **Content lives in the DOM; JS only enhances.** Render all new content at render time; any new interaction must keep body text, numbers, and tables present when JS is off.
2. **Zero external requests.** All CSS, JS, fonts, and images are inline; `<script src>`, `<link href>`, `@import`, remote `url()`, and remote images are blocked by the self-check. `<a href="https://…">` only navigates on user click and never loads automatically, so it is allowed (used for issue, commit, Jenkins, and log links). Keep the CSP meta; it is what makes "offline" verifiable.
3. **Numbers are computed in the engine.** Templates only display: no hardcoded numbers, no arithmetic, no `round`. Add new derived values (pass rate, ASIC text, aging tiers, promotion status, etc.) to `build_context`.
4. **Formatting goes through filters only**: `int_fmt` / `pct`. Add a filter for any new format instead of concatenating strings in templates.
5. **Keep `autoescape` on.** Only use `Markup` / `|safe` for trusted HTML if you add any; link URLs are restricted to `http://` / `https://` by the schema.
6. **When validation fails, fix the data or the rules**—never bypass the JSON Schema check, `validate`, or `cross_check`. A `passed + failed ≠ executed` mismatch, duplicate keys, failed-case count mismatch, or expected-total mismatch is far worse than ugly layout.
7. **Color semantics**: Passed green, Failed red; Promotion `promotable` green / `conditional` amber / `blocked` red; Open Days 30–89 amber, ≥90 red.
8. **Printing is designed separately**: `@page` A4, `thead` repeats across pages, `break-inside: avoid`, hide `.no-print` when printing, and responsive media queries must be written as `@media screen and (...)`, otherwise printing falsely triggers the mobile single-column layout.

## File map

| Path | Purpose |
|---|---|
| `app/reporting/engine.py` | JSON Schema validation → `validate` → `cross_check` → aggregate → render → output self-check; `render`, `validate_report`, `extract_facts`, `Renderer` |
| `app/reporting/__main__.py` | CLI wrapper for rendering a data file to HTML |
| `app/reporting/template.html` | Report template: structure + CSS + inline JS |
| `app/reporting/data.schema.json` | Machine-readable JSON Schema (draft 2020-12) validating report data |
| `examples/data.1.example.json` | Canonical v1.0 sample input with failed-case details, report config, and expected values |
| `examples/example-report.html` | Sample output for reference when restyling |
| `docs/report-data-schema.md` | Field contract, derived values, filters, CSS hooks, table DOM conventions |
| `docs/report-template-customization.md` | Common recipes: add columns / filters, adjust thresholds / fonts / pagination / colors |
| `scripts/verify_report.py` | Optional browser verification: JS-disabled fallback, zero external requests, search/filter/sort, PDF |

## Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| `Schema validation failed: ...` | data violates `data.schema.json` (missing required field, unknown key, wrong type, bad URL/email/date shape) | Fix per `data.schema.json` / `report-data-schema.md`; `additionalProperties: false` also catches misspelled field names |
| `open_issues[0].created is not a valid calendar date: 2026-02-30` | `created` matches `YYYY-MM-DD` but is not a real date | Fix the date in the data |
| `open_issues[0].asic: ASIC string contains an empty segment` | shorthand ASIC string has an empty `/` segment | Fix the shorthand, e.g. `Navi2x/3x/4x` |
| `Inconsistent counts: Navi1x passed 19 + failed 1 != executed 21` | product family counts do not add up | Fix the data, or correct counts from actual execution records |
| `Failed case count mismatch: ...` | `failed_cases` does not list exactly `failed` entries for a family | Align `failed_cases` with `per_product_family[].failed` |
| `Expected totals mismatch: expected.totals.passed is ... but computed ...` | `expected.totals` is stale or inconsistent | Fix `expected.totals` or the per-family counts |
| `failure_issue_mapping references unknown ...` | mapping points to a missing failed case id or open issue key | Fix `expected.failure_issue_mapping` |
| `Unmatched failures require review per promotion_rules, so expected.promotion_conclusion cannot be PROMOTABLE` | a failed case has no mapped issue while review is required | Map every failed case, or change the conclusion / rules |
| `Duplicate issue keys: JIRA-1001` | two issues share the same key | Keep `open_issues[].key` unique |
| `Duplicate failed case ids: F01` | two failed cases share the same id | Keep `test_results.failed_cases[].id` unique |
| `open_issues[0].url: ... does not match '^https?://'` | link scheme not allowed | Use only http(s) links, or omit the optional URL |
| `Output self-check failed: ... Detected external script <script src>` | template contains `<script src>` | Make it inline; add `--allow-external` only if an external reference is truly required |
| `UndefinedError: 'xxx' is undefined` | typo in a template field name | Fix the template against `report-data-schema.md`; do not disable `StrictUndefined` |
| `Output still contains unrendered placeholders` | an inline library/JS contains `{{` or `{%`, or template syntax is broken | Escape them in the inlined library (e.g. `<\/`), or check the template |
| Clicking a column header does nothing | `<th>` lacks `data-type` or `<td>` lacks `data-v` | Add the sort key as described in section 5 of `report-data-schema.md` |
| Printing triggers the mobile single-column layout | media query is not scoped to `screen` | Change to `@media screen and (max-width:…)` |
| Issue table scrolls horizontally on desktop | `.report` is too narrow or cell padding is too large | Adjust `max-width`, or set `white-space: normal` on a column |
