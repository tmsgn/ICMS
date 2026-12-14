# ICMS: Integrated Campus Management System

Final-year project, Faculty of Computing, Bahir Dar University (BDU).
Team: Estifanos Besfat, Temesgen Tarekegn, Yosef Melaku. Advisor: Eline Abebe.

Three modules used by three different offices, linked only by the student ID:

| Module | Office | What it does |
|---|---|---|
| timetable | Department / registrar | Generates, reviews and publishes class and exam timetables (OR-Tools CP-SAT) |
| dorm | Dormitory office | Allocates students to block / room / bed and exports the result for the BDU student portal |
| cafeteria | Cafeteria office + entrance staff | Check-in only. No menu, payment, registration or ordering |

Staff-only login. Students use the existing BDU portal and have no accounts here.
The only public screen is the read-only timetable by section.

## Stack
FastAPI, SQLAlchemy 2, Alembic, PostgreSQL, OR-Tools. React + Vite + TypeScript dashboard. Flutter cafeteria gate app. Docker Compose.

## Read before you write code
1. `AGENTS.md`: the rules every teammate and every AI agent must follow
2. `CONTRIBUTING.md`: branches, commits, pull requests
3. `docs/TEAM.md`: who owns what
4. `docs/rules/`: confirmed business rules per module

## Quick start (fill in as Stage 0 lands)
```
cp .env.example .env
docker compose up
python -m pytest -q      # from backend/
```

## Status
See `docs/TEAM.md` for the stage checklist.
