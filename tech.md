# Technology Reference

This document summarizes the libraries, tooling, deployment model, and frontend design conventions used by **replay**. It is intended as a general reference for operators and contributors: what is used, why it is used, how the pieces fit together, and how to keep new pages visually consistent.

## 1. Stack at a Glance

| Layer | Choice | Version (declared) |
| --- | --- | --- |
| Language (backend) | Python | >= 3.14 |
| Web framework | FastAPI | >= 0.166.0 |
| ASGI server | Uvicorn (`[standard]`) | >= 0.56.0 |
| Server-side rendering | Jinja2 (via `Jinja2Templates`) | >= 3.1.6 |
| Frontend interactivity | htmx | 4.0.2 (pinned) |
| Frontend state | Alpine.js | ^3.17.6 |
| CSS framework | Tailwind CSS + `@tailwindcss/cli` | ^4.3.5 |
| UI components | DaisyUI | ^5.8.3 |
| ORM | SQLAlchemy (asyncio) | >= 2.0, < 2.2 |
| Database driver | aiosqlite (SQLite); asyncpg (PostgreSQL, optional) | >= 0.22.1 |
| Database | SQLite (WAL mode) / PostgreSQL | — |
| Migrations | Alembic | >= 1.20.1 |
| HTTP client | httpx | >= 0.29.0 |
| Settings | pydantic-settings | >= 2.16.4 |
| Forms / uploads | python-multipart | >= 0.0.34 |
| Tests | pytest + pytest-asyncio | >= 9.2.0 / >= 1.5.0 |
| Python package manager | uv | lockfile `uv.lock` |
| JS package manager | npm | lockfile `package-lock.json` |
| Build orchestration | Make (`Makefile`) | — |

## 2. Backend Libraries

### Web and templating

- **FastAPI** serves the application through `app.main:app` (`create_app()` in `app/main.py`). Routes are grouped into routers under `app/routers/`.
- **Jinja2** renders full pages and htmx fragments from `app/templates/`. Custom filters are registered in `app/templating.py`.
- **python-multipart** is required by FastAPI for HTML form submissions.
- **pydantic-settings** loads configuration from `.env` and environment variables into a single `Settings` object (`app/config.py`).

### Report rendering

- **`app/reporting/`** is the built-in offline HTML report engine. `engine.py` validates report data against `data.schema.json` (draft 2020-12), applies semantic and cross-field checks, renders `template.html` with Jinja2 (`StrictUndefined`, autoescape), and runs an output self-check that rejects external resource loads and leftover placeholders. The web app uses it for upload validation, search indexing (`extract_facts`), and re-rendering edited reports through `Renderer`; the CLI is `uv run python -m app.reporting`. See `docs/report-engine.md` for details.

### Persistence

- **SQLAlchemy 2 async** with `create_async_engine` and `async_sessionmaker` (`expire_on_commit=False`). Models use the typed `Mapped[...]` / `mapped_column` style (`app/models.py`).
- **SQLite (default)** — driven by **aiosqlite**; default URL `sqlite+aiosqlite:///./data/replay.db`. On every new SQLite connection, `app/db.py` sets:
  - `PRAGMA journal_mode=WAL` — allows concurrent read/write access across connections and processes.
  - `PRAGMA busy_timeout=30000` — waits up to 30 s on write lock contention.
  - `PRAGMA foreign_keys=ON` — enforces cascading deletes at the database level.
- **PostgreSQL (supported)** — switch by pointing `DATABASE_URL` at an async PostgreSQL driver (e.g. `postgresql+asyncpg://user:pass@host:5432/replay`) and installing that driver (e.g. `asyncpg`). The SQLite PRAGMA hook in `app/db.py` is gated on the URL prefix, so it is skipped automatically. Re-run Alembic migrations against the new database. Use PostgreSQL when multiple hosts or heavier concurrent access are needed.
- Timestamps are stored as **UTC naive** datetimes (`utcnow()` in `app/models.py`) and rendered with an explicit `UTC` label.
- **Alembic** manages schema migrations. `migrations/env.py` reads `DATABASE_URL` from `Settings` and uses `render_as_batch=True` so SQLite table alterations work reliably (and PostgreSQL as well).
- The code avoids dialect-specific SQL outside the conditional SQLite PRAGMA hook, keeping both databases interchangeable through configuration alone.

## 3. Frontend Stack

