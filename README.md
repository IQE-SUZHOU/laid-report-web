# Report Hub

Manage, preview, edit, version, and email offline HTML test reports.

Report Hub (package name `reportweb`) is a server-rendered web application for test teams. CI pipelines upload structured report JSON together with a self-contained HTML rendering; the app stores every submission as an immutable version, lets users review version history, edit report data in-place (re-rendering the HTML with the built-in template), and email reports to contacts.

## Features

- **Report library** — browse and search reports, filter by project, report type, and conclusion; dashboard with activity overview and score trends.
- **Versioned ingestion API** — `POST /api/v1/reports` accepts report JSON plus pre-rendered HTML. Each upload for the same build identity appends a new immutable version; older versions keep their original JSON and HTML.
- **Validation** — submitted `data` is validated against the report data schema (schema_version 1.1) plus cross-check rules; submitted `html` must be a complete, self-contained document (no external scripts, stylesheets, imports, or resource loads).
- **In-app editing** — edit report JSON in a form editor and re-render HTML with the built-in renderer.
- **Email delivery** — configure SMTP servers, senders, and recipients in the UI; send a report version as an HTML email with delivery tracking.
- **Authentication** — optional LDAP login for management pages with signed session cookies; the upload API uses its own Bearer token.
- **SQLite or PostgreSQL** — works out of the box with a local SQLite file (WAL mode); supports async PostgreSQL via `DATABASE_URL`.
- **No frontend build step at deploy time** — CSS and vendored JS are committed; Node.js is only needed when changing styles or upgrading frontend libraries.

## Tech Stack

| Layer | Choice |
| --- | --- |
| Backend | Python ≥ 3.14, FastAPI, Uvicorn, Jinja2 |
| Frontend | htmx 4, Alpine.js 3, Tailwind CSS 4, DaisyUI 5 |
| Persistence | SQLAlchemy 2 (async), aiosqlite / asyncpg, Alembic |
| Tooling | uv (Python), npm (JS), Make |

See [`tech.md`](tech.md) for the full technology reference, architecture notes, and frontend design conventions.

## Quick Start

Prerequisites: [uv](https://docs.astral.sh/uv/), Python 3.14+, and Node.js/npm (only for the initial asset setup).

```bash
make install          # uv sync + npm ci + vendor JS + build CSS
cp .env.example .env  # adjust configuration as needed
make migrate          # create/upgrade the database schema
make dev              # serve at http://127.0.0.1:8000
```

Optional: load realistic sample data for exploring the UI:

```bash
make seed-mock        # runs migrations, then seeds mock reports
```

Common Make targets:

| Target | Purpose |
| --- | --- |
| `make install` | Install Python/JS dependencies, vendor frontend JS, build CSS |
| `make dev` | Run the app with auto-reload on port 8000 |
| `make migrate` | Apply Alembic migrations |
| `make revision m="message"` | Autogenerate a new migration |
| `make css` / `make css-watch` | Rebuild / watch Tailwind CSS output |
| `make seed-mock` | Seed the database with mock reports |
| `make test` | Run the pytest suite |

## Configuration

Under **Email Management → SMTP Configuration**, choose **SMTP relay** (default) or **Direct MX**. Direct MX keeps saved relay settings but ignores them. It needs outbound TCP 25, public MX addresses and verified STARTTLS. Configure sender DNS and mail authorization before use. No DKIM signing or deferred retries are provided. Successful submission indicates server acceptance only.


Settings are read from environment variables or `.env` via pydantic-settings. See [`.env.example`](.env.example) for all supported variables. Key options:

| Variable | Default | Purpose |
| --- | --- | --- |
| `DATABASE_URL` | `sqlite+aiosqlite:///./data/replay.db` | Async database URL (SQLite or PostgreSQL) |
| `API_TOKEN` | empty | Bearer token for `POST /api/v1/reports`; empty disables the write API |
| `MAX_SUBMISSION_BYTES` | `10485760` | Max request body size for `/api/` |
| `LDAP_URL` | empty | LDAP server URL; empty disables login for management pages |
| `SESSION_SECRET` | empty | Signs the session cookie; required when LDAP is enabled |
| `DEBUG` | `false` | SQL echo and debug logging |

### Authentication

- **Management pages** are open when `LDAP_URL` is empty — suitable only for development or an intranet behind an authenticating proxy. Set `LDAP_URL`, `LDAP_BASE_DN`, `LDAP_USER_FILTER`, and `SESSION_SECRET` to require LDAP login.
- **Upload API** always requires `Authorization: Bearer <API_TOKEN>` and is independent of LDAP sessions.

## Report Upload API

CI pipelines submit reports with:

```bash
curl -X POST "$BASE/api/v1/reports" \
  -H "Authorization: Bearer $API_TOKEN" \
  -H "Content-Type: application/json" \
  --data-binary @payload.json
```

A report's identity is `(project, report_type, build.build_id, build.branch)`; `project` is a required request field, and repeated uploads for the same identity append new versions. Interactive API docs are available at `/docs` and `/redoc` while the app is running.

For request/response schemas, validation rules, and full examples, see [`docs/report-upload-api.md`](docs/report-upload-api.md).

## Report Rendering Engine

The built-in engine in [`app/reporting/`](app/reporting/engine.py) defines the report data schema and template and renders self-contained HTML reports. It powers upload validation and in-app editing, and can also be run directly:

```bash
uv run python -m app.reporting \
  --data examples/data.3.example.json \
  --out report.html
```

- Engine and schema: [`app/reporting/engine.py`](app/reporting/engine.py), [`app/reporting/data.schema.json`](app/reporting/data.schema.json)
- Field documentation: [`docs/report-data-schema.md`](docs/report-data-schema.md)
- Engine overview and template guide: [`docs/report-engine.md`](docs/report-engine.md), [`docs/report-template-customization.md`](docs/report-template-customization.md)
- Sample data and output: [`examples/data.3.example.json`](examples/data.3.example.json), [`examples/example-report.html`](examples/example-report.html)

## Testing

```bash
make test
```

Tests run against in-memory SQLite with stubbed external dependencies (LDAP, SMTP, renderer); no network or external services are required.

## Deployment

The app is a single ASGI service: `uvicorn app.main:app`. Production notes:

- Run under a process supervisor (systemd, supervisor) without `--reload`.
- Run `alembic upgrade head` before starting a new version.
- Ensure the `data/` directory is writable when using SQLite, or set `DATABASE_URL` to a PostgreSQL instance.
- Behind a TLS-terminating reverse proxy, forward `X-Forwarded-Proto` (e.g. `uvicorn --proxy-headers`) and set `SESSION_COOKIE_SECURE=true`.

Detailed deployment guidance is in [`tech.md`](tech.md).

## License

[MIT](LICENSE)
