# 0002: Timetable Module Port Plan

Date: 2026-12-15 (amended 2026-12-15)
Branch: `feat/timetable-module`
Source prototype (read-only): `C:\Users\hp\Desktop\TimetableApp` (FastAPI + OR-Tools CP-SAT, 214 passing tests)

---

## 1. Prototype File Map

Every file in the prototype's `app/` package is categorized by portability:

| Prototype file | Lines | Category | ICMS destination & notes |
|---|---:|---|---|
| `app/models.py` | 186 | **Pure Python (portable)** | `backend/app/modules/timetable/engine/models.py`. Frozen dataclasses (`Issue`, `Settings`, `TimeBlock`, `Teacher`, `Room`, `Section`, `Course`, `Session`, `Placement`, `ImportData`, `ImportResult`). Zero web/DB imports. |
| `app/rules.py` | 460 | **Pure Python (portable)** | `backend/app/modules/timetable/engine/rules.py`. Shared hard-rule helpers (`room_fits`, `teacher_allows`, `window_starts`, `half_days`, `bands`, `band_starts`, `allowed_lengths`, `band_aligned`, `half_of_block`, `pair_key`, `paired_lab_keys`, `lab_block_key`, `section_lab_block_counts`, `lab_half_day_blocks`) and quality metrics (`group_day_metrics`, `afternoon_metrics`, `rooms_per_section`, `lab_half_day_metrics`, `lab_mix_details`). Decoupled `normalize_key` into `engine/keys.py` so `engine/` has zero dependency on `openpyxl` or the importer. |
| `app/solver.py` | 1,020 | **Pure Python (portable)** | `backend/app/modules/timetable/engine/solver.py`. Two-phase CP-SAT solver (`SolveOptions`, `SolveResult`, `solve`) with preflight checks, hard model, soft objective, warm-start hinting, and `threading.Event` cancellation via `StopSearch()`. |
| `app/validator.py` | 429 | **Pure Python (portable)** | `backend/app/modules/timetable/engine/validator.py`. Independent post-solve placement validator (`KINDS` — 18 kinds, `Violation`, `ValidationReport`, `validate`). Reads only `ImportData` and `tuple[Placement, ...]`. |
| `app/seeding.py` | 19 | **Pure Python (portable)** | `backend/app/modules/timetable/engine/seeding.py`. Seed helpers (`draw_seed`, `next_cli_seed`). |
| `app/labels.py` | 61 | **Pure Python (portable)** | `backend/app/modules/timetable/engine/labels.py`. Honest version display labels and comparison detail (`version_detail`, `version_display`). |
| `app/importer.py` | 1,407 | **Portable parsing logic (adapt to core import framework)** | `backend/app/modules/timetable/importer.py` (T4). Workbook sheet/column parsing, time normalization, row-level `Issue` reporting, cross-sheet validation, lab-pair validation. Adapt to ICMS `core` preview-then-commit import framework; keep pure `normalize_key` in `engine/keys.py`. |
| `app/layout.py` | 559 | **Pure Python (portable)** | `backend/app/modules/timetable/layout.py` (T8). Shared grid & band span builder (`build_day_grid`, `build_resource_spans`, `grid_to_matrix`, `block_label`, `ethiopian_range`, height distribution). Used by PDF, Excel, and JSON preview. |
| `app/export.py` | 1,290 | **Portable (DB-fed instead of in-memory)** | `backend/app/modules/timetable/export.py` (T8). ReportLab BDU-style PDF (Section, Teacher, Room pages) and openpyxl Excel workbook export. Always validates first and raises `ExportRefused` on any violation. Preserves exact `3:50-4:30` label from BDU source docs. |
| `app/exam.py` | 1,132 | **Portable (split pure engine vs importer/export)** | Split into `engine/exam_solver.py` + `engine/exam_validator.py` (or `exam/` subpackage) in T7: separate exam dataclasses, CP-SAT solver, 11-kind independent validator, importer, and PDF/Excel export. |
| `app/preview.py` | 379 | **Portable (adapt to API responses)** | `backend/app/modules/timetable/preview.py` (T5/T9). Builds JSON grid payloads (`section_view`, `teacher_view`, `room_view`) using `layout.py`. |
| `app/template.py` | 337 | **Portable** | `backend/app/modules/timetable/template.py` (T4). Generates blank valid `.xlsx` template with example rows and README sheet. |
| `app/main.py` | 1,297 | **Tied to single-user in-memory session (DO NOT COPY)** | **Replace completely** in T3–T9 with PostgreSQL-backed SQLAlchemy models, `repository.py`, FastAPI `APIRouter`, `core` RBAC (`timetable_officer`, `admin`), `core` audit logging, and background job state table. Pure version-diff helpers (`version_key`, `count_changed_placements`, `find_duplicate_version`, `select_version_to_drop`, `total_gaps`, `version_metrics`) extracted into `engine/versions.py` in T2. |
| `app/static/*` | — | **Not ported** | ICMS uses the React + Vite + TypeScript dashboard in `web/`. |
| `run.py`, `start.bat`, `scripts/*` | — | **Not ported** | Standalone desktop runner and prototype experiment scripts. |

