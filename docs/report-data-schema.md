# Data Contract and Template API

`app/reporting/engine.py` recognizes only this contract (schema_version `1.1`, matching [`examples/data.3.example.json`](../examples/data.3.example.json)). When editing a template, pull fields by the names listed here; a typo fails the build immediately (`StrictUndefined`) instead of rendering blank.

For the machine-readable version see [`app/reporting/data.schema.json`](../app/reporting/data.schema.json) (JSON Schema draft 2020-12). The engine validates `data.json` against it with `Draft202012Validator`, then runs cross-field checks in `cross_check()`. The schema strictly rejects undeclared fields via `additionalProperties: false`; cross-field rules such as `passed + failed == executed`, uniqueness of issue keys, product-family scope matching, and totals consistency are enforced by the engine.

## 1. data.json structure

### Top level

| Field | Type | Required | Description |
|---|---|---|---|
| `schema_version` | string | ✓ | Must be `"1.1"` |
| `report_type` | string | ✓ | Must be `"dkms_staging_daily_test"` |
| `report_title` | string | ✓ | Report title displayed in the document header and browser title |
| `sanitized` | boolean | ✓ | Whether the data has been sanitized |
| `sanitization_note` | string | | Notice under the title bar; omitted from output when empty or missing |
| `build` | object | ✓ | Metadata for this build |
| `test_scope` | object | ✓ | OS coverage matrix and product families in scope |
| `test_results` | object | ✓ | Totals, promotion conclusion, and per-family counts |
| `ticket_summary` | object | ✓ | Summary lead and ticket items shown above the Open Issue List |
| `open_issues` | array | ✓ | Open issue list; use `[]` when there are none |
| `report_config` | object | ✓ | Issue columns, notes, contact |

### `build`

| Field | Type | Required | Description |
|---|---|---|---|
| `build.build_id` | string | ✓ | Build ID |
| `build.commit` | string | ✓ | Commit short hash / display text |
| `build.commit_url` | string | | Only `http://` / `https://` allowed; when present, Commit renders as a link |
| `build.report_date` | string | ✓ | Report date, shown verbatim (also appears at the top right of the title bar) |
| `build.branch` | string | ✓ | Branch name |
| `build.jenkins_job_url` | string[] | | Optional array of unique `http://` / `https://` URLs; Build Summary lists every link (the row is hidden when empty or omitted). The old single-string form is rejected. |

### `test_scope`

| Field | Type | Required | Description |
|---|---|---|---|
| `test_scope.standard_os` | object | ✓ | Map of lowercase vendor key (`ubuntu`, `rhel`, `debian`, `sles`) to non-empty OS version list |
| `test_scope.customer_os` | string[] | | Customer OS list; the subsection is hidden when empty or omitted |
| `test_scope.product_families` | string[] | ✓ | Unique product family names in scope; must match `test_results.per_product_family` |

Vendor keys are displayed with friendly labels defined in `OS_VENDOR_LABELS` in `app/reporting/engine.py` (`ubuntu` → `Ubuntu`, `rhel` → `RHEL`, `debian` → `Debian`, `sles` → `SLES`); unknown keys are capitalized.

### `test_results`

| Field | Type | Required | Description |
|---|---|---|---|
| `test_results.totals` | object | ✓ | `{executed, passed, failed}` across all product families; cross-check compares against the sums of `per_product_family` |
| `test_results.totals.executed` / `.passed` / `.failed` | int | ✓ | Total counts, ≥ 0 |
| `test_results.promotion_conclusion` | string | ✓ | `PROMOTABLE` / `REVIEW_REQUIRED` / `BLOCKED`; banner text and color source (amber for `REVIEW_REQUIRED`) |
| `test_results.per_product_family` | array | ✓ | At least 1 group: `{product_family, executed, passed, failed}` |
| `test_results.per_product_family[].product_family` | string | ✓ | Product family name; must be unique and listed in `test_scope.product_families` |
| `test_results.per_product_family[].executed` | int | ✓ | Executed test count, ≥ 0 |
| `test_results.per_product_family[].passed` | int | ✓ | Passed count, ≥ 0 |
| `test_results.per_product_family[].failed` | int | ✓ | Failed count, ≥ 0; cross-check requires `passed + failed == executed` |

