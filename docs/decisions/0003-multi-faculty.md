# 0003: Multi-Faculty Architecture for Timetable Module

Date: 2026-12-23
Status: Proposed / Implementing Stage 1
Branch: `feat/multi-faculty-core` (stacked on `feat/exam-polish-and-ux`)

---

## 1. Context & Motivation

Bahir Dar University (BDU) has multiple faculties and institutes (e.g., Faculty of Computing, Faculty of Engineering, College of Science) that each maintain their own class and exam timetables. Previously, `tt_terms` had a globally unique `name`, `tt_departments` had a globally unique `code`, and `timetable_officer` users had unrestricted access to every term in the database.

Stage 1 introduces **strict faculty-level isolation** with minimal, strictly additive changes to `core/`. Stage 2 (deferred) will add cross-faculty shared campus room and lecturer conflict detection without breaking Stage 1 boundaries.

---

## 2. Stage 1 Data Model

### 2.1 New `core` Table: `faculties` (`backend/app/core/faculties.py`)

| Column | Type | Constraints | Notes |
|---|---|---|---|
| `id` | `Integer` | PK, autoincrement | |
| `code` | `String(64)` | UNIQUE, NOT NULL, indexed | Canonical uppercase identifier (e.g. `COMPUTING`) |
| `name` | `String(150)` | NOT NULL | Full official name (e.g. `Faculty of Computing`) |
| `short_name` | `String(64)` | NOT NULL, default `""` | Concise display label (e.g. `Computing`) |
| `is_active` | `Boolean` | NOT NULL, default `True` | Soft disable flag |
| `created_at` | `DateTime(timezone=True)` | NOT NULL, UTC default | |

Default seeded faculty:
- `code = "COMPUTING"`
- `name = "Faculty of Computing"`
- `short_name = "Computing"`

### 2.2 Changes to Existing Tables

1. **`users`** (`core/security.py`):
   - Add `faculty_id: Integer, nullable=True, FK -> faculties.id ON DELETE SET NULL, indexed`.
   - `admin`, `dorm_officer`, `cafeteria_officer`, and `cafeteria_gate` keep `faculty_id = NULL`.
   - `timetable_officer` users are assigned to their faculty (seeded default: `COMPUTING`).

2. **`tt_terms`** (`modules/timetable/models.py`):
   - Add `faculty_id: Integer, NOT NULL, FK -> faculties.id ON DELETE RESTRICT, indexed`.
   - Replace global `UNIQUE(name)` with `UNIQUE(faculty_id, name)` named `uq_tt_terms_faculty_name`.
   - Two different faculties may both have a term named `"2019 Semester I"`.

3. **`tt_departments`** (`modules/timetable/models.py`):
   - Add `faculty_id: Integer, nullable=True, FK -> faculties.id ON DELETE RESTRICT, indexed`.
   - Replace global `UNIQUE(code)` with `UNIQUE(faculty_id, code)` named `uq_tt_departments_faculty_code`.
   - Two different faculties may independently define the same department code (e.g. `SE`, `CS`).
   - `repository.get_or_create_department(db, name, *, code=None, faculty_id=None)` scopes lookup and creation by `faculty_id`.
   - `importers.upsert_import_data_into_term()` passes `faculty_id=term.faculty_id`.

### 2.3 Migration Strategy (`0008_multi_faculty`, `down_revision = "0007_tt_exam_fixed_slot"`)

- Creates `faculties` table.
- Idempotently inserts the default `COMPUTING` faculty row.
- Adds nullable `faculty_id` FK columns on `users`, `tt_terms`, and `tt_departments`.
- **Backfills** all existing `tt_terms`, `tt_departments`, and `users` where `role = 'timetable_officer'` to `COMPUTING.id` (**zero data loss**).
- Enforces `tt_terms.faculty_id` `NOT NULL` via `batch_alter_table` (portable across SQLite and PostgreSQL 16).
- Safely inspects existing unique constraint names on `tt_terms` and `tt_departments`, drops old global constraints, and creates `uq_tt_terms_faculty_name` and `uq_tt_departments_faculty_code`.
- `downgrade()` cleanly restores the exact `0007_tt_exam_fixed_slot` schema (nullable columns dropped, original global unique constraints restored, `faculties` dropped).

---

## 3. Roles & Access Control Rules (Fail-Closed)

