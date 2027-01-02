# ICMS Project State

Snapshot date: 2026-12-17 (aligned with `docs/TIMETABLE_PROGRESS.md`; verified on `main` `89d4517` and updated on `chore/deploy-prep`).

## 1. Git State (as of `main` `89d4517`)
- **Base commit on `main`:** `89d4517` (up to date with `origin/main`, `0 ahead / 0 behind`).
- **Branches merged into `origin/main` (10):** `main`, `feat/core-foundation`, `feat/timetable-module`, `feat/timetable-requirements`, `feat/timetable-database`, `feat/timetable-api-gaps`, `feat/web-timetable`, `feat/timetable-dragdrop`, `feat/timetable-dragdrop-polish`, `feat/web-redesign`.
- **Last 15 commits on `main`:**
  - `89d4517` docs(timetable): record terminal merge of feat/web-redesign into main
  - `7bfb401` Merge feat/web-redesign: production UI redesign, self-hosted fonts, and drag-drop polish
  - `4b698af` docs(web): update design notes and refresh redesigned screenshots
  - `a30ac87` feat(web): redesign shells, public pages, and staff timetable workspaces
  - `b422378` feat(web): adopt architectural design system and self-host offline fonts
  - `4868d44` feat(web): make drag inspector zero-shift HUD and fit 768px tablet grid
  - `c1b0b41` feat(timetable): persist manual edit history in normalized tt_manual_edits table
  - `a221a1c` docs(timetable): record terminal merge of feat/timetable-dragdrop into main
  - `5747b53` Merge feat/timetable-dragdrop: drag-and-drop scheduling with live feasibility
  - `b829dd8` feat(web): quiet blocked drop zones, plain wording, a11y fixes, and history cap note
  - `13947cb` feat(timetable): polish lab-pair bands, wording, and 100-edit history cap
  - `51046aa` docs(timetable): record drag-and-drop verification results and screenshots
  - `c623ea4` feat(web): add drag-and-drop scheduling, feasibility highlights, swap, keyboard picker, and undo/redo
  - `7e82f07` feat(timetable): add feasible-moves, optimistic concurrency, and undo/redo APIs
  - `7892395` feat(timetable): add fast incremental feasibility checker and lab-pair move

## 2. Verified Test & Build Results (`main` `89d4517`)
- **Backend SQLite suite (2026-12-16, `python -m pytest -q` from `backend/`):** **249 passed, 6 skipped, 0 failed** (316.26s).
- **PostgreSQL 16 migration & suite (2026-12-17, `postgres:16-alpine`):**
  - `alembic upgrade head`: cleanly applied `0001` through `0004_tt_manual_edits` (27 tables created).
  - Full suite with `TEST_DATABASE_URL` set: **254 passed, 1 failed, 0 skipped** (all 6 PG-only tests passed; sole failure was `test_real_sample_api_feasible_moves_under_500ms` at 776.73 ms while competing with a concurrent Docker build).
  - Separate idle rerun of `test_real_sample_api_feasible_moves_under_500ms`: **1 passed** in 44.13s (mean 272.60 ms, max 489.03 ms).
- **Web unit/component tests (2026-12-16, `npm test` from `web/`):** **26 passed (6 files), 0 failed** (6.39s).
- **Playwright smoke test (2026-12-17, `web/e2e/smoke_timetable.py`):** **1/1 passed, 0 failed** (89.0s).
- **Axe accessibility audit (2026-12-17, `web/e2e/a11y_audit.py`):** **10/10 states passed, 0 violations** (0 critical/serious/moderate/minor; 40.9s).
- **Web production build (`npm run build` from `web/`):** **Passed** (`tsc -b && vite build`).

