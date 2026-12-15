# Timetable Module Progress

Branch: `feat/timetable-module`
Last updated: 2026-12-15

## Completed Tasks
- [x] **T1**: Studied the prototype (`C:\Users\hp\Desktop\TimetableApp`) end to end and wrote `docs/decisions/0002-timetable-port-plan.md` (file map, DB schema, 18 validator kinds, all solver settings keys, test mapping, open questions).
- [x] **T2**: Ported the pure-Python engine (`backend/app/modules/timetable/engine/`: `keys.py`, `models.py`, `rules.py`, `solver.py`, `validator.py`, `seeding.py`, `labels.py`, `versions.py`) with zero FastAPI/SQLAlchemy/database/openpyxl imports. Copied and anonymised `sample_input_real.xlsx` (136 instructors anonymised to `Instructor 001`..`Instructor 136`) into `docs/sample_data/sample_input_real.xlsx`. Ported engine tests and real-data benchmark into `backend/tests/timetable/engine/`.

## Blocked / Pending Tasks
- [ ] **T3**: Database models, Alembic migration, and `repository.py` — **STOPPED HERE: waiting on `backend/app/core/` (DB `Base`, session factory/dependency, Alembic `env.py`)**.
- [ ] **T4**: Excel imports using `core` preview-then-commit framework — waiting on `core` import framework.
- [ ] **T5**: API routes with permissions and background solver jobs — waiting on `core` auth/roles/audit log.
- [ ] **T6**: Manual review and adjust.
- [ ] **T7**: Exam schedule mode.
- [ ] **T8**: BDU-style PDF and Excel exports.
- [ ] **T9**: Public read-only timetable.

## Tests Passing
- **58 passed in 39.84s** (0 failed, 0 skipped, 0 deselected) via `python -m pytest -q` from `backend/` (using `C:\Users\hp\Desktop\TimetableApp\.venv\Scripts\python.exe`, Python 3.13.13, OR-Tools 9.15.6755).
  - `tests/timetable/engine/test_solver_validator.py` (21 tests: 18-kind check, tiny solve, infeasibility diagnostics, deliberately broken timetables across all core violation kinds)
  - `tests/timetable/engine/test_band_mode.py` (6 tests: allowed lengths, band alignment, band solver, `band` validator kind, `lec_tut`)
  - `tests/timetable/engine/test_start_early.py` (3 tests: `w_start` soft preference, leading-empty metrics)
  - `tests/timetable/engine/test_lab_half_day.py` (9 tests: `one_lab_per_half_day` hard constraint, `lab_mix` validator kind, infeasibility naming section)
  - `tests/timetable/engine/test_pairs_and_home_room.py` (8 tests: `pair_key` hard rule, `pair` validator kind, soft `home_room`, `w_afternoon` preference)
  - `tests/timetable/engine/test_versions_and_seeding.py` (8 tests: AST isolation check, seed helpers, honest version display, duplicate detection, max-10 eviction, cancellation)
  - `tests/timetable/engine/test_real_sample_solve.py` (3 tests: real BDU dimensions 386 sessions / 30 sections / 136 teachers / 39 rooms, 0 violations after solve, deliberately broken real timetable caught by validator)

## What Was NOT Tested
- Database models, Alembic migrations, repository round-trip, max-10 DB cap, single-published DB constraint (T3 — blocked on `core`).
- Excel importer preview/commit and re-import semantics (T4 — blocked on `core`).
- FastAPI routes, background job polling, RBAC 401/403, audit log (T5 — blocked on `core`).
- Manual move/swap API, exam schedule mode, PDF/Excel exports, public read-only API (T6–T9).

## `core` Interfaces Needed to Unblock T3 (and T4–T5)
`backend/app/core/` and `backend/alembic/` currently contain only `.gitkeep`.
1. **For T3 (immediate blocker)**:
   - `app.core.db.Base` (`DeclarativeBase` subclass)
   - `app.core.db.SessionLocal` / `get_db() -> Generator[Session, None, None]` (or async equivalent — confirm sync vs async SQLAlchemy 2.x)
   - `backend/alembic/env.py` + `alembic.ini` configured to discover module metadata / `Base.metadata`
   - `app.core.config.settings` (with `DATABASE_URL` and any solver timeout/env settings)
2. **For T4**:
   - `app.core.imports` preview-then-commit framework (upload -> row-by-row preview report -> confirm commit -> `import_batches` table / FK id + logging who, when, file, counts)
3. **For T5**:
   - `app.core.security` / `app.core.roles`: `require_roles(*roles: str)` FastAPI dependency returning authenticated `CurrentUser` (with `id`, `role`, `username`/`email`), enforcing 401 anonymous and 403 wrong role
   - `app.core.audit.log_audit(db, *, actor_id, action, entity_type, entity_id, details=None)` for import commit, publish, unpublish, etc.

## Open Questions & `TODO(rule)`
- `TODO(rule)`: Confirm fixed 10-period day (2+3 morning + lunch + 2+3 afternoon) with BDU timetable office (`docs/rules/timetable.md`).
- `TODO(rule)`: Confirm real lab room inventory and projector availability (`docs/rules/timetable.md`).
- `TODO(rule)`: Confirm whether public read-only timetable (T9) is section-only or also allows teacher view (default: section-only).
- `TODO(rule)`: Confirm whether timetable versions are published faculty-wide (`department_id=NULL`) or per department.

## Exact Next Step
Once Stage 0 lands `backend/app/core/` (`Base`, `get_db`/`SessionLocal`, `alembic/` setup), resume at **T3**: create `backend/app/modules/timetable/models.py`, generate the timetable Alembic migration, implement `backend/app/modules/timetable/repository.py`, and add round-trip / 10-version-cap / single-published tests in `backend/tests/timetable/test_repository.py`.