| Role | `faculty_id` | Access to `/timetable/*` |
|---|---|---|
| `admin` | `NULL` | Full access to all faculties; ONLY role permitted to call `POST /timetable/faculties` |
| `timetable_officer` | Required (`int`) | Strictly scoped to own `user.faculty_id`. **Fail-closed `403`** when `user.faculty_id is None` or when accessing another faculty's data |
| `dorm_officer` | `NULL` | `403` (unchanged) |
| `cafeteria_officer` | `NULL` | `403` (unchanged) |
| `cafeteria_gate` | `NULL` | `403` (unchanged) |
| Anonymous | N/A | `401` on all officer routes; allowed only on `/public/timetable/*` |

Authoritative identity rule:
- `create_access_token()` includes `faculty_id` as an informational claim.
- `get_current_user()` **always re-reads `user.faculty_id` from the database** so faculty reassignment or removal takes effect immediately without waiting for JWT expiration.

Central helper `_assert_term_access(user, term)` enforced on every officer route in `modules/timetable/router.py`:
- Terms (`GET /timetable/terms`, `POST /timetable/terms`, `settings`, `rooms`, `import/*` including cross-term `batch_id` verification, `generate`, `regenerate`, `versions`, `exams/*`).
- Jobs (`GET /timetable/jobs/{job_id}`, `POST /timetable/jobs/{job_id}/cancel` via `job.term`).
- Versions (`GET`, `grid`, `resources`, `feasible-moves`, `history`, `move`, `swap`, `undo`, `redo`, `publish`, `unpublish`, `export/pdf`, `export/excel`, `exams/move`, `exams/swap`, `export/exam-pdf`, `export/exam-excel` via `version.term`).
- Faculties (`GET /timetable/faculties` returns all active faculties for `admin`, only own faculty for `timetable_officer`, `403` if unscoped; `POST /timetable/faculties` is `admin`-only).

Public read-only routes (`/public/timetable/*`):
- `GET /public/timetable/faculties` — faculties with at least one published **class** version (`code`, `name`, `short_name`, `departments_count`).
- `GET /public/timetable/exams/faculties` — faculties with at least one published **exam** version (`code`, `name`, `short_name`, `departments_count`).
- `GET /public/timetable/departments` & `/exams/departments` — accept optional `?faculty_code=`; include `faculty: { code, name, short_name }` on each department.
- `GET /public/timetable/departments/{department_code}/sections/{section_code}` & `/exams/...` — accept optional `?faculty_code=` to disambiguate identical department codes across faculties; include `faculty: { code, name, short_name }`.
- Drafts, internal IDs, seeds, solver settings, violations, and invigilators are never exposed.

---

## 4. Impact on `core/`, `dorm`, and `cafeteria`

All `core/` changes are **strictly additive** and backward-compatible:

1. `backend/app/core/faculties.py`: new module exporting `Faculty`, `get_faculty_by_code`, `get_or_create_default_faculty`.
2. `backend/app/core/models.py`: imports and re-exports `Faculty` so Alembic discovers it.
3. `backend/app/core/security.py`: adds nullable `User.faculty_id` and `CurrentUser.faculty_id: int | None = None` (default `None` so existing call sites constructing `CurrentUser(id, role, username)` remain valid).
4. `backend/app/core/auth_router.py`: adds `faculty_id`, `faculty_code`, `faculty_name` (all `| None`) to `POST /auth/login` (`user` dict) and `GET /auth/me`. Existing keys are unchanged.
5. `backend/app/core/seed.py`: ensures the default `COMPUTING` faculty exists and attaches `timetable_officer` to `COMPUTING.id` if `faculty_id is None`. Other roles keep `faculty_id = None`.

**Impact on `dorm` and `cafeteria` teammates: ZERO code changes required.** Neither module queries `faculties` or depends on `user.faculty_id`.

---

## 5. Exports

Class and exam PDF/Excel exporters accept an optional `faculty_name: str | None = None` parameter:
- When called from officer routes, `term.faculty.name` is passed and headers render `Bahir Dar University — <Faculty Name>`.
- When omitted (pure engine tests / direct calls), existing output remains unchanged.

---

## 6. Stage 2 Preview (Deferred — Not Implemented in Stage 1)

Stage 2 will address shared campus resources across faculties:
- **Shared campus rooms (`tt_campus_rooms`)**: canonical normalized room code matching across faculties (e.g. `HALL-1A`, `B10-R201`) so two faculties publishing for the same academic term cannot double-book the same physical hall.
- **Shared campus lecturers (`tt_campus_lecturers`)**: auto-link by authoritative `staff_id` or exact normalized name; **similar (fuzzy) names will surface an explicit officer confirmation step — NEVER auto-merge** to prevent false identity merges.
- **Concurrent publish serialization**: acquire a PostgreSQL transaction-scoped advisory lock (`pg_advisory_xact_lock`) keyed by `(academic_year, semester)` (plus a lock table row fallback) during publish so two faculties publishing simultaneously cannot race past cross-faculty conflict checks.