---

## 2. Database Data Model (PostgreSQL / SQLAlchemy 2.x)

All timetable tables use a `tt_` prefix and never join directly to `dorm` or `cafeteria` tables. Changes are applied strictly via Alembic migrations.

### Core Term & Master Data Entities

1. **`tt_terms`**
   - `id` (UUID / int PK)
   - `name` (str, unique, e.g. `"2019 Semester I"`)
   - `academic_year` (str)
   - `semester` (str)
   - `working_days` (JSONB list of ints, default `[1, 2, 3, 4, 5]`)
   - `default_settings` (JSONB — solver settings keys, see Section 4)
   - `created_by` (FK -> staff user id via `core`), `created_at`, `updated_at`

2. **`tt_time_blocks`**
   - `id` (PK), `term_id` (FK -> `tt_terms.id`, cascade delete)
   - `code` (str, e.g. `"P1"`, `"LUNCH"`), unique per `(term_id, code)`
   - `start_minute` (int, minutes since midnight), `end_minute` (int)
   - `kind` (enum: `teaching` | `lunch`)
   - `band` (int nullable; `None` for lunch)
   - `label` (str, exact printed time label e.g. `"3:50-4:30"`)
   - `sort_order` (int)

3. **`tt_departments`**
   - `id` (PK), `code` (str, unique), `name` (str)

4. **`tt_rooms`**
   - `id` (PK), `term_id` (FK -> `tt_terms.id`)
   - `code` (str, unique per term), `display_name` (str), `building` (str)
   - `capacity` (int)
   - `room_type` (str, e.g. `"lecture_hall"`, `"project_lab"`)
   - `is_lab` (bool, derived/explicit flag)
   - `has_projector` (bool, convenience flag synced with `features`)
   - `features` (JSONB list of str, e.g. `["PROJECTOR", "GPU"]`)
   - `import_batch_id` (nullable FK -> `core` import history)

5. **`tt_sections`**
   - `id` (PK), `term_id` (FK -> `tt_terms.id`), `department_id` (FK -> `tt_departments.id`)
   - `code` (str, unique per term, e.g. `"SE-3A"`)
   - `display_name` (str, e.g. `"SE 3rd A"`)
   - `program` (str)
   - `year_of_study_label` (str, e.g. `"3rd Year"` / `"3"`) and `year` (int)
   - `size` / `enrollment` (int), `group1_enrollment` (int), `group2_enrollment` (int)
   - `home_room_id` (nullable FK -> `tt_rooms.id`, soft preference only)
   - `import_batch_id` (nullable FK -> `core` import history)

6. **`tt_courses`**
   - `id` (PK), `term_id` (FK -> `tt_terms.id`)
   - `code` (str, unique per term), `name` (str), `credits` (int nullable)
   - `import_batch_id` (nullable FK -> `core` import history)