The UI is server-rendered HTML enhanced with htmx and Alpine.js; there is no SPA framework or client-side bundler.

- **htmx 4.0.2** — partial routes return `200` with an HTML fragment; redirects from form submissions use the `HX-Redirect` response header. Note that npm's `latest` tag for `htmx.org` still points to 2.x, so the version must be pinned explicitly. Event names use the v4 colon syntax (e.g. `hx-on::after:request`), and success checks read `ctx.response.status` from `event.detail.ctx`.
- **Alpine.js 3** — used for local UI state. Alpine automatically initializes nodes inserted by htmx; `Alpine.start()` must not be called manually. Values rendered by the server should stay in server markup rather than `x-data`.
- **Tailwind CSS 4 + DaisyUI 5** — configured entirely in `assets/input.css`:
  ```css
  @import "tailwindcss";
  @plugin "daisyui" {
    themes: light --default, dark --prefersdark;
  }
  @source "../app/templates";
  ```
  There is no `tailwind.config.js`. DaisyUI provides the light default theme and a dark theme via `prefers-color-scheme` (the base template explicitly sets `data-theme="light"` on `<html>`).
- **Static asset strategy**:
  - `app/static/js/vendor/htmx.min.js` and `alpine.min.js` are vendored copies from `node_modules`, produced by `npm run vendor` (`make vendor`) and committed to the repository.
  - `app/static/css/app.css` is the minified Tailwind build output, committed to the repository.
  - **Deployment therefore requires no Node.js or CSS build step.** Node is only needed when changing template classes or upgrading frontend libraries. Rebuild CSS with `make css` (or `make css:watch`) after adding new utility classes.

## 4. Frontend Design Conventions

The visual language is built on **DaisyUI 5 semantic components and theme tokens** with Tailwind utilities for layout and spacing. New pages should reuse these patterns so the app stays consistent and themeable (light/dark) without custom CSS.

### 4.1 Visual identity and tokens

- **Use semantic DaisyUI colors only:** `bg-base-100` (cards/surfaces), `bg-base-200` (page background, code blocks, subtle tiles), `border-base-300`, and text shades such as `text-base-content`, `text-base-content/60`, `text-base-content/50`, `text-base-content/40`, `text-base-content/30`. Avoid hardcoded hex colors in templates.
- **Accent and feedback tokens:** `primary` (primary buttons, brand mark, links), `success` / `warning` / `error` / `info` for state, and `text-error` for destructive actions or errors. Opacity modifiers (`bg-base-100/90`, `bg-base-200/60`, `text-base-content/60`) create hierarchy.
- **Theme support:** keep all colors semantic so light/dark themes continue to work; `html` currently declares `data-theme="light"`.
- **Typography:** system font stack (no custom web fonts). Page titles use `text-2xl font-bold tracking-tight`; card/section headings `text-sm font-semibold` (or `text-lg font-bold` for sub-pages); body copy `text-sm`; helper/meta text `text-xs text-base-content/50` or `/60`; micro labels `text-[11px] text-base-content/50`; code/IDs/JSON use `font-mono`, JSON blocks `font-mono text-xs leading-relaxed`; numeric values use `tabular-nums`.
- **Icons:** inline Heroicons-style outline SVG (`viewBox="0 0 24 24"`, `stroke-width="2"`, `stroke="currentColor"`, round caps/joins), sized `h-3 w-3` inside `btn-xs` and `h-4 w-4` inside `btn-sm`, placed with `gap-1` / `gap-1.5`. No icon font or icon library.
- **Shape and depth:** containers/cards/tables use `rounded-xl`, inner surfaces and code blocks `rounded-lg`, pills/buttons via DaisyUI radius; only `shadow-sm` is used for elevation. Spacing follows Tailwind's 4px scale (`gap-2/3/4/5/6`, section margin `mb-6`, filter row `mb-4`).

### 4.2 Page shell and layout

