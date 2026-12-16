# ICMS Web Dashboard

React + Vite + TypeScript dashboard for the Bahir Dar University ICMS project.

Currently implements the **Timetable** module (staff portal + public read-only `/timetable` page) inside the shared role-aware ICMS app shell, with non-clickable placeholders for Dormitory and Cafeteria.

## Stack
- React 18, TypeScript, Vite 6
- React Router v6
- TanStack Query v5
- Typed API schema generated from the FastAPI `/openapi.json` via `openapi-typescript` (`src/api/schema.d.ts`)
- Custom lightweight CSS design system (`src/styles/theme.css`) with light/dark themes, responsive layout, and print-friendly BDU 10-period timetable grids
- Vitest + React Testing Library for component tests

## Environment Variables
Create `web/.env.local` (or set in your shell):

```bash
VITE_API_URL=http://localhost:8000
```

## Setup & Commands

```bash
cd web
npm install
```

- **Start dev server**: `npm run dev` (serves on `http://localhost:5173`)
- **Run component tests**: `npm test`
- **Production build & type-check**: `npm run build`
- **Preview production build**: `npm run preview`
- **End-to-end Playwright smoke test** (requires backend Python venv with `playwright` installed):
  ```bash
  python web/e2e/smoke_timetable.py
  ```
- **Regenerate OpenAPI types** (after updating `web/openapi.json` from the running backend's `/openapi.json`):
  ```bash
  npm run gen:api
  ```

## Routes
- `/timetable` — Unauthenticated public read-only timetable (published class schedule only, by department and section, print & phone friendly)
- `/login` — Staff login (JWT stored in memory + `sessionStorage`)
- `/staff/timetable/terms` — Academic terms & workbook preview/confirm import (`timetable_officer`, `admin`)
- `/staff/timetable/generate` — Class CP-SAT generation, job polling/cancel, version list & comparison (`timetable_officer`, `admin`)
- `/staff/timetable/versions/:versionId` — BDU grid viewer, violation panel, manual move/swap, publish/unpublish, PDF/Excel export (`timetable_officer`, `admin`)
- `/staff/timetable/exams` — Exam schedule setup, generation, versions & exam PDF/Excel export (`timetable_officer`, `admin`)
- `/401`, `/403` — Session expiry / role permission pages

## Documented Limitations & Backend API Gaps
- **Exam scheduling**: Scheduled per section; students enrolled across multiple sections are not tracked.
- **Public view**: Section-only (no public teacher view per `TODO(rule)` in `docs/decisions/0002-timetable-port-plan.md`).
- **Officer grid metadata**: `GET /timetable/versions/{id}` returns raw placements (`session_code`, `day`, `start`, `end`, `room_code`) without teacher or full offering-to-section metadata. Per-room grids render directly; per-section grids match via session code; full per-teacher and BDU section grids are available via Export PDF.