## 3. What Is Built (Module by Module)
- **`core` (`backend/app/core/`):** Config (`pydantic-settings`), sync SQLAlchemy 2.x + Alembic (`0001`–`0004`), JWT auth + bcrypt + login throttling + `require_roles`, audit log, canonical `BDU`+7-digit `student_id.normalise()`, `students` upsert, DB-backed preview-then-commit import framework with per-importer roles & `.xlsx`/size limits, seed script.
- **`timetable` backend (`backend/app/modules/timetable/`):** Pure CP-SAT class solver + 18-rule validator + fast incremental feasibility checker, pure CP-SAT exam solver + 11-rule validator, DB models (`tt_*`, term-wide versions, 10-version cap, single-published partial unique index, normalized `tt_manual_edits` capped at 100), workbook importer + template download, background generation jobs, manual move/swap with optimistic concurrency + undo/redo, display layer (Ethiopian times + plain labels), ReportLab PDF & openpyxl Excel exports (class & exam).
- **`timetable` web (`web/`):** React + Vite + TypeScript + TanStack Query + typed OpenAPI client; light/dark architectural design system with self-hosted `Instrument Sans` and `IBM Plex Mono`; role-aware staff shell (Dorm/Cafeteria placeholders), Terms & Import Preview/History, Generate/Regenerate/Job Polling/Versions/Compare, Timetable Viewer (Section/Teacher/Room) with drag-and-drop feasibility highlights, swap, keyboard Move-to picker, undo/redo history, Violations/Publish/Export, and structured Exam Schedule form.
- **Public site (`web/`):** Public landing page (`/`) and no-login read-only student timetable (`/timetable`) with department/section picker, desktop grid, mobile day-by-day view, and print layout.
- **`dorm` backend (`backend/app/modules/dorm/`, branches `feat/dorm-*`, not merged yet):** migrations `0012`–`0013`; inventory import (blocks/rooms/beds, preview then commit) and room/bed availability; proctor accounts created and assigned to blocks by the dorm officer; allocation cycles with a per-cycle student import; ordered-fill allocator (sex, then batch, then department; fresh block per batch; overflow to empty rooms; unplaced report); review view with hard-rule checks and warnings; manual move/swap/assign/unassign; approve/reopen/publish/close (one published cycle, enforced by the database); proctor bed verification for the published cycle; portal and unplaced Excel exports and notice-board PDF. Rules are the owner's working assumptions until the dorm office interview (`docs/rules/dorm.md`).

### Existing API Endpoints (38 operations from `/openapi.json`)
- **Health & Auth (3):** `GET /health`, `POST /auth/login`, `GET /auth/me`
- **Core Generic Imports (4):** `GET /imports/{kind}/batches`, `POST /imports/{kind}/preview`, `POST /imports/{kind}/{batch_id}/confirm`, `POST /imports/{kind}/{batch_id}/cancel`
- **Timetable Terms & Imports (7):** `GET /timetable/template`, `GET /timetable/terms`, `POST /timetable/terms`, `GET /timetable/terms/{term_id}/import/batches`, `POST /timetable/terms/{term_id}/import/preview`, `POST /timetable/terms/{term_id}/import/{batch_id}/confirm`, `POST /timetable/terms/{term_id}/import/{batch_id}/cancel`
- **Generation, Jobs & Versions (8):** `POST /timetable/terms/{term_id}/generate`, `POST /timetable/terms/{term_id}/regenerate`, `GET /timetable/jobs/{job_id}`, `POST /timetable/jobs/{job_id}/cancel`, `GET /timetable/terms/{term_id}/versions`, `GET /timetable/versions/{version_id}`, `GET /timetable/versions/{version_id}/resources`, `GET /timetable/versions/{version_id}/grid`
- **Feasibility, Manual Adjust, History & Publish (8):** `GET /timetable/versions/{version_id}/sessions/{placement_ref}/feasible-moves`, `POST /timetable/versions/{version_id}/move`, `POST /timetable/versions/{version_id}/swap`, `GET /timetable/versions/{version_id}/history`, `POST /timetable/versions/{version_id}/undo`, `POST /timetable/versions/{version_id}/redo`, `POST /timetable/versions/{version_id}/publish`, `POST /timetable/versions/{version_id}/unpublish`
- **Exports (4):** `GET /timetable/versions/{version_id}/export/pdf`, `GET /timetable/versions/{version_id}/export/excel`, `GET /timetable/versions/{version_id}/export/exam-pdf`, `GET /timetable/versions/{version_id}/export/exam-excel`
- **Exam Scheduling (2):** `POST /timetable/terms/{term_id}/exams/setup`, `POST /timetable/terms/{term_id}/exams/generate`
- **Public Read-Only Timetable (2):** `GET /public/timetable/departments`, `GET /public/timetable/departments/{department_code}/sections/{section_code}`