- **Full-width content area:** `main` uses `w-full px-6 py-8 lg:px-10`; there is no centered max-width wrapper.
- **Sticky top bar:** `<header>` is `sticky top-0 z-20 border-b border-base-300 bg-base-100/90 backdrop-blur`, inner row `flex h-14 w-full items-center gap-8 px-6 lg:px-10`.
- **Brand:** 32px square mark (`h-8 w-8 rounded-lg bg-primary text-primary-content shadow-sm`) with a 16px icon plus product name `text-lg font-semibold tracking-tight`.
- **Top navigation:** `flex items-center gap-1 text-sm font-medium`; each link is a pill `rounded-lg px-3 py-1.5 transition-colors`. Active state uses `bg-base-200 text-base-content`; inactive uses `text-base-content/60 hover:bg-base-200/60 hover:text-base-content`.
- **Page header block:** `mb-6 flex flex-wrap items-end justify-between gap-3` on list pages — title + one-line description on the left, primary CTA on the right. Description is `mt-1 text-sm text-base-content/60`. Sub-pages include a muted back link (`link link-hover text-sm text-base-content/50`) or `btn btn-ghost btn-sm` with a back-arrow icon.
- **Responsive grids:** use `grid gap-4 lg:grid-cols-3` (main + side panel, side panel `lg:col-span-2` on the main card) or dashboard-style `grid items-start gap-6 xl:grid-cols-2`. Secondary table columns are hidden below `lg` with `hidden lg:table-cell`; toolbars wrap with `flex flex-wrap items-center gap-3`.

### 4.3 Cards, tables, and empty states

- **Card/surface:** `rounded-xl border border-base-300 bg-base-100 p-4/p-5/p-6 shadow-sm`. Card headings are `text-sm font-semibold` with `mb-2`/`mb-3`; split headers use `border-b border-base-300 px-5 py-3.5` with content padding `px-5 py-4`.
- **Table container:** `overflow-x-auto rounded-xl border border-base-300 bg-base-100 shadow-sm`; inner compact cards use `rounded-lg` borders. Tables use `table table-sm table-zebra`; dense inline tables use `table table-xs`.
- **Table conventions:** first/ID/label columns can be `whitespace-nowrap`; numeric and action columns are right-aligned; numeric cells use `tabular-nums`; IDs and machine strings `font-mono text-xs`; muted cells use `text-base-content/50`–`/60`; truncate long text with `max-w-* truncate` and a `title` attribute. Fixed column widths via `w-*` utilities; action cells end with `flex items-center justify-end gap-1.5`.
- **Empty state:** large placeholder `rounded-xl border-2 border-dashed border-base-300 bg-base-100/50 px-6 py-16 text-center`, muted icon `mx-auto h-10 w-10 text-base-content/30`, text `mt-3 text-sm text-base-content/60`, optional `btn btn-primary btn-sm mt-4`. Smaller inline empty states use `border-2 border-dashed border-base-300` with `px-4 py-10` or `px-5 py-12`. Missing values render as `—` in `text-base-content/40`.
- **Filter toolbar:** on top of lists use `mb-4 flex flex-wrap items-center gap-3`; `select select-bordered select-sm` with optional fixed width (`w-52`, `w-64`) and auto-submit; result counts `text-xs text-base-content/50`.

### 4.4 Buttons and actions

- **Hierarchy:** primary CTA `btn btn-primary btn-sm` (often with an inline SVG and `gap-1.5`); secondary/ghost actions (cancel, subtler row actions) `btn btn-ghost btn-sm`/`btn-xs`; outlined state actions `btn btn-outline btn-xs`; icon-only buttons `btn btn-ghost btn-xs btn-square` with `aria-label`; destructive actions `btn btn-ghost btn-xs text-error`.
- **Sizing:** page-level actions use `btn-sm`, in-table row actions use `btn-xs`; modal confirmations use `btn btn-sm`. Disabled CTAs use the `disabled` attribute or `btn-disabled`.
- **Pagination:** DaisyUI `join` + `btn btn-sm join-item`, disabled ends toggled with `btn-disabled`; summary text `text-xs text-base-content/50`.
- **Pending/async actions:** buttons that trigger requests carry `hx-disabled-elt="this"` to prevent double submission; destructive actions use `hx-confirm` with an explicit, concrete warning.

### 4.5 Forms

- **Structure:** vertical flow `space-y-4`/`space-y-5`; label `mb-1.5 block text-sm font-medium` with matching `for`; inputs `input input-bordered input-sm w-full`; selects `select select-bordered select-sm`; textareas `textarea textarea-bordered w-full` with `font-mono text-sm leading-relaxed` for JSON and plain `text-sm leading-relaxed` for prose.
- **Actions:** bottom-right footer `flex justify-end gap-2 border-t border-base-300 pt-4`; cancel as `btn btn-ghost btn-sm`, submit as `btn btn-primary btn-sm`.
- **Feedback:** errors render above the form as `alert alert-error text-sm` containing a bulleted list; warnings use `alert alert-warning text-sm`; re-render forms with submitted values preserved.
- **Non-JS fallback:** where filter forms auto-submit via `onchange`, wrap a `<button class="btn btn-sm" type="submit">` in `<noscript>`.

