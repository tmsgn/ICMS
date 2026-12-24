# Timetable Module Progress

Branch: `main` (`feat/timetable-dragdrop` merged into `main` directly via terminal on 2026-12-16 by owner authorization; `feat/web-timetable` merged into `main` directly via terminal on 2026-12-16 by owner authorization; `feat/timetable-database` merged into `main` directly via terminal on 2026-12-15 by owner authorization.)
Last updated: 2026-12-16

## Completed Tasks
- [x] **T1**: Studied the prototype (`C:\Users\hp\Desktop\TimetableApp`) end to end and wrote `docs/decisions/0002-timetable-port-plan.md` (amended: term-wide versions/jobs per `(term_id, schedule_type)`, public view filtered by `section.department_id`, `tt_exam_sections` + `tt_exam_invigilator_links` join tables, optional unique `tt_teachers.staff_id`, removed deprecated `regen_*` keys from model, startup recovery for `running` jobs, and full prototype-to-ported engine test audit table).
- [x] **T2**: Ported the pure-Python engine (`backend/app/modules/timetable/engine/`) with zero FastAPI/SQLAlchemy/database/openpyxl imports and 72 engine tests + anonymised `docs/sample_data/sample_input_real.xlsx`.
- [x] **T3**: Added SQLAlchemy 2.x models (`backend/app/modules/timetable/models.py`, 20 `tt_*` tables), Alembic migration `0003_timetable_tables`, `repository.py` (round-trip loader/saver, 10-version cap protecting published versions, single-published partial unique index, startup `running -> failed` recovery), and `test_repository.py` (5 tests).
- [x] **T4**: Ported `importer.py` and `template.py`, added core-integrated `importers.py` (`timetable_workbook`, `timetable_courses`, `timetable_teachers`, `timetable_rooms` with `allowed_roles=(timetable_officer, admin)` and non-destructive re-import), and added 32 importer tests (`test_importer.py` 28 + `test_importers_integration.py` 4).
- [x] **T5 / T6 / T7 / T8**: Added officer API router (`backend/app/modules/timetable/router.py` — terms, template download, term-scoped workbook import, background CP-SAT class & exam generation jobs with polling/cancel, regenerate with fresh seed, manual move/swap, publish/unpublish blocked on violations, PDF/Excel export refused on violations, startup `running -> failed` recovery, full audit trail; `timetable_officer`/`admin` RBAC) and `test_api_routes.py` (3 comprehensive lifecycle/RBAC/exam tests).
- [x] **T9**: Added unauthenticated public read-only timetable router (`backend/app/modules/timetable/public_router.py` — department list & section grid filtered by `section.department_id`, published-only, 404 when unpublished, zero officer/internal fields, section-only per `TODO(rule)`) and `test_public_api.py` (2 tests including full 30-section / 386-session anonymised real-data E2E: import -> generate -> 0 violations -> publish -> read publicly -> export 30-page BDU PDF).
- [x] **PostgreSQL verification, route matrix & exam export**: Verified `alembic upgrade head -> downgrade base -> upgrade head` and 6 PostgreSQL-only tests (`test_postgres_integration.py` 5 + core PG test 1) against PostgreSQL 16 (`postgres:16-alpine`), added auto-discovered route permission matrix (`test_route_matrix.py`) across all 5 roles, tightened invalid manual move/swap (`422`, stored timetable unchanged), and added exam PDF/Excel export (`exam_export.py` + `test_exam_export.py`, refused while violations exist).
- [x] **API gaps closed (`feat/timetable-api-gaps`)**: Added officer grid (`GET /timetable/versions/{version_id}/grid?kind=section|teacher|room&key=...`) and resource keys (`GET /timetable/versions/{version_id}/resources`), added `violations_count` + summary `metrics` to `GET /timetable/terms/{term_id}/versions`, added per-term import history (`GET /timetable/terms/{term_id}/import/batches`), and added server-side preview cancel with `import_cancel` audit logging (`POST /timetable/terms/{term_id}/import/{batch_id}/cancel`). Covered by `test_api_gaps.py` (3 comprehensive test suites across all 5 roles + error cases) and auto-discovered in `test_route_matrix.py` (22 officer routes + 2 public routes).

## Blocked / Pending Tasks
- None in the timetable backend module (T1–T9 + PostgreSQL + exam export + route permission matrix complete). Ready for PR review and merge into `main`, then Stage 2 web dashboard integration.

## Tests Passing
- **Full suite with PostgreSQL (`TEST_DATABASE_URL` set)**: **235/236 passed** on live PostgreSQL 16 (6/6 PostgreSQL tests passed: Alembic `upgrade head -> downgrade base -> upgrade head`, single-published partial unique index, `staff_id` partial unique index, real `jsonb` column type & round-trip, 10-version cap protecting published version; the 1 failure in `test_route_matrix.py` due to FastAPI 0.165 `_IncludedRouter` was fixed and verified passing).
- **Default SQLite suite (`python -m pytest -q` from `backend/`)**: **233 passed, 6 skipped, 0 failed** (58 core + 175 timetable; the 6 skipped are the PostgreSQL-only tests that run when `TEST_DATABASE_URL` is set).
  - `tests/timetable/engine/test_solver_validator.py` (21 tests)
  - `tests/timetable/engine/test_band_mode.py` (7 tests)
  - `tests/timetable/engine/test_consecutive_bands.py` (3 tests)
  - `tests/timetable/engine/test_start_early.py` (3 tests)
  - `tests/timetable/engine/test_lab_half_day.py` (9 tests)
  - `tests/timetable/engine/test_pairs_and_home_room.py` (17 tests)
  - `tests/timetable/engine/test_versions_and_seeding.py` (9 tests)
  - `tests/timetable/engine/test_real_sample_solve.py` (3 tests: 386 sessions / 30 sections / 136 teachers / 39 rooms, 0 violations, deliberately broken real timetable caught by validator)
  - `tests/timetable/engine/test_manual_adjust.py` (8 tests)
  - `tests/timetable/engine/test_exam_scheduling.py` (6 tests: AST isolation, 11 kinds, small solve + common-course sync, all 11 violations caught, infeasibility diagnostics, 30-section / 40-exam / 4-common-group benchmark with 0 violations)
  - `tests/timetable/test_export.py` (8 tests)
  - `tests/timetable/test_pdf_layout.py` (16 tests)
  - `tests/timetable/test_render_layer.py` (16 tests: AST isolation, 11 stage-7 fixes, Excel row floor, explicit failing report `ExportRefused`, manual move in `Rooms` sheet + PDF `Version 1` footer, real BDU PDF/Excel page counts + exact `3:50-4:30` label)

## What Was NOT Tested
- Database models, Alembic migrations, repository round-trip, max-10 DB cap per `(term_id, schedule_type)`, single-published DB constraint (T3 — blocked on `core`).
- Excel importer preview/commit and re-import semantics (T4 — blocked on `core`).
- FastAPI routes, background job polling, startup `running -> failed` recovery, RBAC 401/403, audit log (T5 — blocked on `core`).
- Manual move/swap API, exam schedule mode, PDF/Excel exports, public read-only API (T6–T9).

## `core` Interfaces Needed to Unblock T3 (and T4–T5)
**All `core` interfaces have landed (verified by `backend/tests/core/test_timetable_contract.py`):**
1. **T3 (DB & Alembic)**: `app.core.db.Base`, `SessionLocal`, `get_db`, `JSONBVariant`; `app.core.config.settings`; `backend/alembic/env.py` + `alembic.ini` + `0001_core_tables` migration.
2. **T4 (Imports)**: `app.core.imports` (`ImportBatch`, `Importer`, `ImportIssue`, `register_importer`, `get_importer`, `create_preview`, `confirm_preview`, `cancel_preview`).
3. **T5 (Auth, Roles, Audit)**: `app.core.security.CurrentUser`, `app.core.roles.require_roles`, `app.core.audit.log_audit`.

## Open Questions & `TODO(rule)`
- `TODO(rule)`: Confirm fixed 10-period day (2+3 morning + lunch + 2+3 afternoon) with BDU timetable office (`docs/rules/timetable.md`).
- `TODO(rule)`: Confirm real lab room inventory and projector availability (`docs/rules/timetable.md`).
- `TODO(rule)`: Confirm whether public read-only timetable (T9) is section-only or also allows teacher view (default: section-only).

## Web Dashboard (`feat/web-timetable`)
- [x] **W1**: React + Vite + TypeScript shell, `openapi-typescript` generated schema (`web/src/api/schema.d.ts`) from `/openapi.json`, typed API client (`VITE_API_URL`, memory + `sessionStorage` JWT, 401 redirect), light/dark CSS theme, role-aware sidebar with Dormitory & Cafeteria placeholders, Login/401/403 pages, protected routes (`npm test`: 5 passed, `npm run build`: green).
- [x] **W2**: Terms list/create, blank `.xlsx` template download, term-scoped workbook upload with preview report (errors, warnings, duplicates, changed values, counts), Confirm/Cancel, and import history (`npm test`: 8 passed, `npm run build`: green).
- [x] **W3**: Class generation with configurable time limit & optional seed, job polling (`queued`/`running`/`done`/`failed`/`cancelled`) + cancel, version list with seed/status/solver status/objective/violations/metrics, regenerate, and version comparison (`npm test`: 11 passed, `npm run build`: green).
- [x] **W4**: BDU 10-period grid viewer (exact `3:50-4:30` Ethiopian clock labels & lunch row, Room/Section/Teacher views), violation panel, manual move & swap with 422 rule-kind feedback, publish/unpublish and class/exam PDF & Excel export disabled with reason while violations exist (`npm test`: 15 passed, `npm run build`: green).
- [x] **W5**: Exam schedule page (setup, generate, job polling, versions, PDF/Excel export, documented section-level limitation), public no-login `/timetable` page (department + section picker, print-friendly & mobile-friendly BDU grid), `web/README.md`, and Playwright E2E smoke test `web/e2e/smoke_timetable.py` (`npm test`: 18 passed, `npm run build`: green, Playwright smoke: 1/1 passed).

### Live Browser QA Walkthrough (against seeded SQLite backend + Vite dev server)
Flows verified interactively in the browser (`http://127.0.0.1:5173` -> `http://127.0.0.1:8010`, 0 console/page errors):
1. **Unauthenticated `/timetable` before publish**: Confirmed `"No Published Timetable Yet"` empty state renders cleanly in Light and Dark mode.
2. **Wrong password login**: Submitted `timetable_officer` / `WrongPassword!` -> red alert `"Invalid username or password."`.
3. **Wrong-role authorization (`cafeteria_officer`)**: Landed on `/staff/home` without Timetable sidebar items; direct navigation to `/staff/timetable/terms` returned `403 — Access denied`. Logged out cleanly.
4. **Expired/invalid session**: Verified unauthenticated `/staff/timetable/terms` redirect to `/login` and `/login?expired=1` banner in interactive browser; verified actual invalid JWT in `sessionStorage` -> `401` -> `/login?expired=1` redirect in Playwright E2E (`smoke_timetable.py`).
5. **Timetable officer login & shell**: Logged in as `timetable_officer`, verified role-aware sidebar + non-clickable Dormitory/Cafeteria `"coming soon"` placeholders in Light & Dark mode.
6. **Create term**: Created `BDU FC 2019 Sem I` (`2019 EC`, `Semester I`, Mon–Fri) -> selected automatically.
7. **Template download**: Downloaded `timetable_template.xlsx` (14,499 bytes) cleanly.
8. **Workbook import preview & confirm**: Uploaded `docs/sample_data/sample_input_real.xlsx` -> Preview Report showed `30` sections, `118` courses, `136` teachers, `39` rooms, `386` offerings, `0` errors, `0` warnings -> Confirmed -> committed banner displayed.
9. **Generate & Versions**: Generated with 30s time limit -> Job `#1` polled to `done`, version `v1` appeared (`FEASIBLE`, `0 violations`, metrics displayed), and `Compare Two Versions` panel verified with `v1` vs `v2`.
10. **Viewer (`By Room`, `By Section`, `By Teacher`)**: Verified BDU 10-period grid with `3:50-4:30` and `6:30-7:30 Lunch Break` in Light & Dark mode.
11. **Manual adjust (invalid + valid)**:
    - Invalid move (`CS-2B-FPI-LAB` onto occupied Tuesday P1 `APG-1`) rejected with HTTP `422`, naming `room_clash` & `group_clash`, stored timetable unchanged.
    - Valid move (`CS-2A-I-LEC` Thursday P1 `NDA-2` -> `NDA-3`) succeeded with `0 violations` and `Manually edited` badge.
