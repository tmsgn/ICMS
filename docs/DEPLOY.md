# ICMS Deployment Checklist

## 1. Local Docker Compose
1. Copy the environment template before starting Compose (`docker-compose.yml` requires `.env` via `env_file: - .env`):
   ```bash
   cp .env.example .env
   ```
   ```powershell
   Copy-Item .env.example .env
   ```
   Never commit `.env`. Replace placeholder `POSTGRES_PASSWORD` and `JWT_SECRET` values for shared environments.
2. Build and start PostgreSQL + FastAPI:
   ```bash
   docker compose up --build -d
   docker compose ps
   ```
   Both `db` and `api` should reach `healthy` (`api` checks `/health`; container startup automatically runs `alembic upgrade head`).
3. Verify health and seed initial staff accounts once:
   ```bash
   curl http://localhost:8000/health
   docker compose exec api python -m app.core.seed
   ```
4. Tear down cleanly (add `-v` only if you want to wipe `pgdata`):
   ```bash
   docker compose down
   ```

## 2. Backend on Render (FastAPI + Managed PostgreSQL)
- **Service type:** Web Service using Docker (`Root Directory`: `backend`, `Dockerfile Path`: `Dockerfile`).
- **Startup & healthcheck:** `Dockerfile` runs `alembic upgrade head` automatically and binds `uvicorn` to `${PORT:-8000}`. Set Render **Health Check Path** to `/health`.
- **Database URL driver prefix (required):** `backend/requirements.txt` installs `psycopg` v3 (`psycopg[binary]`) and `app/core/db.py` uses `DATABASE_URL` verbatim. Replace Render's `postgres://` or `postgresql://` scheme with `postgresql+psycopg://` (for example `postgresql+psycopg://user:pass@host:5432/dbname`).
- **Required environment variables:**
  - `DATABASE_URL`: `postgresql+psycopg://...` (from Render Internal Database URL)
  - `ENVIRONMENT`: `production` (enforces non-placeholder `JWT_SECRET` >= 16 chars in `app/core/config.py`)
  - `JWT_SECRET`: strong random string (`>= 32` chars recommended)
  - `CORS_ORIGINS`: exact deployed frontend origin(s), comma-separated, no trailing slash (e.g. `https://<app>.vercel.app`)
  - `SOLVER_TIME_LIMIT_SECONDS`: `120` (default; consider `60`–`90` on constrained instances)
  - Optional defaults: `JWT_EXPIRE_MINUTES=480`, `MAX_UPLOAD_BYTES=10485760`, `IMPORT_PREVIEW_TTL_MINUTES=60`, `LOGIN_MAX_ATTEMPTS=5`, `LOGIN_WINDOW_MINUTES=15`.
- **Single-worker requirement:** Keep `uvicorn` on 1 worker (the `Dockerfile` default; do NOT set `WEB_CONCURRENCY > 1` or `--workers > 1`). Timetable solver jobs run in background threads and `POST /timetable/jobs/{job_id}/cancel` relies on in-process `_CANCEL_EVENTS`. On process restart, FastAPI lifespan marks leftover `running` jobs as `failed`.
- **Initial staff seeding (no default passwords):** In Render Shell, set strong non-default values for `SEED_PASSWORD_ADMIN`, `SEED_PASSWORD_TIMETABLE_OFFICER`, `SEED_PASSWORD_DORM_OFFICER`, `SEED_PASSWORD_CAFETERIA_OFFICER`, and `SEED_PASSWORD_CAFETERIA_GATE` (or leave unset so `seed.py` generates strong one-time random passwords and prints them once), run `python -m app.core.seed`, save the credentials securely, and remove temporary `SEED_PASSWORD_*` variables afterward.

### Render Free-Tier Constraints to Watch
- **Idle spin-down:** Free web services sleep after ~15 min of inactivity (~30–60 s cold start) and restarts interrupt any active solver job (marked `failed` on startup).
- **Ephemeral disk:** Local disk resets on deploy/restart — always use Managed PostgreSQL, never SQLite.
- **CPU/RAM ceiling (512 MB RAM / shared 0.1 CPU):** OR-Tools CP-SAT on the 386-session workload will solve more slowly and can pressure the 512 MB RAM limit; upgrade to a paid tier if OOM kills occur.
- **30-day DB expiry:** Render free PostgreSQL instances expire after 30 days.

## 3. Frontend on Vercel (`web/`)
- **Project settings:** Root Directory `web`, Framework Preset `Vite`, Build Command `npm run build`, Output Directory `dist`.
- **Environment variable:** Set `VITE_API_URL` to your Render HTTPS URL (no trailing slash). Vite bakes `VITE_API_URL` at build time, so redeploy after changing it.
- **SPA fallback routing:** `web/vercel.json` rewrites non-asset routes to `/index.html` so direct hits and browser refreshes on `/timetable`, `/login`, or `/staff/timetable/terms` do not 404.
- **CORS alignment:** Confirm the exact Vercel domain matches Render's `CORS_ORIGINS`.

## 4. Pre-Deploy Sanity Check
- Confirm `git ls-files` contains no `.env` or tracked credentials.
- Hit `GET /health` -> `200 {"status":"ok"}`.
- Reload `/timetable` directly in the browser (no 404) and verify staff login works over HTTPS.
