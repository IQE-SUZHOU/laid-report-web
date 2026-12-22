# Report Upload API Guide

External programs submit report JSON and its static HTML via `POST /api/v1/reports`. Every upload that passes validation appends a new version under the report identified by the build. The application does not re-render submitted HTML; only versions created by in-app edits are rendered with the built-in template.

## 1. Enabling the API

Set the access token in `.env` (or the environment) and restart the service:

```dotenv
API_TOKEN=replace-with-a-long-random-secret
```

- When `API_TOKEN` is empty, the upload endpoint returns `503`; the management pages remain usable.
- Every write request must include `Authorization: Bearer <API_TOKEN>`.
- Size limits:

| Environment variable | Default | Purpose |
| --- | --- | --- |
| `MAX_SUBMISSION_BYTES` | `10485760` (10 MiB) | Maximum size of the whole `/api/` request body; returns `413` when exceeded |
| `MAX_HTML_BYTES` | `8388608` (8 MiB) | Maximum UTF-8 byte length of the `html` field; returns `413` when exceeded |

Start locally:

```bash
make dev
# Default service URL: http://127.0.0.1:8000
```

FastAPI's interactive API documentation is served at `/docs` and `/redoc`, and the OpenAPI description is at `/openapi.json`.

## 2. Request

```http
POST /api/v1/reports
Authorization: Bearer <API_TOKEN>
Content-Type: application/json

{
  "data": { ...report JSON... },
  "html": "<!DOCTYPE html>...",
  "note": "Optional note",
  "jenkins": "jenkins-a",
  "pipeline": "nightly-regression"
}
```

### Request headers

| Header | Required | Description |
| --- | --- | --- |
| `Authorization` | Yes | Must be `Bearer <API_TOKEN>`; missing or mismatched returns `401` |
| `Content-Type` | Yes | `application/json` |

### Request body fields

| Field | Type | Required | Description |
| --- | --- | --- | --- |
| `data` | object | Yes | `offline-report-html` report JSON (schema_version 1.0 or 1.1), validated against the full schema, semantic rules, and cross-checks |
| `html` | string | Yes | Complete self-contained HTML document, stored as-is as an external artifact |
| `note` | string | No | Note for this submission, up to 2000 characters, trimmed before saving |
| `jenkins` | string | No | Jenkins instance identifier, for example `jenkins-a`. Up to 200 characters, trimmed before saving. Defaults to `""` when omitted |
| `pipeline` | string | No | Pipeline identifier within the Jenkins instance, for example `nightly-regression`. Up to 200 characters, trimmed before saving. Defaults to `""` when omitted |

The report identity consists of:

- `jenkins` (from the request body; `""` when omitted)
- `pipeline` (from the request body; `""` when omitted)
- `report_type` (from the JSON)
- `build.build_id` (from the JSON)
- `build.branch` (from the JSON)

When all five match, the submission belongs to the same report for that build on that pipeline, and each upload appends a new version with an incremented version number (for example `v1`, `v2`, `v3`). Changes to `build.report_date`, `build.commit`, or similar fields do not create a new report; they are saved as a new version of the same report. When multiple Jenkins instances or pipelines can produce the same `build_id`, each source must send its own stable `jenkins` and `pipeline` values so their reports do not merge; the same build on different pipelines or Jenkins instances becomes a separate report.

### Validating `data`

`data` must conform to `skills/offline-report-html/references/data.schema.json` and the rendering engine's semantic and cross-check rules. The schema accepts `schema_version` `"1.0"` and `"1.1"`. For example:

- Counts are consistent: `passed + failed = executed`, and reported totals agree (1.0: `expected.totals`; 1.1: `test_results.totals`);
- Failed-case details (1.0) match per-product-family failed counts, and failed-case IDs and open-issue keys are unique; open-issue keys are unique in both versions;
- In 1.0, failed-case to issue mappings and the promotion conclusion comply with `report_config.promotion_rules`;
- Dates, URLs, and other fields satisfy schema constraints (1.0 `open_issues[].created` / `.asic` semantic checks apply only to those fields).

For the full field reference, see `skills/offline-report-html/references/data-schema.md`; for sample data, see `skills/offline-report-html/assets/data.1.example.json` (schema 1.1) and `skills/offline-report-html/assets/data.1.0.example.json` (legacy schema 1.0).

### Validating `html`

`html` is never executed. It is only checked to be a complete, self-contained document that is safe to archive:

- Non-empty, UTF-8 encodable, and free of NUL characters;
- Starts with `<html>` (attributes allowed) and ends with `</html>` (trailing whitespace allowed);
- Does not automatically load any external resources:
  - No `<script src=...>`;
  - No `<link href=...>`;
  - No CSS `@import`;
  - No external `url(...)` (only `data:` and `#` are allowed);
  - No non-`data:` addresses in `img/iframe/source/video/audio/embed/object`;
  - No `srcset`, `<base>`, or `<meta http-equiv="refresh">`;
- UTF-8 byte length does not exceed `MAX_HTML_BYTES`.

`<a href="https://...">` is allowed since it only navigates when clicked; inline CSS/JS and `data:` resources are allowed. The application validates the HTML on its own and does not compare it against `data` or require it to come from the built-in template. When viewing or sending, the HTML is stored and served as-is, isolated with a sandboxed iframe and CSP, and downloaded as an attachment.