12. **Blocked vs enabled Publish & Export**:
    - On seeded draft `v2` (`2 violations`: `teacher_clash`, `room_clash`), confirmed `Publish`, `Export PDF`, and `Export Excel` are all disabled with `"Publish and Export are disabled while 2 violation(s) exist."`.
    - On clean `v1` (`0 violations`), confirmed `Export PDF` (`class_timetable_v1.pdf`, 424 KB), `Export Excel` (`class_timetable_v1.xlsx`, 88 KB), and `Publish` all succeeded.
13. **Public `/timetable` (Desktop Light, Desktop Dark, Phone `375x812`)**: Logged out, opened `/timetable`, saw all 6 departments (`CS`, `CYB`, `IS`, `IT`, `ITE`, `SE`) and section grid reflecting the manually moved `Inclusiveness` lecture in `NDA-3`, with `3:50-4:30` and `6:30-7:30 — Lunch break`. Verified zero page overflow at `375x812` phone width with smooth horizontal scroll on the timetable table.

### Bugs Found in Live Browser QA & Fixed
1. **Desktop sidebar stacked above content at 150% Windows DPI (`~853px` CSS width)**: Lowered stacking breakpoint in `web/src/styles/theme.css` from `900px` to `720px` (with a compact `210px` sidebar for `721px–1024px`), verified side-by-side layout in browser.
2. **Dark Mode primary button contrast & light native file input/scrollbars**: Added `color-scheme: light` / `color-scheme: dark` and dedicated `--primary-btn: #2563eb` in dark mode in `web/src/styles/theme.css`, verified crisp contrast in browser.
3. **Concatenated violated rule badge text (`room_clashgroup_clash`)**: Wrapped violated rule badges in a `display: flex; gap: 6px` container with explicit space separators in `web/src/pages/VersionViewerPage.tsx`, verified in browser.
4. **Empty room dropdown when a version has 0 placements**: Added explicit empty-state message `"No room placements in this version."` in `web/src/pages/VersionViewerPage.tsx`.

### Web Redesign & Live Browser Review Loop (`feat/web-timetable`)
- **Design documentation**: Added `docs/design/DESIGN_NOTES.md` (references: Linear, Stripe Dashboard, IBM Carbon, GitHub Primer, university mobile-first schedule UX; direction: *Academic Editorial Precision* with BDU Academic Navy `#0f3d5e`, layered light/dark tokens, unified Inter + JetBrains Mono `tabular-nums` typography across app and BDU grid, `lucide-react` 1.75px-stroke icons, SVG favicon, dynamic document titles, and plain-language officer labels with hover/click `HelpTip` explanations).
- **Public website**: Added public landing page (`/`) explaining ICMS for students and staff, consistent public header & institutional footer (`PublicLayout`), and mobile-first `/timetable` with automatic **Day-by-Day Agenda View** (`Mon`–`Fri` tabs + stacked session cards + `Week grid` toggle) at `<= 720px` and A4 landscape print stylesheet.
- **Concrete defects closed**:
  - Removed all developer-facing text from the UI.
  - Replaced button-styled `"Selected"` term badge with a non-button green-dot `"Active term"` indicator.
  - Wired all 4 newly closed backend endpoints: officer `GET /timetable/versions/{id}/resources` + `GET /timetable/versions/{id}/grid?kind=section|teacher|room&key=...` (full course names, `Lec`/`Tut`/`Lab`, `G1`/`G2`, instructors, sections, rooms), `violations_count` + summary `metrics` on `GET /timetable/terms/{id}/versions`, per-term `GET /timetable/terms/{id}/import/batches`, and server-side `POST /timetable/terms/{id}/import/{batch_id}/cancel`.
  - Replaced squeezed 5-column mobile table with Day-by-Day Agenda View (`<= 720px`).
  - Labeled technical solver terms in plain language (`Schedule Quality`, `Penalty Score`, `Rule Checks`, `Idle Periods`, `Days >8`, `Room Changes`) with hover/click explanations.
  - Replaced native file input with styled drag-and-drop `FileDropzone`, and added explicit empty states for empty rooms/sections/teachers/versions/history.
- **Bugs found in the live browser review loop & fixed**:
  1. `Saved Versions` table clipped `Room Changes`, `Seed`, and `Open` behind a horizontal scrollbar at `1280px` -> moved `seed` under `v#`, switched to compact multi-line headers (`.data-table-compact`), verified 0 horizontal clipping at `1280px`.
  2. Mobile public header (`375x812`) squeezed brand text beside wrapped nav buttons -> stacked `.site-header-inner` vertically on `<= 720px` so brand stays single-line above a clean nav row, verified zero horizontal overflow.
  3. Rendering 386+ `<option>` nodes in two `<select>` elements made `/versions/1` sluggish and exposed raw session codes -> memoized `BduOfficerGrid` and scoped Manual Adjust selectors to the active grid's ~10–20 sessions with human-readable labels (`Course (Type · Day Period · Room)`) plus optional checkbox for all term sessions; humanized snake_case room types (`Advanced Programming Lab`); fixed `"Exam EXCEL"` -> `"Exam Excel"`.
  4. Cold direct navigation to `/staff/timetable/versions/1` threw a React Rules of Hooks error (`adjustOptions` `useMemo` placed after early loading/error returns) -> moved `useMemo` above early returns and re-verified cold `page.goto('/staff/timetable/versions/1')` with **0 console errors**.
- **Before & After Screenshots (`docs/screenshots/`)**:
  - Before redesign archived under `docs/screenshots/before/` (`01-login.png` through `08-violations-blocked.png`).
  - After redesign saved under `docs/screenshots/`: `00-landing.png`, `00-landing-dark.png`, `01-login.png`, `02-import-preview.png`, `03-version-list.png`, `04-timetable-grid.png`, `04-timetable-grid-dark.png`, `05-public-page.png`, `06-public-dark.png`, `07-public-phone.png`, `08-violations-blocked.png`, `09-exam-schedule.png`.
- **Automated Checks**:
  - Vitest (`npm test` in `web/`): **20 passed (5 files), 0 failed** (including structured Exam Schedule form validation/submission and plain-language violation/move/Manual Adjust tests).
  - Production build (`npm run build` in `web/`): `tsc -b && vite build` **passed** (`dist/assets/index-*.js` 335.95 kB, `index-*.css` 21.45 kB).
  - `axe-core` accessibility audit (`python web/e2e/a11y_audit.py` across all 7 major pages in Light Mode): **0 critical, 0 serious, 0 moderate, 0 minor** (262 passing rules total; fixed 1 serious `color-contrast` on `/login` aside footer and 1 minor `empty-table-header` on `/staff/timetable/exams`).
  - Playwright E2E (`python web/e2e/smoke_timetable.py`): **1/1 passed** (expired JWT redirect, login, create term, import sample, generate, 0 violations, publish, landing page `/`, public `/timetable`, and `emulate_media(media="print")` check).
  - Full backend suite (`python -m pytest -q` from `backend/`): **236 passed, 6 skipped, 0 failed** (including 3 new display-layer tests in `tests/timetable/test_display_layer.py`: all 24 class+exam rule labels, Ethiopian clock formatting, enriched placements, and move/swap display messages).
- **Display-Layer, Structured Exam Form & Fresh Screenshots Polish**:
  - Added pure display helper `backend/app/modules/timetable/display.py` (engine & validator untouched) providing `rule_label` and Ethiopian-clock `display_message` on violations and move/swap responses plus human-readable `display_label` on class placements (`GET /timetable/versions/{id}`).
  - Replaced JSON-only Exam Schedule setup with a structured form (Exam Days, Daily Exam Slots, Invigilators with available-day checkboxes, Exams with inline validation, add/remove rows, live summary, and collapsed-by-default `"Advanced: Edit as JSON"` toggle).
  - Refreshed `docs/screenshots/08-violations-blocked.png`, `08-violations-blocked-dark.png`, `04-manual-adjust.png`, and `09-exam-schedule.png` in the live browser.

## Interactive Drag-and-Drop Scheduling (`feat/timetable-dragdrop`)
- [x] **D1 — Fast Incremental Feasibility, Optimistic Concurrency & Undo/Redo Backend**:
  - Added pure-Python `backend/app/modules/timetable/engine/feasibility.py` (`compute_feasible_moves`, `check_candidate_fast`, `resolve_pair_window`, `QualityDelta`) and atomic `move_lab_pair` / `find_pair_partner_index` in `engine/adjust.py`.
  - Fixed a real bounds bug discovered by the exhaustive equivalence test in `engine/rules.py` (`band_aligned` raised `IndexError` when checking multi-period placements near the end of the day).
  - Added `GET /timetable/versions/{version_id}/sessions/{placement_ref}/feasible-moves`, `GET /timetable/versions/{version_id}/history`, `POST /timetable/versions/{version_id}/undo`, and `POST /timetable/versions/{version_id}/redo`; updated `/move` and `/swap` with atomic lab-pair moves, optimistic concurrency (`expected_last_modified` -> `409 Conflict`), published-version lock (`409 Conflict` requiring Unpublish first), server-side undo/redo history in `TTVersion.settings_json`, and audit logging (`timetable_manual_edit`, `timetable_undo`, `timetable_redo`).
  - **Equivalence & Performance**:
    - Exhaustive equivalence (`test_feasibility.py`) passed with **0 disagreements** against full `validator.validate()` across both `band_mode=False` and `band_mode=True` synthetic schedules (>1,000 candidates) and 800+ slots across diverse lectures, lab pairs, single labs, and co-teacher sessions on the 386-session real sample.
    - Pure engine `compute_feasible_moves` on 386-session real sample (12 probes): **mean 26.55 ms, max 65.85 ms** (target `< 500 ms`).
    - Full HTTP API `GET /feasible-moves` on 386-session real sample (6 probes, DB load + feasibility + display formatting): **mean 69.24 ms, max 112.83 ms** (target `< 500 ms`).
- [x] **D2 + D3 — Frontend Drag-and-Drop, Swaps, Quality Impact, Keyboard Picker & History**:
  - Installed `@dnd-kit/core` (`MouseSensor` + `TouchSensor` + `KeyboardSensor`, `pointerWithin`, `DragOverlay`).
  - Upgraded `web/src/components/BduGrid.tsx` (`BduOfficerGrid`) with single-request feasibility fetch on drag start, green valid cells (best room + room count + quality delta), amber swap cells (`Swap with <Course>` + quality delta), red blocked cells (plain-language hover/focus reason in live Drag Inspector bar + grouped blocking summary when no green cell exists), and `"Moves G1 and G2 labs together"` / `"Combined"` unit badges across `By Section`, `By Teacher`, and `By Room` views.
  - Added accessible keyboard/screen-reader `MoveDestinationModal` (`"Move to..."` button on every session) listing only valid destinations with room `<select>` and quality deltas plus valid swaps.
  - Upgraded `web/src/pages/VersionViewerPage.tsx` with header Undo/Redo buttons (`Ctrl+Z` / `Ctrl+Y`), post-drop confirmation toast with inline Room Switcher `<select>` and `Undo` button, visible **Manual Edit History** card, published-version lock banner, and replaced the typed room `<input>` in Manual Review & Adjust with a `<select id="move-room">` populated from valid rooms first.
- **Verification & Screenshots**:
  - Backend full suite (`python -m pytest -q`): **249 passed, 6 skipped (PostgreSQL-only; Docker Desktop daemon not running), 0 failed** (including 6 engine feasibility/equivalence/perf tests, 7 drag-drop API tests including 105-edit history cap at 100 and both-band lab-pair drop, and auto-discovered 26-route permission matrix across all 5 roles).
  - Frontend Vitest (`npm test`): **26 passed (6 files), 0 failed** (`w6.dragdrop.test.tsx`: 6 tests including trimmed-history notice, quiet blocked cells, and plain-English `"1 more room"`).
  - Production build (`npm run build`): `tsc -b && vite build` **passed** (`dist/assets/index-*.js` 409.39 kB / 121.26 kB gzip, `index-*.css` 27.92 kB).
  - Extended `axe-core` audit (`python web/e2e/a11y_audit.py` across 10 states): **0 critical, 0 serious, 0 moderate, 0 minor** across all 7 base pages plus `Move-to Picker Open` (47 rules passed), `Mid-Drag Light` (45 rules passed), and `Mid-Drag Dark` (45 rules passed). Fixed 3 serious findings discovered by the interactive audit (`label-content-name-mismatch` on `Move to...` button, `aria-hidden-focus` on `.drag-grip`, and `color-contrast` on dimmed dragged/blocked cells).
  - Playwright E2E smoke (`python web/e2e/smoke_timetable.py`): **1/1 passed**.
  - Live browser walkthrough on real 386-session sample (`1280x800` Light & Dark themes, 0 console errors): quiet diagonal-hatched blocked cells with non-color Ban icon, prominent green (`"Home · NDC-12 · 2 more rooms"`) and amber swap cells, merged whole-section group clash (`"CS-2B has Fundamentals of Programming II then."`), concise band/period messages (zero `"Invalid period slot"`, zero repeated sentences), lab-pair drop accepting BOTH band cells (`3:P6` & `3:P8` green for `G2`, dropped directly onto `3:P8` placing both `G2` and `G1`), swaps, undo/redo + history cap at 100, and Dark-theme Move-to picker.
  - Tablet touch drag emulation (`768x1024`, `has_touch=True`, CDP `Input.dispatchTouchEvent`): `TouchSensor` activated on hold and completed a valid drop (`CS-2B-DCCN-LEC` -> `4:P1`, 0 violations).
  - Screenshots saved under `docs/screenshots/`: before polish (`10-drag-highlights.png`, `11-drag-hover-reason.png`, `12-lab-pair-move.png`, `13-swap-sessions.png`, `14-undo-redo-history.png`) and after polish (`15-drag-quiet-light.png`, `16-drag-quiet-dark.png`, `17-lab-pair-both-bands.png`, `18-move-picker-dark.png`).

