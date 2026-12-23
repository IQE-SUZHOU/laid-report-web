# Data Contract and Template API

`app/reporting/engine.py` recognizes only this contract (schema_version `1.0`, matching [`examples/data.1.example.json`](../examples/data.1.example.json)). When editing a template, pull fields by the names listed here; a typo fails the build immediately (`StrictUndefined`) instead of rendering blank.

For the machine-readable version see [`app/reporting/data.schema.json`](../app/reporting/data.schema.json) (JSON Schema draft 2020-12). The engine validates `data.json` against it with `Draft202012Validator` before `validate()` and `cross_check()`. The schema strictly rejects undeclared fields via `additionalProperties: false`; cross-field rules such as `passed + failed == executed`, uniqueness of issue keys and failed case ids, failed-case count consistency, and expected-value checks remain the responsibility of `validate()` and `cross_check()` in the engine.

## 1. data.json structure

### Top level

| Field | Type | Required | Description |
|---|---|---|---|
| `schema_version` | string | ✓ | Must be `"1.0"` |
| `report_type` | string | ✓ | Must be `"dkms_staging_daily_test"`; determines the report title (`Linux DKMS Staging Daily Test Report`) |
| `sanitized` | boolean | ✓ | Whether the data has been sanitized |
| `sanitization_note` | string | | Notice under the title bar; omitted from output when empty or missing |
| `build` | object | ✓ | Metadata for this build |
| `test_scope` | object | ✓ | OS coverage matrix and product families in scope |
| `test_results` | object | ✓ | Per-family counts and failed-case details |
| `open_issues` | array | ✓ | Open issue list; use `[]` when there are none |
| `report_config` | object | ✓ | Promotion rules, issue columns, notes, contact |
| `expected` | object | ✓ | Expected totals, promotion conclusion, and failure-to-issue mapping |

### `build`

| Field | Type | Required | Description |
|---|---|---|---|
| `build.build_id` | string | ✓ | Build ID |
| `build.commit` | string | ✓ | Commit short hash / display text |
| `build.commit_url` | string | | Only `http://` / `https://` allowed; when present, Commit renders as a link |
| `build.report_date` | string | ✓ | Report date, shown verbatim (also appears at the top right of the title bar) |
| `build.branch` | string | ✓ | Branch name |
| `build.jenkins_job_url` | string | | Only `http://` / `https://` allowed; when present, Build Summary shows a Jenkins Job link |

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
| `test_results.per_product_family` | array | ✓ | At least 1 group: `{product_family, executed, passed, failed}` |
| `test_results.per_product_family[].product_family` | string | ✓ | Product family name; must be unique and listed in `test_scope.product_families` |
| `test_results.per_product_family[].executed` | int | ✓ | Executed test count, ≥ 0 |
| `test_results.per_product_family[].passed` | int | ✓ | Passed count, ≥ 0 |
| `test_results.per_product_family[].failed` | int | ✓ | Failed count, ≥ 0; cross-check requires `passed + failed == executed` and that `failed_cases` lists exactly this many cases for the family |
| `test_results.failed_cases` | array | ✓ | Failed case details; may be empty when no tests failed |
| `test_results.failed_cases[].id` | string | ✓ | Failed case ID (e.g. `F01`), globally unique; referenced by `expected.failure_issue_mapping` |
| `test_results.failed_cases[].test_case` | string | ✓ | Test case name |
| `test_results.failed_cases[].product_family` | string | ✓ | Product family; must exist in `test_scope.product_families` |
| `test_results.failed_cases[].asic` | string | ✓ | Affected ASIC |
| `test_results.failed_cases[].os` | string | ✓ | OS version |
| `test_results.failed_cases[].error_summary` | string | ✓ | Failure summary |
| `test_results.failed_cases[].log_url` | string | | Only `http://` / `https://` allowed; when present, Log renders as a link |

### `open_issues[]` (may be an empty array)

