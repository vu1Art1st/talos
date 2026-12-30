<div align="center">
  <img src="frontend/public/favicon.svg" width="72" height="72" alt="Talos Logo" />
  <h1>Talos</h1>
  <p><strong>Modern, self-hosted vulnerability lifecycle management</strong></p>
  <p>
    From vulnerability submission, triage, and remediation tracking to multi-round retesting,<br />
    SLA governance, and Word report delivery — all in one workflow for security and engineering teams.
  </p>
  <p>
    <a href="https://github.com/vu1Art1st/talos/releases"><img src="https://img.shields.io/github/v/release/vu1Art1st/talos?display_name=tag&amp;label=version&amp;color=10b981" alt="Release" /></a>
    <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-22c55e" alt="License: MIT" /></a>
    <a href="https://www.python.org/"><img src="https://img.shields.io/badge/Python-3.12%20%2F%203.14-3776AB?logo=python&amp;logoColor=white" alt="Python 3.12 / 3.14" /></a>
    <a href="https://fastapi.tiangolo.com/"><img src="https://img.shields.io/badge/FastAPI-0E7490?logo=fastapi&amp;logoColor=white" alt="FastAPI" /></a>
    <a href="https://vuejs.org/"><img src="https://img.shields.io/badge/Vue_3-42B883?logo=vuedotjs&amp;logoColor=white" alt="Vue 3" /></a>
    <a href="https://www.postgresql.org/"><img src="https://img.shields.io/badge/PostgreSQL_16-336791?logo=postgresql&amp;logoColor=white" alt="PostgreSQL 16" /></a>
    <a href="#quick-start-docker-compose"><img src="https://img.shields.io/badge/Docker_Compose-2496ED?logo=docker&amp;logoColor=white" alt="Docker Compose" /></a>
  </p>
  <p>
    <a href="#quick-start-docker-compose">Quick Start</a> |
    <a href="#features">Features</a> |
    <a href="docs/USER_GUIDE.md">User Guide (ZH)</a> |
    <a href="docs/OPEN_API_GUIDE.md">Open API (ZH)</a> |
    <a href="docs/DEPLOY.md">Deployment (ZH)</a> |
    <a href="docs/ROADMAP.md">Roadmap</a>
  </p>
  <p>
    <a href="README.md">简体中文</a> | <strong>English</strong>
  </p>
</div>

---

## Why Talos

Security findings often end up scattered across Word files, spreadsheets, and chat threads: manual report transcription, status chasing in messages, and retest rounds that never quite line up with report versions. Talos brings that entire chain into a single platform, running on **PostgreSQL 16 across development, test, and production** to eliminate dialect-specific surprises.

- **Built for closure, not just a register**: vulnerability state transitions stay linked to tickets, reports, and retest rounds with a full audit trail.
- **Designed around report delivery**: import templated Word reports, edit collaboratively online, and export versioned DOCX files without leaving the platform.
- **Tickets and metrics alongside vulnerabilities**: penetration tests, scan baselines, external notices, and special campaigns run their own workflows while feeding shared SLA and dashboard metrics.
- **Automation-ready**: scoped personal access tokens (PATs), per-token rate limits, idempotent writes, and direct Markdown + screenshot pushes from remote agents.

> Talos takes its name from the bronze giant of Greek mythology who guarded Crete — impenetrable everywhere except for a single weakness in his ankle. Security work is much the same: find and fix that one critical vulnerability.

## Features