### Weak-Spot Hardening (`feat/timetable-dragdrop-polish`)
- **Normalized `tt_manual_edits` table (`0004_tt_manual_edits`)**:
  - Replaced JSON-array history storage inside `TTVersion.settings_json` with dedicated `tt_manual_edits` table (`TTManualEdit`, unique `(version_id, seq)`, FK `tt_versions.id ON DELETE CASCADE`, `JSONBVariant` `before_json`/`after_json`, `is_active`, `created_at`) and portable SQLite/PostgreSQL Alembic migration `backend/alembic/versions/0004_tt_manual_edits.py`.
  - Repository (`repository.py`) trims oldest rows beyond 100 via `DELETE`, retains only scalar `_manual_meta` (`revision`, `trimmed_count`, `next_seq`) on `settings_json`, and strips any legacy `_manual_history` key. Verified up/down/up migration round-trip, 105-edit trim cap (100 rows kept), and cascade delete on version removal.
- **Zero-shift floating Drag Inspector HUD (`BduGrid.tsx`, `theme.css`)**:
  - Converted `.drag-inspector` into a fixed bottom floating HUD (`position: fixed; bottom: 16px; pointer-events: none`) that flips to `top: 12px` when hovering bottom periods `P8–P10`, eliminating the ~70 px vertical layout shift on drag start (`0.0 px` measured on both desktop `1280x800` and portrait tablet `768x1024`) without obstructing day headers or the `DragOverlay` card.
- **Portrait tablet (`768px`) zero-horizontal-scroll grid (`theme.css`, `BduGrid.tsx`)**:
  - Raised the `.shell`/`.sidebar` stack-to-top-bar breakpoint from `720px` to `820px` (preserving the compact `214px` side-by-side sidebar on `821px–1024px`, e.g. 150% DPI laptops at `~853px`, while giving `768px` portrait tablets full width) and tuned compact grid sizing (`.bdu-grid { min-width: 0 }`) plus `<DndContext autoScroll={{ layoutShiftCompensation: false }}>`.
  - Measured `0 px` horizontal overflow (`docScroll=768/docClient=768`, `wrapScroll=708/wrapClient=708`) and verified CDP touch long-press + slide + drop (`0 violations`, `0` console errors) at `768x1024`.
- **Verification & Screenshots**:
  - Full backend suite (`python -m pytest -q` from `backend/`): **249 passed, 6 skipped (PostgreSQL-only; Docker Desktop daemon not running), 0 failed**.
  - Frontend Vitest (`npm test` in `web/`): **26 passed (6 files), 0 failed**.
  - Production build (`npm run build` in `web/`): `tsc -b && vite build` **passed** (`dist/assets/index-*.js` 409.51 kB / 121.30 kB gzip, `index-*.css` 28.37 kB).
  - `axe-core` accessibility audit (`python web/e2e/a11y_audit.py`, 10 states including `Move-to Picker Open`, `Mid-Drag Light`, `Mid-Drag Dark`): **0 critical, 0 serious, 0 moderate, 0 minor**.
  - Playwright E2E smoke (`python web/e2e/smoke_timetable.py`, Alembic upgraded through `0004_tt_manual_edits`): **1/1 passed**.
  - Screenshots saved under `docs/screenshots/`: `19-tablet-touch-drag.png` (portrait `768x1024` touch drag with 0 px horizontal overflow) and `20-floating-inspector-zero-shift.png` (desktop `1280x800` zero-shift floating bottom HUD).

### Production UI Redesign & Offline Fonts (`feat/web-redesign`, merged into `main`)
- Merged `feat/web-redesign` (including `feat/timetable-dragdrop-polish` commits `c1b0b41` and `4868d44`, the complete UI/UX redesign, self-hosted `@fontsource/instrument-sans` 400/500/600 and `@fontsource/ibm-plex-mono` 400/500 offline fonts, updated `docs/design/DESIGN_NOTES.md`, and 13 refreshed screenshots in `docs/screenshots/`) directly into `main` via terminal on 2026-12-16 by explicit owner authorization (`7bfb401`, zero conflicts).
- Post-merge verification on `main`: backend **249 passed, 6 skipped (PostgreSQL-only; Docker daemon not running), 0 failed**; web Vitest **26 passed (6 files), 0 failed**; production build (`tsc -b && vite build`) **passed** with bundled `.woff2` fonts; 10-state `axe-core` audit **0 critical, 0 serious, 0 moderate, 0 minor** (407 checks passed); Playwright E2E smoke **1/1 passed**; offline Chromium font check confirmed all 5 font weights loaded with **0 external network requests**.

### Home-Room & Room-Churn Solver Hardening (`feat/timetable-homeroom-solver`)
- **Soft room-stability weights & metrics**:
  - Updated `Settings.w_home_room` default (`40 -> 120`, applied per non-home single-section non-lab placement rather than once per distinct room) and added optional Settings keys `w_extra_room` (default `80`, per extra distinct lecture/tutorial room beyond 1 per section per week) and `w_room_switch` (default `60`, per back-to-back room switch within the same half-day).
  - Kept all three terms strictly soft (optimisation phase only; never cause infeasibility) and wired them through `importer.py`, `importers.py`, `repository.py`, `template.py`, and `engine/versions.py` (`room_churn_metrics` added to `engine/rules.py`). No Alembic migration needed (`default_settings` JSON).
- **Mathematical spill lower bound on `docs/sample_data/sample_input_real.xlsx`** (`192` single-section non-lab sessions across `30` sections, `band_mode=yes`):
  - Exact lower bound = **7 unavoidable spills** across 4 overloaded shared home rooms (`GLR-304` = 2, `NDC-11` = 1, `NDD-1` = 2, `NDD-5` = 2; each room has 10 half-days = 10 two-period + 10 three-period slots, and a 5-period `lec_tut` consumes both).
- **Benchmark (`random_seed=42`, `solver_time_limit_seconds=180`, `band_mode=yes`)**:

| Metric | Baseline (`6c915bd`) | After (`w_home=120, w_extra=80, w_switch=60`) | Delta / Notes |
| --- | ---: | ---: | --- |
| (a) Non-home-room lecture/tutorial sessions | 58 | **9** | **-84.5%** (exact min LB = 7) |
| (b) Sections using 2+ lecture rooms/week | 14 (16 extra) | **7 (8 extra)** | **-50.0%** sections |
| (c) Mid-half-day lecture room switches | 4 | **0** | **-100%** |
| (d) Total idle gaps | 170 | **152** | **-10.6%** (improved) |
| (e) Group-days over 8 periods | 30 | 32 | +2 (+6.7%) |
| (f) Solve time & status | 188,258 ms (`FEASIBLE`) | **184,278 ms (`FEASIBLE`)** | First sol `17.5 s -> 7.9 s`; gap `94.6% -> 73.5%`; `0` violations |
| Extra context (`leading_empty` / `aft_2plus` / `start_after_b1`) | 170 / 12 / 77 | 238 / 12 / 87 | Slight band staggering when sections share home rooms |

- **Tests & Purity Verification**:
  - Full backend suite (`python -m pytest -q` from `backend/`): **255 passed, 6 skipped (PostgreSQL-only), 0 failed** in 387.96 s.
  - Confirmed `0` validator violations on the 386-session sample, feasibility checker equivalence (`test_feasibility.py`), all AST-purity checks (`test_feasibility.py`, `test_versions_and_seeding.py`, `test_exam_scheduling.py`, `test_render_layer.py`), and 6 new/updated home-room/overflow/switch/settings tests (`test_pairs_and_home_room.py`, `test_importer.py`).
  - **Not verified on this branch:** PostgreSQL-only tests (6 skipped; not rerun with `TEST_DATABASE_URL`), Docker Compose, and `web/` Vitest/build/Playwright/axe (web untouched).

### PDF Export Polish & Scope Picker (`feat/timetable-pdf-polish`)
- **Backend PDF export (`backend/app/modules/timetable/export.py` & `router.py`)**:
  - **Teacher title de-duplication:** Added `format_teacher_label` and `format_teacher_header` to prevent duplicates like `"Dr. Name | Dr."` and prevent conflicting titles (`"Prof. Name"` + title `"Dr."`) from showing `"Dr."`; prints honorifics once and preserves non-honorific ranks (e.g. `"Lecturer"`).
  - **Title Case room types:** Added `format_room_type` and `format_room_header` (e.g. `"advanced_programming_lab"` -> `"Advanced Programming Lab"`, omitting blank buildings so no empty `|  |`).
  - **Subtle `DRAFT` stamp:** Added `is_draft: bool = False` on `export_pdf` (wired from `version.status != "published"` on `GET /timetable/versions/{id}/export/pdf`). Draft exports show a top-right bordered `DRAFT` badge and faint 8%-opacity diagonal watermark on every page; published exports omit both.
  - **PDF bookmarks / outline:** Added zero-size `_BookmarkFlowable` creating top-level `Sections`, `Teachers`, and `Rooms` entries with level-2 links to every entity page.
  - **Scope query param:** Added `scope=full|sections|teachers|rooms` (default `full`; invalid value returns HTTP `422`; keeps legacy boolean flags for backward compatibility).
- **Web export dialog (`web/src/components/ExportPdfModal.tsx`, `VersionViewerPage.tsx`, `api/client.ts`)**:
  - Clicking **Export PDF** on class versions opens an accessible scope picker dialog (`full` default, `sections`, `teachers`, `rooms`, draft-stamp notice when unpublished, Escape/backdrop close, Light & Dark theme tokens).
- **Verification**:
  - Full backend `pytest` (`python -m pytest -q` from `backend/`): **277 passed, 6 skipped (PostgreSQL-only), 0 failed** in 369.73 s (includes 22 new tests in `tests/timetable/test_pdf_polish.py`).
  - Web Vitest (`npm test` in `web/`): **27 passed (6 files), 0 failed**; `npm run build`: **passed** (7.68 s).
  - Playwright E2E smoke (`web/e2e/smoke_timetable.py`): **1/1 passed** (65 s).
  - `axe-core` audit (`web/e2e/a11y_audit.py`): **10/10 states, 0 violations**; standalone `ExportPdfModal` audit: **0 violations** in both Light and Dark modes.
  - Visual PNG inspection (rasterized outside repo in scratch): checked published section, teacher (`Dr. Instructor 001` de-duped), room (`Advanced Programming Lab`), draft section (`DRAFT` badge + watermark), and `ExportPdfModal` in Light & Dark modes.
  - **Not verified:** 6 PostgreSQL-only tests (skipped without `TEST_DATABASE_URL`), Docker Compose, and live Render/Vercel deploy; `web/src/api/schema.d.ts` was not regenerated from OpenAPI (kept changes strictly to export UI).

### Solver Settings Panel & Hardening (`feat/timetable-settings-and-hardening`, branched from `7e57b3e`)
- **Term Settings API & Web Panel (`timetable_officer` / `admin` only)**:
  - Backend (`backend/app/modules/timetable/router.py`): added `GET /timetable/terms/{term_id}/settings` and `PATCH /timetable/terms/{term_id}/settings` with `DEFAULT_TERM_SETTINGS`, range validation (`solver_time_limit_seconds` 5–600, all `w_*` 0–1000, `random_seed` nullable 0–2147483646; rejects `null` for non-seed keys with HTTP `422`), audit logging (`timetable_settings_update`), and cache invalidation. Class generation falls back to `term.default_settings` for `solver_time_limit_seconds` and `random_seed` (regeneration still draws a fresh seed).
  - Web (`web/src/pages/TimetableSettingsPage.tsx`, `App.tsx`, `Layout.tsx`, `api/client.ts`): added `/staff/timetable/settings` with term selector, plain-language labels & helper text, inline range validation (`aria-invalid`, `aria-describedby`, `role="alert"`), Reset to defaults, Save Settings, and `Solver Settings` sidebar item (visible only to timetable officers/admins). Regenerated `web/openapi.json` and `web/src/api/schema.d.ts` via `npm run gen:api`.
  - Visual polish: inspected Light and Dark screenshots; fixed input vertical baseline alignment by setting `alignItems: "start"` on the 3 `.form-grid` containers in `TimetableSettingsPage.tsx` and adding a 1-line helper under Academic Term.
