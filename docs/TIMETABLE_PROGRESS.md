# Timetable Module Progress

Branch: `feat/timetable-module`
Last updated: 2026-12-15

## Completed Tasks
- [x] **T1**: Studied the prototype (`C:\Users\hp\Desktop\TimetableApp`) end to end and wrote `docs/decisions/0002-timetable-port-plan.md` (file map, DB schema, 18 validator kinds, all solver settings keys, test mapping, open questions).

## Pending Tasks
- [ ] **T2**: Port the engine as pure Python into `backend/app/modules/timetable/engine/` and port engine tests + real-data benchmark into `backend/tests/timetable/engine/`.
- [ ] **T3**: Database models, Alembic migration, and `repository.py` — **BLOCKED on `core` (DB session, `Base`, Alembic setup)**.
- [ ] **T4**: Excel imports using `core` preview-then-commit framework — **BLOCKED on `core` import framework**.
- [ ] **T5**: API routes with permissions and background solver jobs — **BLOCKED on `core` auth/roles/audit**.
- [ ] **T6**: Manual review and adjust.
- [ ] **T7**: Exam schedule mode.
- [ ] **T8**: BDU-style PDF and Excel exports.
- [ ] **T9**: Public read-only timetable.

## Tests Passing
- Not yet run (T1 is documentation-only; no code added yet).

## What Was NOT Tested
- No timetable code exists in `backend/` yet (will be added and tested in T2).

## Open Questions & `TODO(rule)`
- Confirm 10-period day (2+3 morning + lunch + 2+3 afternoon) with BDU timetable office.
- Confirm real lab room inventory and projector availability.
- Confirm whether public read-only timetable should expose only section views or also teacher views (default: section only).
- Confirm whether timetable versions are published faculty-wide (`department_id=NULL`) or per department.

## Exact Next Step
Proceed to **T2**: port the pure-Python engine (`models.py`, `keys.py`, `rules.py`, `solver.py`, `validator.py`, `seeding.py`, `labels.py`, `versions.py`) into `backend/app/modules/timetable/engine/`, anonymise and copy sample workbook(s) into `docs/sample_data/`, port the engine tests into `backend/tests/timetable/engine/`, run `python -m pytest -q` from `backend/`, and verify the 30-section / 386-session real-data benchmark gives 0 violations.