### 4.6 Badges, statuses, and metrics

- **Badges:** use `badge badge-sm`; neutral labels/agents use `badge badge-ghost`; semantic states use soft badges (`badge-success badge-info badge-warning badge-error` + `badge-soft`); always `whitespace-nowrap`, and `tabular-nums` for numeric scores.
- **Status indicator:** status badges prepend a 6px dot (`h-1.5 w-1.5 rounded-full bg-current`); pending uses a ghost badge with a 50%-opacity dot, while in-progress/completed/waiting/failed map to info/success/warning/error.
- **Threshold coloring:** shared numeric quality scale `>= 80` → `success`, `>= 60` → `warning`, `< 60` → `error`, applied consistently to score badges, average score text (`text-success`/`warning`/`error`), and chart bars.
- **Stat tiles:** summary metrics in `rounded-lg bg-base-200/60 px-2 py-2` cells inside a `grid grid-cols-4/5 gap-2 text-center`; value `text-lg font-semibold tabular-nums`, caption `text-[11px] text-base-content/50`; headline average `text-3xl font-bold tabular-nums` with threshold color and `text-xs text-base-content/50` caption.
- **Inline charts:** pure-CSS flex bar chart — container `flex h-36 items-end gap-1`; bars `w-full max-w-8 flex-1 rounded-t opacity-80 transition-opacity hover:opacity-100` colored by the score thresholds; height as inline `style="height: N%"` with a 4% minimum; `title` tooltip for value and timestamp.

### 4.7 Data display and overlays

- **Code/JSON blocks:** `pre` with `max-h-* overflow-auto rounded-lg bg-base-200 p-3 font-mono text-xs leading-relaxed`, pretty-printed; height caps `max-h-40`/`max-h-96`/`max-h-[60vh]`.
- **Disclosure:** long details use native `<details>` with `summary` styled `cursor-pointer text-base-content/50 hover:text-base-content/80`.
- **Links:** primary inline links `link link-primary` (often `font-medium`); back links `link link-hover`; query/filters stay in server-rendered URLs.
- **Modal:** injected fragment root `div.modal.modal-open` with `div.modal-box max-w-5xl`, header with `text-lg font-bold` title and muted mono subtitle, optional `grid gap-4 lg:grid-cols-2` body, `modal-action` footer and `div.modal-backdrop bg-black/40`; closing removes the node via inline `onclick` (current templates do not rely on Alpine state). Icon close button has `aria-label`.
- **Tooltips:** DaisyUI `tooltip tooltip-left` with `data-tip`.
- **Motion:** minimal — `transition-colors` on nav links and `transition-opacity` on chart bars only.

### 4.8 Reusable partials

- Small UI fragments are extracted under `app/templates/partials/` and included from page templates, e.g. status badge, score badge, table rows, form, modal, and chart macro (`_macros.html`). Follow this pattern for repeated visual elements rather than duplicating markup.

## 5. Frontend–Backend Integration

The frontend and backend are integrated through **server-rendered HTML** rather than a JSON API:

- **One server, two response shapes.** FastAPI serves both full pages (Jinja2 layouts) and HTML fragments (Jinja2 partials), plus static assets mounted at `/static`. There is no separate frontend build or API contract to maintain.
- **Page load.** The browser requests a page; the backend renders a full HTML document from `base.html`, which loads the CSS bundle and includes the vendored htmx and Alpine scripts with `defer`.
- **Interactive requests.** Forms and buttons carry htmx attributes (`hx-get`, `hx-post`, etc.). The backend handler runs inside FastAPI with access to the async database session and returns a rendered HTML fragment, typically built from a template under `app/templates/partials/`. htmx swaps that fragment into the target element.
- **State lives on the server.** The database is the source of truth. After handlers mutate data, they re-render the affected fragment from fresh server state; the client does not keep a parallel model. Alpine.js is limited to transient UI state (e.g. dropdowns, modals).
- **Redirects and errors.** Successful form submissions that should change the whole page respond with the `HX-Redirect` header (or a normal `303` for non-htmx forms). Partial routes conventionally return `200` with a fragment even for validation errors, because htmx 4 does not swap `4xx`/`5xx` responses by default.
- **htmx × Alpine handoff.** htmx-inserted nodes are initialized by Alpine automatically. Server-rendered values stay in the HTML markup rather than `x-data`, avoiding client-side state duplication.
- **Libraries.** Jinja2 handles templating and custom filters; python-multipart parses form submissions; htmx handles partial navigation and in-place updates; Alpine handles local interactivity.

