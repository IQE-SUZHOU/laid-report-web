# Common Customization Recipes

Every customization follows one boundary: **content is baked into the DOM at build time; JS only enhances.** Adding content = change `data.json` + template; adding interaction = change the `<script>` in the template, and the report must remain complete with JS disabled.

## 1. Change the report title / notice / footer notes

- Report title: for schema 1.1 it comes from `report_title` (schema const `Linux DKMS Staging Daily Test Report`); for schema 1.0 it is derived from `report_type` through `REPORT_TITLES` in `build.py` (default `dkms_staging_daily_test` → `Linux DKMS Staging Daily Test Report`). The title is used in `<title>`, the top bar, and the footer. Add a mapping entry if you add a new `report_type` (and update the schema const/enum). The date at the top right of the title bar and Report Date in Build Summary both come from `build.report_date`.
- Notice under the title: `sanitization_note` (the whole line is omitted when empty or missing).
- Jenkins link in Build Summary: `build.jenkins_job_url` (row omitted when absent).
- Bottom "Reading This Report" box: fixed section heading; lines come from `report_config.notes`; contact comes from `report_config.contact`.

## 2. Add a product family / OS group

- Product family: append the name to `test_scope.product_families`, append `{"product_family": "MI350", "executed": 40, "passed": 40, "failed": 0}` to `test_results.per_product_family`, and update the reported totals (1.0: `expected.totals`; 1.1: `test_results.totals`); in 1.0 also make sure `failed_cases` lists exactly `failed` entries for that family. You must keep `passed + failed == executed` and the scope/result family lists identical or `cross_check` rejects the build.
- OS: add a lowercase vendor key to `test_scope.standard_os`, e.g. `"fedora": ["fedora40", "fedora41"]` (display labels live in `OS_VENDOR_LABELS` in `build.py`; unknown keys are capitalized), or append hostnames to `test_scope.customer_os`. The template renders them automatically; no HTML changes needed.
- When adding required fields, update both `references/data.schema.json` and `validate` / `cross_check` in `build.py`.

## 3. Add a stat card (e.g. a Pass Rate overview strip)

The context already has build-time computed values; insert them directly in the matching section of the template and **do not write arithmetic**:

```html
<div class="aging-chips">
  <span class="chip">Pass rate <b>{{ pass_rate|pct }}</b></span>
  <span class="chip">Open issues <b>{{ issue_count }}</b></span>
  <span class="chip">Open ≥ 90 days <b>{{ long_open_count }}</b></span>
  <span class="chip">Failed cases <b>{{ failed_case_count }}</b></span>
</div>
```

When you need a new derived value (e.g. "average issue age"), compute it in `build_context` and pass it in.

## 4. Add a column / filter to the issue table

The issue table columns are driven by `report_config.open_issue_columns`, limited to the supported column names in the schema and `ISSUE_COLUMN_TYPES`. Schema 1.1 allows `Key`, `Summary`, `Priority`, `Triage Assignment`, `Assignee`, `reporter`, `Open Days`; schema 1.0 additionally allows `Affected Test Cases`, `ASIC`, and uses `Reporter` (capitalized).

Adding a column:
1. Add the new column name to the `open_issue_columns` enum in `references/data.schema.json`, add its sort type to `ISSUE_COLUMN_TYPES` in `build.py`, and list it in `report_config.open_issue_columns` in `data.json`;
2. In `build_context`, prepare display text for each issue (e.g. `owner_team`) and append it to `search_text` if needed;
3. Add a matching branch to the column loop in the template's `<tbody>` (`{% elif col.name == 'Your Column' %}<td data-v="{{ it.your_field }}">{{ it.your_field }}</td>`); headers are generated automatically from `issue_columns`.

Adding a filter (e.g. filter by Triage):
1. Add `<select id="triage">` to the template's `.toolbar`, with options from a new `triage_options` in `build_context` (e.g. sorted distinct `triage_text` values);
2. Add `data-triage="{{ it.triage_text }}"` to each row;
3. In the JS `apply()`, add `&& (!filterState.triage || tr.dataset.triage === filterState.triage)` following the `filterState.priority` pattern, and update `reset` accordingly.
   You can add a matching assertion in `verify.py` following the `#priority` check.

## 5. Adjust aging thresholds / colors

- Aging tiers are defined in `build_context` (the `aging` field and `aging_buckets`); the matching CSS is `td.age-warn`, `td.age-critical`, plus the chip colors.
- Core and semantic colors live in the template's `:root`: `--navy` (headings/emphasis), `--pass`, `--fail`, `--warn`, `--link`.
- Promotion banner: `expected.promotion_conclusion` (1.0) or `test_results.promotion_conclusion` (1.1) drives `promotion.conclusion` and maps through `PROMOTION_STATUS_BY_CONCLUSION` to `promotion.status` (`promotable` / `conditional` / `blocked`), which applies classes such as `.banner-promotable`. The rules caption (1.0 only) comes from `report_config.promotion_rules`.

## 6. Chinese fonts: consistency vs. size trade-off

- By default the system font stack is used: 0 bytes, but appearance varies across machines.
- For identical rendering across machines, inline a subsetted woff2: use `pyftsubset` to keep only characters that actually appear in the report; typical result is 200 KB–1.5 MB.
- Inline form: `@font-face{font-family:ReportSans;src:url(data:font/woff2;base64,...)}`, and make `ReportSans` the first `font-family`.
- CSP must allow fonts: `font-src data:` (the current template has no `font-src`, so adding a font would be blocked by `default-src 'none'`).

## 7. Paginate long tables (thousands of issues)

Pure CSS pagination cannot break "by row". Three approaches:
1. Scroll on screen + print relies on `thead{display:table-header-group}` to repeat headers and accepts automatic page breaks (default, simplest);
2. At build time, chunk into N rows per page, each chunk a `<table>` + `page-break-after`;
3. Keep only the Top N in the table (e.g. sorted by Open Days descending) and put the full list in an attachment.

Above a thousand rows, add a 120ms debounce to the `input` event on `#q`, otherwise typing lags.

## 8. Export PDF and reproducible builds

```bash
# Build (using uv)
uv run python scripts/build.py --data data.json --out report.html

# Build the bundled example
uv run python scripts/build.py --data assets/data.example.json --out assets/example-report.html

# Headless Chromium print (preserves @page and print styles)
chromium --headless --no-pdf-header-footer --print-to-pdf=report.pdf report.html

# Or use verify.py (also runs interaction checks)
uv run python scripts/verify.py report.html --chromium /usr/bin/chromium --pdf report.pdf

# Fix the timestamp so two builds are byte-for-byte identical
SOURCE_DATE_EPOCH=$(date -d '2025-10-09 09:30' +%s) uv run python scripts/build.py
```
In the browser you can also click "Print / Export PDF" in the report, which uses the same `@media print` rules.
