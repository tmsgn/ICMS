# ICMS Backend

FastAPI + SQLAlchemy 2.x + Alembic + OR-Tools CP-SAT backend for Bahir Dar University ICMS.
See `../AGENTS.md` for module boundaries and rules.

## Setup (Local SQLite)

From `backend/`:

```powershell
# PowerShell
python -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -r requirements-dev.txt
```

```bash
# bash / zsh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-dev.txt
```

Use `requirements.txt` for production runtime only and `requirements-dev.txt` for local development and tests.

## Database & Environment

- By default, `app.core.config.Settings` reads `.env` from the current working directory (`backend/`) and falls back to `sqlite:///./icms.db` when `DATABASE_URL` is unset.
- Do **not** copy the repo-root Docker `.env.example` straight into `backend/.env` unless you replace the Docker hostname `db` with `localhost` (or `sqlite:///./icms.db`).
- For PostgreSQL locally, set `DATABASE_URL=postgresql+psycopg://icms:<password>@localhost:5432/icms`.

## Migrate & Seed

From `backend/`:

```bash
python -m alembic upgrade head
python -m alembic heads          # must report exactly 1 head
python -m app.core.seed          # creates 1 staff user per role; prints one-time passwords
```

`app.core.seed` reads optional `SEED_PASSWORD_<ROLE_UPPER>` environment variables (e.g., `SEED_PASSWORD_ADMIN`). When unset, it generates strong one-time random passwords and prints them once.

## Run

```bash
python -m uvicorn app.main:app --reload --port 8000
```

Health check: `GET http://localhost:8000/health` → `{"status":"ok"}`.
Interactive API docs: `http://localhost:8000/docs`.

## Tests

From `backend/`:

```bash
python -m pytest -q
```

- PostgreSQL-only integration tests skip automatically unless `TEST_DATABASE_URL` is set to a running PostgreSQL database (for example, `postgresql+psycopg://icms:pass@localhost:5432/icms`).
- `tests/core/test_alembic_heads.py` fails if more than one Alembic migration head exists.