Request flow in short:

1. Browser loads a full page rendered server-side by Jinja2.
2. A user action triggers an htmx request to a FastAPI route.
3. The handler reads/writes the database through SQLAlchemy async and renders a partial HTML fragment.
4. htmx swaps the fragment into the DOM; Alpine manages any local UI state.
5. When a full-page transition is required, the backend sends `HX-Redirect`.

## 6. Project Layout (Key Paths)

| Path | Purpose |
| --- | --- |
| `app/main.py` | FastAPI app factory, lifespan wiring, static mount, router registration |
| `app/config.py` | `Settings` loaded via pydantic-settings from `.env` / environment |
| `app/db.py` | Async engine, SQLite PRAGMAs, session factory, `get_session` dependency |
| `app/models.py` | SQLAlchemy ORM models |
| `app/routers/` | HTTP route handlers for full pages and htmx fragments |
| `app/services/` | Service layer for application workflows |
| `app/reporting/` | Offline HTML report engine, template, JSON schema, and CLI |
| `app/templates/` | Jinja2 page templates and htmx partial fragments |
| `app/static/` | Committed CSS build and vendored JS |
| `assets/input.css` | Tailwind/DaisyUI input file |
| `examples/` | Sample report data and rendered reference HTML |
| `docs/` | Upload API, data schema, engineering, and deployment docs |
| `migrations/` | Alembic environment and versioned migrations |
| `tests/` | pytest suite with in-memory SQLite and stubbed external dependencies |
| `data/` | SQLite database files (gitignored, `.gitkeep` tracked) |

## 7. Development Workflow

```bash
make install   # uv sync + npm ci + vendor JS + build CSS
cp .env.example .env
make migrate   # alembic upgrade head -> creates the SQLite database
make dev       # uv run uvicorn app.main:app --reload --port 8000
```

Common Make targets:

| Target | Command | Purpose |
| --- | --- | --- |
| `install` | `uv sync && npm ci && make vendor && make css` | Full developer setup |
| `dev` | `uv run uvicorn app.main:app --reload --port 8000` | Run app with reload |
| `css` / `css-watch` | `npm run css` / `npm run css:watch` | Build / watch Tailwind output |
| `vendor` | `npm run vendor` | Refresh vendored htmx/Alpine from `node_modules` |
| `migrate` | `uv run alembic upgrade head` | Apply pending migrations |
| `revision` | `uv run alembic revision --autogenerate -m "$(m)"` | Create a new migration |
| `test` | `uv run pytest -q` | Run the test suite |

To use PostgreSQL in development, install the async driver (`uv add asyncpg`), set `DATABASE_URL=postgresql+asyncpg://...` in `.env`, and run `make migrate`.

## 8. Configuration

Settings are environment variables (or `.env` entries) loaded by pydantic-settings from `app/config.py`. `.env.example` lists all supported variables.

| Variable | Default | Purpose |
| --- | --- | --- |
| `DEBUG` | `false` | SQL echo and debug log level |
| `DATABASE_URL` | `sqlite+aiosqlite:///./data/replay.db` | Async database URL (SQLite or PostgreSQL) |
| `LDAP_URL` | empty | `ldaps://...` or `ldap://...`; empty disables login entirely |
| `LDAP_STARTTLS` | `false` | Upgrade `ldap://` connections with STARTTLS |
| `LDAP_BASE_DN` | empty | Search base for user lookup |
| `LDAP_BIND_DN` / `LDAP_BIND_PASSWORD` | empty | Read-only service account used to search users |
| `LDAP_USER_FILTER` | `(\|(uid={username})(mail={username}))` | User search filter; `{username}` is escaped and substituted (use `sAMAccountName={username}` for AD) |
| `LDAP_NAME_ATTR` | `displayName` | Display name attribute (falls back to `cn`, then username) |
| `LDAP_TIMEOUT_SECONDS` | `5.0` | Connect and receive timeout |
| `LDAP_CA_CERT` | empty | PEM CA bundle for a private CA; system CAs when empty |
| `SESSION_SECRET` | empty | Signs the session cookie; required when `LDAP_URL` is set |
| `SESSION_COOKIE_SECURE` | `false` | Set `Secure` on the session cookie (enable behind HTTPS) |
| `SESSION_MAX_AGE_SECONDS` | `28800` | Session lifetime |