### `ticket_summary`

| Field | Type | Required | Description |
|---|---|---|---|
| `ticket_summary.lead` | string | ✓ | Non-empty summary lead sentence |
| `ticket_summary.items` | array | ✓ | May be empty; each item has `{key, text, meta}` |
| `ticket_summary.items[].key` | string | ✓ | Ticket key; linked to the matching `open_issues[].url` when available |
| `ticket_summary.items[].text` | string | ✓ | Summary text |
| `ticket_summary.items[].meta` | string | ✓ | Short metadata label (for example priority or family) |

### `open_issues[]` (may be an empty array)

| Field | Type | Required | Description |
|---|---|---|---|
| `key` | string | ✓ | Issue key (e.g. `JIRA-1001` or `BUG 2001`); globally unique and used as the search key |
| `tracker` | string | ✓ | `jira` or `azure_devops` |
| `url` | string | | Only `http://` / `https://` allowed; when present, Key renders as a link |
| `summary` | string | ✓ | Issue summary |
| `priority` | string | ✓ | Priority (for example `Undefined`, `P2: Medium`, `P3`), used as filter options |
| `triage_assignment` | string \| null | ✓ | Triage team; `null` means unassigned and is displayed as `-` |
| `assignee` | string | ✓ | Assignee |
| `asic_raw` | string | ✓ | Raw ASIC/family label as reported by the tracker |
| `asic` | string | ✓ | Normalized ASIC family |
| `affected_test_cases` | string | ✓ | Affected test case(s) |
| `open_days` | number | ✓ | Days open, ≥ 0; ≥ 30 highlighted amber, ≥ 90 red |

The schema has no `reporter` issue field. Because `report_config.open_issue_columns` still allows a `Reporter` column, that column is supported and renders `-` for each issue.

### `report_config`

| Field | Type | Required | Description |
|---|---|---|---|
| `open_issue_columns` | string[] | ✓ | Ordered columns of the Open Issue List; allowed values: `Key`, `Summary`, `Affected Test Cases`, `ASIC`, `Priority`, `Triage Assignment`, `Assignee`, `Reporter`, `Open Days`; unique, at least one |
| `notes` | string[] | ✓ | Lines rendered under "Reading This Report" (may be empty) |
| `contact` | string | | Optional contact email; rendered as a `mailto:` link |

## 2. Build-time derived values (available directly in templates)

| Variable | Computation |
|---|---|
| `report_title` | `report_title` from the input data |
| `notice` | `sanitization_note`, shown when non-empty |
| `os_standard` | `[{vendor, versions}]` built from `test_scope.standard_os` in input order with display labels |
| `os_customer` | `test_scope.customer_os` (defaults to `[]`) |
| `build` | Normalized build metadata; `commit_url` defaults to `""`, `jenkins_job_url` to `[]` |
| `families` | Rows from `test_results.per_product_family` with added `pass_rate` and `pass_rate_text` |
| `families[].pass_rate` | `passed / executed * 100` (0 when `executed == 0`) |
| `families[].pass_rate_text` | Formatted percentage, or `—` when `executed == 0` |
| `total_executed` / `total_passed` / `total_failed` | Values from `test_results.totals` |
| `pass_rate` | `total_passed / total_executed * 100` (0 when `total_executed == 0`) |
| `pass_rate_text` | Formatted total percentage, or `—` when `total_executed == 0` |
| `product_family_names` | `test_scope.product_families` |
| `issues[].triage_text` | `triage_assignment`, or `-` when `null` |
| `issues[].reporter_text` | `-` (the reported issue schema has no reporter field; used by the `Reporter` column) |
| `issues[].search_text` | `key/tracker/summary/priority/triage/assignee/asic/asic_raw/affected_test_cases` concatenated and lowercased (`unassigned` is also included when triage is null) |
| `issues[].aging` | `open_days ≥ 90` → `age-critical`; `≥ 30` → `age-warn`; otherwise an empty string |
| `issue_columns` | `[{name, field, type}]` built from `report_config.open_issue_columns`; `type` is `num` for Open Days, `text` otherwise |
| `promotion` | `{conclusion: test_results.promotion_conclusion, status: promotable\|review-required\|blocked}` |
| `ticket_lead` | `ticket_summary.lead` |
| `ticket_items` | `ticket_summary.items` with `url` resolved from matching `open_issues[].key` (empty string if none) |
| `issue_count` | `len(open_issues)` |
| `long_open_count` | Number of issues with `open_days ≥ 90` |
| `aging_buckets` | Issue counts for 4 ranges (0-7d / 8-30d / 31-89d / 90d+), including color |
| `priorities` | Distinct priorities that appear, sorted |
| `footer_notes` / `contact` | `report_config.notes` / `report_config.contact` (defaults to `""`) |
| `built_at` / `data_digest` / `template_version` | Build metadata |

