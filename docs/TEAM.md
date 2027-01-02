# Team and ownership

Fill this in together. One owner per area. The owner reviews changes to it and answers questions about it.

| Area | Owner | GitHub |
|---|---|---|
| core (auth, roles, student id, import framework) | TBD | |
| timetable module | TBD | |
| dorm module | Estifanos Besfat | |
| cafeteria module | TBD | |
| web dashboard | TBD | |
| gate app (Flutter) | TBD | |
| deployment (Render / Vercel / Docker) | TBD | |

## Stage checklist
- [x] Stage 0: foundation (repo, Docker, auth and roles, student id util, import framework)
- [x] Stage 1: timetable engine port (plus DB models, API, exam solver/validator/export)
- [x] Stage 2: web dashboard and public timetable (`/`, `/timetable`, `/exams`)
- [ ] STOP GATE A: dorm office interview done, `docs/rules/dorm.md` filled
- [ ] Stage 3: dorm module
- [ ] STOP GATE B: cafeteria office interview done, `docs/rules/cafeteria.md` filled
- [ ] Stage 4: cafeteria check-in and gate app
- [ ] Stage 5: integration and deployment
- [ ] Stage 6: hardening, RAD update, demo script

## Building `dorm` and `cafeteria` without editing `core/` or `timetable/`

Both modules can be built completely independently **without editing `backend/app/core/` or `backend/app/modules/timetable/`**. The following public `core` interfaces are already implemented and tested:

- `app.core.db`: `Base`, `JSONBVariant`, `get_db`, `SessionLocal`
- `app.core.roles`: `ROLE_ADMIN`, `ROLE_DORM_OFFICER`, `ROLE_CAFETERIA_OFFICER`, `ROLE_CAFETERIA_GATE`, `ROLE_DORM_PROCTOR`, `require_roles(*roles)`
- `app.core.security`: `CurrentUser`, `get_current_user`
- `app.core.audit`: `log_audit(db, *, actor_id, action, entity_type, entity_id, details=None)`
- `app.core.student_id`: `normalise(raw)` (canonical `BDU` + 7 digits)
- `app.core.students`: `Student`, `StudentRepository` (the **only** table shared across modules)
- `app.core.imports`: `Importer` protocol, `ImportBatch`, `ImportIssue`, `register_importer(...)`
- `app.core.seed`: already seeds the 5 starter staff accounts (`admin`, `timetable_officer`, `dorm_officer`, `cafeteria_officer`, `cafeteria_gate`); `dorm_proctor` is not seeded (the dorm officer creates proctors) — **do not edit `core/seed.py`**; keep any module demo seeders inside `backend/app/modules/<module>/`.

### Shared files you must touch (keep in a small, separate wiring PR)

All business logic, models, services, routers, importers, unit/API tests, and frontend pages live inside your module folders. Touch the shared files below **only in a tiny, separate PR** after pulling `main`:

| Shared file | Why it must be touched | How to avoid merge conflicts |
|---|---|---|
| `backend/alembic/env.py` | Import `app.modules.<module>.models` so Alembic autogenerate discovers your tables | One-line import added alphabetically right under existing module imports |
| `backend/alembic/versions/` | Linear migration chain (only 1 Alembic head allowed) | Rebase `down_revision` onto the current `main` head; verify with `python -m alembic heads` and `tests/core/test_alembic_heads.py` |
| `backend/app/main.py` | Call `application.include_router(<module>_router)` (which also triggers importer registration) | Add one import block + one `include_router` line in a dedicated wiring PR |
| `backend/requirements.txt` / `requirements-dev.txt` | Only if your module needs a brand-new Python package | Ask first (stack is fixed); add packages in their own small PR |
| `web/src/App.tsx` | Register `/staff/dorm/*` or `/staff/cafeteria/*` `<ProtectedRoute>` routes | Keep each module's pages under `web/src/pages/dorm/` or `web/src/pages/cafeteria/`; add route lines in a tiny wiring PR |
| `web/src/components/Layout.tsx` | Replace the "coming soon" sidebar placeholder and add breadcrumbs | Replace only your own module's placeholder block |
| `web/src/pages/LoginPage.tsx` | Redirect `dorm_officer` / `cafeteria_officer` / `cafeteria_gate` after login | Keep role redirect as a small map/entry for your own role only |
| `web/src/pages/ErrorPages.tsx` | Replace the "Coming soon" card on `/staff/home` with your active module card | Update only your own office card |
| `web/src/pages/LandingPage.tsx` | Optional: change your module badge from "Coming soon" to "Live" | One-row edit in the wiring PR |
| `web/src/api/client.ts`, `web/openapi.json`, `web/src/api/schema.d.ts` | API helpers and OpenAPI-generated types | Put module API helpers in **`web/src/api/dorm.ts`** or **`web/src/api/cafeteria.ts`** (not `client.ts`); regenerate `openapi.json` and `schema.d.ts` in the wiring PR |
| `backend/tests/<module>/test_route_matrix.py` | Verify 401/403/200 for every route across all 5 roles | Create your **own** file under `tests/dorm/` or `tests/cafeteria/`; **do not edit** `tests/timetable/test_route_matrix.py` |
| `web/e2e/a11y_audit.py` | Add new routes to automated axe-core audit | Add in a small follow-up PR after the page merges |
| `docs/TEAM.md`, `docs/PROJECT_STATE.md`, `.github/CODEOWNERS`, `.github/workflows/` | Ownership, status, and CI | Small docs/config PRs only |

### Four rules to avoid conflicts
1. Do 95% of your work strictly inside your module folders (`backend/app/modules/<module>/`, `backend/tests/<module>/`, `web/src/pages/<module>/`, `web/src/api/<module>.ts`, `gate_app/`, `docs/rules/<module>.md`).
2. Pull `main` and open a **separate, tiny wiring PR** for shared files (`main.py`, `alembic/env.py`, `App.tsx`, `Layout.tsx`, `openapi.json`/`schema.d.ts`). Get it merged quickly so the other teammate can rebase onto it.
3. Keep `web/src/api/dorm.ts` and `web/src/api/cafeteria.ts` separate instead of appending to `web/src/api/client.ts`.
4. Always run `python -m alembic heads` before merging any migration PR — exactly **one** head is allowed.

## Communication
- Where do we talk (Telegram / WhatsApp group): TBD
- Weekly sync day and time: TBD