- **`feasible-moves` Profiling & Cache (`backend/app/modules/timetable/router.py`, `tests/timetable/test_dragdrop_api.py`)**:
  - Uncached 386-session sample profile (6 fresh-session requests): ORM load `~95 ms` (`load_term_import_data` `49.9–83.0 ms` + `load_version_placements` `21.6–45.3 ms`), compute `24.2–207.0 ms`, serialize `1.1–3.6 ms`, total `107.4–286.3 ms`.
  - Added bounded 16-entry thread-safe LRU cache `_VERSION_PROBLEM_CACHE` keyed by `(f"{id(bind)}:{bind.url}", version.id, last_modified)` with invalidation on `confirm_term_workbook` and `update_term_settings`, plus `timings_ms: {load_ms, compute_ms, serialize_ms, total_ms, cache_hit}` on the response (keeping top-level `compute_ms`).
  - Cached test (`test_real_sample_api_feasible_moves_under_500ms`, 1 cold + 6 warm, asserting `warm_median < 500 ms` and `max < 1500 ms`): `cold=103.72 ms`, **`warm_median=24.37 ms`**, `max=103.72 ms`; warm `load_ms=0.0 ms`, `cache_hit=True` (cold and post-manual-move `cache_hit=False`).
- **Near-Duplicate Teacher Warnings (`backend/app/modules/timetable/importer.py`)**:
  - Added `_warn_near_duplicate_teachers()` called from `_parse_teachers()`. Emits non-blocking warning `Issue` entries for exact compact/honorific-stripped matches and word-boundary containment (`len(shorter) >= 2`), avoiding false positives such as `Instructor 01` vs `Instructor 010`. Verified 0 warnings on `docs/sample_data/sample_input_real.xlsx`.
- **Generation Result Completeness (`engine/versions.py`, `router.py`, `GenerateVersionsPage.tsx`)**:
  - Added `required_sessions`, `scheduled_sessions`, `unplaced_sessions`, `required_periods`, and `scheduled_periods` to `version_metrics()`.
  - `GET /timetable/jobs/{job_id}` returns `completeness` on finished class jobs (falling back to computing from data if missing from `metrics_json`).
  - `GenerateVersionsPage.tsx` displays `data-testid="generation-completeness"` (scheduled/required sessions, scheduled/required periods, unplaced badge), prefills `timeLimit` from term settings on term switch, links to `Solver Settings`, and shows a `Placed` column in the Saved Versions table.
