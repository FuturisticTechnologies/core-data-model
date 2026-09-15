# PayrollFuturistic

A UK-compliant, API-first Payroll SaaS platform by **Snovasys Software Solutions Ltd**.

Aligned with HMRC regulations for PAYE, National Insurance, RTI, statutory
payments, pension auto-enrolment and UK GDPR.

## Status

**Milestone 2 - Core Data Models, Employee Structures, Payroll Framework Setup**
(1 May 2026 - 31 May 2026)

Milestone 2 extends the Milestone 1 runnable scaffold with:

- Employer tenants with seeded Snovasys/Futuristic default tenant.
- Tenant-scoped employees with employee numbers, NI category and employment status.
- RBAC tables and bearer-token permission enforcement for M2 tenant, employee,
  contract and framework endpoints.
- Employment contracts with contract type, pay frequency, salary, hours and dates.
- Payroll framework catalog endpoint for pay frequencies, contract types, NI categories and roles.
- Transactional idempotency support for create endpoints through `Idempotency-Key`.
- Security headers for CSP, HSTS in production, frame protection, content sniffing
  protection and CSRF bootstrap/guard.
- Alembic migration `20260501_0002` with strict Postgres row-level security
  policies and forced tenant isolation.

See [`docs/`](./docs) for requirements, architecture, data model, HMRC compliance
notes, security/GDPR posture, API design and deployment guidance.

## Tech Stack

| Layer | Choice | Why |
|---|---|---|
| Backend API | Python 3.12 + FastAPI | Async, typed, API-first, strong integration DX |
| ORM | SQLAlchemy 2.x + Alembic | Typed models and migration-driven schema |
| Frontend | Angular 21 standalone | Enterprise-grade, typed, component-driven UI |
| Database | PostgreSQL 16 | Strict types, numeric precision, RLS, JSONB audit/context |
| Cache / Jobs | Redis 7 | Session store, rate limit and background job foundation |
| Auth | OAuth2 + JWT | Standard, stateless, SSO-ready |
| Runtime | Docker Compose | One command brings up the local stack |
| CI | GitHub Actions | Backend, frontend and security pipelines |

## Local Setup

Everything a new developer needs to install and run the project on their own
machine. There are two ways to run it:

- **Docker Compose (recommended)** - one command brings up Postgres, Redis, the
  backend and the frontend.
- **Native** - a Python virtual environment and the Angular dev server on your
  machine, against the Compose Postgres, a native Postgres, or SQLite.

Commands are for **Windows PowerShell**. Where macOS, Linux or Git Bash differ,
the difference is noted next to the command.

### 1. Prerequisites