7. **`tt_teachers`**
   - `id` (PK), `term_id` (FK -> `tt_terms.id`)
   - `staff_id` (str nullable; **partial unique index on `(term_id, staff_id)` where `staff_id IS NOT NULL`**). Preferred identity key when provided; `name` is kept as the fallback match key (unique per term) for workbooks that omit `staff_id`.
   - `name` (str, unique per term), `title` (str)
   - `available_days` (JSONB list of ints)
   - `available_from_minute` (int nullable), `available_to_minute` (int nullable)
   - `max_minutes_per_day` (int nullable), `max_minutes_per_week` (int nullable)
   - `import_batch_id` (nullable FK -> `core` import history)

8. **`tt_offerings`** (maps to prototype `Session`)
   - `id` (PK), `term_id` (FK -> `tt_terms.id`), `course_id` (FK -> `tt_courses.id`)
   - `code` (str, unique per term, max 32 chars)
   - `name` (str, fallback display name)
   - `session_type` (enum: `lecture` | `tutorial` | `lab` | `lec_tut`)
   - `is_lab` (bool, true when `session_type == "lab"`)
   - `weekly_frequency` (int, sessions per week)
   - `consecutive_periods` (int)
   - `scope` (enum: `whole_section` | `group`)
   - `group_code` (str nullable: `"G1"` or `"G2"` when `scope == "group"`)
   - `min_capacity` (int)
   - `required_room_type` (str)
   - `required_features` (JSONB list of str)
   - `pair_key` (str nullable, links two G1/G2 lab offerings into a hard lab pair)
   - `import_batch_id` (nullable FK -> `core` import history)
   - Many-to-many join tables:
     - **`tt_offering_sections`** (`offering_id`, `section_id`) — supports combined lectures across multiple sections
     - **`tt_offering_teachers`** (`offering_id`, `teacher_id`) — supports co-taught sessions

### Versioning, Generation Jobs & Placements (Term-Wide)

Versions and generation jobs are **term-wide** (no `department_id` column on `tt_versions` or `tt_generation_jobs`), because BDU departments share common lecture halls, labs, and lecturers across the faculty. **Public read-only views (T9)** read the single term-wide `published` version and filter placements by `section.department_id` (and section code).

9. **`tt_generation_jobs`** (background solver tracking for T5)
   - `id` (PK), `term_id` (FK -> `tt_terms.id`)
   - `schedule_type` (enum: `class` | `exam`)
   - `status` (enum: `queued` | `running` | `done` | `failed` | `cancelled`)
   - `time_limit_seconds` (int), `seed` (int nullable), `settings_snapshot` (JSONB)
   - `version_id` (nullable FK -> `tt_versions.id`)
   - `diagnostics` (JSONB list of str), `error_message` (text nullable)
   - `started_at`, `finished_at`, `created_by`
   - **Startup recovery**: on backend startup, any `tt_generation_jobs` row left in status `running` (e.g. after a process crash or container restart) is automatically marked `failed` with a clear error message and `finished_at` timestamp.

10. **`tt_versions`**
    - `id` (PK), `term_id` (FK -> `tt_terms.id`)
    - `schedule_type` (enum: `class` | `exam`, default `class`)
    - `version_number` (int, sequential per `(term_id, schedule_type)`)
    - `status` (enum: `draft` | `published`, default `draft`)
    - **Partial unique index**: at most ONE `published` version per `(term_id, schedule_type)`.
    - **Cap**: max 10 kept versions per `(term_id, schedule_type)`; when an 11th arrives, drop the worst-objective non-published, non-selected draft version (matching prototype Stage 14 rule).
    - `seed` (int nullable)
    - `settings_json` (JSONB — snapshot of settings used for this solve; does not store deprecated `regen_*` keys)
    - `score` / `objective_value` (float nullable), `objective_bound` (float nullable), `objective_gap_percent` (float nullable)
    - `solver_status` (str: `OPTIMAL` | `FEASIBLE` | `INFEASIBLE` | `UNKNOWN` | `CANCELLED`)
    - `runtime_ms` (int nullable), `first_solution_ms` (int nullable)
    - `metrics_json` (JSONB — `group_day_metrics`, `rooms_per_section`, `total_gaps`, etc.)
    - `manually_edited` (bool, default `False`)
    - `published_at` (timestamp nullable), `published_by` (nullable staff user id)
    - `created_by`, `created_at`