| Field | Type | Required | Description |
|---|---|---|---|
| `key` | string | ✓ | Issue key (e.g. `JIRA-1001` or `BUG 2001`); globally unique and used as the search key |
| `tracker` | string | ✓ | `jira` or `azure_devops` |
| `url` | string | | Only `http://` / `https://` allowed; when present, Key renders as a link |
| `summary` | string | ✓ | Issue summary |
| `affected_test_cases` | string | ✓ | Affected test cases; displayed verbatim |
| `asic` | string | ✓ | Affected ASICs, possibly abbreviated with `/` (e.g. `Navi2x/3x/4x`); expanded at build time for display and filtering |
| `priority` | string | ✓ | Priority (P0/P1/P2/P3…), used as filter options |
| `triage_assignment` | string \| null | ✓ | Triage team; `null` means unassigned and is displayed as `-` |
| `assignee` | string | ✓ | Assignee |
| `reporter` | string | ✓ | Reporter |
| `created` | string | ✓ | Creation date `YYYY-MM-DD`; must be a real calendar date |
| `open_days` | number | ✓ | Days open, ≥ 0; ≥ 30 highlighted amber, ≥ 90 red |

### `report_config`

| Field | Type | Required | Description |
|---|---|---|---|
| `promotion_rules.known_issue_is_blocking` | boolean | ✓ | When true, failures matched to known issues block promotion |
| `promotion_rules.unmatched_failure_requires_review` | boolean | ✓ | When true, unmapped failed cases require review and cannot yield `PROMOTABLE` |
| `promotion_rules.blocking_conditions` | string[] | ✓ | Human-readable blocking conditions; rendered below the promotion banner (`[]` hides them) |
| `open_issue_columns` | string[] | ✓ | Ordered columns of the Open Issue List; allowed values: `Key`, `Summary`, `Affected Test Cases`, `ASIC`, `Priority`, `Triage Assignment`, `Assignee`, `Reporter`, `Open Days`; unique, at least one |
| `notes` | string[] | ✓ | Lines rendered under "Reading This Report" (may be empty) |
| `contact` | string | | Optional contact email; rendered as a `mailto:` link |

### `expected`

| Field | Type | Required | Description |
|---|---|---|---|
| `expected.totals` | object | ✓ | `{executed, passed, failed}`; cross-check compares against sums of `per_product_family` |
| `expected.totals.executed` / `.passed` / `.failed` | int | ✓ | Expected total counts, ≥ 0 |
| `expected.promotion_conclusion` | string | ✓ | `PROMOTABLE` / `CONDITIONAL` / `BLOCKED`; banner text and color source |
| `expected.failure_issue_mapping` | object | ✓ | Map of failed case `id` → open issue `key`; used to link failed cases to issues |

## 2. Build-time derived values (available directly in templates)

| Variable | Computation |
|---|---|
| `report_title` | Title from `REPORT_TITLES[report_type]` (`Linux DKMS Staging Daily Test Report`) |
| `notice` | `sanitization_note`, shown when non-empty |
| `os_standard` | `[{vendor, versions}]` built from `test_scope.standard_os` in input order with display labels |
| `os_customer` | `test_scope.customer_os` (defaults to `[]`) |
| `families` | Rows from `test_results.per_product_family` with added `pass_rate` |
| `families[].pass_rate` | `passed / executed * 100` (0 when `executed == 0`) |
| `total_executed` / `total_passed` / `total_failed` | Sum across product families |
| `pass_rate` | `total_passed / total_executed * 100` (0 when `total_executed == 0`) |
| `product_family_names` | `test_scope.product_families` joined with ` / ` |
| `issues[].asic_tokens` | Expanded ASIC token list (see below) |
| `issues[].asic_text` | `asic_tokens` joined with `/` |
| `issues[].triage_text` | `triage_assignment`, or `-` when `null` |
| `issues[].search_text` | `key/tracker/summary/affected_test_cases/asic/asic tokens/priority/triage/assignee/reporter/created` concatenated and lowercased (`unassigned` is also included when triage is null) |
| `issues[].aging` | `open_days ≥ 90` → `age-critical`; `≥ 30` → `age-warn`; otherwise an empty string |
| `failed_cases[].issue_key` | Mapped open issue key from `expected.failure_issue_mapping`, or empty when unmapped |
| `failed_cases[].issue_url` | URL of the mapped open issue (when present) |
| `failed_cases[].mapped` | True when the failed case has a mapped issue key |
| `failed_case_count` | `len(failed_cases)` |
| `issue_columns` | `[{name, type}]` built from `report_config.open_issue_columns`; `type` is `num` for Open Days, `text` otherwise |
| `promotion` | `{conclusion: expected.promotion_conclusion, status: promotable\|conditional\|blocked}` |
| `promotion_rules_text` | Readable summary of `promotion_rules` and blocking conditions for the caption under the banner |
| `issue_count` | `len(open_issues)` |
| `long_open_count` | Number of issues with `open_days ≥ 90` |
| `aging_buckets` | Issue counts for 4 ranges (0-7d / 8-30d / 31-89d / 90d+), including color |
| `priorities` | Distinct priorities that appear, sorted |
| `asic_options` | Distinct expanded ASIC tokens that appear, in order of appearance |
| `footer_notes` / `contact` | `report_config.notes` / `report_config.contact` (defaults to `""`) |
| `built_at` / `data_digest` / `template_version` | Build metadata |