---

## 7. Risks & Mitigations

| Risk | Mitigation |
|---|---|
| Data loss when migrating existing terms/departments/officers | Migration `0008_multi_faculty` inserts `COMPUTING`, adds nullable columns, backfills all existing `tt_terms`, `tt_departments`, and `timetable_officer` users, then tightens `tt_terms.faculty_id` to `NOT NULL`. Tested with seeded `0007` DB on both SQLite and PG16. |
| Cross-faculty data leakage or ID tampering | Every officer route calls `_assert_term_access(user, term)`; import confirm/cancel checks `_batch_term_id(db, batch) == term_id`. Unscoped `timetable_officer` fails closed with `403`. |
| Stale JWT carrying outdated `faculty_id` | `get_current_user()` always reads authoritative `user.faculty_id` from DB. |
| Multiple Alembic heads | Single linear head `0008_multi_faculty` with `down_revision = "0007_tt_exam_fixed_slot"`, verified by `test_alembic_heads.py` and PG16 round-trip. |
| Concurrent cross-faculty publish race | Deferred to Stage 2 (`pg_advisory_xact_lock`); documented above. |
| `TODO(rule)` — Faculty creation & officer management UI | Only `admin` can create faculties via `POST /timetable/faculties`. Confirm with registrar/offices whether faculty-scoped admins or cross-faculty read-only views are required. |
| `TODO(rule)` — Department code uniqueness on legacy SQLite downgrade | If two faculties create identical department codes after upgrading to `0008`, downgrading to `0007` (which enforces global `UNIQUE(code)`) requires resolving duplicates first. |

---

## 8. Stage 2–4 Evolution (Implemented)

Stages 2–4 complete the multi-faculty architecture on top of Stage 1's strict faculty isolation:

- **Stage 2 (`feat/multi-faculty-shared-resources`, migration `0009_campus_shared_resources`):**
  - `tt_campus_rooms` deduplicated strictly by `canonical_room_code()` (e.g., `NDA-5` / `NDA 5` → `NDA5`, `CAMPUS-HALL-1` / `CAMPUSHALL1` → `CAMPUSHALL1`).
  - `tt_campus_lecturers` auto-linked ONLY on exact `staff_id` or exact title-stripped `normalized_name`; similar names (e.g., `Instructor 1` vs `Instructor 001`) always surface a blocking preview confirmation step (`400` if unresolved).
  - Cross-faculty conflict checks across class↔class, exam↔exam, and class↔exam in solvers, validators, feasibility, and manual move/swap, naming the holding faculty.
  - Concurrent publish serialization via PostgreSQL `pg_advisory_xact_lock` + lock table row keyed by `(academic_year, semester)`.
- **Stage 3 (`feat/multi-faculty-class-engine`, migration `0010_class_engine_gaps`):**
  - Arbitrary custom & multi-type rooms (`room_types`, zero allowlist, Title-Cased in display/exports), Saturday teaching (`working_days` `1..6`, Sunday rejected in both API and importer), `allow_single_period_in_band_mode` (default `true`), `allow_cross_band_sessions` (default `false`), per-group `one_lab_per_half_day`, `parallel_lab_key` synchronized rotating labs, section `reserved_slots`, per-term `TimeBlocks.label` precedence, multiple `home_rooms`, `"prac"`/`"practical"` session type, and `teacher_roles`/`instructor_attends_lab` (default `true`, marked `TODO(rule)` in `docs/rules/timetable.md`).
  - Global `INFEASIBLE` external-blocker diagnostics in both class and exam solvers naming blocking rooms/lecturers/halls/invigilators and holding faculties (with `"another faculty"` fallback if holder metadata is blank).
- **Stage 4 (`feat/multi-faculty-e2e-and-samples`):**
  - Optional `staff_id` column wired end-to-end through `importer.py`, `importers.py`, `engine/models.py`, `repository.py`, and `template.py` (alongside `room_types`, `home_rooms`, `parallel_lab_key`, `reserved_slots`, `teacher_roles`, `instructor_attends_lab`).
  - 100% synthetic engineering sample `docs/sample_data/sample_engineering_synthetic.xlsx` generated by `docs/sample_data/generate_engineering_sample.py`.
  - 5-faculty Campus E2E, remaining free room capacity, and saturation blocker diagnostics suite `backend/tests/timetable/test_five_faculty_e2e.py` (runs on both SQLite and PostgreSQL 16).
  - Neutral multi-faculty branding in `web/src/components/PublicLayout.tsx` and `web/src/pages/LoginPage.tsx`, and strict badge/type-token classification in `web/src/components/BduGrid.tsx`.
