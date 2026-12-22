# ICMS Web Dashboard

React + Vite + TypeScript dashboard for the Bahir Dar University ICMS project.

Currently implements the **Timetable** module (staff portal + public read-only `/timetable` and `/exams` pages) inside the shared role-aware ICMS app shell, with non-clickable placeholders for Dormitory and Cafeteria.

## Stack
- React 18, TypeScript, Vite 6
- React Router v6
- TanStack Query v5
- Typed API schema generated from the FastAPI `/openapi.json` via `openapi-typescript` (`src/api/schema.d.ts`)
- Custom lightweight CSS design system (`src/styles/theme.css`) with light/dark themes, responsive layout, self-hosted fonts (`Instrument Sans`, `IBM Plex Mono`), and print-friendly BDU 10-period timetable grids
- Vitest + React Testing Library for component tests

## Environment Variables
Create `web/.env.local` (or set in your shell). Defaults to `http://localhost:8000` if omitted:

```bash
VITE_API_URL=http://localhost:8000
```

## Setup & Commands

```bash
cd web
npm ci        # preferred for exact lockfile installs (or: npm install)
```

- **Start dev server**: `npm run dev` (serves on `http://localhost:5173`)
- **Run component tests**: `npm test`
- **Production build & type-check**: `npm run build`
- **Preview production build**: `npm run preview`
- **End-to-end Playwright smoke test** (requires backend Python venv with `playwright` installed):
  ```bash
  python web/e2e/smoke_timetable.py
  ```
- **Automated axe-core accessibility audit**:
  ```bash
  python web/e2e/a11y_audit.py
  ```
- **Regenerate OpenAPI types** (after updating `web/openapi.json` from the running backend's `/openapi.json`):
  ```bash
  npm run gen:api
  ```

## Routes
- `/` — Unauthenticated public campus portal landing page
- `/timetable` — Unauthenticated public read-only class timetable (published version only, by department and section, print & phone friendly)
- `/exams` — Unauthenticated public read-only exam schedule (published version only, by department and section)
- `/login` — Staff login (JWT stored in memory + `sessionStorage`)
- `/staff/home` — Authenticated role-aware staff workspace overview
- `/staff/timetable/terms` — Academic terms & workbook preview/confirm import (`timetable_officer`, `admin`)
- `/staff/timetable/generate` — Class CP-SAT generation, job polling/cancel, version list & comparison (`timetable_officer`, `admin`)
- `/staff/timetable/versions/:versionId` — BDU grid viewer, violation panel, drag-and-drop & manual move/swap, undo/redo, publish/unpublish, PDF/Excel export (`timetable_officer`, `admin`)
- `/staff/timetable/exams` — Exam schedule setup, BDU sheet validator, import, generation & exam PDF/Excel export (`timetable_officer`, `admin`)
- `/staff/timetable/settings` — Term solver settings (`timetable_officer`, `admin`)
- `/401`, `/403` — Session expiry / role permission pages

## Documented Limitations
- **Exam scheduling**: Scheduled per section; students enrolled across multiple sections are not tracked.
- **Public view**: Section-only (no public teacher view per `TODO(rule)` in `docs/decisions/0002-timetable-port-plan.md`).
