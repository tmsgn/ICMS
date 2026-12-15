# Timetable Module Progress

Branch: `feat/timetable-requirements` (branched from `main` after PR #1 merge `89cd32e`)
Last updated: 2026-12-15

## Completed Tasks
- [x] **T1**: Studied the prototype (`C:\Users\hp\Desktop\TimetableApp`) end to end and wrote `docs/decisions/0002-timetable-port-plan.md` (amended: term-wide versions/jobs per `(term_id, schedule_type)`, public view filtered by `section.department_id`, `tt_exam_sections` + `tt_exam_invigilator_links` join tables, optional unique `tt_teachers.staff_id`, removed deprecated `regen_*` keys from model, startup recovery for `running` jobs, and full prototype-to-ported engine test audit table).
- [x] **T2**: Ported the pure-Python engine (`backend/app/modules/timetable/engine/`: `keys.py`, `models.py`, `rules.py`, `solver.py`, `validator.py`, `seeding.py`, `labels.py`, `versions.py`) with zero FastAPI/SQLAlchemy/database/openpyxl imports. Copied and anonymised `sample_input_real.xlsx` (136 instructors anonymised to `Instructor 001`..`Instructor 136`) into `docs/sample_data/sample_input_real.xlsx`. Ported all pure-engine tests and real-data benchmark into `backend/tests/timetable/engine/` (0 pure-engine coverage lost).
- [x] **T6a**: Added pure manual adjust helpers (`backend/app/modules/timetable/engine/adjust.py`: `AdjustResult`, `move_session`, `swap_sessions`, `can_export`) and unit tests in `backend/tests/timetable/engine/test_manual_adjust.py` (8 tests).
- [x] **T7a**: Added pure exam scheduling engine (`backend/app/modules/timetable/engine/exam/`: `models.py`, `solver.py`, `validator.py` with 11 kinds, zero web/DB/openpyxl/reportlab imports), documented the section-level exam limitation in `backend/app/modules/timetable/README.md`, and added `backend/tests/timetable/engine/test_exam_scheduling.py` (6 tests including AST check and 30-section / 40-exam benchmark with 0 violations).
- [x] **T8a**: Ported pure render layer (`backend/app/modules/timetable/layout.py` and `backend/app/modules/timetable/export.py`, taking `ImportData` + `placements` + optional `report: ValidationReport` and returning PDF/Excel `bytes`, raising `ExportRefused` on any violation, preserving exact `3:50-4:30` time label). Ported render/layout tests (`test_export.py` 8, `test_pdf_layout.py` 16, `test_render_layer.py` 16 including real BDU PDF/Excel completeness and manual move in `Rooms` sheet).
- [x] **Module requirements & CI workflow**: Split runtime (`backend/app/modules/timetable/requirements.txt`: `ortools==9.15.6755`, `reportlab==4.5.1`, `openpyxl==3.1.5`) and test-only (`backend/app/modules/timetable/requirements-dev.txt`: `-r requirements.txt`, `pytest==8.4.2`, `pymupdf==2.2`) requirements verified via AST scan, updated `backend/app/modules/timetable/README.md` Setup section, and added `.github/workflows/timetable-tests.yml` (Python 3.13 clean install + full `pytest -q` on PRs and pushes to `main`).

## Blocked / Pending Tasks
**UNBLOCKED — `core` has landed on `feat/core-foundation` (all required interfaces verified by `tests/core/test_timetable_contract.py`).**
- [x] **T3**: Added SQLAlchemy 2.x models (`backend/app/modules/timetable/models.py`, 20 `tt_*` tables with term-wide versions/jobs, join tables, optional `tt_teachers.staff_id`, portable partial unique indexes), Alembic migration `0003_timetable_tables`, `repository.py` (round-trip loader/saver, 10-version cap protecting published versions, single-published enforcement, startup `running -> failed` recovery), and `backend/tests/timetable/test_repository.py` (5 tests).
- [x] **T4**: Ported `importer.py` and `template.py`, added core-integrated `importers.py` (`timetable_workbook`, `timetable_courses`, `timetable_teachers`, `timetable_rooms` with `allowed_roles=(timetable_officer, admin)` and non-destructive re-import), and added 32 importer tests (`test_importer.py` 28 + `test_importers_integration.py` 4).
- [ ] **T5**: API routes with permissions and background solver jobs — **READY (core auth/roles/audit landed)**.
- [ ] **T6**: Manual review and adjust (DB/API layer; pure logic done in T6a).
- [ ] **T7**: Exam schedule mode (DB/API/export layer; pure engine done in T7a).
- [ ] **T8**: BDU-style PDF and Excel exports (DB/API layer; pure renderers done in T8a).
- [ ] **T9**: Public read-only timetable.

## Tests Passing
- **184 passed, 1 skipped in 134.73s** (0 failed, 0 warnings) via `python -m pytest -q` from `backend/` (58 core tests + 126 timetable tests; 1 PostgreSQL-only test skipped because Docker daemon is not running / `TEST_DATABASE_URL` unset). Core hardening verified: constant-behavior login + DB-backed 5-attempt/15-min throttling (`429`), DB-backed preview expiry & cleanup (`410`), `.xlsx`-only + 10 MB upload limits (`400`/`413`), and per-importer `allowed_roles` (`401`/`403`/`200`).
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

## Exact Next Step
Resume at **T3**: create `backend/app/modules/timetable/models.py` (following the amended `0002-timetable-port-plan.md`), generate the timetable Alembic migration, implement `backend/app/modules/timetable/repository.py`, and add round-trip / 10-version-cap / single-published tests in `backend/tests/timetable/test_repository.py`.
