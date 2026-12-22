# Contributing

## Branches
- `main` is always working. **Never push or merge to `main` directly.**
- Pull `main` before starting every new branch:
  ```bash
  git checkout main
  git pull --ff-only origin main
  git checkout -b feat/<module>-<short-name>
  ```
- One branch per task: `feat/<module>-<short-name>`, `fix/<module>-<short-name>`, `docs/<short-name>`, `chore/<short-name>`.
  Examples: `feat/core-student-id`, `feat/dorm-allocation`, `fix/cafeteria-gate-duplicate`.
- Keep branches short (days, not weeks). Pull/rebase `main` into your branch often.
- Never use `git push --force`.

## Module boundaries & shared files
- Each person (and their AI agent) edits **only their own module folders**. Do not edit another module's folder.
- Any change to shared files (`backend/app/core/`, `backend/app/main.py`, `backend/alembic/env.py`, `web/src/App.tsx`, `web/src/components/Layout.tsx`, `web/src/pages/LoginPage.tsx`, `web/src/pages/ErrorPages.tsx`, `web/src/pages/LandingPage.tsx`, `AGENTS.md`, `.github/workflows/`) must be opened as a **small, separate PR** reviewed by a teammate.
- See `docs/TEAM.md` for the full shared-file map and conflict-avoidance rules for `dorm` and `cafeteria`.

## Commits
Format: `type(scope): short message`
- types: `feat`, `fix`, `test`, `docs`, `refactor`, `chore`
- scope: `core`, `timetable`, `dorm`, `cafeteria`, `web`, `gate`, `docs`, `team`, `ci`
- Example: `feat(core): add student id normaliser`
- One logical change per commit. Do not commit generated files, `.env`, `.venv`, or large binaries.

## Pull requests
- **Every change goes through a PR into `main`, reviewed by at least one teammate.**
- Fill in `.github/pull_request_template.md`. Say what you tested and what you did not.
- Pre-PR checks:
  - Backend: `python -m pytest -q` from `backend/` must pass (including `tests/core/test_alembic_heads.py`).
  - Web (when touching `web/`): `npm test` and `npm run build` from `web/` must pass.
- Squash-merge. Delete the branch after merging.
- Changes in `backend/app/core/`, migrations, shared wiring files, or `AGENTS.md` need review from a teammate who does not own that change.

## Data, scope & AI-agent guardrails
- Give every AI agent `AGENTS.md` and tell it which module folder it owns.
- Review every line the agent writes before you commit. You are responsible for it.
- Never let an agent change files outside your module without asking the owner.
- **No real student or staff data in the repo.** Never commit real names, real student IDs, real `.xlsx`/`.pdf` exports, or secrets. Use synthetic/anonymized fixtures only.
- **Cafeteria is CHECK-IN ONLY.** No menu, payment, cafe registration, or ordering.
- **Never invent business rules.** If a rule is not confirmed in `docs/rules/<module>.md`, mark `TODO(rule)` with a configurable safe default and ask the office/human.

## Migrations (one Alembic head)
- Create migrations with Alembic only. Never edit an already-merged migration.
- Only **one Alembic head** is allowed on `main`.
- Before opening or merging a PR that adds a migration:
  1. Fetch and pull `main` (`git fetch origin && git checkout main && git pull --ff-only origin main`).
  2. Rebase your branch onto `main`. If another migration merged ahead of yours, update your migration's `down_revision` (and filename prefix if needed) to point to the latest head on `main`.
  3. From `backend/`, verify:
     ```bash
     python -m alembic heads
     python -m pytest tests/core/test_alembic_heads.py -q
     ```
     `alembic heads` must print **exactly one** line.

## Decisions
Write significant decisions as a short file in `docs/decisions/` (number, date, decision, reason).