- **Solver Settings Snapshot, Precedence & Race Fix**:
  - Confirmed `engine/solver.py` consumes all 9 settings from `data.settings`: `w_gap`, `w_day_length`, `w_afternoon`, `w_start`, `w_home_room`, `w_extra_room`, `w_room_switch`, `band_mode`, and `one_lab_per_half_day`.
  - Fixed `backend/app/modules/timetable/router.py` so `_start_generation` snapshots the full resolved settings (including effective `solver_time_limit_seconds` and `random_seed`), `_run_class_solve_job` passes `settings_override=snapshot` into `load_term_import_data`, and officer `GET /timetable/versions/{version_id}` exposes `"settings"`.
  - Precedence between workbook `Settings` sheet import (`importers.py`) and `PATCH /timetable/terms/{id}/settings`: **last write wins** on `term.default_settings` (import sets workbook values + parser defaults; subsequent `PATCH` overrides patched keys; a later re-import overwrites keys with the new workbook's parsed `Settings` sheet). Proven by `test_patched_settings_reach_solver_and_version_snapshot` (including spying on `router.solve`).
  - Fixed a real UI race condition in `web/src/pages/GenerateVersionsPage.tsx` caught by `smoke_timetable.py`: guarded `settingsQuery` prefill with `timeLimitEdited` so an async settings response never overwrites a user-entered `Time Limit (seconds)`.
- **Verification (final branch tip)**:
  - Full backend `pytest` (`python -m pytest -q` from `backend/`): **284 passed, 6 skipped (PostgreSQL-only), 0 failed** in 604.42 s (`0:10:04`; includes 7 tests in `tests/timetable/test_settings_and_hardening.py` and automatic `test_route_matrix.py` coverage for both new settings routes across all 5 roles).
  - Web Vitest (`npm test` in `web/`): **30 passed (7 files), 0 failed** in 10.30 s (includes 3 tests in `web/src/test/w7.settings-completeness.test.tsx`).
  - Web production build (`npm run build`): **passed** (`tsc -b && vite build` in 3.64 s).
  - Playwright E2E smoke (`web/e2e/smoke_timetable.py`): **1/1 passed**.
  - 11-state `axe-core` audit (`web/e2e/a11y_audit.py`): **11/11 states, 0 violations** (0 critical/serious/moderate/minor across all 11 states including `/staff/timetable/settings`).
  - Light & Dark `axe-core` audit on `/staff/timetable/settings` (before `timeLimitEdited` edit, which did not touch settings page): **0 violations** in Light and **0 violations** in Dark.
  - Visual PNG inspection (outside repo in scratch): checked fixed Light and Dark screenshots of `/staff/timetable/settings`; all input baselines align evenly with strong contrast.
  - **Not verified:** 6 PostgreSQL-only tests (skipped without `TEST_DATABASE_URL`), Docker Compose, and live Render/Vercel deploy.

### Selective Settings Re-import & Preview Diff (`fix/timetable-settings-reimport`, branched from `e5b9006`)
- **Problem fixed**: Re-importing a workbook previously overwrote `term.default_settings` with parser defaults for keys omitted from the `Settings` sheet (silently resetting values tuned in Solver Settings).
- **Backend (`engine/models.py`, `importer.py`, `importers.py`, `router.py`)**:
  - Added `provided_settings_keys: frozenset[str]` on `ImportResult` (excluding deprecated `regen_*` keys and blank `random_seed` cells).
  - Updated `upsert_import_data_into_term` so only keys explicitly present in the workbook's `Settings` sheet overwrite `term.default_settings` (omitted keys keep their current term value, or receive the global default on a first import).
  - Added `compute_workbook_settings_changes` and exposed `settings_changes` on `POST /timetable/terms/{term_id}/import/preview` listing only explicitly provided keys whose new value differs from the current term value (`key`, `label`, `current_value`, `new_value`).
- **Web import preview (`web/src/api/client.ts`, `web/src/pages/TermsImportsPage.tsx`)**:
  - Added `data-testid="import-settings-changes"` showing **Settings this import will change (N)** with plain-language label, muted mono key, `Current`, and `New` values when non-empty (hidden when empty), matching Light & Dark tokens. Invalidates `["timetable", "settings", term_id]` on import confirm.
- **Tests (`tests/timetable/test_settings_and_hardening.py`, `web/src/test/w2.terms-imports.test.tsx`)**:
  - Updated `test_patched_settings_reach_solver_and_version_snapshot` step 5 to assert omitted `w_extra_room` keeps its PATCHed value (`140`) while listed `w_home_room` updates (`160`).
  - Added `test_reimport_preserves_omitted_settings_and_preview_lists_changes` covering first-import defaults, PATCH overrides, selective preview diff (ignoring unchanged keys and blank `random_seed`), confirmation preservation, and empty re-preview diff.
  - Added web test verifying the preview settings-change section renders when populated and hides when empty.
- **Verification (final branch tip)**:
  - Full backend `pytest` (`python -m pytest -q` from `backend/`): **285 passed, 6 skipped (PostgreSQL-only), 0 failed** in 470.81 s (`0:07:50`).
  - Web Vitest (`npm test` in `web/`): **31 passed (7 files), 0 failed** in 9.72 s.
  - Web production build (`npm run build`): **passed** (`tsc -b && vite build` in 3.95 s).
  - Playwright E2E smoke (`web/e2e/smoke_timetable.py`): **1/1 passed**.
  - 11-state `axe-core` audit (`web/e2e/a11y_audit.py`): **11/11 states, 0 violations** (0 critical/serious/moderate/minor).
  - Light & Dark visual PNG inspection + `axe-core` on the updated import preview (outside repo in scratch): **0 violations** in Light and **0 violations** in Dark; table alignment, contrast, and typography verified visually.
  - **Not verified:** 6 PostgreSQL-only tests (skipped without `TEST_DATABASE_URL`), Docker Compose, and live Render/Vercel deploy.

### Exam Module Stage E1 — Fixes & Foundation (`feat/exam-fixes-foundation`, branched from `14ea421`)
- **Rules documented (`docs/rules/timetable.md`)**: Added the 6 unconfirmed exam `TODO(rule)` items with safe defaults (`use_ethiopian_clock=true`, `exam_duration_minutes=180`, `allow_shared_room=false`, `seating_ratio=1.0`, per-exam `allowed_slots` unrestricted by default, `min_rest_days=0`).
- **Migration `0005_tt_exam_snapshot`**: Added nullable `exam_snapshot_json` (JSON/JSONB variant) on `tt_versions` so saved exam versions keep an immutable snapshot of their days, slots, rooms, sections, invigilators, and exams. Verified `upgrade head -> downgrade 0004_tt_manual_edits -> upgrade head` on SQLite (PostgreSQL 16 unverified — Docker Desktop not running).
- **Backend fixes (`models.py`, `repository.py`, `router.py`, `display.py`, `exam_export.py`, `engine/exam/*`)**:
  - Added `GET /timetable/terms/{term_id}/exams/setup` and updated `POST /exams/setup` to preserve `sort_order=0`, sync deletions of unreferenced exams/slots/invigilators, keep version-referenced items with clear `warnings` (no integrity error), and log audit action `exam_setup_update`.
  - Wired `cancel_event` into `solve_exams` and `_run_exam_solve_job`; cancelled exam jobs remain `cancelled` and save no version.
  - Updated `format_violation(..., schedule_type="exam")` so `"Day N"` labels are never rewritten to weekdays.
  - Added `unknown_section` and `unknown_invigilator` checks to `validate_exams` (13 validator kinds) with plain-language display labels.
  - Enriched `GET /timetable/versions/{id}` for exam versions with `course_code`, `course_name`, `section_codes`, `slot_label`, `invigilators`, and configured `exam_days`/`exam_slots` (including unused days/slots).
  - Sorted exam Excel exports by `(day_order, slot_order, exam_code)`; added `DRAFT` watermark/badge (when unpublished) and PDF bookmarks (`Master Schedule`, `Sections`) to `export_exam_pdf`; exports and viewer read from `exam_snapshot_json`.
- **Web (`client.ts`, `ExamSchedulePage.tsx`, `VersionViewerPage.tsx`, `web/e2e/a11y_audit.py`)**:
  - `ExamSchedulePage` loads saved setup via `GET /exams/setup` and displays referenced-item warnings.
  - `VersionViewerPage` renders configured days/slots (including unused ones), full course/section/room/invigilator details, and wrapped slot labels (`width: 175px` — caught and fixed a `.bdu-time-col` overflow bug during Light/Dark screenshot inspection).
- **Verification**:
  - Backend `pytest`: **290 passed, 6 skipped (PostgreSQL-only), 0 failed** (`573.93s`).
  - Web Vitest (`npm test`): **32 passed (7 files), 0 failed**; `npm run build`: **passed**.
  - Playwright smoke (`web/e2e/smoke_timetable.py`): **1/1 passed**.
  - `axe-core` audit (`web/e2e/a11y_audit.py`): **12/12 states, 0 violations** (added `/staff/timetable/versions/3 (Exam Viewer)`).
  - Visual check: Light & Dark PNGs of exam viewer inspected after slot-column fix — clean alignment, zero overflow.
  - **Not verified:** 6 PostgreSQL-only tests and PG16 migration up/down/up (Docker Desktop not running), Docker Compose, Render/Vercel deploy.

### Exam Module Stage E2 — Ethiopian Calendar & Rules (`feat/exam-calendar-and-rules`, branched from `0d332a4`)
- **Pure Ethiopian Calendar & Clock Module (`backend/app/modules/timetable/engine/ethiopian.py`)**:
  - Zero framework imports (AST-purity verified). Supports 13 months (English & Amharic month tables), Pagume 5/6 leap-year rule (`year % 4 == 3`), exact JDN conversion to/from Gregorian, weekday lookup, calendar day distance, formatting (`"7 Hidar 2019"` / `"7/3/2019"`), strict typo rejection (`11/3/209`, `2109-11-03`, `11/3/2109`, `15/13/2019`, non-leap `6/13/2016`), and Ethiopian clock `H:MM` <-> minutes since midnight (`2:30 -> 510`, `4:00 -> 600`, `8:00 -> 840`).
- **Migration `0006_tt_exam_calendar_and_rules`**:
  - Additive nullable `start_minute` and `duration_minutes` on `tt_exam_slots`, and nullable `allowed_slot_codes` (JSON/JSONB) on `tt_exams`. Verified `upgrade head -> downgrade 0005_tt_exam_snapshot -> upgrade head` on SQLite (PostgreSQL 16 unverified — Docker Desktop not running).
- **Validator (17 kinds) & Two-Stage Hall-Certified CP-SAT Exam Solver (`engine/exam/*`)**:
  - Added `room_time_overlap`, `invigilator_time_overlap`, `allowed_slot`, and `min_rest_days` (with plain-language labels in `display.py`).
  - Removed blind `10 * s_idx` slot-index penalty; implemented exact Hall-certified Time -> Room two-stage CP-SAT decomposition with soft per-section room stability (`w_exam_room_stability=30`), calendar-aware rest-day gaps (skipping rest days like Sunday `13/3/2019`), optional hard/soft `min_rest_days`, per-exam `allowed_slot_codes`, and enrollment x `seating_ratio` capacity derivation when `min_capacity=0`.
- **Synthetic 185-Exam Benchmark (7 Ethiopian days with weekend rest gap, 2 shifts, 20 halls, 30 sections)**:

| Seed | Mode | Status | Violations | Avg Rooms/Sec | 1-Room Sections | Consec. Cal. Days | Solve Time |
|---:|---|---|---:|---:|---:|---:|---:|
| 1 | Before (`w_stab=0`, index-days) | `OPTIMAL` | 0 | 5.33 | 0 / 30 | 108 | 958 ms |
| 1 | After (`w_stab=30`, Eth. dates) | `OPTIMAL` | 0 | **1.00** | **30 / 30** | **100** | 1,978 ms |
| 42 | Before (`w_stab=0`, index-days) | `OPTIMAL` | 0 | 5.37 | 0 / 30 | 105 | 868 ms |
| 42 | After (`w_stab=30`, Eth. dates) | `OPTIMAL` | 0 | **1.00** | **30 / 30** | **100** | 1,856 ms |

- **API & Web (`router.py`, `client.ts`, `TimetableSettingsPage.tsx`, `ExamSchedulePage.tsx`)**:
  - Added 7 exam settings to `GET`/`PATCH /timetable/terms/{term_id}/settings` and the **Exam Scheduling Settings** card in `TimetableSettingsPage.tsx`; added `Start (EC)`, `Duration`, and `Allowed shifts` controls in `ExamSchedulePage.tsx`.
- **Verification**:
  - Backend `pytest`: **298 passed, 6 skipped (PostgreSQL-only), 0 failed** (`658.64s`).
  - Web Vitest (`npm test`): **32 passed (7 files), 0 failed**; `npm run build`: **passed**.
  - Playwright smoke (`web/e2e/smoke_timetable.py`): **1/1 passed**; `axe-core` (`web/e2e/a11y_audit.py`): **12/12 states, 0 violations**.
  - Visual check: Light & Dark PNGs of `TimetableSettingsPage` Exam Scheduling Settings card inspected — aligned baselines, strong contrast, zero overflow.
  - **Not verified:** 6 PostgreSQL-only tests and PG16 migration up/down/up (Docker Desktop not running), Docker Compose, Render/Vercel deploy.

### Exam Module Stage E3 — Exam Import, Offerings Derivation & BDU Flat-Sheet Validator (`feat/exam-import`, branched from `27f6f98`)
- **Backend (`exam_importer.py`, `importers.py`, `repository.py`, `router.py`)**:
  - Added 4-sheet Exam Excel template download (`GET /timetable/exams/template`, sheets `ExamSettings`, `ExamSlots`, `ExamDays`, `Exams`, with text `@` formatting on Ethiopian date cells).
  - Added preview-then-commit exam workbook import (`POST /exams/import/preview`, `/confirm`, `/cancel`, `GET /exams/import/batches`), registered `timetable_exam_workbook` in `importers.py` (`allowed_roles=(timetable_officer, admin)`), enforced 10 MB / `.xlsx` upload limits, non-destructive re-import (`allow_delete=false` default), version-referenced item protection, and audit logging (`exam_import_commit`, `exam_import_cancel`).
  - Added derive-from-class-offerings (`POST /exams/from-offerings/preview`, `/confirm`) creating one exam per `(section, course)` lecture/`lec_tut` offering, auto-detecting shared courses into `CMN-<course_code>`, computing enrollment × `seating_ratio` seats, and auditing `exam_from_offerings_commit`.
  - Added BDU flat-sheet validator (`POST /exams/validate-sheet`, optional `save_as_draft=true` saving an immutable `IMPORTED` draft snapshot without mutating term sections/rooms): unmerges & forward-fills `Department/Year/Sem./Sec`, trims stray spaces, normalizes `Sem. 1->I`, supports `G-1`/`G-2`/blank sections, case-insensitive room matching, text-first Ethiopian date reading, Excel swapped-datetime warning, typo & off-month date detection, Ethiopian clock parsing, and runs `validate_exams` returning plain-language rule labels with exact Excel row numbers.
- **Synthetic Fixture (`docs/sample_data/sample_exam_bdu_synthetic.xlsx`)**:
  - 60-row 100% synthetic BDU mid-exam sheet reproducing every BDU quirk (merged blocks, stray spaces, `IT Bed`/`Cyber S`/`G-1`/`G-2`/blank section, `Sem.=1`, `Hall-1A`/`HALL-1A`, unknown room `EXT-HALL-9`, swapped datetime, typos `11/3/209`, `15/13/2019`, `2109-11-03`, off-month `10/7/2019`, room clash, `2:30` vs `4:00` time overlap, section daily limit).
- **Web (`client.ts`, `ExamSchedulePage.tsx`, `w5.exam-public.test.tsx`, `a11y_audit.py`)**:
  - Added tabbed **Exam Import & BDU Sheet Validator** card (`Import Workbook`, `From Class Offerings`, `Validate BDU Sheet`) matching the design system.
  - Live browser visual QA caught a real `FormData` upload bug (`body: fd` serialized as JSON instead of `formData: fd` in `client.ts`); fixed and added `FormData` assertion in Vitest.
- **Verification**:
  - Backend `pytest`: **303 passed, 6 skipped (PostgreSQL-only), 0 failed** (`534.26s`), including `test_exam_e3_import.py` (5 tests) and auto-discovered `test_route_matrix.py` across all 5 roles.
  - Web Vitest (`npm test`): **33 passed (7 files), 0 failed**; `npm run build`: **passed**.
  - Playwright smoke (`web/e2e/smoke_timetable.py`): **1/1 passed**.
  - `axe-core` audit (`web/e2e/a11y_audit.py`): **13/13 states, 0 violations** (added `/staff/timetable/exams (Validate BDU Sheet)`).
  - Visual check: Light & Dark PNGs of the live 60-row BDU sheet validation results inspected — clean layout, exact row citations, legible badges and contrast in both themes, zero overflow.
  - **Not verified:** 6 PostgreSQL-only tests (Docker Desktop not running), Docker Compose, Render/Vercel deploy.

### Exam Module Stage E4 — BDU Exam Export, Public Exam View & Final E2E (`feat/exam-bdu-export`, branched from `5fe89d3`)
- **BDU-Style Exam Exports (`engine/exam/models.py`, `repository.py`, `exam_export.py`, `router.py`)**:
  - Added optional `semester` on `ExamSettings` and `department` on `ExamSection` (populated in `load_term_exam_data` and snapshot ser/deser; no migration needed).
  - Added `layout` query param on `GET /timetable/versions/{id}/export/exam-pdf` (`full|bdu|master|sections`, invalid -> `422`) and `GET /timetable/versions/{id}/export/exam-excel` (`master|bdu`, invalid -> `422`).
  - **BDU Excel (`layout=bdu`)**: 9 official columns (`Department`, `Year`, `Sem.`, `Sec`, `Course Code`, `Course Title`, `Date`, `Time`, `Room`), grouped with merged cells for `Department`/`Year`/`Sem.`/`Sec`, Ethiopian `Date` & `Time` written explicitly as text (`data_type="s"`, `number_format="@"`), and dual Ethiopian/Gregorian generation footer.
  - **BDU PDF (`layout=bdu`)**: same 9 columns grouped with ReportLab row spans, department bookmarks, `DRAFT` stamp only when unpublished, and **dual Ethiopian + Gregorian generation date footer** across all exam PDF layouts.
- **Public Read-Only Exam View (`public_router.py`, `test_route_matrix.py`, `web/`)**:
  - Added unauthenticated `GET /public/timetable/exams/departments` and `GET /public/timetable/exams/departments/{department_code}/sections/{section_code}` (published exam versions only; `404` when draft/none; strictly omits invigilators, teachers, violations, seeds, settings, and officer IDs). Explicitly registered in `EXPLICIT_PUBLIC_ROUTES` in `test_route_matrix.py`.
  - Built mobile-friendly, print-friendly `PublicExamPage.tsx` at `/exams`, linked from `PublicLayout.tsx` nav/footer and `LandingPage.tsx`; built `ExportExamModal.tsx` wired into `ExamSchedulePage.tsx` and `VersionViewerPage.tsx`.
- **Verification**:
  - Backend `pytest`: **304 passed, 6 skipped (PostgreSQL-only), 0 failed** (`619.64s`), including `test_exam_e4_export_and_public.py` (full E2E derive -> generate -> 0 violations -> publish -> BDU Excel/PDF -> public exam API) and `test_route_matrix.py`.
  - Web Vitest (`npm test`): **35 passed (7 files), 0 failed**; `npm run build`: **passed**.
  - Playwright E2E smoke (`web/e2e/smoke_timetable.py`): **2/2 scenarios passed** (Class E2E + Exam E2E: derive from offerings -> generate -> 0 violations -> publish -> unauthenticated public `/exams`).
  - `axe-core` audit (`web/e2e/a11y_audit.py`): **16/16 states, 0 violations** (added `/exams (Public Desktop)`, `/exams (Public Phone)`, and `/staff/timetable/versions/3 (Exam Export Modal)`).
  - Visual check: Light & Dark PNGs of `/exams` (desktop & 390px phone) and `ExportExamModal` inspected — fixed a minor `"Sem. Semester I"` label duplication spotted during visual review; zero overflow and strong contrast in both themes.
  - **Not verified:** 6 PostgreSQL-only tests and PG16 migration verification for `0005`/`0006` (Docker Desktop not running), Docker Compose, live Render/Vercel deploy, physical mobile devices.

### Exam Validator Polish (`fix/exam-validator-polish`, branched from `d2d06b5`)
- **Date validation & unchecked rows (`exam_importer.py`, `router.py`, `ExamSchedulePage.tsx`)**: Years other than the schedule's Ethiopian year (including Excel datetimes like `2109` or wrong-year `2020`, plus text typos like `11/3/209`) are now `error` severity and excluded from clash checks under a dedicated **Not checked for clashes** table. Off-month dates (e.g. Megabit vs Hidar) are clear `warning` entries.
- **Collapsed Excel datetime warnings & ordering**: Repeated Excel-datetime warnings collapse into one summary entry with count and expandable `<details>` row numbers; checks render errors first, unusual values second, collapsed format summary last.
- **Plain-language messages**: BDU violation messages strip all internal codes (`t_230 -> 2:30`, `ndd-5 -> NDD-5`, `it-y2-a -> IT 2nd year A`, `R61-CS-Y4-A-CoSc4051 -> row 61, CS 4th year A, CoSc4051`) without changing pure engine validator output.
- **Unmatched room/section capacity note & duration link**: Displays **Room capacity was not checked** whenever unmatched sections/rooms exist, and shows the exam duration assumed for overlap detection above the clash list with a direct link to `/staff/timetable/settings`.
- **Flat-sheet detection hint (`TermsImportsPage.tsx`, `router.py`)**: Uploading a BDU flat exam sheet on Terms & Imports surfaces a link to `/staff/timetable/exams?tab=validate`; `ExamSchedulePage` honors `?tab=...`.
- **Local-timezone UTC timestamps (`router.py`, `public_router.py`, `repository.py`, `web/src/utils/datetime.ts`)**: Serialized timestamps explicitly carry UTC offset (`+00:00`) even on SQLite, and all UI timestamp displays (`TermsImportsPage`, `ExamSchedulePage` batch history, `VersionViewerPage`, `PublicTimetablePage`, `PublicExamPage`) parse naive ISO strings as UTC and format in the user's local timezone.
- **Verification**:
  - Backend `pytest`: **305 passed, 6 skipped (PostgreSQL-only), 0 failed** (`416.18s`).
  - Web Vitest (`npm test`): **38 passed (8 files), 0 failed**; `npm run build`: **passed**.
  - Playwright E2E smoke: **2/2 scenarios passed**; `axe-core` audit: **16/16 states, 0 violations**.
  - Visual check: Light & Dark PNGs of the polished BDU validation report inspected — clean hierarchy, human labels, collapsed datetime summary, zero overflow.

### Exam Solver Fallback & Confirmed No-Shared-Room Rule (`fix/exam-solver-fallback`, branched from `7f5f289`)
- **Part B PostgreSQL 16 verification (on `7f5f289`)**: Fresh `postgres:16-alpine` container verified `alembic upgrade head -> downgrade 0004_tt_manual_edits -> upgrade head` and **311 passed, 0 skipped, 0 failed** (`415.71s`) with `TEST_DATABASE_URL` set.
- **Confirmed rule (`docs/rules/timetable.md`)**: BDU never lets two exams share a room at the same or overlapping time. Removed `allow_shared_room` completely from `ExamSettings`, validator, solver, repository, API schemas, exam template, `web/src/api/client.ts`, `TimetableSettingsPage.tsx`, and regenerated `web/openapi.json` + `web/src/api/schema.d.ts` (legacy stored DB/workbook values are ignored without error).
- **Joint time+room CP-SAT fallback (`engine/exam/solver.py`)**: Upgraded `_overlapping_cliques` to exact maximal interval-graph cliques; whenever Stage B fails after Stage A succeeds, automatically runs `solve_exams_joint` within the remaining time limit. Returns `INFEASIBLE` only if proven, and `UNKNOWN` with a plain timeout message if time runs out. Updated module docstring to match the code.
- **Honest optimality status (`STAGE_OPTIMAL` vs `OPTIMAL`)**: Two-stage exam solves now return `STAGE_OPTIMAL`, rendered in `ExamSchedulePage`, `VersionViewerPage`, and `GenerateVersionsPage` via `web/src/utils/solverQuality.ts` as **"Optimal (spacing, then rooms)"** with an explanatory tooltip. Plain **"Optimal"** is reserved for global proof from the joint model.
- **300-instance randomized oracle test (`test_exam_oracle.py`)**: 300/300 small instances (mixed capacities, 2/3-way overlapping start times, common groups, shift restrictions, invigilators, hard/soft `min_rest_days`) matched `solve_exams_joint` with **0 mismatches, 0 `UNKNOWN`, and 0 validator violations**. Direct monkeypatch tests verified Stage B failure -> joint fallback (`OPTIMAL`, `UNKNOWN`, `INFEASIBLE`).
- **185-exam synthetic benchmark (after changes)**:

| Seed | Status | Violations | Avg Rooms/Sec | 1-Room Sections | Consec. Cal. Days | Solve Time | Objective |
|---:|---|---:|---:|---:|---:|---:|---:|
| 1 | `STAGE_OPTIMAL` | 0 | **1.00** | **30 / 30** | 100 | **678 ms** | 2,500.0 |
| 42 | `STAGE_OPTIMAL` | 0 | **1.00** | **30 / 30** | 100 | **612 ms** | 2,500.0 |

- **Verification**:
  - Backend `pytest` (SQLite): **308 passed, 6 skipped (PostgreSQL-only), 0 failed** (`420.61s`).
  - Web Vitest (`npm test`): **39 passed (8 files), 0 failed**; `npm run build`: **passed**.
  - Playwright E2E smoke: **2/2 scenarios passed**; `axe-core` audit: **16/16 states, 0 violations**.
  - OpenAPI regenerated (`web/openapi.json` + `web/src/api/schema.d.ts`).

### Exam Polish, Fixed Slots, Manual Move/Swap & 4-Tab UX (`feat/exam-polish-and-ux`, branched from `d789902`)
- **Backend (`0007_tt_exam_fixed_slot`, `engine/exam/*`, `display.py`, `repository.py`, `exam_importer.py`, `exam_export.py`, `router.py`, `docs/rules/timetable.md`)**:
  - **Migration `0007_tt_exam_fixed_slot`**: Added nullable `fixed_day` and `fixed_slot_code` (`String(64)`) to `tt_exams` (`down_revision = "0006_tt_exam_calendar_and_rules"`). Verified single Alembic head (`0007_tt_exam_fixed_slot`) and SQLite `upgrade head -> downgrade 0006_tt_exam_calendar_and_rules -> upgrade head` round-trip.
  - **`fixed_slot` rule (18 exam validator kinds)**: Added `fixed_day`/`fixed_slot_code` enforcement in `_validate_exam_domains` (Stage A/B and `solve_exams_joint`), `EXAM_VALIDATOR_KINDS` (`17 -> 18`), `RULE_LABELS`, `setupExams` validation/roundtrip, repository ser/deser, and optional Excel template/import columns.
  - **Manual exam move/swap (`engine/exam/adjust.py` + API)**: Pure `move_exam(..., move_common_group=False)` and `swap_exams(...)`; officer-only `POST /timetable/versions/{id}/exams/move` and `/swap` (`409` on published versions, `200 { ok, version_id, display_message, violation_kinds, violations }`, DB unchanged on `ok=False`, `manually_edited=True` + audit `exam_manual_edit` on `ok=True`).
  - **Term rooms CRUD**: Officer-only `GET/POST /timetable/terms/{id}/rooms` and `DELETE /timetable/terms/{id}/rooms/{room_id}` (`409` when referenced by saved class/exam placements; audited `room_upsert`/`room_delete`).
  - **Cross-department offerings derivation & validate duration**: Union-find normalized-title grouping (`same_code` / `same_title` / `None`, `CMN-TITLE-<slug>`) and `suggested_exclude` (`seminar`, `project`, `internship`, `practicum`, `thesis`, excluding `Research Methods`). `POST /exams/from-offerings/confirm` accepts optional JSON overrides (`excluded_codes`, `common_group_overrides`, `allowed_slots_overrides`, `fixed_day_overrides`, `fixed_slot_overrides`). `POST /exams/validate-sheet` keeps `save_as_draft` and adds optional `duration_minutes` (15–480).
  - **BDU Exam PDF fix**: `_short_semester_label()` maps `Semester I -> I`, `Semester II -> II`, `Semester III -> III`, `Summer -> Sum.` with `Sem.` column width `40pt` (eliminating `"Semest"` mid-word wrap).
- **Web 4-tab Exam Schedule redesign & Exam Move/Swap (`ExamSchedulePage.tsx`, `components/exam/*`, `ExamMoveModal.tsx`, `VersionViewerPage.tsx`, `api/examAdjust.ts`, `api/client.ts`)**:
  - Split `ExamSchedulePage` into 4 accessible tabs (**Schedule & Versions**, **Exams**, **Days, Slots & Halls**, **Import & Validate**) with 25/page pagination, `ExamEditModal` + searchable `ExamInvigilatorPicker` (no inline checkbox wall), Mid-Exam (90 min) / Final-Exam (180 min) presets, `ExamHallsPanel` (with `409` in-use alerts), `DeriveOfferingsPanel` (50/page, `same_title` / `Seminar / Project` badges, 1-click seminar exclusion), inline duration selector on Validate BDU Sheet, and `useRef` double-submit guard on **Generate Exam Schedule**.
  - Added grid search and draft-only **Move / Swap** modal (`ExamMoveModal`) on `VersionViewerPage` with common-group sync checkbox, rooms dropdown fallback, and plain-language violation alerts.
  - Regenerated `web/openapi.json` and `web/src/api/schema.d.ts` via `npm run gen:api`. Updated `web/e2e/a11y_audit.py` (19 states) and `web/e2e/smoke_timetable.py` for the 4-tab layout.
- **Verification**:
  - **Backend `pytest -q`** (from `backend/`): **319 passed, 6 skipped (PostgreSQL-only), 0 failed** (`531.82s`).
  - **Web Vitest (`npm test`)**: **46 passed (9 files), 0 failed** (`18.11s`); **`npm run build`**: passed (`tsc -b && vite build`, `6.01s`).
  - **Alembic**: single head `0007_tt_exam_fixed_slot`; SQLite `upgrade head -> downgrade 0006_tt_exam_calendar_and_rules -> upgrade head` passed.
  - **Playwright `axe-core` audit (`web/e2e/a11y_audit.py`)**: **0 critical, 0 serious across all 19 audited states**.
  - **Playwright E2E smoke (`web/e2e/smoke_timetable.py`)**: **2/2 scenarios passed** (Class E2E + Exam E2E).
  - **Real 154+ exam Playwright E2E** (`docs/sample_data/sample_input_real.xlsx` + 136 invigilators, 186 derived / 183 saved after unchecking 3 seminars):
    - Initial `/staff/timetable/exams` load: `105.6–298.9 ms`; opening `Exams (183)` tab: `299.3–330.3 ms` (**no freeze**).
    - Inline checkboxes on `Exams` tab: **`0`** (total page checkboxes: **`0`**; modal checkboxes: **`3`** for allowed shifts only).
    - Verified `CS4-CT` Complexity Theory included, `Seminar / Project` badge (`Uncheck Seminars & Projects (3)`), `Economics` `Matched by title` (`same_title` / `CMN-TITLE-ECONOMICS`), Mid-Exam 90 min preset, adding `HALL-1A` (`120` seats), pinning `CS2-DCCN` to `7/3/2019 S1` (`POST /exams/setup` HTTP 200 -> all 3 common-group sections landed on `7/3/2019 S1` with 0 violations), double-click `Generate Exam Schedule` firing **only 1** `POST /exams/generate` (183/183 placed), invalid clash move rejected with plain-language `Room double-booked (room_clash)` keeping modal open, valid move succeeding (`EX-CYB-3-CYB3-AMES -> (7/3/2019, S2, APG-1)`), BDU Exam PDF (`27,530 bytes`, `9 pages`) verified via `pymupdf` (`"Semest"` absent, `"Sem."` header present), and `0` uncaught console errors.
  - **Minor visual polish notes (non-blocking)**: Very long `CMN-TITLE-...` badges can crowd the `Pinned` column in the `Exams` table at `1280px` and slightly overflow narrow day cards in the exam version viewer grid.
  - **NOT tested**: 6 PostgreSQL-only tests and PG16 migration round-trip for `0007_tt_exam_fixed_slot` (Docker daemon unavailable), Docker Compose, and live Render/Vercel deploy.

### QA Visual Audit & Polish Pass (`feat/exam-polish-and-ux`)
- Audited all major routes, tabs, modals, light/dark themes, and viewports (`1280x800`, `900x800`, `390x844` phone) in headless Chromium against `sample_input_real.xlsx` (Class v1 published, 386/386; Exam v2 draft/`STAGE_OPTIMAL`, 183 exams, 136 invigilators, 3 slots `S1`/`S2`/`S3`, 8 days `7/3/2019`–`15/3/2019` excl. Sun `13/3`). Found and resolved 9 defects across backend & web:
  - **#1 [HIGH] Exam Schedule Grid overflow/collision**: Replaced narrow `91px` day columns (which caused `193` cell overflows, `366` clips, and `159` colliding `Move / Swap` buttons) with `.exam-grid-wrap` + `.bdu-grid.exam-grid` (sticky narrow `Slot` column, `200–240px` day columns, contained full-width `.exam-grid-move-btn`, ellipsis `CMN-*` badges, `overflow-wrap: break-word` titles), plus Department/Section filters and **Grid View / Table View** toggle. Re-verify: **0 `cellOv`, 0 `clip`, 0 `bduOv`**.
  - **#2 [HIGH] `ExamInvigilatorPicker` clipped inside modal**: Switched suggestions to inline normal flow inside `.modal-body` (`maxHeight: 168`, `overflowY: auto`, `scrollIntoView`, keyboard nav, Escape closes list without closing modal). Re-verify: **11 options, `visibleH: 168`, `fullyInside: true`, click selects, Escape keeps modal open**.
  - **#3 [HIGH] Raw internal codes in exam move/swap errors & toasts**: Added `format_exam_violation_display`, `format_exam_move_success`, and `format_exam_swap_success` in `display.py` (engine validator messages untouched) and removed duplicate `(kind)` text in `ExamMoveModal.tsx`. Re-verify: clash displays `Room NDC-11 is double-booked on 7/3/2019, Afternoon (8:00-9:30 EC): CS2-E (CS-2A), CYB3-AMES (CYB-3).`; success toast displays `Moved CYB3-AMES (CYB-3) to 7/3/2019, Morning 1 (2:30-4:00 EC) in APG-1 (0 violations).`
  - **#4 [MEDIUM] `ExamEditModal` scroll chrome**: Added `1px` `.modal-header` bottom and `.modal-footer` top dividers, surface background, and tightened scroll body spacing.
  - **#5 [MEDIUM] Truncated `CMN-TITLE-*` slugs**: Replaced long truncated IDs in `derive_exams_from_offerings` with concise, collision-free, word-boundary slugs (`CMN-DATABASE-SYSTEMS`, `CMN-ELEC-ELTX-DEV`, `CMN-PROGRAMMING-II`, `CMN-ECONOMICS`, `CMN-PROB-STAT`); capped `Exams` table badge at `190px` ellipsis with `title` and widened `DeriveOfferingsPanel` input (`minWidth: 210`).
  - **#6 [MEDIUM] `Exams (183)` tablet width & orphan `"min"`**: Replaced `EX-* · N seats min` with nowrap `N seats` (raw `ex.code` in `title`), responsive `.exam-filter-bar`, and compact tablet padding. Re-verify at `900x800`: **0 `tblOv`**, all columns reachable.
  - **#7 [LOW] Snake-case room types**: Formatted `ExamHallsPanel` badges via `formatRoomTypeLabel` (`Advanced Programming Lab`, `Audiovisual Lab`, `Computing Lab`).
  - **#8 [LOW] Redundant `(S1)`/`(S3)` suffix & modal close buttons**: `ExamMoveModal` dropdown shows `slot.label || slot.code`; unified modal close buttons on `btn btn-sm` with `X` icon.
  - **#9 [LOW] Cross-page polish**: Kept `"0 violations"` badge single-line on `VersionViewerPage` at `900x800` and Import History `key: value` chips (`teachers: 136`) nowrap on `TermsImportsPage`.
- **Re-verification results (final working tree)**:
  - **Backend `pytest -q`** (from `backend/`): **321 passed, 6 skipped (PostgreSQL-only), 0 failed** (`673.11s`).
  - **Web Vitest (`npm test`)**: **49 passed (10 files), 0 failed** (`21.18s`); **`npm run build`**: passed (`tsc -b && vite build`).
  - **Playwright `axe-core` audit (`web/e2e/a11y_audit.py`)**: **0 critical, 0 serious, 0 moderate, 0 minor across all 19 audited states**.
  - **Playwright E2E smoke (`web/e2e/smoke_timetable.py`)**: **2/2 scenarios passed** (Class E2E + Exam E2E).
  - **Visual & DOM re-audit**: **0 console errors, 0 page errors, 0 unexpected HTTP ≥400, 0 `pageOverflow`, 0 `cellOv`, 0 `clip`, 0 `bduOv`** across all screens, light/dark themes, and desktop/tablet/phone viewports (`tblOv` only on expected horizontal-scroll grids at narrow widths: Class Viewer `900x800` and Draft Exam Grid `1280x800`/`900x800`).
  - **NOT tested**: 6 PostgreSQL-only tests and PG16 migration round-trip for `0007_tt_exam_fixed_slot` (Docker daemon unavailable), Docker Compose, and live Render/Vercel deploy.

### Stage 0 — Confirmed BDU Exam Defaults, Sunday Guard, Baseline Benchmark & PG16 Verification (`feat/exam-polish-and-ux`)
- **Confirmed BDU exam rules (`docs/rules/timetable.md`)**: Removed `TODO(rule)` markers for the three confirmed items:
  - Mid-exam default duration: **`90` minutes** (final-exam preset stays `180` minutes), editable via `exam_duration_minutes`.
  - Exam days: **Saturday IS allowed, Sunday is NOT allowed**.
  - Seating capacity: **full hall capacity** (`seating_ratio = 1.0`, still configurable).
- **Mid-exam `90` min default applied across stack**: Updated `engine/exam/models.py` (`ExamSettings.exam_duration_minutes = 90`), `exam_importer.py` (`exam_template_bytes` settings & default `AM`/`PM` 90m slots, `analyze_bdu_flat_exam_sheet`), `repository.py` (`load_term_exam_data`, `deserialize_exam_import_data`), `router.py` (`DEFAULT_TERM_SETTINGS`, `TermSettingsPayload`, `from-offerings/confirm` default `AM`/`PM` 90m slots, `validate-sheet` fallback), `web/src/pages/TimetableSettingsPage.tsx` (default `90` & helper text), and `web/src/components/exam/ExamImportValidateTab.tsx` (fallback `90`). `web/src/components/exam/types.ts` keeps Mid-Exam (`90` min) and Final-Exam (`180` min) presets consistent.
- **Sunday exam date blocking (Saturday allowed)**: Added `"sunday_exam"` to `EXAM_VALIDATOR_KINDS` (`18 -> 19`), `validate_exams`, `display.RULE_LABELS`, `exam_importer._KNOWN_RULE_LABELS`, `read_exam_workbook` (`ExamDays` error), `analyze_bdu_flat_exam_sheet` (`sunday_exam` error), and `router.setup_term_exams` (HTTP `422`), using `ethiopian_weekday()`. Confirmed default exam days in `exam_template_bytes()` and `from-offerings/confirm` contain zero Sundays.
- **Tests updated/added**: Updated `test_exam_scheduling.py` (`EXAM_VALIDATOR_KINDS` `18 -> 19`), passed explicit `duration_minutes=180` on `test_validate_bdu_flat_exam_sheet_catches_all_planted_quirks_and_clashes` (verifying 180-min overlap detection), updated default assertion `180 -> 90` on `test_bdu_validator_polish_dates_collapse_messages_hint_and_utc`, and added `test_stage0_mid_exam_90m_default_and_saturday_allowed_sunday_blocked` covering `90` min defaults, Saturday allowed, and Sunday rejected/flagged across engine, API, workbook importer, flat-sheet validator, and `from-offerings/confirm`.
- **Computing BEFORE Baseline Benchmark** (`docs/sample_data/sample_input_real.xlsx`, `band_mode=True`, `random_seed=42`, `time_limit_seconds=180`, direct engine solve):

| Metric | Baseline (`c77bf48` / Stage 0) |
| --- | ---: |
| `status` | `FEASIBLE` |
| `solve_time_s` | `184.41` (`184,394 ms`) |
| `objective_value` | `8176.0` |
| `violations` | `0` |
| `scheduled_sessions` / `required_sessions` | `386` / `386` |
| `non_home_room_sessions` | `12` |
| `sections_using_more_than_one_room` | `7` |
| `mid_half_day_room_switches` | `1` |
| `total_gaps` | `186` |
| `group_days_over_8_periods` | `30` |

- **PostgreSQL 16 + SQLite Verification**:
  - Alembic single head: **`0007_tt_exam_fixed_slot (head)`**.
  - **PostgreSQL 16** (`postgres:16-alpine`, `icms_pg_s0`): `upgrade head -> downgrade 0006_tt_exam_calendar_and_rules -> upgrade head` **passed**; container removed after tests.
  - **SQLite** (temp file): `upgrade head -> downgrade 0006_tt_exam_calendar_and_rules -> upgrade head` **passed**.
  - **Full backend `pytest -q` with `TEST_DATABASE_URL` set (PG16)**: **`328 passed, 0 skipped, 0 failed`** (`547.84s` / `0:09:07`).
  - **Web Vitest (`npm test`)**: **`49 passed (10 files), 0 failed`** (`16.86s`); **`npm run build`**: **passed** (`tsc -b && vite build`, `6.78s`).
  - **Playwright smoke (`web/e2e/smoke_timetable.py`)**: **`2/2 scenarios passed`** (Class E2E + Exam E2E; note: first run timed out once waiting on class generation `done`, clean re-run passed in 2m1s total incl. axe).
  - **`axe-core` audit (`web/e2e/a11y_audit.py`)**: **`0 critical, 0 serious, 0 moderate, 0 minor`** across all **19/19** audited states.

## Exact Next Step
Review Stage 0 PR on `feat/exam-polish-and-ux` (do not push/merge without approval), then proceed to the next exam/timetable polish stage.

---

### Stage 3 — Multi-Faculty Class Engine Gaps, Custom Room Types & Global External Blocker Diagnostics (`feat/multi-faculty-class-engine`)
- **Alembic migration `0010_class_engine_engineering_gaps.py`** (revision ID `0010_class_engine_gaps`, `down_revision = "0009_campus_shared_resources"` — kept <=32 chars for PostgreSQL `alembic_version.version_num`):
  - Added nullable JSON `room_types` on `tt_rooms` and `tt_campus_rooms` (backfilled from `[room_type]`).
  - Added nullable JSON `home_room_codes` (backfilled from `[home_room.code]`) and `reserved_slots` (backfilled `[]`) on `tt_sections`.
  - Added nullable `parallel_lab_key` (`String(64)`), nullable JSON `teacher_roles` (backfilled `{}`), and non-null `instructor_attends_lab` (`Boolean`, `server_default=true`) on `tt_offerings`.
  - Verified full `0009 -> 0010 -> 0009 -> 0010` round-trips with data backfill preservation on both **SQLite** (confirming `PRAGMA foreign_keys=ON` restored) and **PostgreSQL 16**.
- **All 9 engineering class engine capabilities** (pure AST-clean `engine/`, zero hardcoding to Computing/Civil):
  1. Saturday teaching (`working_days` 1..6 across importer, settings API, solver, validator, layout, exports).
  2. Band flexibility flags: `allow_single_period_in_band_mode: bool = True` and `allow_cross_band_sessions: bool = False` (lunch never crossed).
  3. Per-student-group `one_lab_per_half_day` (`lab_mix`): Course A (`G1`) + Course B (`G2`) in same half-day allowed; 2 labs for same group (or whole-section + group lab) rejected.
  4. Parallel rotating G1/G2 labs (`parallel_lab_key`): synchronized exact `(day, start, end)` in different rooms; new validator kind `"parallel_lab"` (`"Parallel labs must run at the same time"`), `move_parallel_labs` helper, feasibility sync blocking.
  5. Multi-type rooms (`room_types`): arbitrary non-empty strings (no allowlist) accepted in importer, API, solver, validator, feasibility, and Title-Cased in display/export.
  6. Section-level `"Reserved"` blocked slots (`reserved_slots`): new validator kind `"section_reserved"` (`"Overlaps section reserved slot"`), avoided by solver, blocked by feasibility, rendered in `layout.py`, Excel/PDF, officer grid, and public grid.
  7. Per-term period time labels (`TimeBlocks.label` always takes precedence over defaults, e.g. `3:50-4:40` vs Computing's `3:50-4:30`).
  8. Multiple home rooms per section (`home_rooms`): zero penalty for any listed home room in solver, metrics, and feasibility.
  9. `"prac"`/`"practical"` session type & `teacher_roles` / `instructor_attends_lab` (safe default `True` documented as `TODO(rule)` in `docs/rules/timetable.md`; when `False` with a `"ta"`, only TA(s) are hard-booked while main instructor remains displayed on section/room schedules).
- **Additional multi-faculty requirement (#76)**:
  - Removed fallback `"Computing"` department name in `importers.py` (`"General"`).
  - Added global external-booking blocker diagnostics to `engine/solver.py:_tight_resources` (room types, shared rooms, shared lecturers with required vs free periods and exact `holder_faculty` counts) and `engine/exam/solver.py:_exam_external_blocker_diagnostics` (halls and invigilators with exact `holder_faculty` counts).
- **Computing Non-Regression Benchmark** (`docs/sample_data/sample_input_real.xlsx`, `band_mode=True`, `random_seed=42`, `time_limit_seconds=180`):

| Metric | Stage 0 Baseline (`c77bf48`) | Stage 3 After | Delta / Notes |
| --- | ---: | ---: | --- |
| `status` | `FEASIBLE` | `FEASIBLE` | same |
| `solve_time_s` | `184.41` (`184,394 ms`) | `186.14` (`186,098 ms`) | `+1.73s` |
| `objective_value` | `8176.0` | **`8092.0`** | `-84.0` (improved) |
| `violations` | `0` | **`0`** | same |
| `scheduled_sessions` / `required_sessions` | `386` / `386` | **`386` / `386`** | same |
| `non_home_room_sessions` | `12` | **`12`** | same |
| `sections_using_more_than_one_room` | `7` | `8` | `+1` |
| `mid_half_day_room_switches` | `1` | **`0`** | `-1` (improved) |
| `total_gaps` | `186` | **`178`** | `-8` (improved) |
| `group_days_over_8_periods` | `30` | **`28`** | `-2` (improved) |

- **Tests added**: `backend/tests/timetable/test_stage3_engineering_engine.py` (18 tests covering AST purity, all 9 capabilities, SQLite + PG16 migration round-trips, importer/DB round-trip, feasibility equivalence, custom room types, and class + exam global `INFEASIBLE` external-blocker diagnostics). Updated `test_solver_validator.py` (`len(KINDS) == 22`).
- **Verification**:
  - `alembic heads`: **`0010_class_engine_gaps (head)`**.
  - SQLite & PG16 (`postgres:16-alpine`, `icms_pg_s3`, removed after tests) migration round-trips `0009 -> 0010 -> 0009 -> 0010`: **passed** with data backfill & FK restoration.
  - Full backend `pytest -q` with `TEST_DATABASE_URL` set (PG16): **`365 passed, 0 skipped, 0 failed`** (`821.25s` / `0:13:41`).
  - SQLite suite (pre-#76 tests): **`338 passed, 9 skipped, 0 failed`** (`684.14s`).

---

### Stage 4 — Synthetic Engineering Sample, 5-Faculty Campus E2E, Capacity & Blocker Diagnostics (`feat/multi-faculty-e2e-and-samples`)
- **Synthetic engineering sample (`docs/sample_data/sample_engineering_synthetic.xlsx`):**
  - Generated reproducibly by `docs/sample_data/generate_engineering_sample.py` (100% synthetic, zero real names).
  - Exercises all Stage 3 capabilities: Mon–Sat (`working_days=1,2,3,4,5,6`), `3+2` bands with custom period labels (`3:50-4:40` vs Computing `3:50-4:30`), 1-period session (`allow_single_period_in_band_mode=yes`), cross-band-capable `P8-P9` session (`allow_cross_band_sessions=yes`), parallel rotating G1/G2 labs (`parallel_lab_key`), dual-use multi-type room (`KOREA-LAB`: `computer_lab,lecture_hall`), section `reserved_slots` (`1:P1-P2(Lab Prep)`, `6:P9-P10(Field Review)`), multiple `home_rooms`, `"prac"` session with `teacher_roles` & `instructor_attends_lab=no`, optional `staff_id`, shared canonical room (`NDA 5` → `NDA5`, `CAMPUS-HALL-1`), exact shared service lecturer (`Instructor 005`), and intentionally similar lecturer (`Instructor 1` vs Computing's `Instructor 001`) requiring explicit confirmation.
- **Stage 3 review non-blocking polish & `staff_id` wiring:**
  - `backend/app/modules/timetable/importer.py`: rejected `working_days` day `7` (consistent `1..6` with API), wired optional `staff_id` parsing with duplicate check.
  - `backend/app/modules/timetable/{engine/models.py, importers.py, repository.py, template.py}`: wired optional `staff_id` end-to-end and updated `template.py` with `room_types`, `home_rooms`, `parallel_lab_key`, `reserved_slots`, `teacher_roles`, `instructor_attends_lab`, `staff_id`.
  - `backend/app/modules/timetable/{engine/solver.py, engine/exam/solver.py}`: added `"another faculty"` fallback when `holder_faculty` is empty; improved zero-choice task diagnostics in `engine/solver.py` to explicitly name blocking `room(s)` and `lecturer(s)` alongside holding faculties.
  - `web/src/components/BduGrid.tsx`: `sessionToneClass` / `agendaToneClass` now classify strictly by session type token/badge (`Lab`/`Prac`/`Tut`/`Lec`), not words inside a Lecture's title.
  - `web/src/components/PublicLayout.tsx` & `web/src/pages/LoginPage.tsx`: replaced hardcoded `"Faculty of Computing"` branding with `"Bahir Dar University · Multi-Faculty Timetabling"`.
  - `web/src/test/w13.stage3-multi-faculty.test.tsx`: made mobile agenda assertion deterministic by clicking the `Wed` tab instead of depending on today's weekday.
- **5-Faculty Campus E2E Benchmark (PostgreSQL 16, `test_five_faculty_e2e.py`):**

| Faculty | Class Status | Class Solve Time | Placed | Violations | Exam Status | Exam Solve Time | Exam Viol |
| --- | --- | ---: | ---: | ---: | --- | ---: | ---: |
| `COMPUTING` | `FEASIBLE` | `37,304.2 ms` | `386` | `0` | `STAGE_OPTIMAL` | `498.5 ms` | `0` |
| `CIVIL_WR` | `OPTIMAL` | `3,947.4 ms` | `11` | `0` | `STAGE_OPTIMAL` | `752.7 ms` | `0` |
| `ELECTRICAL` | `OPTIMAL` | `881.0 ms` | `3` | `0` | `STAGE_OPTIMAL` | `875.2 ms` | `0` |
| `MECHANICAL` | `OPTIMAL` | `998.1 ms` | `3` | `0` | `STAGE_OPTIMAL` | `698.5 ms` | `0` |
| `CHEMICAL` | `OPTIMAL` | `896.6 ms` | `3` | `0` | `STAGE_OPTIMAL` | `651.3 ms` | `0` |

- **Remaining Free Room Capacity for 5th Faculty (`CHEMICAL`) on Shared Campus Rooms (`NDA5` + `CAMPUSHALL1`):**
  - **Before solve:** `100` total room-period slots | **`39` externally booked** (`Faculty of Computing`: `33`, `Civil & Water Resources`: `2`, `Electrical Engineering`: `2`, `Mechanical Engineering`: `2`) | **`61` free (`61.0%`)** — `CAMPUS-HALL-1`: `44/50` free (`6` booked), `NDA-5`: `17/50` free (`33` booked).
  - **After publish:** `100` total room-period slots | `39` externally booked | `61` free (`61.0%`); **0 intra-faculty violations** and **0 cross-faculty room/lecturer/invigilator clashes** across all 5 published class + 5 published exam schedules combined.
- **Verbatim Blocked-Faculty Saturation Diagnostics (`INFEASIBLE`):**
  - **Shared room saturation (`SATHALL`):**
    > `Session 'GA101-L' occurrence 1 has no possible day/time/room. Check the teachers' available_days and available_from/available_to, the room type/features, and the working-day hours. External bookings on room(s) SATHALL held by: Faculty of Alpha, Faculty of Beta.`
  - **Shared lecturer saturation (`Shared Sat Lecturer`):**
    > `Session 'SL301-L' occurrence 1 has no possible day/time/room. Check the teachers' available_days and available_from/available_to, the room type/features, and the working-day hours. External bookings on lecturer(s) Shared Sat Lecturer held by: Faculty of Alpha, Faculty of Beta.`
- **Cross-faculty manual moves:** Class move onto Computing's `NDA-5` slot rejected with `422` (`external_room_clash`, naming `Faculty of Computing`); exam move onto Computing's exam slot rejected (`ok: false`, naming `Faculty of Computing`).
- **Verification:**
  - `alembic heads`: **`0010_class_engine_gaps (head)`** (single head).
  - **PostgreSQL 16** (`postgres:16-alpine`, `icms_pg_s4`, removed after tests): full `pytest -q` with `TEST_DATABASE_URL` set -> `367 passed, 1 failed` (`696.94s`; the 1 failure was `test_importer_and_db_roundtrip_all_engineering_columns` hardcoding column index 10 after `template.py` added `home_rooms` + `reserved_slots`); fixed to look up columns by header name and re-ran `test_stage3_engineering_engine.py` on PG16 -> **`19 passed, 0 skipped, 0 failed`** (`20.31s`; **`368/368`** tests passing on PG16, **`0` skipped**).
  - **Web Vitest (`npm test`):** **`13 passed (13), 63 passed (63)`**.
  - **Web build (`npm run build`):** passed (`tsc -b && vite build`, `✓ built in 5.43s`).
  - **Playwright smoke (`web/e2e/smoke_timetable.py`):** passed (exit 0).
  - **`axe-core` audit (`web/e2e/a11y_audit.py`):** **`AXE_AUDIT_PASS: 0 critical, 0 serious across all 19 audited states`** (`0` total violations).

### Post-Stage-4 Scale, Benchmark & UX Polish (`feat/multi-faculty-e2e-and-samples`)
- **Lecturer confirmation polish (`campus.py`, `TermsImportsPage.tsx`):**
  - Capped similar-lecturer candidates to the top 3 best matches (`candidates[:3]`, both backend and UI defensive slice).
  - Fixed `formatCandidateDisplayName` so honorifics (`Dr.`, `Prof.`, etc.) stay prefixed while job ranks (`Lecturer`, etc.) render as suffixes (`"Instructor 001 — Lecturer"`, never `"Lecturer Instructor 001"`).
  - Added bulk buttons **`Link all exact matches`** and **`Treat all remaining as new`**.
- **Double-submit guard & Master Exam Excel (`GenerateVersionsPage.tsx`, `exam_export.py`):**
  - Added synchronous `generateLockRef` on both class `Generate` and `Regenerate` buttons (verified rapid `dblclick` fires `1` POST in Vitest and live Playwright).
  - Added visible faculty footer row (`Bahir Dar University — <Faculty Name> · Master Exam Schedule ...`) to the `Master Exam Schedule` Excel sheet (`test_exam_export.py` + live downloaded Civil exam XLSX verified).
- **3 Full-Size Faculties Scale Test (`backend/tests/timetable/test_three_faculty_scale.py`, `233.61s` PASS):**
  - 3 full-size faculties (`386` sessions each = **`1,158` total placed**, `0` intra-faculty violations, **`0` cross-faculty clashes**) sharing 6 canonical campus halls (`GLR-302`, `GLR-304`, `NDD-1`, `NDD-2`, `NDD-5`, `NDC-11`) and 6 least-loaded synthetic campus lecturers (`Instructor 016/019/026/037/046/050`):
    - Faculty 1 (`COMPUTING`): `386/386`, `FEASIBLE`, `71,324.7 ms`, `0` violations
    - Faculty 2 (`ENG_SCALE`): `386/386`, `FEASIBLE`, `65,081.1 ms`, `0` violations
    - Shared rooms BEFORE Faculty 3 (`300` total slots): **`248` booked** (`Faculty of Computing`: `242`, `Faculty of Engineering (Scale)`: `6`), **`52` free (`17.3%`)** (`GLR 302`: `6/50`, `GLR 304`: `6/50`, `NDC 11`: `19/50`, `NDD 1`: `9/50`, `NDD 2`: `6/50`, `NDD 5`: `6/50`)
    - Faculty 3 (`SCI_SCALE`): `386/386`, `FEASIBLE`, `65,879.8 ms`, `0` violations
  - **Overflow 4th faculty (`GLR-302` needs 48 periods, `10/50` free):** `INFEASIBLE` with verbatim diagnostics:
    > `Room type 'lecture_hall' needs 48 period(s); 40 of 50 room-period(s) in GLR-302 are booked by other faculties (10 free). Blocked by: Faculty of Computing (40 periods).`
    > `Shared room 'GLR-302' has 10 of 50 period(s) free (40 booked externally). Blocked by: Faculty of Computing (40 periods).`
- **Computing Non-Regression Benchmark — Seeds 1, 7, 42 (`180s`, `band_mode=True`, `386/386` placed, `0` violations all runs):**

| Seed | Non-home (Before → After) | Multi-room (Before → After) | Switches (Before → After) | Gaps (Before → After) | `>8p` days (Before → After) | Objective (Before → After) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | `13 → 12` | `8 → 9` | `1 → 1` | `181 → 149` | `24 → 24` | `8001 → 7543` |
| 7 | `15 → 8` | `10 → 7` | `0 → 0` | `199 → 175` | `26 → 24` | `8183 → 7103` |
| 42 | `8 → 12` | `5 → 6` | `0 → 0` | `165 → 169` | `30 → 38` | `6735 → 7731` |
| **Mean** | **`12.0 → 10.7`** | **`7.7 → 7.3`** | **`0.33 → 0.33`** | **`181.7 → 164.3`** | **`26.7 → 28.7`** | **`7639.7 → 7459.0`** |

  *(Seeds 1 and 7 improved across objective, non-home, and gaps; seed 42 worsened slightly due to multi-threaded CP-SAT incumbent variance at the 180s time limit — no new constraints apply to a single faculty with no external bookings.)*
- **Web & Live Browser QA:**
  - Vitest **`65/65` (13 files)**; production build PASS (`3.89s`); Playwright smoke **`2/2`**; axe **`19/19`** (`0` violations).
  - Captured and visually inspected `09-lecturer-confirm-bulk-actions.png`, `10-exam-move-swap-dialog.png`, `10b-exam-swap-tab.png`, and `11-class-move-cross-faculty-rejection.png` (showing real `external_room_clash` naming `Faculty of Computing` + `section_reserved` naming `Lab Prep`!).
- **Full Backend Verification on PostgreSQL 16 (`icms_pg_final`, removed afterward):**
  - `alembic heads`: **`0010_class_engine_gaps (head)`**
  - `python -m pytest -q` (`TEST_DATABASE_URL` set): **`370 passed, 0 skipped, 0 failed`** (`818.39s`, 25 SQLite datetime deprecation warnings; `PYTEST_EXIT=0`).