11. **`tt_placed_sessions`** (maps to prototype `Placement`)
    - `id` (PK), `version_id` (FK -> `tt_versions.id`, cascade delete)
    - `offering_id` (FK -> `tt_offerings.id`)
    - `occurrence` (int, 0-based)
    - `day` (int, 1=Monday .. 7=Sunday)
    - `start_minute` (int), `end_minute` (int)
    - `start_period_code` (str, e.g. `"P1"`)
    - `room_id` (FK -> `tt_rooms.id`)
    - `group_code` (str nullable: `"G1"`, `"G2"`, or `None` for whole section — denormalised from offering for fast queries)

12. **`tt_violations`**
    - `id` (PK), `version_id` (FK -> `tt_versions.id`, cascade delete)
    - `kind` (str — one of the 18 class kinds or 11 exam kinds)
    - `message` (text)
    - `created_at` (timestamp)
    - Replaced atomically on every validation / manual adjustment.

### Exam Schedule Entities (T7 — Separate Mode on Same Term)

13. **`tt_exam_slots`**
    - `id` (PK), `term_id` (FK -> `tt_terms.id`)
    - `code` (str, unique per term), `label` (str), `sort_order` (int)

14. **`tt_exam_invigilators`**
    - `id` (PK), `term_id` (FK -> `tt_terms.id`)
    - `name` (str, unique per term), `available_days` (JSONB list of day strings)

15. **`tt_exams`**
    - `id` (PK), `term_id` (FK -> `tt_terms.id`)
    - `code` (str, unique per term), `course_code` (str), `course_name` (str)
    - `common_group` (str nullable — forces exact same day + slot across sections)
    - `min_capacity` (int)
    - `import_batch_id` (nullable FK -> `core` import history)
    - Many-to-many join tables (replacing JSON lists):
      - **`tt_exam_sections`** (`exam_id` FK -> `tt_exams.id` cascade delete, `section_id` FK -> `tt_sections.id`, composite PK `(exam_id, section_id)`)
      - **`tt_exam_invigilator_links`** (`exam_id` FK -> `tt_exams.id` cascade delete, `invigilator_id` FK -> `tt_exam_invigilators.id`, composite PK `(exam_id, invigilator_id)`)

16. **`tt_exam_placements`**
    - `id` (PK), `version_id` (FK -> `tt_versions.id`, cascade delete)
    - `exam_id` (FK -> `tt_exams.id`)
    - `day_label` (str), `slot_id` (FK -> `tt_exam_slots.id`), `room_id` (FK -> `tt_rooms.id`)

---

## 3. Validator's 18 Rule Kinds (Class Timetable)

Exact list from `app/validator.py` (`KINDS`):

| # | Kind | Hard rule checked |
|---:|---|---|
| 1 | `teacher_clash` | Two overlapping placements share a teacher on the same day. |
| 2 | `room_clash` | Two overlapping placements occupy the same room on the same day. |
| 3 | `group_clash` | Two overlapping placements occupy the same student group (`SECTION G1` or `SECTION G2`; whole-section occupies both) on the same day. |
| 4 | `lunch` | A placement overlaps any `lunch` time block. |
| 5 | `day` | A placement is scheduled on a day not in `settings.working_days`. |
| 6 | `block` | End <= start, start is not a teaching block start, span does not cover `consecutive_periods` contiguous teaching blocks, or end != `start + consecutive_periods * 60`. |
| 7 | `room` | Placement references an unknown `room_code`. |
| 8 | `room_capacity` | Assigned room capacity < `session.min_capacity`. |
| 9 | `room_type` | Assigned room `room_type` != `session.required_room_type` (case-insensitive). |
| 10 | `room_feature` | Assigned room is missing one or more of `session.required_features`. |
| 11 | `availability` | Unknown teacher, or placement falls on a day outside `teacher.available_days`, before `available_from`, or after `available_to`. |
| 12 | `workload` | Teacher exceeds `max_minutes_per_day` on any day or `max_minutes_per_week` across the week. |
| 13 | `occurrence` | Session does not have exactly `weekly_frequency` placements, or occurrence indices `0..weekly_frequency-1` are missing/duplicated/out of range. |
| 14 | `repeated_day` | A session with `weekly_frequency > 1` has more than one occurrence on the same day. |
| 15 | `unknown_session` | Placement references a `session_code` not present in `ImportData.sessions`. |
| 16 | `band` | When `band_mode=True`, placement is not aligned to whole consecutive bands within one half-day. |
| 17 | `pair` | Two sessions sharing a non-empty `pair_key` are not on the same day, not in the same half-day, not back-to-back with no gap, or not in the same physical room. |
| 18 | `lab_mix` | When `one_lab_per_half_day=True`, a section has more than 1 lab block (a G1/G2 lab pair counts as 1 block) in the same half-day. |