**Validation pipeline**:

1. `validate_schema(data)`: JSON Schema draft 2020-12 structural validation, including the required `ticket_summary` and new issue fields; old fields such as `open_issues[].reporter` or a string `build.jenkins_job_url` are rejected.
2. `cross_check(data)`:
   - Every product family satisfies `passed + failed == executed`.
   - Product family names in `test_results.per_product_family` are unique and match `test_scope.product_families` exactly.
   - `open_issues[].key` must be unique; duplicates fail the build.
   - `test_results.totals` must equal the computed sums of `per_product_family`.

## 3. Filters

| Filter | Usage | Output |
|---|---|---|
| `int_fmt` | `{{ total_executed|int_fmt }}` | `123` / `1,234` |
| `pct` | `{{ pass_rate|pct }}` / `pct(2)` | `95.2%` / `95.16%` |

When adding formatting rules, change the filters in `app/reporting/engine.py`; do not build strings with `round`/`format` inside templates.

## 4. Template CSS hooks

To restyle, edit only `app/reporting/template.html`:

| class | Purpose |
|---|---|
| `.pass` / `.fail` | Pass/fail text color (tables and summary row) |
| `.age-warn` / `.age-critical` | Open Days 30–89 / ≥90 highlight |
| `.banner-promotable` / `.banner-review-required` / `.banner-blocked` | Promotion banner colors |
| `.ticket-summary` / `.ticket-summary-head` / `.ticket-summary-body` / `.ticket-summary-list` / `.count-line` / `.meta` | Ticket Summary section styling |

## 5. Table DOM conventions (relied on by JS)

### Open Issue List (`#issue-table`)

```html
<tr data-idx="0" data-priority="P2: Medium" data-search="rocm-36423 …">
  <td data-v="ROCM-36423">ROCM-36423</td>
  <td data-v="91" class="num age-critical">91</td>   <!-- data-v is the sort key: raw value for numeric columns, original text for text columns -->
```

- Columns are generated from `report_config.open_issue_columns`; each `<th>` has `data-type="num|text"` and each `<td>` has `data-v`. Supported column names are validated by the schema, and cell rendering branches on `col.field` in the template.
- `data-idx` preserves the original row order and breaks sort ties; Reset also restores the original order from it.
- `data-search` must be lowercased search text (the `search_text` generated by `build_context`).
- `data-priority` feeds the priority dropdown filter.
- Adding a supported column: add the display field and search text in `build_context`, add the column name to the schema enum plus `ISSUE_COLUMN_TYPES` / `ISSUE_COLUMN_FIELDS` in `app/reporting/engine.py`, add the matching branch in the template's column loop, and list it in `report_config.open_issue_columns`.
- First click on a header: numeric columns sort descending (e.g. Open Days shows the oldest first), text columns ascending; click again to reverse.
- Text sorting uses `localeCompare(..., 'en')`; for cross-machine consistency, put the sort key in `data-v`.
