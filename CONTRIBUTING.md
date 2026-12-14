# Contributing

## Branches
- `main` is always working. Nobody pushes to it directly.
- One branch per task: `feat/<module>-<short-name>`, `fix/<module>-<short-name>`, `docs/<short-name>`.
  Examples: `feat/core-student-id`, `feat/timetable-import`, `fix/dorm-capacity-check`.
- Keep branches short (days, not weeks). Pull `main` into your branch often.

## Commits
Format: `type(scope): short message`
- types: `feat`, `fix`, `test`, `docs`, `refactor`, `chore`
- scope: `core`, `timetable`, `dorm`, `cafeteria`, `web`, `gate`, `docs`
- Example: `feat(core): add student id normaliser`
- One logical change per commit. Do not commit generated files, `.env`, `.venv`, or large binaries.

## Pull requests
- Every change goes through a PR into `main`, reviewed by at least one other teammate.
- Fill in the PR template. Say what you tested and what you did not.
- Tests must pass (`python -m pytest -q` in `backend/`) before you ask for review.
- Squash-merge. Delete the branch after merging.
- Changes in `backend/app/core/`, migrations, or `AGENTS.md` need a review from a teammate who does not own that change.

## Working with AI agents
- Give the agent `AGENTS.md` and tell it which module folder it owns.
- Review every line the agent writes before you commit. You are responsible for it.
- Never let an agent change files outside your module without asking the owner.
- If an agent invents a business rule, remove it and put the question in `docs/rules/` or ask the office.

## Migrations
- Create with Alembic only. Never edit an already merged migration.
- If two PRs both add a migration, the second one rebases and renumbers.

## Decisions
Write significant decisions as a short file in `docs/decisions/` (number, date, decision, reason).