| Area | Capabilities |
|---|---|
| **Vulnerability lifecycle** | Primary flow Unfixed → Fixing → Retesting → Fixed, plus Ignored, Deferred, reopening, and failed-retest rollback; multi-round retest history, bulk Excel export (up to 20,000 rows), nested condition-tree filters, and data-scope permissions |
| **CVSS & knowledge base** | Embedded CVSS 4.0 calculator (11 base metrics, real-time scoring and severity sync, legacy 3.1 vector support, vector paste-and-parse from prose); OWASP Top 10–aligned vulnerability templates with JSON export/re-import |
| **Report Center** | Initial/retest DOCX parsing (images included), dual deduplication via SHA-256 and business fingerprints, preview-and-confirm batch import; TipTap rich-text editing (3s debounced autosave, optimistic-lock conflict protection, cross-route/logout/tab-close save protection); versioned DOCX export and report template management |
| **Testing & special tickets** | Penetration testing plans (with daily/weekly/monthly submission trend dashboard), vulnerability scan baseline tickets, external notice handling and appeals, and special campaigns; report targets, accounts, periods, and participants auto-populated via the ticket → asset chain |
| **Assets, organizations & SLA** | Many-to-many asset-to-vulnerability links with public/internal URLs flowing into tickets and reports; organization groups with owner sync; per-severity remediation deadlines (calendar or business days) driving unified overdue, due-soon, and mean-time-to-remediate metrics |
| **Dashboards & collaboration** | Security posture dashboard (remediation rate, SLA, retest backlog, undelivered reports, department rankings, personal/department saved views); personal todo workbench, in-app notification center, and global command palette (`Ctrl+K` / `⌘K` across vulns, assets, tickets, and reports) |
| **Security & administration** | RBAC with data scopes (all / department / own), JWT session management (password change or reset revokes all sessions), email-based password recovery and email-change confirmation, searchable login and sensitive-operation audit logs |
| **Notifications & Open API** | WeCom / DingTalk webhooks and SMTP email across six events (including SLA due-soon and overdue), with delivery logs and retries; scoped PATs, per-token rate limiting, read-only and ticket/vulnerability write endpoints |

## Quick Start (Docker Compose)

### 1. Prerequisites

- Docker Engine / Docker Desktop with the Docker Compose plugin installed.
- Host port **27012** available (the frontend Nginx maps `27012:8080` by default; edit `ports` in `docker-compose.yml` to change it).

### 2. Configure and run

```bash
git clone https://github.com/vu1Art1st/talos.git
cd talos

cp .env.example .env
# Generate a 64-character hex key: openssl rand -hex 32
# Edit .env and set at minimum:
#   VP_SECRET_KEY      JWT signing key (>=32 random chars; startup fails if missing)
#   POSTGRES_PASSWORD  PostgreSQL password (startup fails if missing)

docker compose up -d --build
```

> In Windows PowerShell, use `Copy-Item .env.example .env` to copy the config. Database tables, built-in roles, dictionaries, and the `admin` account are created automatically on first start.

### 3. Get initial credentials and verify

If `VP_INITIAL_ADMIN_PASSWORD` is not set, a random password is generated and printed **only once** in the logs. A password change is forced on first login:

```bash
docker compose logs api | grep "初始密码"
curl -fsS http://127.0.0.1:27012/api/health/ready
```

Open `http://localhost:27012` (replace with your server IP or domain for remote access). The frontend Nginx proxies `/api` and `/storage` same-origin to the backend, so backend port 8000 does not need to be exposed. OpenAPI docs are disabled by default; to enable `/api/docs` while debugging, add `VP_DEBUG: "1"` under `api.environment` in `docker-compose.yml` (do not enable it in production).

> [!IMPORTANT]
> For production, keep `VP_DEBUG=false`, use strong random values for `VP_SECRET_KEY` and the database password, and back up the `pg_data` and `storage_data` volumes regularly. Behind HTTPS, set `VP_COOKIE_SECURE=true`. To enable password recovery and email-change links, set `VP_PUBLIC_BASE_URL` (public frontend URL) together with the SMTP settings.

### Day-to-day operations

| Task | Command / Notes |
|---|---|
| One-command upgrade | `bash scripts/upgrade.sh` (backup → pull code → migrate database → rebuild images and restart) |
| Database migration only | `bash scripts/migrate.sh` (run Alembic migrations before starting the new API version) |
| Backup / restore | `bash scripts/backup.sh` / `bash scripts/restore.sh backups/<timestamp>` |
| Health probes | `GET /api/health/live` (liveness), `GET /api/health/ready` (dependency readiness), `GET /api/health/metrics` (Prometheus metrics) |

See the [Deployment Guide](docs/DEPLOY.md) (Chinese) for all environment variables, reverse-proxy setup (`VP_TRUSTED_PROXY_HOPS`), restore drills, and troubleshooting.

## Local Development

