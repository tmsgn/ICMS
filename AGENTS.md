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
backend/alembic/                  migrations
backend/tests/                    tests, mirrored per module
web/                              React dashboard
gate_app/                         Flutter app for the cafeteria entrance
docs/                             team, rules, decisions, interview notes, sample data
```

## Rules
1. **Stay inside your module folder.** Do not edit another module's folder. Changes in `core/` need a note in the PR and a review from a second teammate.
2. **Modules never import each other.** They share only the `students` table, through `core`.
3. **Database changes only through Alembic migrations.** Never edit the schema by hand. One migration per change. If two PRs add migrations, the second one rebases and renumbers before merging.
4. **Student ID.** Canonical form is `BDU` + 7 digits, uppercase, no spaces or slashes (example `BDU1602534`). Always normalise through `core.student_id.normalise()`. Accept input with or without the `BDU` prefix, lowercase, spaces, `BDU/1602534`, and numeric Excel cells. Reject anything that does not become 7 digits. The ID does NOT encode year of study (students who repeat a year keep their ID). Year of study and section come from each office's import file.
5. **Roles** (enforced on every route and tested): `admin`, `timetable_officer`, `dorm_officer`, `cafeteria_officer`, `cafeteria_gate`. An officer reads and changes only their own module. `cafeteria_gate` can only run check-in. The public read-only timetable is the only unauthenticated route.
6. **Imports are always preview, then commit.** Upload Excel, show a row-by-row report (errors, duplicates, changed values), the user confirms, then it saves. Re-import updates and adds but never deletes unless the officer explicitly chooses. Every import is logged (who, when, file, counts).
7. **Audit log** for login, import commit, publish, allocate, and check-in override.
8. **No invented rules.** If a business rule is not in `docs/rules/<module>.md`, do not guess. Add a marked `TODO(rule)` and a configurable setting with a safe default, and tell the human.
9. **Tests with every feature.** Unit tests for rules, API tests for every route including permission failures, one end-to-end test per module. The full suite must pass before you say a task is done.
10. **Small steps.** Finish one task, run the full suite, report what changed, what was tested, and what was NOT tested. Do not start the next task unasked.
11. **Secrets only in environment variables.** Never commit `.env`. Keep `.env.example` updated.
12. **Report honestly.** If something is unfinished or partly tested, say so.

## Reuse from the timetable prototype
The standalone prototype (FastAPI + CP-SAT, 214 passing tests) is the source for `modules/timetable`: engine, validator (18 rule kinds), versions/regenerate, manual adjust, exam mode, BDU PDF/Excel export. Replace its single-user in-memory session with database-backed data and keep its tests passing.