*(Exam mode has 11 separate validator kinds in `app/exam.py`: `unknown_exam`, `occurrence`, `day`, `slot`, `room`, `room_capacity`, `room_clash`, `section_daily_limit`, `common_course_sync`, `invigilator_clash`, `invigilator_availability`.)*

---

## 4. Solver Settings Keys

Active settings stored in the model (`tt_terms.default_settings` / `tt_versions.settings_json`):

| Key | Type | Default | Role / Phase |
|---|---|---|---|
| `title` | `str` | `""` | Header title printed on PDF/Excel exports. |
| `working_days` | `tuple[int, ...]` | `(1, 2, 3, 4, 5)` | Allowed teaching days (1=Monday .. 7=Sunday). |
| `solver_time_limit_seconds` | `int` | `120` | Total two-phase CP-SAT wall-time budget (Phase 1 uses `min(60s, 0.6 * limit)`). |
| `ethiopian_time_labels` | `bool` | `False` | Adds Ethiopian clock labels when `TimeBlock.label` is not explicitly provided. |
| `band_mode` | `bool` | `False` | **Hard** (both phases): restricts sessions to whole consecutive bands in one half-day (2+3 morning, 2+3 afternoon). Also disables the non-band early/late slot penalty. |
| `w_gap` | `int` | `10` | **Soft** (Phase 2): penalty per idle gap period inside a student group's day. |
| `w_day_length` | `int` | `1` | **Soft** (Phase 2): penalty per last-period index on occupied student group-days. |
| `w_home_room` | `int` | `40` | **Soft** (Phase 2): penalty per non-home room (or extra distinct room if no `home_room`) used by a section's non-lab, non-combined sessions. |
| `w_afternoon` | `int` | `20` | **Soft** (Phase 2): penalty `w_afternoon * max(0, A - 1)` for non-lab sessions `A` in the afternoon half-day (labs exempt). |
| `w_start` | `int` | `8` | **Soft** (Phase 2): penalty `w_start * L` for leading empty teaching periods `L` before a group's first class of the day. |
| `one_lab_per_half_day` | `bool` | `True` | **Hard** (both phases): at most one lab block per section per half-day. |
| `random_seed` | `int \| None` | `None` | Optional integer seed for deterministic first solve; regenerations always draw fresh seeds. |

**Deprecated legacy keys removed from the model**: `regen_tolerance_percent` and `regen_min_change_percent` are NOT stored in `tt_terms.default_settings`, `tt_versions.settings_json`, or the ICMS DB models. Legacy `.xlsx` workbooks may still contain these rows in `Settings`; the T4 importer accepts and ignores them (recording no error unless their value is malformed).

Additional fixed soft penalties inside `_add_objective` (candidates for future `TODO(rule)` configurability if the office asks):
- Group day-spread penalty: `50 * (len(working_days) - used_days)`
- Teacher > 6 periods/day penalty: `20 * over`
- Non-band-mode first/last slot penalty: `3` per placement

---

## 5. Prototype Test Mapping & Audit

### 5.1 Engine Test Audit (Prototype → Ported T2 Suite)

Every prototype test file that contains engine (models / rules / solver / validator / seeding / labels / versions) tests is accounted for below. Total ported in T2: **72 tests** across 8 files in `backend/tests/timetable/engine/`.