## 3. Version saving rules

- Report does not exist: create the report and save the upload as `version_no = 1`.
- Report already exists: append the next version regardless of whether the JSON or HTML matches an earlier version.
- Older versions are immutable and always keep their original JSON and HTML; the latest version is the one with the highest version number.
- Saving an in-app edit still checks whether the JSON matches the latest version; if unchanged, no duplicate edit version with only template differences is created. This rule does not affect the external upload API.

## 4. Response

A successful response always has status code `201` and includes a `Location` header (for example `Location: /reports/1?v=1`). The response body is:

```json
{
  "status": "created",
  "report_id": 1,
  "version_no": 1,
  "data_digest": "<SHA-256 hex digest of the canonical JSON>",
  "links": {
    "view": "/reports/1?v=1",
    "download": "/reports/1/versions/1/download"
  }
}
```

| Field | Meaning |
| --- | --- |
| `status` | Always `created` |
| `report_id` | Report ID |
| `version_no` | Version number created by this upload |
| `data_digest` | Canonical SHA-256 digest of the submitted JSON, independent of whitespace and field order |
| `links.view` | In-app page path for viewing this version |
| `links.download` | In-app download path for this version's original HTML |

`links.view` and `links.download` are relative in-app paths; access them via `http://<host>:8000<path>`.

## 5. Error status codes

| Status | Scenario | Response body |
| --- | --- | --- |
| `401` | Missing or invalid Bearer token | `{"detail": "Invalid API token"}`, with `WWW-Authenticate: Bearer` |
| `503` | `API_TOKEN` is not configured | `{"detail": "Write API is disabled: API_TOKEN is not configured"}` |
| `413` | Request body exceeds `MAX_SUBMISSION_BYTES` or `html` exceeds `MAX_HTML_BYTES` | `{"detail": "Request body exceeds the size limit (... bytes)"}` or `{"detail": "HTML exceeds the size limit"}` |
| `422` | Malformed request body (missing required field, wrong type, `note` too long, etc.) | FastAPI's default validation error format |
| `422` | `data` or `html` fails report validation | Custom format, see below |

A report validation failure response summarizes issues from both `data` and `html`, and no report or version is created:

```json
{
  "detail": "Report validation failed",
  "errors": [
    {
      "path": "test_results.per_product_family[2].passed",
      "message": "..."
    },
    {
      "path": "html",
      "message": "HTML is not self-contained: found external script"
    }
  ]
}
```

`path` is the field path within `data`; HTML issues always use `path: "html"`. Fix all `errors` and resubmit.

## 6. Examples

Sample assets in this repository:

- JSON (schema 1.1): `skills/offline-report-html/assets/data.1.example.json`
- JSON (legacy schema 1.0): `skills/offline-report-html/assets/data.1.0.example.json`
- HTML: `skills/offline-report-html/assets/example-report.html`

You can also regenerate HTML from JSON with the skill:

```bash
uv run python skills/offline-report-html/scripts/build.py \
  --data skills/offline-report-html/assets/data.1.example.json \
  --out report.html
```

### curl

Use `jq` to assemble the request body from the JSON and HTML (avoiding manual HTML escaping):

```bash
API_TOKEN='your-token'
BASE='http://127.0.0.1:8000'

jq -n \
  --argjson data "$(cat skills/offline-report-html/assets/data.1.example.json)" \
  --rawfile html skills/offline-report-html/assets/example-report.html \
  --arg note 'nightly report' \
  --arg instance 'jenkins-a' \
  --arg pipeline 'nightly-regression' \
  '{data: $data, html: $html, note: $note, jenkins: $instance, pipeline: $pipeline}' > payload.json

curl -i -X POST "$BASE/api/v1/reports" \
  -H "Authorization: Bearer $API_TOKEN" \
  -H "Content-Type: application/json" \
  --data-binary @payload.json
```

### Python (standard library only)

```python
import json
import os
import urllib.error
import urllib.request
from pathlib import Path

BASE = os.environ.get("REPORTWEB_URL", "http://127.0.0.1:8000")
TOKEN = os.environ["API_TOKEN"]

data = json.loads(
    Path("skills/offline-report-html/assets/data.1.example.json").read_text(encoding="utf-8")
)
html = Path("skills/offline-report-html/assets/example-report.html").read_text(encoding="utf-8")
body = json.dumps(
    {
        "data": data,
        "html": html,
        "note": "nightly report",
        "jenkins": "jenkins-a",
        "pipeline": "nightly-regression",
    },
    ensure_ascii=False,
).encode("utf-8")

request = urllib.request.Request(
    f"{BASE}/api/v1/reports",
    data=body,
    method="POST",
    headers={
        "Authorization": f"Bearer {TOKEN}",
        "Content-Type": "application/json",
    },
)

try:
    with urllib.request.urlopen(request, timeout=30) as response:
        print(response.status)
        print(response.headers.get("Location"))
        print(response.read().decode("utf-8"))
except urllib.error.HTTPError as exc:
    print(exc.code)
    print(exc.read().decode("utf-8"))
    raise
```

The first submission returns `201`, `status: "created"`, and `version_no: 1`. Submitting again for the same build returns `201`, `status: "created"`, and an incremented `version_no` (such as `2`, `3`), saved directly under the same report.