**ASIC shorthand expansion (`expand_asic_tokens`)**: the string is split on `/`, segments are trimmed, and a continuation segment starting with a digit inherits the leading alphabetic prefix of the first segment. For example, `Navi2x/3x/4x` → `["Navi2x", "Navi3x", "Navi4x"]`; `Navi3x passthrough` remains one token; `MI100/MI200` stays `["MI100", "MI200"]`. Empty segments fail validation.

**Validation pipeline**:

1. `validate_schema(data)`: JSON Schema draft 2020-12 structural validation.
2. `validate(data)`: calendar validity of `open_issues[].created` and parseability of `open_issues[].asic`.
3. `cross_check(data)`:
   - Every product family satisfies `passed + failed == executed`.
   - Product family names in `test_results.per_product_family` are unique and match `test_scope.product_families` exactly.
   - Failed case ids are unique; failed cases reference a known product family; per-family failed case counts and the total match `per_product_family[].failed`.
   - `open_issues[].key` must be unique; duplicates fail the build.
   - `expected.totals` must equal the computed totals.
   - `failure_issue_mapping` keys must be known failed case ids and values must be known open issue keys.
   - If `unmatched_failure_requires_review` is true and any failed case has no mapping, `expected.promotion_conclusion` cannot be `PROMOTABLE`.
   - If `known_issue_is_blocking` is true and at least one failed case is mapped, `expected.promotion_conclusion` cannot be `PROMOTABLE`.
   - Note: a real daily report may show "12 failed tests, 15 open issues, and a conclusion of PROMOTABLE", so rules such as `failed == issue count` or `failed == 0 required for promotable` are intentionally not enforced.

## 3. Filters

| Filter | Usage | Output |
|---|---|---|
| `int_fmt` | `{{ total_executed|int_fmt }}` | `248` / `1,234` |
| `pct` | `{{ pass_rate|pct }}` / `pct(2)` | `95.2%` / `95.16%` |

When adding formatting rules, change the filters in `app/reporting/engine.py`; do not build strings with `round`/`format` inside templates.

## 4. Template CSS hooks

To restyle, edit only `app/reporting/template.html`:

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
- `data-priority` feeds the priority dropdown filter; `data-asic` holds `|`-separated expanded ASIC tokens so the ASIC dropdown matches whole tokens (e.g. `Navi2x/3x/4x` matches options `Navi2x`, `Navi3x`, `Navi4x`).
- Adding a supported column: add the display field and search text in `build_context`, add the column name to the schema enum and `ISSUE_COLUMN_TYPES` in `app/reporting/engine.py`, add the matching branch in the template's column loop, and list it in `report_config.open_issue_columns`.
- First click on a header: numeric columns sort descending (e.g. Open Days shows the oldest first), text columns ascending; click again to reverse.
- Text sorting uses `localeCompare(..., 'en')`; for cross-machine consistency, put the sort key in `data-v`.

### Failed Cases (`#failed-table`)

Each row has `data-idx` and cells with `data-v`; the table uses the same generic `initSortable` helper. The Mapped Issue cell falls back to `Unmapped` when a failed case is absent from `failure_issue_mapping`.