| Prototype file | Proto count | Engine tests in proto | Ported file (`backend/tests/timetable/engine/`) | Ported count | Difference & Disposition |
|---|---:|---:|---|---:|---|
| `test_solver_validator.py` | 19 | 19 | `test_solver_validator.py` | 21 | **+2 added**: all 19 prototype tests ported 1:1; added `test_validator_has_all_18_rule_kinds` and `test_unknown_room_violation` so all 18 `KINDS` are directly exercised. |
| `test_band_mode.py` | 7 | 6 | `test_band_mode.py` | 7 | **All 6 pure-engine tests ported 1:1** (+1 new `test_band_mode_solver_places_only_band_aligned`). The 7th prototype test (`test_bdu_sample_band_mode_import_and_solve`) uses `read_workbook` on `sample_input_bdu.xlsx` (importer part deferred to T4; band-mode real solve covered by `test_real_sample_solve.py`). |
| `test_consecutive_bands.py` | 5 | 3 | `test_consecutive_bands.py` | 3 | **All 3 pure-engine tests ported 1:1** (`window_starts` lengths, 5-period validator acceptance, G1/G2 different lengths). Remaining 2 prototype tests are non-engine and explicitly deferred: `test_possible_start_blocks_allows_2_3_and_5_not_only_one_band` (importer → T4 `backend/tests/timetable/test_importer.py`) and `test_lab_entry_prints_lab_name_then_teacher_lecture_unchanged` (export → T8 `backend/tests/timetable/test_export.py`). |
| `test_stage8.py` | 39 | 15 | `test_pairs_and_home_room.py` | 14 (of 17) | **All 15 pure-engine tests covered** (1 merged: `test_rooms_per_section_metric_shape` merged into `test_home_room_soft_preference_prefers_home_room`; `test_validator_pair_not_same_half_day` checked inside `test_validator_catches_broken_pair_with_gap`). Remaining 24 prototype tests are non-engine: 17 importer tests (→ T4 `backend/tests/timetable/test_importer.py`), 7 PDF/template/summary tests (→ T4/T8 `backend/tests/timetable/test_export.py`). |
| `test_stage9.py` | 13 | 6 | `test_pairs_and_home_room.py` | 3 (of 17) | **All 6 pure-engine tests covered via 3 focused tests** (merged: `test_afternoon_penalty_metric_math` + `test_afternoon_labs_excluded` → `test_afternoon_penalty_metric_math_and_labs_excluded`; `test_w_afternoon_setting_keys_defaults_and_override` + `test_afternoon_zero_vs_default_still_feasible_and_valid` → `test_w_afternoon_setting_keys_defaults_and_zero_override_feasible`; `test_group_day_metrics_includes_stage9_and_stage8` merged into `test_group_day_metrics_shape_and_math`; `test_no_balance_days_term` covered by `test_afternoon_preference_avoids_two_afternoon_lectures_and_exempts_labs`). Remaining 7 prototype tests are non-engine: 1 importer test (→ T4 `backend/tests/timetable/test_importer.py`), 6 PDF/Excel/preview height tests (→ T8 `backend/tests/timetable/test_export.py`). |
| `test_stage11.py` | 4 | 3 | `test_start_early.py` | 3 | **All 3 pure-engine tests ported 1:1**. Remaining 1 prototype test (`test_importer_w_start_read_default_and_clear_errors`) tests Excel `Settings` parsing of `w_start` and is deferred to T4 (`backend/tests/timetable/test_importer.py`). |
| `test_stage12.py` | 9 | 9 | `test_lab_half_day.py` | 9 | **All 9 tests ported 1:1** (0 difference). |
| `test_stage13.py` | 9 | 2 | `test_versions_and_seeding.py` | 2 (of 9) | **Both pure-engine tests ported 1:1** (`test_difference_key_ignores_room_and_occurrence_but_not_slot` → `test_duplicate_detection_ignores_room_and_occurrence`, `test_solver_seeded_generation_is_reproducible`). Remaining 7 prototype tests are non-engine: 4 importer settings tests (→ T4), 3 in-memory API/export version tests (→ T3/T5/T8). |
| `test_stage14.py` | 14 | 3 | `test_versions_and_seeding.py` | 7 (of 9) | **All 3 pure seeding/label/duplicate engine behaviors ported** (`next_cli_seed`, `version_detail`/`version_display`, duplicate rejection) **+4 new pure-engine tests** (`test_engine_has_no_web_or_database_imports`, `test_draw_seed_avoids_excluded_and_stays_in_range`, `test_select_version_to_drop_enforces_max_10_and_protects_published`, `test_total_gaps_and_version_metrics`, `test_solver_honours_pre_set_cancel_event`). Remaining 11 prototype tests are non-engine: 2 importer tests (→ T4), 9 API/CLI/JS/template tests (→ T5/T8; JS/CLI dropped because ICMS replaces `app/static/` with React in `web/`). |
| `test_real_sample.py` | 2 | 1 | `test_real_sample_solve.py` | 3 | **Solver benchmark ported and expanded to 3 tests**: dimensions (386/30/136/39), 0-violation solve, and deliberately broken real timetable caught by validator. Importer-only test (`test_real_sample_imports_with_zero_errors`) deferred to T4; PDF completeness assertion deferred to T8. |
| `test_sample_solve.py` | 1 | 1 | `test_real_sample_solve.py` | — | **Superseded / merged**: `sample_input.xlsx` (18 sections, 254 sessions) is strictly smaller than `sample_input_real.xlsx` (30 sections, 386 sessions) already solved and validated in `test_real_sample_solve.py`. |

