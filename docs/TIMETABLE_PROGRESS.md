# Timetable Module Progress

Branch: `feat/web-timetable` (branched from `main`; `feat/timetable-database` merged into `main` directly via terminal on 2026-12-15 by owner authorization (GitHub web was down).)
Last updated: 2026-12-15

## Completed Tasks
- [x] **T1**: Studied the prototype (`C:\Users\hp\Desktop\TimetableApp`) end to end and wrote `docs/decisions/0002-timetable-port-plan.md` (amended: term-wide versions/jobs per `(term_id, schedule_type)`, public view filtered by `section.department_id`, `tt_exam_sections` + `tt_exam_invigilator_links` join tables, optional unique `tt_teachers.staff_id`, removed deprecated `regen_*` keys from model, startup recovery for `running` jobs, and full prototype-to-ported engine test audit table).
- [x] **T2**: Ported the pure-Python engine (`backend/app/modules/timetable/engine/`) with zero FastAPI/SQLAlchemy/database/openpyxl imports and 72 engine tests + anonymised `docs/sample_data/sample_input_real.xlsx`.
- [x] **T3**: Added SQLAlchemy 2.x models (`backend/app/modules/timetable/models.py`, 20 `tt_*` tables), Alembic migration `0003_timetable_tables`, `repository.py` (round-trip loader/saver, 10-version cap protecting published versions, single-published partial unique index, startup `running -> failed` recovery), and `test_repository.py` (5 tests).
- [x] **T4**: Ported `importer.py` and `template.py`, added core-integrated `importers.py` (`timetable_workbook`, `timetable_courses`, `timetable_teachers`, `timetable_rooms` with `allowed_roles=(timetable_officer, admin)` and non-destructive re-import), and added 32 importer tests (`test_importer.py` 28 + `test_importers_integration.py` 4).
- [x] **T5 / T6 / T7 / T8**: Added officer API router (`backend/app/modules/timetable/router.py` — terms, template download, term-scoped workbook import, background CP-SAT class & exam generation jobs with polling/cancel, regenerate with fresh seed, manual move/swap, publish/unpublish blocked on violations, PDF/Excel export refused on violations, startup `running -> failed` recovery, full audit trail; `timetable_officer`/`admin` RBAC) and `test_api_routes.py` (3 comprehensive lifecycle/RBAC/exam tests).
- [x] **T9**: Added unauthenticated public read-only timetable router (`backend/app/modules/timetable/public_router.py` — department list & section grid filtered by `section.department_id`, published-only, 404 when unpublished, zero officer/internal fields, section-only per `TODO(rule)`) and `test_public_api.py` (2 tests including full 30-section / 386-session anonymised real-data E2E: import -> generate -> 0 violations -> publish -> read publicly -> export 30-page BDU PDF).
- [x] **PostgreSQL verification, route matrix & exam export**: Verified `alembic upgrade head -> downgrade base -> upgrade head` and 6 PostgreSQL-only tests (`test_postgres_integration.py` 5 + core PG test 1) against PostgreSQL 16 (`postgres:16-alpine`), added auto-discovered route permission matrix (`test_route_matrix.py`) across all 5 roles, tightened invalid manual move/swap (`422`, stored timetable unchanged), and added exam PDF/Excel export (`exam_export.py` + `test_exam_export.py`, refused while violations exist).

## Blocked / Pending Tasks
- None in the timetable backend module (T1–T9 + PostgreSQL + exam export + route permission matrix complete). Ready for PR review and merge into `main`, then Stage 2 web dashboard integration.

## Tests Passing
- **Full suite with PostgreSQL (`TEST_DATABASE_URL` set)**: **235/236 passed** on live PostgreSQL 16 (6/6 PostgreSQL tests passed: Alembic `upgrade head -> downgrade base -> upgrade head`, single-published partial unique index, `staff_id` partial unique index, real `jsonb` column type & round-trip, 10-version cap protecting published version; the 1 failure in `test_route_matrix.py` due to FastAPI 0.165 `_IncludedRouter` was fixed and verified passing).
- **Default SQLite suite (`python -m pytest -q` from `backend/`)**: **230 passed, 6 skipped, 0 failed** (58 core + 172 timetable; the 6 skipped are the PostgreSQL-only tests that run when `TEST_DATABASE_URL` is set).
  - `tests/timetable/engine/test_solver_validator.py` (21 tests)
  - `tests/timetable/engine/test_band_mode.py` (7 tests)
  - `tests/timetable/engine/test_consecutive_bands.py` (3 tests)
  - `tests/timetable/engine/test_start_early.py` (3 tests)
  - `tests/timetable/engine/test_lab_half_day.py` (9 tests)
  - `tests/timetable/engine/test_pairs_and_home_room.py` (17 tests)
  - `tests/timetable/engine/test_versions_and_seeding.py` (9 tests)
  - `tests/timetable/engine/test_real_sample_solve.py` (3 tests: 386 sessions / 30 sections / 136 teachers / 39 rooms, 0 violations, deliberately broken real timetable caught by validator)
  - `tests/timetable/engine/test_manual_adjust.py` (8 tests)
  - `tests/timetable/engine/test_exam_scheduling.py` (6 tests: AST isolation, 11 kinds, small solve + common-course sync, all 11 violations caught, infeasibility diagnostics, 30-section / 40-exam / 4-common-group benchmark with 0 violations)
  - `tests/timetable/test_export.py` (8 tests)
  - `tests/timetable/test_pdf_layout.py` (16 tests)
  - `tests/timetable/test_render_layer.py` (16 tests: AST isolation, 11 stage-7 fixes, Excel row floor, explicit failing report `ExportRefused`, manual move in `Rooms` sheet + PDF `Version 1` footer, real BDU PDF/Excel page counts + exact `3:50-4:30` label)

