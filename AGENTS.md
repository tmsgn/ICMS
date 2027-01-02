# Rules for every teammate and every AI agent

Claude Code, Antigravity, Cursor, Copilot or anything else: read this file before changing code.

## Project
ICMS for Bahir Dar University. Three modules for three separate offices, linked only by the student ID:
- **timetable**: class and exam timetable generation (OR-Tools CP-SAT), review, publish, BDU-style PDF/Excel export, public read-only view by section.
- **dorm**: allocation of students to block/room/bed, review, publish, export file for the BDU student portal.
- **cafeteria**: CHECK-IN ONLY. No menu, payment, cafe registration, or ordering.

Students do not have accounts. Staff-only login.

## Stack (fixed; ask before changing)
- Backend: Python 3.12+, FastAPI, SQLAlchemy 2.x, Alembic, PostgreSQL, Pydantic v2.
- Solver: OR-Tools CP-SAT, in-process inside the timetable and dorm modules.
- Web dashboard: React + Vite + TypeScript.
- Cafeteria gate app: Flutter.
- Tests: pytest, run as `python -m pytest -q` from `backend/`.
- Packaging: Docker Compose. The same setup runs locally and on Render.

## Layout
```
backend/app/core/                 shared: config, db, security, roles, audit, student-id util, import framework
backend/app/modules/timetable/    timetable module
backend/app/modules/dorm/         dorm module
backend/app/modules/cafeteria/    cafeteria module
backend/alembic/                  migrations (single linear head)
backend/tests/                    tests, mirrored per module
web/                              React dashboard
gate_app/                         Flutter app for the cafeteria entrance
docs/                             team, rules, decisions, interview notes, sample data
```

## Rules
1. **Stay inside your module folder.** Each teammate (and their AI agent) edits ONLY their own module folders (`backend/app/modules/<module>/`, `backend/tests/<module>/`, `web/src/pages/<module>/`, `web/src/api/<module>.ts`, `gate_app/`, `docs/rules/<module>.md`). Do not edit another module's folder. Shared files (`backend/app/core/`, `backend/app/main.py`, `backend/alembic/env.py`, `web/src/App.tsx`, `web/src/components/Layout.tsx`, `web/src/pages/LoginPage.tsx`, `web/src/pages/ErrorPages.tsx`, `web/src/pages/LandingPage.tsx`, `AGENTS.md`, `.github/workflows/`) go in a **small, separate PR** reviewed by a teammate (see `docs/TEAM.md` for the full shared-file map).
2. **Modules never import each other.** They share only the `students` table, through `core`.
3. **Git workflow — never push or merge to `main` directly.** Pull `main` (`git checkout main && git pull --ff-only origin main`) before starting any new branch. Every change goes through a pull request reviewed by at least one teammate. Never use `git push --force`.
4. **Database changes only through Alembic migrations (one head).** Never edit the schema by hand. One migration per change. Before opening or merging a migration PR, rebase your migration's `down_revision` onto the current `main` head and run `python -m alembic heads` from `backend/` — it must report **exactly 1 head**. This is enforced automatically by `backend/tests/core/test_alembic_heads.py`.
5. **Student ID.** Canonical form is `BDU` + 7 digits, uppercase, no spaces or slashes (example `BDU1602534`). Always normalise through `core.student_id.normalise()`. Accept input with or without the `BDU` prefix, lowercase, spaces, `BDU/1602534`, and numeric Excel cells. Reject anything that does not become 7 digits. The ID does NOT encode year of study (students who repeat a year keep their ID). Year of study and section come from each office's import file.
6. **Roles** (enforced on every route and tested): `admin`, `timetable_officer`, `dorm_officer`, `cafeteria_officer`, `cafeteria_gate`, `dorm_proctor`. An officer reads and changes only their own module. `cafeteria_gate` can only run check-in. `dorm_proctor` accounts are created by the dorm officer and see only their assigned blocks. The public read-only timetable routes (`/public/timetable/*`, serving `/timetable` and `/exams`) are the only unauthenticated routes.
7. **Imports are always preview, then commit.** Upload Excel, show a row-by-row report (errors, duplicates, changed values), the user confirms, then it saves. Re-import updates and adds but never deletes unless the officer explicitly chooses. Every import is logged (who, when, file, counts).
8. **Audit log** for login, import commit, publish, allocate, and check-in override.
9. **No invented rules.** If a business rule is not in `docs/rules/<module>.md`, do not guess. Add a marked `TODO(rule)` and a configurable setting with a safe default, and tell the human/office.
10. **Cafeteria scope is fixed: CHECK-IN ONLY.** No menu, payment, cafe registration, or ordering.
11. **No real student or staff data in the repo.** Never commit real student lists, real student IDs, real names, or real `.xlsx`/`.pdf` exports from university offices. Use synthetic or fully anonymized fixtures only.
12. **Tests with every feature.** Unit tests for rules, API tests for every route including permission failures, one end-to-end test per module. The full suite must pass before you say a task is done.
13. **Small steps.** Finish one task, run the full suite, report what changed, what was tested, and what was NOT tested. Do not start the next task unasked.
14. **Secrets only in environment variables.** Never commit `.env`. Keep `.env.example` updated.
15. **Report honestly.** If something is unfinished or partly tested, say so.

## Reuse from the timetable prototype
The standalone prototype (FastAPI + CP-SAT, 214 passing tests) is the source for `modules/timetable`: engine, validator (18 rule kinds), versions/regenerate, manual adjust, exam mode, BDU PDF/Excel export. Replace its single-user in-memory session with database-backed data and keep its tests passing.
