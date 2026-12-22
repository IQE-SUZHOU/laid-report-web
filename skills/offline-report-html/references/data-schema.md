# Data Contract and Template API

`scripts/build.py` supports two input contract versions:

| Version | Canonical sample | Status |
|---|---|---|
| `1.0` | `assets/data.1.0.example.json` | Legacy, still accepted |
| `1.1` | `assets/data.1.example.json` (mirrored at `assets/data.example.json`) | Current |

The root `schema_version` value selects the contract branch in `references/data.schema.json`. When editing a template, pull fields by the names listed here; a typo fails the build immediately (`StrictUndefined`) instead of rendering blank.

For the machine-readable version see [`references/data.schema.json`](data.schema.json) (JSON Schema draft 2020-12). `build.py` validates `data.json` against it with `Draft202012Validator` before `validate()` and `cross_check()`. The schema strictly rejects undeclared fields via `additionalProperties: false`; cross-field rules such as `passed + failed == executed`, uniqueness of issue keys, totals checks, failed-case consistency, and expected-value checks remain the responsibility of `validate()` and `cross_check()` in `build.py`.

## Version differences at a glance

| Area | 1.0 | 1.1 |
|---|---|---|
| Top level | `schema_version: "1.0"`, `expected` required | `schema_version: "1.1"`, `report_title` required (const `Linux DKMS Staging Daily Test Report`), no `expected` |
| `test_results` | `per_product_family` + `failed_cases` | `per_product_family` + `totals` + `promotion_conclusion`; no `failed_cases` |
| `open_issues[]` | key/tracker/url/summary/affected_test_cases/asic/priority/triage_assignment/assignee/reporter/created/open_days | key/tracker/url/summary/priority/triage_assignment/assignee/reporter/open_days (no affected_test_cases/asic/created) |
| `report_config` | `promotion_rules` + 9 allowed columns + `notes` + optional `contact` | `open_issue_columns` (7 allowed columns) + `notes` + optional `contact`; no `promotion_rules` |
| Rendered report | Includes Failed Cases section and promotion-rules caption | Failed Cases section omitted; promotion conclusion comes from `test_results.promotion_conclusion` |

## 1. data.json structure

### Top level

| Field | Type | Required | Description |
|---|---|---|---|
| `schema_version` | string | ✓ | `"1.0"` or `"1.1"` |
| `report_type` | string | ✓ | Must be `"dkms_staging_daily_test"` |
| `report_title` | string | 1.1 only | Must be `"Linux DKMS Staging Daily Test Report"`; 1.0 derives the title from `report_type` through `REPORT_TITLES` |
| `sanitized` | boolean | ✓ | Whether the data has been sanitized |
| `sanitization_note` | string | | Notice under the title bar; omitted from output when empty or missing |
| `build` | object | ✓ | Metadata for this build |
| `test_scope` | object | ✓ | OS coverage matrix and product families in scope |
| `test_results` | object | ✓ | Per-family counts; 1.0 adds failed-case details, 1.1 adds totals and conclusion |
| `open_issues` | array | ✓ | Open issue list; use `[]` when there are none |
| `report_config` | object | ✓ | Issue columns, notes, contact; 1.0 also has promotion rules |
| `expected` | object | 1.0 only | Expected totals, promotion conclusion, and failure-to-issue mapping |

### `build` (both versions)

| Field | Type | Required | Description |
|---|---|---|---|
| `build.build_id` | string | ✓ | Build ID |
| `build.commit` | string | ✓ | Commit short hash / display text |
| `build.commit_url` | string | | Only `http://` / `https://` allowed; when present, Commit renders as a link |
| `build.report_date` | string | ✓ | Report date, shown verbatim (also appears at the top right of the title bar) |
| `build.branch` | string | ✓ | Branch name |
| `build.jenkins_job_url` | string | | Only `http://` / `https://` allowed; when present, Build Summary shows a Jenkins Job link |

### `test_scope` (both versions)

| Field | Type | Required | Description |
|---|---|---|---|
| `test_scope.standard_os` | object | ✓ | Map of lowercase vendor key (`ubuntu`, `rhel`, `debian`, `sles`) to non-empty OS version list |
| `test_scope.customer_os` | string[] | | Customer OS list; the subsection is hidden when empty or omitted |
| `test_scope.product_families` | string[] | ✓ | Unique product family names in scope; must match `test_results.per_product_family` |