| Tool | Version | What It Is For |
|---|---|---|
| Git | Any recent 2.x (not pinned) | Cloning the repository; runs the pre-commit hook |
| Docker Desktop or Docker Engine + Compose v2 | Compose v2 (`docker compose`, not `docker-compose`). Pulls `postgres:16-alpine`, `redis:7-alpine`, `python:3.12-slim` and `node:24-alpine` | Running the whole stack (recommended) |
| Python | **3.12** - `backend/Dockerfile`, CI and `pyproject.toml` | Native backend, Alembic, tests, ruff, mypy, data-quality report. 3.13+ does not install on Windows (see [Troubleshooting](#9-troubleshooting)) |
| Node.js + npm | **Node 20** LTS as in CI, 20.19 or later (Angular 21.2 accepts `^20.19.0`, `^22.12.0` or `>=24.0.0`; the Docker image uses Node 24). npm ships with Node | Native frontend: dev server, unit tests, production build |
| PostgreSQL | 16 - optional | Only for a native backend against a native Postgres instead of the `postgres` container |
| Google Chrome | Optional | Frontend unit tests (Karma `ChromeHeadless`) |
| GNU Make | Optional | The `Makefile` shortcuts. Not bundled with Git for Windows; every target is a single command you can run directly |
| pre-commit | Optional (`pip install pre-commit`) | Local hooks from `.pre-commit-config.yaml` (ruff, append-only migrations) |

Compose also starts Redis 7, but no Milestone 2 code uses it yet, so a native
run does not need it.

### 2. Get the Code

```powershell
git clone https://github.com/FuturisticTechnologies/core-data-model.git
cd core-data-model
git checkout development
```

`development` is the integration branch - branch from it for day-to-day work.
`main` holds the released Milestone 2.

### 3. Configure

There are two env files, one for each way of running:

| Copy | To | Read By |
|---|---|---|
| `.env.example` | `.env` | Docker Compose (variable substitution in `docker-compose.yml`) |
| `backend/.env.example` | `backend/.env` | The backend when run natively. It is read from the current directory, so start the backend from `backend/` |

```powershell
Copy-Item .env.example .env
Copy-Item backend\.env.example backend\.env
```

On macOS, Linux or Git Bash use `cp .env.example .env` and
`cp backend/.env.example backend/.env`. Both files are git-ignored.

The defaults are safe development values and work unchanged. The ones that
matter:

| Variable | Default | Notes |
|---|---|---|
| `DATABASE_URL` / `DATABASE_URL_SYNC` | User `payroll`, password `payroll_dev_pwd`, database `payroll` on `postgres:5432` (root `.env`) or `localhost:5432` (`backend/.env`) | Async URL for the app, sync URL for Alembic - keep both on the same database. See [Database](#5-database) for SQLite |
| `APP_SECRET_KEY` | `change-me-in-production-...` | JWT signing key, at least 32 characters. The placeholder is rejected only when `APP_ENV=production` |
| `APP_ENV` | `development` | Anything but `production` seeds the development data. `production` also turns on HSTS and the CSRF guard |
| `LOCAL_ADMIN_EMAIL` / `LOCAL_ADMIN_PASSWORD` | `admin@payrollfuturistic.co.uk` / `Admin12345!` | Development admin created on startup (password at least 8 characters) |
| `APP_CORS_ORIGINS` | `http://localhost:4200,http://127.0.0.1:4200` | Must include the origin the frontend is served from |
| `POSTGRES_PORT`, `REDIS_PORT`, `BACKEND_PORT`, `FRONTEND_PORT` | `5432`, `6379`, `8000`, `4200` | Host ports Compose publishes (root `.env` only) |
| `HMRC_CLIENT_ID` / `HMRC_CLIENT_SECRET` | Empty | Not needed locally. Real credentials come from the vault - never put them in `.env` |

The frontend has no env file. The API URL used by `npm start` is set in
`frontend/src/environments/environment.development.ts`
(`http://127.0.0.1:8000/api/v1`); `FRONTEND_API_BASE_URL` is passed to the
container but the Angular app does not read it.

### 4. Run Locally

#### Option A - Docker Compose (Recommended)

With Docker Desktop running, from the repository root:

```powershell
docker compose up --build
```

This starts `postgres` and `redis`, then `backend` (runs `alembic upgrade head`,
then uvicorn with `--reload`) and `frontend` (the Angular dev server).
`backend/` and `frontend/` are mounted into the containers, so code edits reload
without a rebuild. Add `-d` to run in the background, then follow a service with
`docker compose logs -f backend`.

#### Option B - Native

1. **Start a database.** The quickest is the Compose Postgres on its own -
   `backend/.env` already points at it:

   ```powershell
   docker compose up -d postgres
   ```

   Or use a native PostgreSQL 16, or SQLite with no server at all - see
   [Database](#5-database).

2. **Backend**, from `backend/`:

   ```powershell
   cd backend
   py -3.12 -m venv .venv
   .venv\Scripts\Activate.ps1
   python -m pip install --upgrade pip
   pip install -r requirements.txt
   alembic upgrade head            # Postgres only - skip for SQLite
   uvicorn app.main:app --reload
   ```

   On macOS/Linux create the venv with `python3.12 -m venv .venv` and activate
   it with `source .venv/bin/activate`; in Git Bash use
   `source .venv/Scripts/activate`. `requirements.txt` also installs the test
   and lint tools.

3. **Frontend**, in a second terminal, from `frontend/`:

   ```powershell
   cd frontend
   npm ci
   npm start
   ```

   `npm start` runs `ng serve` on http://localhost:4200 and calls the backend at
   `http://127.0.0.1:8000/api/v1`, so keep the backend on port 8000.

### 5. Database

**Postgres (Compose and CI).** The first time the `postgres` container starts
with an empty volume it runs `infra/postgres/init.sql`, which creates the
`pgcrypto` and `citext` extensions and the `payroll`, `audit` and `reference`
schemas. Tables are managed by Alembic: the backend container applies
migrations every time it starts; natively you run `alembic upgrade head` from
`backend/`. The revisions live in `backend/app/db/migrations/versions/`:

| Revision | Adds |
|---|---|
| `20260410_0001` | Milestone 1 baseline - `users`, `employees`, `audit_logs` |
| `20260501_0002` | Milestone 2 - tenants, RBAC, employment contracts, idempotency keys and the row-level security policies |

To add a migration, run `alembic revision --autogenerate -m "describe the change"`
from `backend/` (or `make revision msg="..."` against Compose). Revisions already
on `main` are append-only - never edit one; the `no-edited-migrations`
pre-commit hook enforces this.

**Native PostgreSQL 16.** Create a role and database that match `backend/.env`,
then migrate from `backend/`:

```sql
CREATE ROLE payroll LOGIN PASSWORD 'payroll_dev_pwd';
CREATE DATABASE payroll OWNER payroll;
```

```powershell
alembic upgrade head
```

The first migration creates the extensions it needs itself.

**SQLite (no database server).** For a quick backend-only run, set these in
`backend/.env`:

```env
DATABASE_URL=sqlite+aiosqlite:///./payrollfuturistic-dev.db
DATABASE_URL_SYNC=sqlite:///./payrollfuturistic-dev.db
```

With SQLite the backend creates its tables on startup. Do **not** run
`alembic upgrade head` - the migrations are Postgres-only. Row-level security
exists only on Postgres, so SQLite does not enforce tenant isolation. The
database file, `backend/payrollfuturistic-dev.db`, is git-ignored.

**Seed data.** There are no seed scripts. On startup, in any `APP_ENV` other
than `production`, the backend creates whatever is missing of:

- the default tenant, `Snovasys Futuristic Technologies`
  (id `00000000-0000-4000-8000-000000000001`);
- the system roles and permissions;
- the development admin from `LOCAL_ADMIN_EMAIL` / `LOCAL_ADMIN_PASSWORD`, as
  `tenant_owner` of the default tenant.

On Postgres the tables must exist first, so migrate before starting the backend
(Compose does this for you).

### 6. Verify

| What | URL | Expect |
|---|---|---|
| Frontend | http://localhost:4200 | Redirects to `/login`; after sign-in, Dashboard, Employees, Framework and Health |
| Liveness | http://localhost:8000/api/v1/health | `{"status":"ok",...}` |
| Readiness (checks the database) | http://localhost:8000/api/v1/health/ready | `{"status":"ready","database":"ok"}`; HTTP 503 if the database is unreachable |
| Milestone | http://localhost:8000/api/v1/meta/milestone | `"milestone":"2"` |
| OpenAPI docs | http://localhost:8000/docs (ReDoc at `/redoc`) | Swagger UI |
| Postgres | `localhost:5432`, database `payroll` | User `payroll`, password `payroll_dev_pwd` |

The development admin is seeded automatically in non-production environments:

| Email | Password |
|---|---|
| `admin@payrollfuturistic.co.uk` | `Admin12345!` |

Tenant, employee, contract and framework endpoints need a bearer token. To get
one and call an endpoint from PowerShell (`curl` there is an alias for
`Invoke-WebRequest`; use `curl.exe` if you prefer curl):

```powershell
$login = Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/api/v1/auth/login `
  -ContentType 'application/json' `
  -Body '{"email":"admin@payrollfuturistic.co.uk","password":"Admin12345!"}'
$headers = @{ Authorization = "Bearer $($login.access_token)" }
Invoke-RestMethod -Uri http://127.0.0.1:8000/api/v1/framework -Headers $headers
```

The token carries the default tenant; send `X-Tenant-ID` only to pick a
different one. The snippet uses `127.0.0.1` because a native uvicorn listens on
IPv4 only, and Windows PowerShell tries `localhost` over IPv6 first, which adds
about two seconds to every request.

### 7. Tests and Linters

CI runs these on every pull request (`.github/workflows/`). Run them the same
way before you push.

**Backend** - `ci-backend.yml`, Python 3.12, from `backend/` with the venv
active:

```powershell
ruff check app tests     # blocking
mypy app                 # non-blocking (CI runs `mypy app || true`); currently reports errors
alembic upgrade head     # blocking; needs Postgres
pytest                   # blocking
```

`tests/conftest.py` points the tests at a throwaway SQLite file in your temp
directory unless `DATABASE_URL` and `DATABASE_URL_SYNC` are already set in the
environment, so `pytest` needs no database whatever `backend/.env` says. CI sets
both to its Postgres 16 service. To do the same, point them at a freshly
migrated Postgres (for example, the Compose one after `docker compose down -v`):

```powershell
$env:DATABASE_URL = 'postgresql+asyncpg://payroll:payroll_dev_pwd@localhost:5432/payroll'
$env:DATABASE_URL_SYNC = 'postgresql+psycopg2://payroll:payroll_dev_pwd@localhost:5432/payroll'
pytest
```

In Git Bash, macOS or Linux use `export DATABASE_URL=...` instead.

**Data quality** - `data-quality.yml` (daily, and on pushes to `main` that touch
the checks), from `backend/`:

```powershell
pytest tests/test_data_quality.py -q
python -m app.core.data_quality          # tenant-isolation report for the database in backend/.env
```

**Frontend** - `ci-frontend.yml`, Node 20, from `frontend/`:

```powershell
npm ci
npm test -- --watch=false --browsers=ChromeHeadless    # non-blocking in CI; needs Chrome
npm run build -- --configuration production           # blocking
```

No frontend linter is configured (there is no ESLint), so there is no
`npm run lint`. `make frontend-lint` only says so, and `make lint` runs the
backend lint: ruff, then mypy non-blocking as in CI.

**Security scans** - `ci-security.yml`, report-only:

```powershell
pip install pip-audit
pip-audit -r requirements.txt          # from backend/
npm audit --audit-level=high           # from frontend/
```

**Pre-commit hooks** (optional, they mirror CI): from the repository root run
`pip install pre-commit`, then `pre-commit install`.

### 8. Stop and Reset

| Goal | Command |
|---|---|
| Stop Compose, keep data | `Ctrl+C`, or `docker compose down` if you started it with `-d` |
| Wipe Postgres and Redis (deletes all local data) | `docker compose down -v` - the next `up` re-runs `init.sql`, the migrations and the seed |
| Stop the native backend or frontend | `Ctrl+C` in its terminal; `deactivate` leaves the venv |
| Rebuild a native Postgres schema | `alembic downgrade base`, then `alembic upgrade head` (from `backend/`) |
| Reset SQLite | Stop the backend and delete `backend\payrollfuturistic-dev.db` |

### 9. Troubleshooting

- **`pip install` tries to compile `asyncpg` or `psycopg2-binary` and fails.**
  The venv uses Python 3.13 or newer. The pinned `asyncpg==0.29.0` and
  `psycopg2-binary==2.9.9` publish Windows wheels only up to 3.12. Delete
  `.venv` and recreate it with `py -3.12 -m venv .venv`. If `python` opens the
  Microsoft Store, use the `py` launcher instead.
- **`Activate.ps1 cannot be loaded because running scripts is disabled`.**
  Allow local scripts once with
  `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`, or skip activation and
  run `.venv\Scripts\python.exe -m uvicorn app.main:app --reload`.
- **`/api/v1/health/ready` returns 503 and the backend logs
  `database.init_skipped`.** It cannot reach the Postgres in `backend/.env`. It
  still starts and `/api/v1/health` answers, but it does not fall back to
  anything and skips the seed. Start `docker compose up -d postgres`, or switch
  to the SQLite URLs, then restart the backend.
- **API calls return 401.** Tenant, employee, contract and framework endpoints
  need the bearer token from `/api/v1/auth/login` (see [Verify](#6-verify)). If
  the admin login itself returns 401 on Postgres, the backend started before the
  tables existed and the seed was skipped - run `alembic upgrade head` and
  restart the backend.
- **`alembic upgrade head` fails with `near "EXTENSION": syntax error`.**
  `backend/.env` points at SQLite and the migrations are Postgres-only. With
  SQLite, just start the backend.
- **Compose reports `port is already allocated`.** Something on your machine
  already uses 5432, 6379, 8000 or 4200 - often a native Postgres. Change
  `POSTGRES_PORT`, `REDIS_PORT`, `BACKEND_PORT` or `FRONTEND_PORT` in `.env`. If
  you move the backend off 8000, also change `apiBaseUrl` in
  `frontend/src/environments/environment.development.ts`.

## Repository Layout

```text
core-data-model/
|-- backend/              FastAPI application, models, migrations, tests
|-- frontend/             Angular 21 standalone application
|-- docs/                 Architecture, requirements, compliance, API
|-- infra/                Database init scripts and local dev infra
|-- .github/workflows/    CI pipelines
|-- docker-compose.yml    Local orchestration
|-- Makefile              Developer shortcuts
`-- .env.example          Template environment variables
```

## Useful API Calls

```bash
curl http://localhost:8000/api/v1/health
curl http://localhost:8000/api/v1/meta/milestone
```

Tenant, employee, contract and framework endpoints need a bearer token. Log in,
then put the `access_token` from the response in `TOKEN`:

```bash
curl -X POST http://localhost:8000/api/v1/auth/login \
  -H "Content-Type: application/json" \
  -d '{"email":"admin@payrollfuturistic.co.uk","password":"Admin12345!"}'
TOKEN=<access_token>
curl -H "Authorization: Bearer $TOKEN" http://localhost:8000/api/v1/tenants
curl -H "Authorization: Bearer $TOKEN" http://localhost:8000/api/v1/framework
```

Create endpoints accept idempotency:

```bash
curl -X POST http://localhost:8000/api/v1/employees \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -H "Idempotency-Key: demo-employee-001" \
  -d "{\"first_name\":\"Jane\",\"last_name\":\"Doe\",\"email\":\"jane@example.com\",\"national_insurance_number\":\"AB123456C\",\"tax_code\":\"1257L\",\"employment_start_date\":\"2026-05-01\"}"
```

## Compliance & Security

- HMRC: PAYE, NI, RTI FPS/EPS, P60, P45 and tax-code handling are tracked in
  [`docs/05-hmrc-compliance.md`](./docs/05-hmrc-compliance.md).
- UK GDPR: data minimisation, RBAC, RLS, auditability and security headers are
  tracked in [`docs/04-security-gdpr.md`](./docs/04-security-gdpr.md).
- Payroll framework: tenants, employee structure, contracts and pay frequency
  setup are tracked in [`docs/03-data-model.md`](./docs/03-data-model.md).

## License

Proprietary (c) 2026 Snovasys Software Solutions Ltd. All rights reserved.