### 5.2 Remaining Non-Engine Prototype Tests (Deferred to T3–T9)

| Prototype test file (tests) | Target ICMS test file | Target task |
|---|---|---|
| *(new)* Repository round-trip, 10-version cap, 1-published constraint | `backend/tests/timetable/test_repository.py` | T3 |
| `test_importer.py` (28), `test_sample_import.py` (1), `test_stage12_importer.py` (5), plus importer subsets of `stage8/9/11/13/14`, `band_mode`, `consecutive_bands`, `real_sample` | `backend/tests/timetable/test_importer.py` | T4 |
| `test_api_e2e.py` (4), API subsets of `stage13/14`, plus RBAC 401/403 & startup job-recovery tests | `backend/tests/timetable/test_api_routes.py` | T5 |
| `test_manual_adjust.py` (5) | `backend/tests/timetable/test_manual_adjust.py` | T6 |
| `test_exam_scheduling.py` (6) + 30-section benchmark | `backend/tests/timetable/test_exam_scheduling.py` | T7 |
| `test_export.py` (8), `test_pdf_layout.py` (16), `test_stage7_fixes.py` (13), `test_stage8_completeness.py` (6), `test_stage9_1.py` (6), plus export subsets of `stage8/9`, `consecutive_bands`, `real_sample` | `backend/tests/timetable/test_export.py` | T8 |
| *(new)* Public read-only endpoints (draft hidden, 404 unpublished, department filter via `section.department_id`, no internal fields) | `backend/tests/timetable/test_public_api.py` | T9 |

---

## 6. Open Questions & `TODO(rule)` Items

1. **Fixed 10-period day (`docs/rules/timetable.md`)**: Marked `(TO CONFIRM: ten-period day)`. The engine computes periods/bands dynamically from `TimeBlock` rows, so changing the day structure requires only data changes, not solver changes — but BDU's default template assumes 5 morning + lunch + 5 afternoon (2+3 / 2+3 bands).
2. **Lab rooms and projectors (`docs/rules/timetable.md` & `README_real_data.md`)**: Marked `(TO CONFIRM: lab rooms and projectors)`. Real sample data assumes 60-seat lab rooms and projectors in all lecture halls until BDU confirms its inventory.
3. **Public teacher view (T9)**: `docs/rules/timetable.md` and `README.md` mention public read-only timetable **by section** only; they do not explicitly allow a public teacher timetable view. Until confirmed, T9 will expose only department/section public endpoints (`TODO(rule): confirm whether public teacher view is permitted`).
4. **Core interfaces needed before T3**: `backend/app/core/` and `backend/alembic/` are currently empty (Stage 0 has not landed yet). T1 and T2 are complete; T3 is paused until `core` provides `Base`, DB session dependency/factory, `settings`, and Alembic setup.
