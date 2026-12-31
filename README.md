# ICMS: Integrated Campus Management System

Final-year project, Bahir Dar University (BDU) — multi-faculty Integrated Campus Management System (ICMS).
Team: Estifanos Besfat, Temesgen Tarekegn, Yosef Melaku. Advisor: Eline Abebe.

Three modules used by three different offices, linked only by the student ID:

| Module | Office | What it does |
|---|---|---|
| timetable | Faculty / registrar offices (multi-faculty) | Generates, reviews and publishes class and exam timetables (OR-Tools CP-SAT) with cross-faculty shared room & lecturer conflict prevention |
| dorm | Dormitory office | Allocates students to block / room / bed and exports the result for the BDU student portal |
| cafeteria | Cafeteria office + entrance staff | Check-in only. No menu, payment, registration or ordering |

Staff-only login. Students use the existing BDU portal and have no accounts here.
The only unauthenticated public screens are the landing page (`/`), the published read-only class timetable (`/timetable`), and the published read-only exam schedule (`/exams`).

## Stack
FastAPI, SQLAlchemy 2, Alembic, PostgreSQL, OR-Tools. React + Vite + TypeScript dashboard. Flutter cafeteria gate app. Docker Compose.

## Read before you write code
1. `AGENTS.md`: the rules every teammate and every AI agent must follow
2. `CONTRIBUTING.md`: branches, commits, pull requests, migrations
3. `docs/TEAM.md`: ownership, stage checklist, and shared-file map for `dorm` & `cafeteria`
4. `docs/rules/`: confirmed business rules per module

## Quick start

### Prerequisites
- Python 3.12+ (3.13 recommended)
- Node.js 20+ and npm
- Docker Desktop (optional — only needed for PostgreSQL / Docker Compose)

### Option A — Local development (SQLite, fastest for dev and tests)

**1. Backend** (from `backend/`):
```powershell
# PowerShell
cd backend
python -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -r requirements-dev.txt
python -m alembic upgrade head
python -m app.core.seed
python -m uvicorn app.main:app --reload --port 8000
```
```bash
# bash / zsh
cd backend
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-dev.txt
python -m alembic upgrade head
python -m app.core.seed
python -m uvicorn app.main:app --reload --port 8000
```
- `python -m app.core.seed` creates one staff user per role (`admin`, `timetable_officer`, `dorm_officer`, `cafeteria_officer`, `cafeteria_gate`; dorm proctors are created later by the dorm officer, not seeded) and prints strong one-time generated passwords (or reads `SEED_PASSWORD_<ROLE_UPPER>` if set).
- **Important `.env` note:** `app.core.config.Settings` reads `.env` from the current working directory (`backend/`) and defaults to `sqlite:///./icms.db` when unset. Do **not** copy the repo-root Docker `.env.example` directly into `backend/.env` unless you replace the Docker hostname `db` with `localhost` (or `sqlite:///./icms.db`), because `db` only resolves inside Docker Compose.
- Verify health: `http://localhost:8000/health` → `{"status":"ok"}`.

**2. Web dashboard** (new terminal, from `web/`):
```bash
cd web
npm ci              # installs exact lockfile versions (or: npm install)
npm run dev         # http://localhost:5173 (defaults VITE_API_URL to http://localhost:8000)
```
Optional: create `web/.env.local` with `VITE_API_URL=http://localhost:8000`.
(On npm 11+, `npm ci` may print an `allowScripts` warning for `esbuild`; tests and builds still succeed.)

**3. Tests:**
```bash
# From backend/
python -m pytest -q      # PostgreSQL-only tests skip unless TEST_DATABASE_URL is set
python -m alembic heads  # must print exactly 1 head

# From web/
npm test
npm run build
```

### Option B — Docker Compose (PostgreSQL 16 + FastAPI)
```powershell
# PowerShell (repo root)
Copy-Item .env.example .env
docker compose up --build -d
docker compose exec api python -m app.core.seed
```
```bash
# bash / zsh (repo root)
cp .env.example .env
docker compose up --build -d
docker compose exec api python -m app.core.seed
```
- `.env` at the repo root is required by `docker-compose.yml` (`env_file: - .env`). Never commit `.env`.
- The `api` container runs `alembic upgrade head` automatically on startup and exposes `http://localhost:8000/health`.
- Run the web dashboard locally with `cd web && npm ci && npm run dev`.
- For production deployment (Render + Vercel), see `docs/DEPLOY.md`.

## Status
See `docs/TEAM.md` for the stage checklist and `docs/PROJECT_STATE.md` for the latest verified snapshot.