Vendor keys are displayed with friendly labels defined in `OS_VENDOR_LABELS` in `build.py` (`ubuntu` → `Ubuntu`, `rhel` → `RHEL`, `debian` → `Debian`, `sles` → `SLES`); unknown keys are capitalized.

### `test_results` (both versions)

Shared:

| Field | Type | Required | Description |
|---|---|---|---|
| `test_results.per_product_family` | array | ✓ | At least 1 group: `{product_family, executed, passed, failed}` |
| `test_results.per_product_family[].product_family` | string | ✓ | Product family name; must be unique and listed in `test_scope.product_families` |
| `test_results.per_product_family[].executed` | int | ✓ | Executed test count, ≥ 0 |
| `test_results.per_product_family[].passed` | int | ✓ | Passed count, ≥ 0 |
| `test_results.per_product_family[].failed` | int | ✓ | Failed count, ≥ 0; cross-check requires `passed + failed == executed` |

1.0 only:

| Field | Type | Required | Description |
|---|---|---|---|
| `test_results.failed_cases` | array | ✓ | Failed case details; may be empty when no tests failed |
| `test_results.failed_cases[].id` | string | ✓ | Failed case ID (e.g. `F01`), globally unique; referenced by `expected.failure_issue_mapping` |
| `test_results.failed_cases[].test_case` | string | ✓ | Test case name |
| `test_results.failed_cases[].product_family` | string | ✓ | Product family; must exist in `test_scope.product_families` |
| `test_results.failed_cases[].asic` | string | ✓ | Affected ASIC |
| `test_results.failed_cases[].os` | string | ✓ | OS version |
| `test_results.failed_cases[].error_summary` | string | ✓ | Failure summary |
| `test_results.failed_cases[].log_url` | string | | Only `http://` / `https://` allowed; when present, Log renders as a link |

Cross-check in 1.0 also requires that `failed_cases` lists exactly `per_product_family[].failed` entries per family and in total.

1.1 only:

| Field | Type | Required | Description |
|---|---|---|---|
| `test_results.totals` | object | ✓ | `{executed, passed, failed}`; must equal the sums of `per_product_family` |
| `test_results.totals.executed` / `.passed` / `.failed` | int | ✓ | Reported total counts, ≥ 0 |
| `test_results.promotion_conclusion` | string | ✓ | `PROMOTABLE` / `CONDITIONAL` / `BLOCKED`; banner text and color source |

### `open_issues[]` (may be an empty array)

| Field | Type | Required | Description |
|---|---|---|---|
| `key` | string | ✓ | Issue key (e.g. `JIRA-1001` or `BUG 2001`); globally unique and used as the search key |
| `tracker` | string | ✓ | `jira` or `azure_devops` |
| `url` | string | | Only `http://` / `https://` allowed; when present, Key renders as a link |
| `summary` | string | ✓ | Issue summary |
| `priority` | string | ✓ | Priority (P0/P1/P2/P3…), used as filter options |
| `triage_assignment` | string \| null | ✓ | Triage team; `null` means unassigned and is displayed as `-` |
| `assignee` | string | ✓ | Assignee |
| `open_days` | number | ✓ | Days open, ≥ 0; ≥ 30 highlighted amber, ≥ 90 red |
| `affected_test_cases` | string | 1.0 only | Affected test cases; displayed verbatim |
| `asic` | string | 1.0 only | Affected ASICs, possibly abbreviated with `/` (e.g. `Navi2x/3x/4x`); expanded at build time for display and filtering |
| `reporter` | string | ✓ | Reporter |
| `created` | string | 1.0 only | Creation date `YYYY-MM-DD`; must be a real calendar date |

### `report_config`

Shared:

| Field | Type | Required | Description |
|---|---|---|---|
| `open_issue_columns` | string[] | ✓ | Ordered columns of the Open Issue List; unique, at least one |
| `notes` | string[] | ✓ | Lines rendered under "Reading This Report" (may be empty) |
| `contact` | string | | Optional contact email; rendered as a `mailto:` link |

- 1.0 `open_issue_columns` allowed values: `Key`, `Summary`, `Affected Test Cases`, `ASIC`, `Priority`, `Triage Assignment`, `Assignee`, `Reporter`, `Open Days`.
- 1.1 `open_issue_columns` allowed values: `Key`, `Summary`, `Priority`, `Triage Assignment`, `Assignee`, `reporter`, `Open Days`. Note the 1.1 reporter column name is lowercase `reporter`, matching the issue field name; 1.0 uses `Reporter`.