### LDAP login

When `LDAP_URL` is set, the application authenticates users by binding as a service account, searching for exactly one entry matching the filter, and re-binding as that entry's DN with the supplied password. Empty passwords are rejected locally, filter values are escaped, and TLS certificates are always verified (use `LDAP_CA_CERT` for private CAs). On success a signed cookie (`reportweb_session`, HttpOnly, SameSite=Lax) holds the username, display name and DN; passwords are never stored. Every authenticated user has full access to the management pages. `POST /api/v1/reports` keeps using its Bearer `API_TOKEN` and is not affected by the session. Required missing settings (or a non-LDAP URL scheme) make `create_app()` fail at startup.

## 9. Testing

- **pytest** in auto asyncio mode (`asyncio_mode = "auto"`, function-scoped loops), configured in `pyproject.toml`.
- Tests run without external services or network:
  - `session_factory` fixture uses an in-memory SQLite engine (`sqlite+aiosqlite:///:memory:`) with `Base.metadata.create_all`.
  - `client` fixture uses `httpx.AsyncClient` with `ASGITransport(app=app)`, overrides `get_session`, and injects stubs for external dependencies into app state.
- Coverage spans full-page rendering, htmx fragments, route handlers, form validation, and database behavior.

## 10. Deployment Model

The application is deployed as a standard ASGI web service:

| Service | Entrypoint | Responsibilities |
| --- | --- | --- |
| **app** | `uvicorn app.main:app` | Serves pages and htmx fragments, handles form submissions, serves static assets |

### Operational rules

- **Access control.** Configure LDAP (see section 8) to require login for all management pages; the upload API keeps its separate Bearer token. When `LDAP_URL` is empty the management pages are open, so expose the app only on an intranet or behind an authenticating reverse proxy. Behind a TLS-terminating proxy, forward `X-Forwarded-Proto` (e.g. uvicorn `--proxy-headers`) so `SameOriginMiddleware` matches the original scheme on form POSTs.
- **Production process management.** Run the service under a supervisor such as systemd or supervisor, using a production ASGI server. `--reload` is for development only.
- **No build step at deploy time.** `app/static/css/app.css` and vendored JS are committed. A deployment only needs the Python environment (`uv sync --no-dev` / prebuilt venv) and a writable `data/` directory (for SQLite).
- **Database choice:**
  - *SQLite (default):* single file plus `-wal`/`-shm` sidecars, suitable for single-host deployment. Back up with `sqlite3 data/replay.db ".backup '<dest>'"` or copy all three files with the application stopped.
  - *PostgreSQL:* configure `DATABASE_URL` with an async PostgreSQL driver and run migrations. Suitable for multi-host deployments and higher concurrency; back up with standard PostgreSQL tooling.
- **Migrations:** run `alembic upgrade head` (or `make migrate`) before starting new versions. Alembic reads `DATABASE_URL` from the same settings as the app.

### Example systemd unit (illustrative)

Adapt `WorkingDirectory`, `User`, and paths to your host; put shared settings in `.env` or an `EnvironmentFile`.

```ini
# /etc/systemd/system/replay.service
[Unit]
Description=replay
After=network.target

[Service]
WorkingDirectory=/opt/replay
ExecStart=/opt/replay/.venv/bin/uvicorn app.main:app --host 0.0.0.0 --port 8000
Restart=on-failure
EnvironmentFile=/opt/replay/.env

[Install]
WantedBy=multi-user.target
```

### Runtime dependencies

- **Required external services:** a database (SQLite file or PostgreSQL server).
- **Shared state:** configure the same `DATABASE_URL` for every instance. SQLite requires a single host with local disk; use PostgreSQL for multi-host or concurrent deployments.
- **Hardening to consider for production:** place the service behind a reverse proxy, restrict network exposure to the intranet, and schedule database backups.
