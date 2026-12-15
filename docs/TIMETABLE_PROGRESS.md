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
- [ ] **T3**: Database models, Alembic migration, and `repository.py` — **STOPPED HERE: waiting on `backend/app/core/` (DB `Base`, session factory/dependency, Alembic `env.py`)**.
- [ ] **T4**: Excel imports using `core` preview-then-commit framework — waiting on `core` import framework.
- [ ] **T5**: API routes with permissions and background solver jobs — waiting on `core` auth/roles/audit log.
- [ ] **T6**: Manual review and adjust.
- [ ] **T7**: Exam schedule mode.
- [ ] **T8**: BDU-style PDF and Excel exports.
- [ ] **T9**: Public read-only timetable.

## Tests Passing
- **126 passed in 128.45s** (0 failed, 0 skipped, 0 deselected) via `python -m pytest -q` from `backend/` using the existing project venv (`C:\Users\hp\Desktop\TimetableApp\.venv\Scripts\python.exe`, Python 3.13.13). `.github/workflows/timetable-tests.yml` validated with PyYAML and proves the clean install on GitHub Actions.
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
`backend/app/core/` and `backend/alembic/` currently contain only `.gitkeep`.
1. **For T3 (immediate blocker)**:
   - `app.core.db.Base` (`DeclarativeBase` subclass)
   - `app.core.db.SessionLocal` / `get_db() -> Generator[Session, None, None]` (confirm sync vs async SQLAlchemy 2.x)
   - `backend/alembic/env.py` + `alembic.ini` configured to discover `Base.metadata`
   - `app.core.config.settings` (with `DATABASE_URL` and solver timeout env settings)
2. **For T4**:
   - `app.core.imports` preview-then-commit framework (upload -> row-by-row preview report -> confirm commit -> `import_batches` table / FK id + logging who, when, file, counts)
3. **For T5**:
   - `app.core.security` / `app.core.roles`: `require_roles(*roles: str)` FastAPI dependency returning authenticated `CurrentUser` (`id`, `role`, `username`/`email`), enforcing 401 anonymous and 403 wrong role
   - `app.core.audit.log_audit(db, *, actor_id, action, entity_type, entity_id, details=None)` for import commit, publish, unpublish, etc.

## Open Questions & `TODO(rule)`
- `TODO(rule)`: Confirm fixed 10-period day (2+3 morning + lunch + 2+3 afternoon) with BDU timetable office (`docs/rules/timetable.md`).
- `TODO(rule)`: Confirm real lab room inventory and projector availability (`docs/rules/timetable.md`).
- `TODO(rule)`: Confirm whether public read-only timetable (T9) is section-only or also allows teacher view (default: section-only).

## Exact Next Step
Once Stage 0 lands `backend/app/core/` (`Base`, `get_db`/`SessionLocal`, `alembic/` setup), resume at **T3**: create `backend/app/modules/timetable/models.py` (following the amended `0002-timetable-port-plan.md`), generate the timetable Alembic migration, implement `backend/app/modules/timetable/repository.py`, and add round-trip / 10-version-cap / single-published tests in `backend/tests/timetable/test_repository.py`.