1.0 only:

| Field | Type | Required | Description |
|---|---|---|---|
| `promotion_rules.known_issue_is_blocking` | boolean | ✓ | When true, failures matched to known issues block promotion |
| `promotion_rules.unmatched_failure_requires_review` | boolean | ✓ | When true, unmapped failed cases require review and cannot yield `PROMOTABLE` |
| `promotion_rules.blocking_conditions` | string[] | ✓ | Human-readable blocking conditions; rendered below the promotion banner (`[]` hides them) |

### `expected` (1.0 only)

| Field | Type | Required | Description |
|---|---|---|---|
| `expected.totals` | object | ✓ | `{executed, passed, failed}`; cross-check compares against sums of `per_product_family` |
| `expected.totals.executed` / `.passed` / `.failed` | int | ✓ | Expected total counts, ≥ 0 |
| `expected.promotion_conclusion` | string | ✓ | `PROMOTABLE` / `CONDITIONAL` / `BLOCKED`; banner text and color source |
| `expected.failure_issue_mapping` | object | ✓ | Map of failed case `id` → open issue `key`; used to link failed cases to issues |

## 2. Build-time derived values (available directly in templates)

| Variable | Computation |
|---|---|
| `report_title` | `data.report_title` (1.1) or `REPORT_TITLES[report_type]` (1.0) |
| `notice` | `sanitization_note`, shown when non-empty |
| `os_standard` | `[{vendor, versions}]` built from `test_scope.standard_os` in input order with display labels |
| `os_customer` | `test_scope.customer_os` (defaults to `[]`) |
| `families` | Rows from `test_results.per_product_family` with added `pass_rate` |
| `families[].pass_rate` | `passed / executed * 100` (0 when `executed == 0`) |
| `total_executed` / `total_passed` / `total_failed` | Sum across product families |
| `pass_rate` | `total_passed / total_executed * 100` (0 when `total_executed == 0`) |
| `product_family_names` | `test_scope.product_families` joined with ` / ` |
| `issues[].asic_tokens` | Expanded ASIC token list (1.1: `[]` because issues have no `asic`) |
| `issues[].asic_text` | `asic_tokens` joined with `/` (1.1: `""`) |
| `issues[].triage_text` | `triage_assignment`, or `-` when `null` |
| `issues[].search_text` | Lowercased concatenation of `key/tracker/summary`, plus `affected_test_cases`, `asic` + ASIC tokens, `reporter`, `created` when present, plus `priority/triage/assignee` (`unassigned` is also included when triage is null) |
| `issues[].aging` | `open_days ≥ 90` → `age-critical`; `≥ 30` → `age-warn`; otherwise an empty string |
| `failed_cases[].issue_key` | (1.0) Mapped open issue key from `expected.failure_issue_mapping`, or empty when unmapped |
| `failed_cases[].issue_url` | (1.0) URL of the mapped open issue (when present) |
| `failed_cases[].mapped` | (1.0) True when the failed case has a mapped issue key |
| `failed_case_count` | (1.0) `len(failed_cases)`; (1.1) `total_failed` from product family sums |
| `has_failed_case_details` | `true` for 1.0, `false` for 1.1; the template hides the Failed Cases section when false |
| `issue_columns` | `[{name, type}]` built from `report_config.open_issue_columns`; `type` is `num` for Open Days, `text` otherwise |
| `promotion` | `{conclusion, status}`; conclusion from `expected.promotion_conclusion` (1.0) or `test_results.promotion_conclusion` (1.1) |
| `promotion_rules_text` | (1.0) Readable summary of `promotion_rules` and blocking conditions for the caption under the banner; (1.1) `""` |
| `issue_count` | `len(open_issues)` |
| `long_open_count` | Number of issues with `open_days ≥ 90` |
| `aging_buckets` | Issue counts for 4 ranges (0-7d / 8-30d / 31-89d / 90d+), including color |
| `priorities` | Distinct priorities that appear, sorted |
| `asic_options` | Distinct expanded ASIC tokens that appear, in order of appearance (empty for 1.1, which hides the ASIC filter) |
| `footer_notes` / `contact` | `report_config.notes` / `report_config.contact` (defaults to `""`) |
| `built_at` / `data_digest` / `template_version` | Build metadata |