Local development connects to host-native **PostgreSQL 16 (port 5432)** and **Redis 7 (port 16379)** and runs background jobs inside the API process (`VP_DISABLE_QUEUE=1`), so no separate worker process is required. [DBngin](https://dbngin.com/) or native services work equally well.

**Prerequisites**:

- Python **3.14** (managed via [uv](https://astral.sh/uv/) recommended; application code also remains compatible with Python 3.12 in Docker)
- Node.js `^22.22.2` or `>=24.15.0`, and pnpm `11.6.0`
- Running PostgreSQL 16 and Redis 7, with the role and **UTF8-encoded** `vulnplatform` and `vulnplatform_test` databases created per the [Local Setup Guide](docs/LOCAL_DEV_SETUP.md) (Chinese); `POSTGRES_PASSWORD` in `.env` must match the database role

**One-command startup** (creates the virtualenv, installs dependencies, probes ports, migrates the database, and starts both servers):

```bash
# Windows (PowerShell 7 recommended)
pwsh -NoProfile -ExecutionPolicy Bypass -File .\dev.ps1

# Linux / macOS
bash dev.sh
```

| Service | Default URL | Notes |
|---|---|---|
| Frontend (Vite) | `http://localhost:27014` | Local credentials: `admin` / `admin123` (local dev only) |
| Backend API | `http://localhost:27015` | API prefix `/api/v1` |
| API docs | `http://localhost:27014/api/docs` | Dev scripts enable `VP_DEBUG=1` automatically |

Press `Ctrl+C` to stop both servers. Custom ports: pass `-FrontendPort 27020 -BackendPort 27021` to `dev.ps1`, or run `FRONTEND_PORT=27020 BACKEND_PORT=27021 bash dev.sh`.

<details>
<summary><strong>Manual setup (without the one-command scripts)</strong></summary>

```bash
# 1. Backend (copy .env.example to .env first and set the database password)
cd backend
uv venv .venv --python 3.14
uv pip install --python .venv/Scripts/python.exe -r requirements-dev.txt
# Linux / macOS: use .venv/bin/python for the interpreter path
```

Set environment variables, run migrations, and start the API (Windows PowerShell example):

```powershell
$env:VP_DATABASE_URL = "postgresql+asyncpg://vulnplatform:<password>@127.0.0.1:5432/vulnplatform"
$env:VP_REDIS_URL = "redis://127.0.0.1:16379/0"
$env:VP_SECRET_KEY = "<at-least-32-random-characters>"
$env:VP_INITIAL_ADMIN_PASSWORD = "admin123"
$env:VP_DISABLE_QUEUE = "1"
$env:VP_DEBUG = "1"
.venv/Scripts/python.exe -m scripts.migrate
.venv/Scripts/python.exe -m uvicorn app.main:app --reload --host 0.0.0.0 --port 27015
```

Start the frontend in a separate terminal:

```bash
cd frontend
pnpm install
pnpm run dev
```

</details>

## Testing & Quality Gates

The project intentionally does not use cloud CI; all quality gates run locally. Backend tests should go through the test wrapper scripts, which isolate temporary directories and per-process test schemas:

```bash
# Backend test suite (add -Workers 4 / --workers 4 for parallel execution)
pwsh -NoProfile -ExecutionPolicy Bypass -File .\scripts\test.ps1
bash scripts/test.sh

# Lint, dead-code, and frontend/backend API contract checks (run in backend/)
.venv/Scripts/python -m ruff check app scripts alembic tests
.venv/Scripts/python -m vulture app --min-confidence 80
.venv/Scripts/python -m scripts.check_api_contract

# Frontend gates (run in frontend/)
pnpm typecheck
pnpm test
pnpm run build

# End-to-end tests: spin up an isolated full stack automatically (run from repo root)
pwsh -NoProfile -ExecutionPolicy Bypass -File .\scripts\e2e.ps1
bash scripts/e2e.sh
```

## Open API & Automation

The Open API accepts only personal access tokens with the `tlp_` prefix (created in the Web UI under **Avatar menu → Access Tokens**; plaintext is shown once). The base path is `{site-url}/api/v1/open`. Tokens come in five scopes (`read`, `plan_write`, `vuln_write`, `admin_read`, `full`), are rate-limited per token (120 req/min by default), and write endpoints accept an `Idempotency-Key` header.

```bash
curl -H "Authorization: Bearer tlp_your_token_here" \
  "http://localhost:27012/api/v1/open/vulns?page=1&size=20"
```

You can query vulnerabilities, stats, and both ticket types; create/update penetration-testing and scan-baseline tickets; and push Markdown-formatted vulnerabilities plus images from remote agents into assigned tickets (the token owner must be the ticket assignee). See the [Open API Guide](docs/OPEN_API_GUIDE.md) (Chinese) for full endpoint schemas, the scope matrix, and Python/JavaScript examples.

## Architecture & Tech Stack

```mermaid
flowchart LR
    U[Browser / Open API Client] -->|Same-origin HTTPS / HTTP| N[Frontend Nginx :27012]
    N -->|Static assets| S[Vue 3 SPA]
    N -->|/api reverse proxy| A[FastAPI API]
    N -->|/storage auth proxy| A
    A -->|X-Accel-Redirect after auth| N
    N -->|internal location reads file directly| D[(storage_data volume)]

    A --> P[(PostgreSQL 16<br/>Single source of truth)]
    A -->|Refresh token rotation & rate limits<br/>fail-closed on Redis failure| R[(Redis 7)]
    A -->|Light jobs: webhooks / security email| RL[ARQ light queue arq:queue]
    A -->|Heavy jobs: Word parse / DOCX export| RH[ARQ heavy queue arq:queue:heavy]
    RL --> WL[ARQ light worker pool<br/>+ cron jobs]
    RH --> WH[ARQ heavy worker pool]
    WL --> P
    WH --> P & D
    WL -->|Isolated outbound pool| EXT[SMTP / WeCom / DingTalk Webhooks]
    M[One-shot migrate service<br/>Alembic with advisory lock] -.-> P
```

| Layer | Stack |
|---|---|
| Backend | Python 3.12 (Docker) / 3.14 (local), FastAPI, Pydantic v2, SQLAlchemy 2.0 (async), Alembic |
| Data & background jobs | PostgreSQL 16 (single database stack everywhere), Redis 7, ARQ **split light/heavy queues** (parsing & export on the heavy queue, notifications & email on the light queue; DB CAS claim mutex + single retry track) |
| Frontend | Vue 3 (`<script setup>` + TypeScript), Vite 8, Pinia, Element Plus, Tailwind CSS 4, ECharts, TipTap 3, Radix Colors |
| Document processing | python-docx (parsing), html4docx + Pygments (DOCX export), File Viewer (in-browser preview and print — no LibreOffice dependency) |
| Deployment | Docker Compose services: `postgres`, `redis`, one-shot `migrate`, `api`, `worker-light`, `worker` (heavy jobs), and `frontend`; only the frontend port is published, persisted via `pg_data` and `storage_data` volumes |

**Architectural resilience (since v3.1.0):**

- **Atomic migrations first**: the one-shot `migrate` service runs Alembic under a PostgreSQL advisory lock before `api` or any worker starts. Production API startup never runs `create_all` (only idempotent seed data); `upgrade.sh` stops old `api` / `worker` containers before migrating.
- **Queue isolation & claim mutex**: slow webhook/SMTP delivery cannot starve report parsing or DOCX export. Workers acquire leases via atomic database CAS updates, ARQ-level retries are disabled in favor of the DB backoff scheduler, and duplicate `job_id` rejections fall back instead of silently dropping jobs.
- **Fail-closed session & rate-limit state**: when Redis is configured (and not explicitly disabled via `VP_DISABLE_REDIS=true`), token rotation and rate-limit operations return HTTP 503 on Redis failure instead of falling back to per-process memory.
- **Decoupled image delivery**: image URLs, auth, and reference checks stay unchanged. Behind Nginx, authorized images are served via `X-Accel-Redirect` from an `internal` location (frontend mounts `storage_data` read-only); direct API calls transparently fall back to `FileResponse`, and Word export localizes files straight from disk.
- **Non-blocking import confirm**: uploads stream to disk with chunked SHA-256 hashing and atomic renames; when ARQ is enabled, post-import DOCX generation runs asynchronously on the heavy queue.
- **Healthchecks, metrics & trace IDs**: container healthchecks on `api` (HTTP live probe) and both worker pools (Redis heartbeat keys); Prometheus metrics for queue depth and expired task leases; `X-Request-Id` surfaced in error payloads, toast messages, and the error page.
- **Consistent backups**: storage files are staged first, then `pg_dump` runs, then newly written files during the dump window are copied in — guaranteeing that every file referenced by the database snapshot exists in the backup.

<details>
<summary><strong>Repository layout</strong></summary>

```text
├── backend/
│   ├── app/
│   │   ├── api/v1/       # REST routes and Open API (/open)
│   │   ├── core/         # Config, security, auth deps, filter engine, rate limiting, sanitization, storage
│   │   ├── models/       # SQLAlchemy models
│   │   ├── schemas/      # Pydantic schemas (re-exported via schemas/__init__.py)
│   │   ├── services/     # State machine, Word parsing/building, import pipeline, reports, SLA, notifications
│   │   ├── workers/      # ARQ background tasks
│   │   └── constants.py  # Single source of truth for dictionaries, enums, permissions, and colors (/meta)
│   ├── alembic/          # Single-track database schema migrations
│   ├── scripts/          # Migration management, backfills, seed sync, and ops scripts
│   └── tests/            # pytest unit and API integration tests
├── frontend/src/         # api / components / composables / router / stores / utils / views
├── docs/                 # User, deployment, local dev, Open API, design, release, and roadmap docs (mostly ZH)
├── scripts/              # Deploy, upgrade, backup/restore, test, E2E, and cleanup scripts
├── dev.ps1 / dev.sh      # One-command local development
└── docker-compose.yml    # Container orchestration
```

</details>

## Documentation

| Document | Scope |
|---|---|
| [User Guide](docs/USER_GUIDE.md) (ZH) | Step-by-step workflows, field reference, and permission matrix |
| [Deployment Guide](docs/DEPLOY.md) (ZH) | Installation, upgrades, backup/restore, HTTPS/reverse proxy, and troubleshooting |
| [Local Dev Setup](docs/LOCAL_DEV_SETUP.md) (ZH) | DBngin, UTF8 database DDL, toolchain versions, and test database rules |
| [Open API Guide](docs/OPEN_API_GUIDE.md) (ZH) | PAT authentication, scopes, parameters, idempotency, and code examples |
| [Scripts Catalog](docs/SCRIPTS.md) (ZH) | Purpose and usage of operational and data scripts |
| [Design System](docs/DESIGN_SYSTEM.md) (ZH) | Radix color scale, typography, radii, and component styling |
| [Changelog](docs/RELEASE.md) / [Roadmap](docs/ROADMAP.md) | Release history (single source of truth for versioning) and future plans |
| [AGENTS.md](AGENTS.md) (ZH) | Engineering conventions, naming rules, and local pre-push gates (required reading before contributing) |

**Document preview & PDF**: exports are generated as local DOCX files and previewed directly in the browser by File Viewer — no server-side Office converter required. To save as PDF, use **Print / Save as PDF** in the preview dialog in Chrome or Edge (A4 paper, browser headers/footers off recommended). Browser printing does not create a server-side export record; update Word TOC fields in Word when page numbers matter.

## Migrating from legacy insight2

The legacy MySQL migration script (`backend/scripts/migrate_from_insight2.py`) has been **removed**. It referenced the removed `App` model, `Asset.value / asset_type`, and `Vul.app_id`, so it fails against current models.

To migrate a legacy database, write a new script against the current schema: `Asset` now covers the former application semantics (`name`, `sub_system`, `department`, `public_urls`, etc.), and `Vul` links to assets via a many-to-many relationship instead of `app_id`. Validate new scripts against a test database first and document them in [docs/SCRIPTS.md](docs/SCRIPTS.md).

## Version & License

Talos follows [Semantic Versioning](https://semver.org/). Current version: **2.37.0**, kept in sync across `docs/RELEASE.md`, `APP_VERSION` in `backend/app/core/config.py`, and `frontend/package.json`.

Talos is open-sourced under the [MIT License](LICENSE). You may use, copy, modify, distribute, and commercially exploit the project (including proprietary derivatives), provided that the original copyright and license notice are retained in all copies or substantial portions. The software is provided "as is", without warranty of any kind.

---

<div align="center">
  If Talos helps your security team, consider giving it a star or opening an issue with feedback.
</div>