## 4. Not Built or Not Verified Yet
- **`dorm` web pages** (`web/src/pages/dorm/`): not built yet (the backend is on the `feat/dorm-*` branches).
- **`cafeteria` module** (`backend/app/modules/cafeteria/`): placeholder only.
- **`gate_app`** (`gate_app/`): Flutter cafeteria entrance app not started (placeholder only).
- **Docker Compose E2E & Live Deployment:** `docker compose up --build` failed mid-`pip install` due to ISP TLS `RECORD_LAYER_FAILURE` and remains unverified; live Render and Vercel deployments are not configured or tested yet.
- **Exam Excel import:** Not built; exam schedules are currently entered via the structured UI form (or advanced JSON toggle).
- **Open `TODO(rule)` items (awaiting BDU office confirmation):**
  1. Confirm fixed 10-period day (2+3 morning, lunch, 2+3 afternoon) with BDU timetable office.
  2. Confirm real lab room inventory and projector availability.
  3. Confirm whether public timetable stays section-only or also exposes a public teacher view.

## 5. Merge Status of Recent Frontend & Polish Work
- **Self-hosted fonts (`b422378`), UI redesign (`a30ac87`, `4b698af`), and drag-and-drop polish (`13947cb`, `b829dd8`, `c1b0b41`, `4868d44`) are ALL merged into `main` (`7bfb401`) and pushed to `origin/main` (`89d4517`).**
- **Deployment prep (`chore/deploy-prep`):** `Dockerfile`, `docker-compose.yml` healthcheck, `web/vercel.json`, `docs/DEPLOY.md`, and this state file sit on `chore/deploy-prep` pending review.

## 6. Known Issues & Weak Spots
- **Clean full 255-test PG pass:** All 6 PG-only tests passed and the single timing test passed separately idle, but the full 255-test PG suite has not been rerun in one clean idle pass.
- **Exam scheduling limitation:** Exams are scheduled per section; individual students enrolled in courses across multiple sections are not tracked.
- **Solver limitations:** Fixed 10-period day, assumed lab room capacities, and weak CP-SAT lower bound on large 386-session inputs.
- **Font asset footprint:** `@fontsource` copies non-Latin `.woff`/`.woff2` subsets into `dist/assets/` (browsers only download the ~17 kB Latin `.woff2` files).
- **Hardware testing:** Mobile/tablet layouts and touch drag were tested in Chromium emulation, not on physical iOS/Android devices.
- **GitHub Actions CI:** Remote CI checks show a GitHub billing error unrelated to repository code.

## 7. Local Startup & Seeded Demo Accounts
### Backend (PowerShell from `backend/`)
```powershell
$env:DATABASE_URL = "sqlite:///./icms_local.db"
$env:CORS_ORIGINS = "http://localhost:5173,http://127.0.0.1:5173"
python -m alembic upgrade head
python -m app.core.seed
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```
### Web Dashboard (PowerShell from `web/`)
```powershell
$env:VITE_API_URL = "http://127.0.0.1:8000"
npm install
npm run dev -- --host 127.0.0.1 --port 5173
```
- **Seeded demo usernames** (created by `python -m app.core.seed`; passwords are generated or read from `SEED_PASSWORD_*` env vars and printed once at seed time): `admin`, `timetable_officer`, `dorm_officer`, `cafeteria_officer`, `cafeteria_gate`. `dorm_proctor` accounts are not seeded.
- **Credential check:** Confirmed via `git grep` that no `.env` file and no real or seeded passwords are tracked in the repository (`.env.example` contains only commented placeholder keys; only throwaway local test strings exist inside ephemeral temp-SQLite test scripts).