**ASIC shorthand expansion (`expand_asic_tokens`, 1.0 only)**: the string is split on `/`, segments are trimmed, and a continuation segment starting with a digit inherits the leading alphabetic prefix of the first segment. For example, `Navi2x/3x/4x` → `["Navi2x", "Navi3x", "Navi4x"]`; `Navi3x passthrough` remains one token; `MI100/MI200` stays `["MI100", "MI200"]`. Empty segments fail validation.

**Validation pipeline**:

1. `validate_schema(data)`: JSON Schema draft 2020-12 structural validation (branch chosen by `schema_version`).
2. `validate(data)` (1.0 only): calendar validity of `open_issues[].created` and parseability of `open_issues[].asic`.
3. `cross_check(data)`:
   - Every product family satisfies `passed + failed == executed`.
   - Product family names in `test_results.per_product_family` are unique and match `test_scope.product_families` exactly.
   - `open_issues[].key` must be unique; duplicates fail the build.
   - 1.1: `test_results.totals` must equal the computed totals.
   - 1.0: failed case ids are unique; failed cases reference a known product family; per-family failed case counts and the total match `per_product_family[].failed`; `expected.totals` must equal the computed totals; `failure_issue_mapping` keys must be known failed case ids and values must be known open issue keys; if `unmatched_failure_requires_review` is true and any failed case has no mapping, `expected.promotion_conclusion` cannot be `PROMOTABLE`; if `known_issue_is_blocking` is true and at least one failed case is mapped, `expected.promotion_conclusion` cannot be `PROMOTABLE`.
   - Note: a real daily report may show "12 failed tests, 15 open issues, and a conclusion of PROMOTABLE", so rules such as `failed == issue count` or `failed == 0 required for promotable` are intentionally not enforced.

## 3. Filters

| Filter | Usage | Output |
|---|---|---|
| `int_fmt` | `{{ total_executed|int_fmt }}` | `248` / `1,234` |
| `pct` | `{{ pass_rate|pct }}` / `pct(2)` | `95.2%` / `95.16%` |

When adding formatting rules, change the filters in `build.py`; do not build strings with `round`/`format` inside templates.

## 4. Template CSS hooks

To restyle, edit only `assets/template.html`:

| class | Purpose |
|---|---|
| `.pass` / `.fail` | Pass/fail text color (tables and summary row) |
| `.age-warn` / `.age-critical` | Open Days 30–89 / ≥90 highlight |
| `.banner-promotable` / `.banner-conditional` / `.banner-blocked` | Promotion banner colors |

## 5. Table DOM conventions (relied on by JS)

### Open Issue List (`#issue-table`)

```html
<tr data-idx="0" data-priority="P2" data-asic="Navi3x|Navi4x" data-search="jira-1006 …">
  <td data-v="Navi3x/Navi4x">Navi3x/Navi4x</td>
  <td data-v="91" class="num age-critical">91</td>   <!-- data-v is the sort key: raw value for numeric columns, original text for text columns -->
```

- Columns are generated from `report_config.open_issue_columns`; each `<th>` has `data-type="num|text"` and each `<td>` has `data-v`. Supported column names are validated by the schema, and cell rendering branches on the column name in the template.
- `data-idx` preserves the original row order and breaks sort ties; Reset also restores the original order from it.
- `data-search` must be lowercased search text (the `search_text` generated by `build_context`).
- `data-priority` feeds the priority dropdown filter; `data-asic` holds `|`-separated expanded ASIC tokens so the ASIC dropdown matches whole tokens (e.g. `Navi2x/3x/4x` matches options `Navi2x`, `Navi3x`, `Navi4x`). The ASIC dropdown itself is only rendered when `asic_options` is non-empty (never for 1.1).
- Adding a supported column: add the display field and search text in `build_context`, add the column name to the schema enum(s) and `ISSUE_COLUMN_TYPES` in `build.py`, add the matching branch in the template's column loop, and list it in `report_config.open_issue_columns`.
- First click on a header: numeric columns sort descending (e.g. Open Days shows the oldest first), text columns ascending; click again to reverse.
- Text sorting uses `localeCompare(..., 'en')`; for cross-machine consistency, put the sort key in `data-v`.

### Failed Cases (`#failed-table`, 1.0 only)

Rendered only when `has_failed_case_details` is true (schema 1.0). Each row has `data-idx` and cells with `data-v`; the table uses the same generic `initSortable` helper. The Mapped Issue cell falls back to `Unmapped` when a failed case is absent from `failure_issue_mapping`.