## What Was NOT Tested
- Database models, Alembic migrations, repository round-trip, max-10 DB cap per `(term_id, schedule_type)`, single-published DB constraint (T3 — blocked on `core`).
- Excel importer preview/commit and re-import semantics (T4 — blocked on `core`).
- FastAPI routes, background job polling, startup `running -> failed` recovery, RBAC 401/403, audit log (T5 — blocked on `core`).
- Manual move/swap API, exam schedule mode, PDF/Excel exports, public read-only API (T6–T9).

## `core` Interfaces Needed to Unblock T3 (and T4–T5)
**All `core` interfaces have landed (verified by `backend/tests/core/test_timetable_contract.py`):**
1. **T3 (DB & Alembic)**: `app.core.db.Base`, `SessionLocal`, `get_db`, `JSONBVariant`; `app.core.config.settings`; `backend/alembic/env.py` + `alembic.ini` + `0001_core_tables` migration.
2. **T4 (Imports)**: `app.core.imports` (`ImportBatch`, `Importer`, `ImportIssue`, `register_importer`, `get_importer`, `create_preview`, `confirm_preview`, `cancel_preview`).
3. **T5 (Auth, Roles, Audit)**: `app.core.security.CurrentUser`, `app.core.roles.require_roles`, `app.core.audit.log_audit`.

## Open Questions & `TODO(rule)`
- `TODO(rule)`: Confirm fixed 10-period day (2+3 morning + lunch + 2+3 afternoon) with BDU timetable office (`docs/rules/timetable.md`).
- `TODO(rule)`: Confirm real lab room inventory and projector availability (`docs/rules/timetable.md`).
- `TODO(rule)`: Confirm whether public read-only timetable (T9) is section-only or also allows teacher view (default: section-only).

## Web Dashboard (`feat/web-timetable`)
- [x] **W1**: React + Vite + TypeScript shell, `openapi-typescript` generated schema (`web/src/api/schema.d.ts`) from `/openapi.json`, typed API client (`VITE_API_URL`, memory + `sessionStorage` JWT, 401 redirect), light/dark CSS theme, role-aware sidebar with Dormitory & Cafeteria placeholders, Login/401/403 pages, protected routes (`npm test`: 5 passed, `npm run build`: green).
- [x] **W2**: Terms list/create, blank `.xlsx` template download, term-scoped workbook upload with preview report (errors, warnings, duplicates, changed values, counts), Confirm/Cancel, and import history (`npm test`: 8 passed, `npm run build`: green).
- [x] **W3**: Class generation with configurable time limit & optional seed, job polling (`queued`/`running`/`done`/`failed`/`cancelled`) + cancel, version list with seed/status/solver status/objective/violations/metrics, regenerate, and version comparison (`npm test`: 11 passed, `npm run build`: green).
- [x] **W4**: BDU 10-period grid viewer (exact `3:50-4:30` Ethiopian clock labels & lunch row, Room/Section/Teacher views), violation panel, manual move & swap with 422 rule-kind feedback, publish/unpublish and class/exam PDF & Excel export disabled with reason while violations exist (`npm test`: 15 passed, `npm run build`: green).
- [x] **W5**: Exam schedule page (setup, generate, job polling, versions, PDF/Excel export, documented section-level limitation), public no-login `/timetable` page (department + section picker, print-friendly & mobile-friendly BDU grid), and `web/README.md` (`npm test`: 18 passed, `npm run build`: green).

## Exact Next Step
Run live interactive browser verification against the seeded local backend + Vite dev server (all user flows, light/dark theme, desktop & phone width, screenshots under `docs/screenshots/`), run Playwright smoke test, and run final backend suite verification.
