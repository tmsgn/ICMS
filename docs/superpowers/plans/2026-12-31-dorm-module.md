# Dorm Module Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build the ICMS dorm module (version 1): dorm inventory, proctor accounts, per-semester
allocation cycles with ordered-fill allocation, review and manual changes, approve and publish,
proctor occupancy verification, exports, and the web dashboard pages.

**Architecture:** A FastAPI module in `backend/app/modules/dorm/`. Its parts:
- `allocator.py` and `checks.py`: pure functions with no database access.
- Service files that load and save through SQLAlchemy.
- Two routers: officer and proctor.

Imports reuse `app.core.imports`: a registered importer, plus dorm wrapper routes for database-aware
checks. React pages live in `web/src/pages/dorm/`.

**Tech Stack:** Python 3.13 (in `backend/.venv`), FastAPI, SQLAlchemy 2, Alembic, openpyxl,
ReportLab, pytest. React 18, TypeScript, TanStack Query, Vitest.

**Spec:** `docs/superpowers/specs/2026-12-31-dorm-module-design.md`. Read it first. Section numbers
below (§) refer to it.

## Global Constraints

- Follow `AGENTS.md`:
  - stay inside `backend/app/modules/dorm/`, `backend/tests/dorm/` and `web/src/pages/dorm/`,
  - shared files (`core/roles.py`, `app/main.py`, `alembic/env.py`, `web/src/App.tsx`,
    `web/src/components/Layout.tsx`, `web/src/api/client.ts`) change only in the tasks that name
    them, and are flagged in the PR description,
  - no imports from `app.modules.timetable`.
- Every table name starts with `dorm_`. One migration: `backend/alembic/versions/0011_dorm_tables.py`
  with `revision = "0011_dorm_tables"` and `down_revision = "0010_class_engine_gaps"`.
- Student IDs always go through `app.core.student_id.normalise()`.
- Officer routes use `require_roles(ROLE_ADMIN, ROLE_DORM_OFFICER)`. Proctor routes use
  `require_roles(ROLE_DORM_PROCTOR)`.
- Error codes:
  - 404 for missing objects (and for a proctor `user_id` whose role is not `dorm_proctor`),
  - 409 for a wrong cycle state or a refused change,
  - 400 for a bad upload,
  - 403 for a proctor touching another proctor's block.
- Audit every import commit (core does this), allocation run, manual change, approve, reopen,
  publish, close, verification and proctor-account change. Audit details never contain a password.
- Default room capacity is `6`: `DEFAULT_ROOM_CAPACITY = 6` in `models.py`, marked `TODO(rule)`.
- Run the backend from `backend/` with `.venv/Scripts/python.exe -m pytest -q` (plain `python` is
  not on the owner's PATH). Run web tests from `web/` with `npm test`.
- Commit format: `type(dorm): message`, ending with the line
  `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
- Each group of tasks is its own branch off `main`, as listed in each task header. Open a PR per
  branch, reviewed by a teammate. Never push to `main`.

## Review Focus

1. **Excel cells come in as numbers.** A batch cell `2016` arrives as `2016.0`, a room `204` as
   `204.0`, and an ID as `1601234`. Expect `"2016"`, `"204"` and `BDU1601234`, never `"2016.0"`.
   Pinned in Task 5 and Task 7.
2. **Department spelling varies.** `Software Engineering` and `software engineering ` are one
   department for grouping and ordering, and the first spelling seen is displayed. Pinned in Task 3.
3. **Bed labels sort naturally.** Beds `1`…`10` fill in order 1, 2, …, 10, not 1, 10, 2. Pinned
   in Task 3.
4. **Re-uploading the student list after generating clears the allocation.** The cycle returns to
   draft and the preview says so before confirming. It must not leave allocations pointing at
   deleted students. Pinned in Task 7.
5. **A deactivated proctor's existing token stops working at once**, not only at the next login.
   Pinned in Task 6.

---

## Prerequisite (once, before Task 1)

- [ ] From `backend/`, run `.venv/Scripts/python.exe -m pip install -r requirements-dev.txt`.
  Expected: it finishes without errors.
- [ ] Run `.venv/Scripts/python.exe -m pytest -q`. Expected: the existing suite passes. Record the
  pass count in the first PR description. If anything fails before you change code, stop and tell
  the owner.
- [ ] From `web/`, run `npm install` and then `npm test`. Expected: all pass.

---

### Task 1: `dorm_proctor` role (core)

Branch: `feat/core-dorm-proctor-role`

**Files:**
- Modify: `backend/app/core/roles.py`
- Modify: `web/src/api/client.ts` (the `UserRole` union)
- Modify: `web/src/components/Layout.tsx` (the role label map)
- Test: `backend/tests/core/test_dorm_proctor_role.py`

**Interfaces:**
- Produces: `ROLE_DORM_PROCTOR = "dorm_proctor"` in `app.core.roles`, appended last to
  `ALL_ROLES`. Web `UserRole` includes `"dorm_proctor"`, with the label `"Dormitory Proctor"`.

- [ ] **Step 1: Write the failing tests**

```python
from app.core.roles import ALL_ROLES, ROLE_DORM_PROCTOR, require_roles

def test_dorm_proctor_role_registered():
    assert ROLE_DORM_PROCTOR == "dorm_proctor"
    assert ALL_ROLES[-1] == "dorm_proctor"

def test_require_roles_accepts_dorm_proctor():
    require_roles(ROLE_DORM_PROCTOR)  # must not raise

def test_seed_creates_dorm_proctor_user(sqlite_db):  # fixture from tests/core/conftest.py
    from app.core.seed import seed_users
    session, _, _ = sqlite_db
    rows = seed_users(session)
    assert ("dorm_proctor", "dorm_proctor") in {(u, r) for u, r, _ in rows}
```

- [ ] **Step 2: Run and confirm they fail.** Run
  `.venv/Scripts/python.exe -m pytest tests/core/test_dorm_proctor_role.py -q`.
  Expected: ImportError for `ROLE_DORM_PROCTOR`.
- [ ] **Step 3: Implement.**
  - Add the constant and append it to `ALL_ROLES`.
  - Add `| "dorm_proctor"` to `UserRole`.
  - Add `dorm_proctor: "Dormitory Proctor"` to the label map in `Layout.tsx`.
- [ ] **Step 4: Run the full backend suite and `npm test`.** Expected: all pass, including the
  existing tests that loop over `ALL_ROLES`.
- [ ] **Step 5: Commit** with the message `feat(core): add dorm_proctor role`.

---

### Task 2: Dorm tables, migration and module wiring

Branch: `feat/dorm-foundation` (Tasks 2–4)

**Files:**
- Create: `backend/app/modules/dorm/__init__.py`, `models.py`, `router.py`, `proctor_router.py`
- Create: `backend/alembic/versions/0011_dorm_tables.py`
- Modify: `backend/app/main.py` (include both routers)
- Modify: `backend/alembic/env.py` (add `import app.modules.dorm.models  # noqa: F401`)
- Create: `backend/tests/dorm/__init__.py`, `backend/tests/dorm/conftest.py`
- Test: `backend/tests/dorm/test_models_migration.py`

**Interfaces:**
- Produces ORM classes in `app.modules.dorm.models`, with the columns exactly as in spec §6:
  `DormBlock`, `DormRoom`, `DormBed`, `DormProctor`, `DormProctorBlock`, `DormCycle`,
  `DormCycleStudent`, `DormAllocation`, `DormVerification`.
- Produces constants:
  - `CYCLE_STATUSES = ("draft", "generated", "approved", "published", "closed")`
  - `EDITABLE_STATUSES = ("draft", "generated")`
  - `ALLOCATION_BASES = ("grouped", "department_mix", "batch_overflow", "manual")`
  - `VERIFICATION_RESULTS = ("present", "absent", "discrepancy")`
  - `DEFAULT_ROOM_CAPACITY = 6`
  - `DEFAULT_CYCLE_SETTINGS = {"batch_order": [], "department_order": [], "fresh_block_per_batch": True, "allow_batch_overflow": True}`
- Produces `router = APIRouter(prefix="/dorm", tags=["dorm"])` in `router.py`, and
  `proctor_router = APIRouter(prefix="/dorm/proctor", tags=["dorm-proctor"])` in
  `proctor_router.py`. Both are empty for now.
- Produces test fixtures in `tests/dorm/conftest.py`, which later tasks reuse:
  - `dorm_env` yields `(app, db_session, client)`. It is built like `matrix_env` in
    `tests/timetable/test_route_matrix.py`, with `import app.modules.dorm.models` before
    `create_all`.
  - `make_user(db, role: str, username: str | None = None) -> User`
  - `auth(user: User) -> dict[str, str]` returns a Bearer header via `create_access_token`.
  - `xlsx_bytes(rows: list[list[object]]) -> bytes` builds a one-sheet workbook with openpyxl.

**Key column details** (everything else is as in spec §6):
- `DormBlock.sex`: `String(1)`, values `M` or `F`.
- `DormCycle.settings` and `DormCycle.last_run` use `JSONBVariant` from `app.core.db`.
- `DormCycle.name` is unique.
- `DormCycleStudent.student_pk` is an FK to `students.id` with `ondelete="RESTRICT"`.
- `DormAllocation` has an FK to `dorm_cycle_students.id` (`ondelete="CASCADE"`) and to
  `dorm_beds.id` (`ondelete="RESTRICT"`). It has unique constraints `uq_dorm_alloc_cycle_bed` and
  `uq_dorm_alloc_cycle_student`.
- `DormProctor.user_id` is unique, with an FK to `users.id`.
- Timestamps are timezone-aware.

- [ ] **Step 1: Write the failing tests**

```python
def test_alembic_upgrade_creates_dorm_tables(tmp_path, monkeypatch):
    # run `alembic upgrade head` against sqlite:///tmp/dorm_mig.db via alembic.command.upgrade
    # with Config("alembic.ini"); then inspect
    assert {"dorm_blocks", "dorm_rooms", "dorm_beds", "dorm_proctors", "dorm_proctor_blocks",
            "dorm_cycles", "dorm_cycle_students", "dorm_allocations",
            "dorm_verifications"} <= set(inspect(engine).get_table_names())

def test_allocation_bed_unique_per_cycle(dorm_env):
    # insert two DormAllocation rows with the same (cycle_id, bed_id) -> IntegrityError

def test_allocation_student_unique_per_cycle(dorm_env):
    # insert two DormAllocation rows with the same (cycle_id, cycle_student_id) -> IntegrityError
```

(Route mounting is proven by the route matrix test in Task 5.)

- [ ] **Step 2: Run them.** Expected: FAIL, because the tables don't exist.
- [ ] **Step 3: Implement** the models, the migration (portable: use `_JSON`, the same pattern as
  migration 0010, and `batch_alter_table` only if needed), the routers, the `main.py` includes and
  the `env.py` import.
- [ ] **Step 4: Run the tests and the full suite.** Expected: all pass.
- [ ] **Step 5: Commit** with the message `feat(dorm): add dorm tables, migration and module wiring`.

---

### Task 3: Ordered-fill allocator (pure)

**Files:**
- Create: `backend/app/modules/dorm/allocator.py`
- Test: `backend/tests/dorm/test_allocator.py`

**Interfaces:**
- Produces (all frozen dataclasses):

```python
Sex = Literal["M", "F"]
Basis = Literal["grouped", "department_mix", "batch_overflow", "manual"]

@dataclass(frozen=True)
class StudentIn: cycle_student_id: int; student_id: str; sex: Sex; batch: str; department: str
@dataclass(frozen=True)
class BedIn: bed_id: int; room_id: int; block_id: int; block_code: str; block_sex: Sex
             block_order: int; room_code: str; room_order: int; bed_label: str
@dataclass(frozen=True)
class AllocationSettings: batch_order: tuple[str, ...] = (); department_order: tuple[str, ...] = ()
                          fresh_block_per_batch: bool = True; allow_batch_overflow: bool = True
@dataclass(frozen=True)
class Placement: cycle_student_id: int; bed_id: int; basis: Basis
@dataclass(frozen=True)
class Unplaced: cycle_student_id: int; reason: str
@dataclass(frozen=True)
class AllocationResult: placements: tuple[Placement, ...]; unplaced: tuple[Unplaced, ...]; summary: dict

def allocate(students: Sequence[StudentIn], beds: Sequence[BedIn],
             settings: AllocationSettings) -> AllocationResult
def natural_key(text: str) -> tuple            # "2" < "10"; reused by Task 8 and Task 12
def department_key(name: str) -> str           # " ".join(name.split()).casefold()
def ordered_batches(batches: Iterable[str], explicit: Sequence[str]) -> list[str]
def ordered_departments(names: Iterable[str], explicit: Sequence[str]) -> list[str]  # returns department_key values
```

`beds` contains only available beds (the caller filters them). The result never places a student
twice or uses a bed twice.

**Ordering rules (spec §9):**
- Block order is `(block_order, natural_key(block_code))`. Room order is
  `(room_order, natural_key(room_code))`. Bed order is `natural_key(bed_label)`.
- `ordered_batches`: the explicit values come first, in the given order. The rest follow ascending:
  numerically if every remaining value is all digits, otherwise by `casefold`.
- `ordered_departments`: the same, using `department_key`. The default is alphabetical.
- Students within a batch are ordered by `(department rank, student_id)`.

**Algorithm** (the tests don't fully determine it):

```
for sex in ("F", "M"):
    blocks = ordered blocks whose block_sex == sex; free[block] = deque(ordered beds)
    used = set()
    leftovers = []                                  # (batch, student) in batch order
    for batch in ordered_batches(...):
        queue = deque(students of this sex and batch, ordered)
        candidates = [b for b in blocks if b not in used] if settings.fresh_block_per_batch else blocks
        for block in candidates:
            while queue and free[block]:
                place(queue.popleft(), free[block].popleft()); used.add(block)
            if not queue: break
        leftovers += [(batch, s) for s in queue]
    if settings.allow_batch_overflow and leftovers:
        snapshot = rooms with zero placements after the loop above
        pool = all remaining free beds of this sex, sorted by
               (0 if room in snapshot else 1, block order, room order, bed order)
        place leftovers in order into pool, with basis "batch_overflow"
    whoever is left -> Unplaced(reason=f"No free bed in {'female' if sex == 'F' else 'male'} blocks (batch {batch})")
afterwards, each non-overflow placement gets basis "department_mix" if its room holds more than one
department_key among non-overflow placements, otherwise "grouped"
```

`summary` = `{"total_students", "placed", "unplaced", "groups": [{"sex", "batch", "students", "placed"}], "settings": asdict(settings)}`.

- [ ] **Step 1: Write the failing tests.** Use a helper `beds(block, sex, rooms, per_room,
  order)` that builds `BedIn` lists, and a helper `students(n, sex, batch, dept, start_id)`.

```python
def test_sexes_never_mix():                     # 3 F students, 3 M students, one F block and one M block -> each student's bed.block_sex == student.sex
def test_department_continues_in_same_block():  # batch 2016: 4 SE + 4 CS, one block with 2 rooms x 6
    # beds 1-4 of room 1 = SE (sorted by ID), beds 5-6 of room 1 and beds 1-2 of room 2 = CS
    # room 1 basis == "department_mix", room 2 basis == "grouped"
def test_new_batch_starts_fresh_block():        # 2016 x 3 and 2017 x 3, blocks A and B of 6 beds -> all 2016 in A, all 2017 in B
def test_fresh_block_off_continues_same_block():# same input, fresh_block_per_batch=False -> all 6 in A
def test_overflow_uses_empty_rooms_first():     # A has 2 rooms x 2 beds; 2016 x 1 fills A/R1 bed 1; 2017 x 3 and no other block
    # -> 2017 students take A/R2 beds 1-2 first, then A/R1 bed 2; basis "batch_overflow"
def test_overflow_off_reports_unplaced():       # same input, allow_batch_overflow=False -> 3 Unplaced, reason "No free bed in male blocks (batch 2017)"
def test_more_students_than_beds():             # 8 students, 6 beds -> 6 placed, 2 unplaced (the 2 highest IDs)
def test_no_block_for_sex():                    # F students, only M blocks -> all unplaced, reason contains "female"
def test_natural_bed_order():                   # one room with beds "1".."10" -> placement order by bed label is 1, 2, ..., 10
def test_department_spelling_variants_group():  # "Software Engineering" and "software engineering " -> one group, basis "grouped"
def test_explicit_orders():                     # batch_order=("2017",), department_order=("CS",) -> 2017 fills block A, and CS comes before SE
def test_numeric_batches_sort_numerically():    # batches "9" and "10" -> "9" first
def test_deterministic():                       # allocate(x) == allocate(shuffled x)
def test_summary_counts():                      # summary["placed"] + summary["unplaced"] == summary["total_students"]
```

- [ ] **Step 2: Run them.** Expected: FAIL (module missing).
- [ ] **Step 3: Implement `allocator.py`** following the algorithm above.
- [ ] **Step 4: Run.** Expected: all pass.
- [ ] **Step 5: Commit** with the message `feat(dorm): add ordered-fill allocator`.

---

### Task 4: Hard-rule checks and warnings (pure)

**Files:**
- Create: `backend/app/modules/dorm/checks.py`
- Test: `backend/tests/dorm/test_checks.py`

**Interfaces:**
- Consumes: `department_key` from Task 3.
- Produces:

```python
@dataclass(frozen=True)
class PlacedRow: cycle_student_id: int; student_sex: str; batch: str; department: str
                 bed_id: int; room_id: int; block_sex: str; bed_usable: bool; room_usable_beds: int
@dataclass(frozen=True)
class Violation: code: Literal["over_capacity", "wrong_sex", "duplicate_student", "duplicate_bed", "unavailable_bed"]
                 message: str; room_id: int | None = None; bed_id: int | None = None; cycle_student_id: int | None = None
@dataclass(frozen=True)
class Warning: code: Literal["mixed_department", "mixed_batch", "unplaced", "excluded"]
               message: str; room_id: int | None = None; count: int = 0

def check_hard_rules(rows: Sequence[PlacedRow], *, labels: Mapping[int, str]) -> list[Violation]
def compute_warnings(rows: Sequence[PlacedRow], unplaced_count: int, excluded_count: int,
                     *, labels: Mapping[int, str]) -> list[Warning]
# labels: room_id -> "B12-204", used in messages
```

- `bed_usable` is false when the bed, its room or its block is unavailable or inactive.
- `room_usable_beds` is the count of usable beds in the room.
- One `over_capacity` violation per room, when its placements exceed `room_usable_beds`.
- `unplaced` and `excluded` warnings appear only when the count is above 0.
- Messages are plain sentences built from `labels`, e.g.
  `"Room B12-204 has 7 students but 6 usable beds."`

- [ ] **Step 1: Write the failing tests:**
  - `test_clean_rows_have_no_violations`,
  - `test_over_capacity`,
  - `test_wrong_sex`,
  - `test_duplicate_student`,
  - `test_duplicate_bed`,
  - `test_unavailable_bed`,
  - `test_mixed_department_warning_once_per_room`,
  - `test_mixed_batch_warning`,
  - `test_unplaced_and_excluded_warnings_only_when_nonzero`.

  Each test asserts the exact `code` list.
- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run.** Expected: all pass.
- [ ] **Step 5: Commit** with the message `feat(dorm): add allocation rule checks`. Then open the PR
  for `feat/dorm-foundation`.

---

### Task 5: Inventory import and inventory routes

Branch: `feat/dorm-inventory` (Tasks 5–6)

**Files:**
- Create: `backend/app/modules/dorm/parsing.py`, `importers.py`, `inventory.py`, `schemas.py`
- Modify: `backend/app/modules/dorm/router.py`, `backend/app/modules/dorm/__init__.py` (import
  `importers` so they register)
- Test: `backend/tests/dorm/test_inventory_import.py`, `backend/tests/dorm/test_route_matrix.py`

**Interfaces:**
- Consumes: `create_preview`, `confirm_preview`, `cancel_preview`, `register_importer`,
  `ImportIssue` and `ImportBatch` from `app.core.imports`.
- Produces in `parsing.py` (also used by Task 7):
  - `parse_sex(value) -> str`: `"M"` or `"F"`. Accepts M, Male, F, Female in any case. Raises
    `ValueError("Sex must be M, F, Male or Female.")`.
  - `cell_text(value) -> str | None`: a whole-number float becomes an int string, and text is
    stripped and space-collapsed. Blank gives `None`.
  - `parse_yes_no(value, default: bool) -> bool`: yes/no/y/n/true/false/1/0. Blank gives the
    default.
  - `read_sheet(file_bytes, filename, required: tuple[str, ...]) -> list[dict]`: the same header
    cleaning and `_row` numbering as core's `StudentListImporter.parse`. Raises
    `ValueError("Required column 'x' is missing.")`.
- Produces `DormInventoryImporter` with `kind = "dorm_inventory"` and
  `allowed_roles = (ROLE_ADMIN, ROLE_DORM_OFFICER)`. Its parts:
  - `parse` and `validate`. Columns are as in spec §8.
  - `row_key = f"{block_code.casefold()}|{room.casefold()}"`.
  - `diff(db, rows)` returns `{"new", "updated", "unchanged", "changed_values"}`, counting
    rooms.
  - `apply(db, rows, batch, allow_delete)` returns
    `{"blocks_created", "blocks_updated", "rooms_created", "rooms_updated", "beds_created", "beds_removed", "rooms_deleted", "blocks_deleted"}`.
- Produces `inventory_conflicts(db, rows) -> list[ImportIssue]`. It flags:
  1. a block's sex differing from the stored block: message
     `"Block B12 is male; sex blocks never change."`,
  2. the same block code with different sex in the file (rows after the first),
  3. a capacity lower than the highest allocated bed label in any non-closed cycle.

  `apply` re-checks all three and raises `ValueError` on any of them.
- Produces in `inventory.py`:
  - `list_blocks(db) -> list[dict]`: blocks with rooms and beds, plus
    `{"beds_total", "beds_usable", "proctor_count"}` per block.
  - `set_room_available(db, room_id, available, actor_id)` and
    `set_bed_available(db, bed_id, available, actor_id)`. Both raise `DormStateError` when making
    something unavailable that is allocated in an `approved` or `published` cycle.
  - `active_allocation_bed_ids(db) -> set[int]`: beds allocated in non-closed cycles.
- Produces in `schemas.py`: shared Pydantic models (`AvailabilityPatch {is_available: bool}`, …),
  plus `class DormStateError(Exception)` and `class DormNotFound(Exception)`, mapped to 409 and 404
  by one helper, `raise_http(exc)`.
- Routes (officer):
  - `GET /dorm/blocks`
  - `GET /dorm/inventory/template` (xlsx with the headers from spec §8 and one example row)
  - `POST /dorm/inventory/import/preview`: calls `create_preview`, then moves conflicting rows from
    `batch.preview_payload["valid_rows"]` into `errors`, then updates `counts` and commits.
  - `POST /dorm/inventory/import/{batch_id}/confirm?allow_delete=false`
  - `POST /dorm/inventory/import/{batch_id}/cancel`
  - `PATCH /dorm/rooms/{room_id}`
  - `PATCH /dorm/beds/{bed_id}`

- [ ] **Step 1: Write the failing tests** (`test_inventory_import.py`):

```python
def test_preview_then_confirm_creates_blocks_rooms_beds(dorm_env):
    # rows: B12/M/204/cap 6 ; B12/M/205/(blank cap) ; G1/Female/101/cap 4/available "no"
    # confirm -> 2 blocks; B12 sex "M"; room 205 capacity 6; G1 room 101 is_available False;
    # beds: 204 -> labels "1".."6"
def test_numeric_room_cell_becomes_text(dorm_env):        # room cell 204.0 -> room code "204"
def test_block_sex_change_is_preview_error(dorm_env):     # existing B12 male, file says F -> error row, valid_rows excludes it
def test_conflicting_sex_inside_file(dorm_env):           # B12 M on row 2, B12 F on row 3 -> row 3 error
def test_capacity_reduction_below_allocated_bed_refused(dorm_env)  # allocation on bed "6" in a draft cycle, new capacity 4 -> preview error
def test_reimport_updates_never_deletes_by_default(dorm_env)        # second file without room 205 -> 205 still exists
def test_allow_delete_removes_unallocated_rooms(dorm_env)
def test_allow_delete_refuses_allocated_room(dorm_env)    # room allocated in a draft/generated cycle -> confirm 409, nothing deleted
def test_patch_bed_unavailable_refused_when_published(dorm_env)     # -> 409
def test_template_has_expected_headers(dorm_env)          # block_code, block_name, sex, room, floor, capacity, available
```

And `test_route_matrix.py` (it grows in later tasks). Discover every `/dorm` route from
`app.openapi()`, the same way as `tests/timetable/test_route_matrix.py`. Then:
- for every route outside `/dorm/proctor`: anonymous gets 401, and `timetable_officer`,
  `cafeteria_officer`, `cafeteria_gate` and `dorm_proctor` get 403,
- for every `/dorm/proctor` route: `admin` and `dorm_officer` get 403,
- `test_every_dorm_route_is_classified`: the officer set plus the proctor set equals all
  discovered routes.

- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement** `parsing.py`, the importer (registered in `importers.py`),
  `inventory.py` and the routes.
- [ ] **Step 4: Run the dorm tests and the full suite.** Expected: all pass.
- [ ] **Step 5: Commit** with the message `feat(dorm): add inventory import and room/bed availability`.

---

### Task 6: Proctor account management

**Files:**
- Create: `backend/app/modules/dorm/proctors.py`
- Modify: `backend/app/modules/dorm/router.py`, `schemas.py`
- Test: `backend/tests/dorm/test_proctors.py`

**Interfaces:**
- Consumes: `User` and `hash_password` from `app.core.security`, `log_audit`, and
  `ROLE_DORM_PROCTOR`.
- Produces in `proctors.py`:

```python
USERNAME_RE = re.compile(r"^[a-z0-9._-]{3,100}$")   # usernames are lower-cased before matching
class ProctorError(ValueError): ...                   # route -> 409 (duplicate username) or 422 (bad input)
def generate_temp_password() -> str                   # secrets.token_urlsafe(9): 12 chars
def create_proctor(db, *, username: str, full_name: str, phone: str | None,
                   block_ids: list[int], actor_id: int) -> tuple[User, str]   # str = temp password
def update_proctor(db, user_id: int, *, full_name: str | None = None, phone: str | None = None,
                   block_ids: list[int] | None = None, actor_id: int) -> User
def reset_proctor_password(db, user_id: int, *, actor_id: int) -> str
def set_proctor_active(db, user_id: int, *, active: bool, actor_id: int) -> User
def list_proctors(db) -> list[dict]   # every user with role dorm_proctor, with or without a profile:
    # {user_id, username, full_name, phone, is_active, blocks: [{id, code}], last_verified_at}
def proctor_block_ids(db, user_id: int) -> set[int]   # used by Task 11
```

- `_get_proctor_user(db, user_id)` raises `DormNotFound` unless the user exists **and**
  `role == "dorm_proctor"`. This is the guard that keeps other roles out of reach.
- Unknown `block_ids` raise `ProctorError`.
- Audit actions: `dorm_proctor_create`, `dorm_proctor_update`, `dorm_proctor_reset_password`,
  `dorm_proctor_deactivate`, `dorm_proctor_reactivate`. Details: `{"username", "block_ids"}` only.
- Routes (officer):
  - `GET /dorm/proctors`
  - `POST /dorm/proctors` returns 201 with `{"proctor": {...}, "temporary_password": "..."}`
  - `PATCH /dorm/proctors/{user_id}`
  - `POST /dorm/proctors/{user_id}/reset-password` returns `{"temporary_password": "..."}`
  - `POST /dorm/proctors/{user_id}/deactivate`
  - `POST /dorm/proctors/{user_id}/reactivate`

- [ ] **Step 1: Write the failing tests:**

```python
def test_create_proctor_returns_password_once_and_stores_hash(dorm_env)
    # response has temporary_password (len 12); User.password_hash != password; verify_password(...) is True;
    # GET /dorm/proctors does not include any password field
def test_created_proctor_can_log_in(dorm_env)         # POST /auth/login with the temp password -> 200, role dorm_proctor
def test_duplicate_username_refused(dorm_env)        # existing "timetable_officer" username -> 409
def test_bad_username_refused(dorm_env)              # "A B" -> 422
def test_update_blocks_replaces_assignment(dorm_env) # [b1] -> [b2] -> blocks == [b2]
def test_reset_password_invalidates_old(dorm_env)    # old password login -> 401, new -> 200
def test_deactivated_token_rejected_immediately(dorm_env)  # token issued before deactivation -> GET /auth/me returns 401
def test_cannot_touch_non_proctor_users(dorm_env)    # PATCH/reset/deactivate on a timetable_officer user_id -> 404, user unchanged
def test_seeded_proctor_without_profile_is_listed(dorm_env)
def test_audit_entries_have_no_password(dorm_env)    # every dorm_proctor_* AuditLog.details is free of the temp password string
```

- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run the dorm tests (including the route matrix) and the full suite.** Expected: all
  pass.
- [ ] **Step 5: Commit** with the message `feat(dorm): add proctor account management`. Then open
  the PR for `feat/dorm-inventory`.

---

### Task 7: Cycles, settings and the student import

Branch: `feat/dorm-allocation` (Tasks 7–10)

**Files:**
- Create: `backend/app/modules/dorm/cycles.py`
- Modify: `importers.py`, `router.py`, `schemas.py`
- Test: `backend/tests/dorm/test_cycles_students.py`

**Interfaces:**
- Consumes: `parsing.py` (Task 5) and `StudentRepository.upsert` from core.
- Produces `DormStudentsImporter` with `kind = "dorm_students"` and the same roles. Its parts:
  - columns as in spec §8,
  - `row_key = student_id`,
  - `apply` reads `batch.preview_payload["cycle_id"]` and raises
    `ValueError("Student lists must be uploaded from a dorm cycle.")` if it's missing,
  - `apply` raises `DormStateError` unless the cycle is in `EDITABLE_STATUSES`,
  - if the cycle is `generated`, `apply` deletes the cycle's allocations and sets status `draft`,
  - it upserts `students` (ID, name, department) and replaces the cycle's `DormCycleStudent` rows
    with the file's valid rows,
  - it returns `{"students": n, "regular": r, "excluded": e, "allocation_cleared": bool}`.
- Produces in `cycles.py`:

```python
class CycleSettings(BaseModel):
    batch_order: list[str] = []; department_order: list[str] = []
    fresh_block_per_batch: bool = True; allow_batch_overflow: bool = True
def create_cycle(db, *, name: str, academic_year: str, semester: str, actor_id: int) -> DormCycle  # duplicate name -> DormStateError
def get_cycle(db, cycle_id: int) -> DormCycle                    # raises DormNotFound
def require_status(cycle: DormCycle, *allowed: str) -> None      # raises DormStateError("This cycle is <status>; ...")
def update_settings(db, cycle: DormCycle, settings: CycleSettings) -> DormCycle   # only in EDITABLE_STATUSES
def serialize_cycle(cycle: DormCycle) -> dict   # includes "settings_changed_since_run": last_run and last_run["settings"] != settings
```

- Routes (officer):
  - `GET/POST /dorm/cycles`, `GET /dorm/cycles/{cycle_id}`
  - `PATCH /dorm/cycles/{cycle_id}/settings`
  - `GET /dorm/cycles/{cycle_id}/students`
  - `GET /dorm/students/template`
  - `POST /dorm/cycles/{cycle_id}/students/import/preview`: core `create_preview`, then set
    `preview_payload["cycle_id"]`, and add `"resets_allocation": cycle.status == "generated"` to
    the response.
  - `POST /dorm/cycles/{cycle_id}/students/import/{batch_id}/confirm`: verifies the payload's
    cycle_id matches the URL, otherwise 404.
  - `POST /dorm/cycles/{cycle_id}/students/import/{batch_id}/cancel`

- [ ] **Step 1: Write the failing tests:**

```python
def test_create_cycle_defaults(dorm_env)               # status "draft", settings == DEFAULT_CYCLE_SETTINGS
def test_duplicate_cycle_name_409(dorm_env)
def test_student_import_normalises_and_upserts(dorm_env)
    # rows: "bdu1601234" / 1601235 (number) / "BDU/1601236"; batch 2016.0 -> "2016"; sex "female" -> "F"
    # -> 3 DormCycleStudent rows; students table has BDU1601234..36; batch == "2016"
def test_student_row_errors_skipped(dorm_env)          # missing sex, bad ID, missing batch, duplicate ID -> 4 errors/duplicates, 1 valid row saved
def test_status_excluded_kept_but_excluded(dorm_env)
def test_reimport_after_generate_clears_allocation(dorm_env)
    # build a cycle in "generated" with allocations; preview response resets_allocation True;
    # confirm -> status "draft", DormAllocation count for cycle == 0, students replaced
def test_import_refused_when_approved(dorm_env)        # -> 409, students unchanged
def test_generic_route_without_cycle_refused(dorm_env) # /imports/dorm_students/... confirm -> 409 or 400, nothing saved
def test_batch_id_from_other_cycle_404(dorm_env)
def test_settings_patch_only_when_editable(dorm_env)   # approved -> 409
```

- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run the dorm tests and the full suite.** Expected: all pass.
- [ ] **Step 5: Commit** with the message `feat(dorm): add allocation cycles and student import`.

---

### Task 8: Generate, the allocation view and the unplaced list

**Files:**
- Create: `backend/app/modules/dorm/service.py`
- Modify: `router.py`
- Test: `backend/tests/dorm/test_generate_review.py`

**Interfaces:**
- Consumes: `allocate` (Task 3), `check_hard_rules` and `compute_warnings` (Task 4), and
  `get_cycle` and `require_status` (Task 7).
- Produces in `service.py`:

```python
def load_allocator_inputs(db, cycle) -> tuple[list[StudentIn], list[BedIn]]   # regular students; usable beds only
def run_generation(db, cycle, *, actor_id: int) -> dict
    # require_status(draft|generated); delete the cycle's allocations; insert placements;
    # cycle.last_run = {**result.summary, "unplaced": {str(id): reason}, "ran_at": iso}; status -> "generated";
    # audit "dorm_allocate" with the summary counts; returns serialize_cycle + summary
def placed_rows(db, cycle) -> tuple[list[PlacedRow], dict[int, str]]   # rows + room labels for checks
def build_allocation_view(db, cycle) -> dict
    # {"cycle", "summary": {"students", "placed", "unplaced", "violations", "warnings"},
    #  "violations": [...], "warnings": [...],
    #  "blocks": [{id, code, sex, rooms: [{id, code, capacity, usable_beds, assigned,
    #              departments: [...], batches: [...], basis_set: [...],
    #              beds: [{id, label, status, student: {cycle_student_id, student_id, full_name, department, batch} | None}]}]}]}
def list_unplaced(db, cycle) -> list[dict]
    # regular students without an allocation; reason = last_run["unplaced"].get(id) or "Unassigned by administrator"
def bed_status(bed_usable: bool, allocated: bool, latest_result: str | None) -> str   # spec §6: unavailable|vacant|assigned|verified
```

- Routes (officer):
  - `POST /dorm/cycles/{cycle_id}/generate`
  - `GET /dorm/cycles/{cycle_id}/allocation`
  - `GET /dorm/cycles/{cycle_id}/unplaced`

- [ ] **Step 1: Write the failing tests.** Add a `seeded_cycle(dorm_env, ...)` helper in
  `conftest.py`: it imports a small inventory and student list through the routes.

```python
def test_generate_places_and_sets_generated(dorm_env)
    # 2 male blocks x 1 room x 6 beds; batch 2016: 5 SE + 3 CS -> 8 placed, status "generated";
    # block 1 room: 5 SE + 1 CS (basis department_mix); block 2: 2 CS
def test_generate_twice_replaces_allocations(dorm_env)   # second run: same placements, row count unchanged
def test_unavailable_beds_skipped(dorm_env)              # bed 6 unavailable -> nobody on it
def test_unplaced_list_with_reasons(dorm_env)            # 14 students, 12 beds -> 2 unplaced with the "No free bed in male blocks" reason
def test_view_summary_counts_and_no_violations(dorm_env)
def test_view_reports_violation_after_bed_disabled(dorm_env)
    # generate, then PATCH a used bed unavailable (allowed in generated) -> violations contains code "unavailable_bed"
def test_generate_refused_when_approved(dorm_env)        # 409
def test_generate_writes_audit(dorm_env)                 # AuditLog action "dorm_allocate"
def test_excluded_students_not_placed_and_warned(dorm_env)
```

- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run.** Expected: all pass.
- [ ] **Step 5: Commit** with the message `feat(dorm): generate allocation and review view`.

---

### Task 9: Manual changes

**Files:**
- Modify: `service.py`, `router.py`, `schemas.py`
- Test: `backend/tests/dorm/test_manual_changes.py`

**Interfaces:**
- Produces in `service.py`. Each function requires status `generated`, raises `DormStateError` with
  a plain reason, writes basis `"manual"`, audits and returns `build_allocation_view(db, cycle)`:

```python
def move_student(db, cycle, *, cycle_student_id: int, bed_id: int, actor_id: int) -> dict
def swap_students(db, cycle, *, first_id: int, second_id: int, actor_id: int) -> dict
def unassign_student(db, cycle, *, cycle_student_id: int, actor_id: int) -> dict
def assign_student(db, cycle, *, cycle_student_id: int, bed_id: int, actor_id: int) -> dict
```

- Refusal messages:
  - `"Bed is already taken."`
  - `"Bed is unavailable."`
  - `"<name> is female; block B12 is for male students."`
  - `"Student already has a bed; use move."`
  - `"Student has no bed; use assign."`
  - for swap, the sex check runs on both sides.
- Audit actions: `dorm_move`, `dorm_swap`, `dorm_unassign`, `dorm_assign`.
- Routes (officer), all `POST /dorm/cycles/{cycle_id}/...`:
  - `move` with body `{cycle_student_id, bed_id}`
  - `swap` with body `{first_id, second_id}`
  - `unassign` with body `{cycle_student_id}`
  - `assign` with body `{cycle_student_id, bed_id}`

- [ ] **Step 1: Write the failing tests:**
  - `test_move_to_empty_bed`,
  - `test_move_to_taken_bed_409`,
  - `test_move_to_wrong_sex_block_409_message`,
  - `test_move_to_unavailable_bed_409`,
  - `test_swap_same_sex`,
  - `test_swap_across_sex_blocks_409`,
  - `test_unassign_moves_to_unplaced_with_admin_reason`,
  - `test_assign_unplaced_student`,
  - `test_changes_refused_unless_generated` (draft gives 409, approved gives 409),
  - `test_manual_change_basis_and_audit`.
- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run.** Expected: all pass.
- [ ] **Step 5: Commit** with the message `feat(dorm): add manual move, swap, assign and unassign`.

---

### Task 10: Lifecycle (approve, reopen, publish, close)

**Files:**
- Modify: `service.py`, `router.py`
- Test: `backend/tests/dorm/test_lifecycle.py`

**Interfaces:**
- Produces:

```python
def approve_cycle(db, cycle, *, actor_id: int) -> dict    # generated only; any hard violation -> DormStateError listing the count; sets approved_by/at
def reopen_cycle(db, cycle, *, actor_id: int) -> dict     # approved -> generated
def publish_cycle(db, cycle, *, actor_id: int, close_previous: bool = False) -> dict
    # approved only; if another cycle is published and close_previous is False -> DormStateError
    # "Cycle '<name>' is published; confirm closing it first."; with True -> previous becomes closed (audited)
def close_cycle(db, cycle, *, actor_id: int) -> dict      # published -> closed
def published_cycle(db) -> DormCycle | None
```

- Audit actions: `dorm_approve`, `dorm_reopen`, `dorm_publish`, `dorm_close`.
- Routes (officer), all `POST /dorm/cycles/{cycle_id}/...`: `approve`, `reopen`,
  `publish?close_previous=false`, `close`.

- [ ] **Step 1: Write the failing tests:**
  - `test_approve_clean_cycle`,
  - `test_approve_blocked_by_violation`,
  - `test_reopen_allows_edits_again`,
  - `test_publish_requires_approved`,
  - `test_second_publish_needs_close_previous`,
  - `test_publish_with_close_previous_closes_old`,
  - `test_close_makes_read_only` (generate, import, move and settings all give 409),
  - `test_lifecycle_audit_actions`.
- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run the dorm tests and the full suite.** Expected: all pass.
- [ ] **Step 5: Commit** with the message `feat(dorm): add approve, reopen, publish and close`.
  Then open the PR for `feat/dorm-allocation`.

---

### Task 11: Proctor verification

Branch: `feat/dorm-proctor-exports` (Tasks 11–13)

**Files:**
- Create: `backend/app/modules/dorm/verification.py`
- Modify: `proctor_router.py`, `router.py`
- Test: `backend/tests/dorm/test_verification.py`

**Interfaces:**
- Consumes: `proctor_block_ids` (Task 6), `published_cycle` (Task 10), `bed_status` (Task 8).
- Produces:

```python
def proctor_blocks(db, user) -> dict          # {"cycle": serialize_cycle | None, "blocks": [{id, code, sex, rooms_count, beds_assigned, verified, absent, discrepancy, unchecked}]}
def proctor_block_detail(db, user, block_id: int) -> dict   # rooms -> beds with occupant, status, latest {result, note, verified_at}; 403 if not assigned
def record_verification(db, user, *, bed_id: int, result: str, note: str | None) -> dict
    # requires a published cycle (else DormStateError "No published allocation yet.");
    # bed's block in proctor_block_ids else PermissionError -> 403;
    # result "present" on a vacant bed -> DormStateError "No student is assigned to this bed; record a discrepancy instead.";
    # note max 500 chars; append DormVerification; audit "dorm_verify"; returns the updated bed dict
def verification_progress(db, cycle) -> list[dict]   # per block: verified, absent, discrepancy, unchecked (assigned beds without a verification)
```

- Routes:
  - proctor: `GET /dorm/proctor/blocks`, `GET /dorm/proctor/blocks/{block_id}`,
    `POST /dorm/proctor/beds/{bed_id}/verify` with body `{result, note}`
  - officer: `GET /dorm/cycles/{cycle_id}/verification-progress`

- [ ] **Step 1: Write the failing tests:**
  - `test_proctor_sees_only_assigned_blocks`,
  - `test_other_block_detail_403`,
  - `test_verify_other_block_bed_403`,
  - `test_verify_present_then_status_verified`,
  - `test_absent_keeps_assignment_and_flags` (the allocation still exists and the status is
    `assigned`),
  - `test_present_on_vacant_bed_409`,
  - `test_discrepancy_note_saved`,
  - `test_history_is_append_only_latest_wins`,
  - `test_no_published_cycle_returns_empty`,
  - `test_progress_counts`,
  - `test_deactivated_proctor_blocked`.
- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run.** Expected: all pass, including the route matrix.
- [ ] **Step 5: Commit** with the message `feat(dorm): add proctor occupancy verification`.

---

### Task 12: Exports

**Files:**
- Create: `backend/app/modules/dorm/exports.py`
- Modify: `router.py`, `proctor_router.py`
- Test: `backend/tests/dorm/test_exports.py`

**Interfaces:**
- Produces:

```python
PORTAL_COLUMNS = ("student_id", "full_name", "sex", "batch", "department", "block", "room", "bed")  # TODO(rule): replace with the portal's template
def export_portal_xlsx(db, cycle) -> bytes          # one row per placement, sorted by block, room, bed (natural order)
def export_unplaced_xlsx(db, cycle) -> bytes        # student_id, full_name, sex, batch, department, reason
def export_notice_board_pdf(db, cycle, block_ids: set[int] | None = None) -> bytes
    # ReportLab; one section per block ("Block B12 — Male — 2019 E.C. Semester 1"); rooms in order; ID, name, department per bed
```

- Routes:
  - officer: `GET /dorm/cycles/{cycle_id}/export/portal`, `/export/unplaced`,
    `/export/notice-board`. All require `approved` or `published`, otherwise 409. They use the
    `Content-Disposition` filenames `dorm-portal-<cycle_id>.xlsx`, `dorm-unplaced-<cycle_id>.xlsx`
    and `dorm-notice-board-<cycle_id>.pdf`.
  - proctor: `GET /dorm/proctor/notice-board` (the published cycle, own blocks only).

- [ ] **Step 1: Write the failing tests:**
  - `test_portal_columns_and_rows` (the headers equal `PORTAL_COLUMNS`, the row count equals the
    placements, and `BDU…` IDs are present),
  - `test_portal_natural_order` (room `2` before `10`),
  - `test_unplaced_export_reasons`,
  - `test_notice_board_pdf_starts_with_pdf_magic` (`b"%PDF"`),
  - `test_proctor_notice_board_only_own_blocks` (the raw PDF bytes contain `b"B1"` and not
    `b"B2"`; this works because the PDF is built uncompressed, see Step 3),
  - `test_exports_409_in_draft`.
- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement** with `openpyxl` and `reportlab`, both already in `requirements.txt`.
  Use `SimpleDocTemplate(..., invariant=1)` and `pageCompression=0` so tests can read the text.
- [ ] **Step 4: Run.** Expected: all pass.
- [ ] **Step 5: Commit** with the message `feat(dorm): add portal, unplaced and notice-board exports`.

---

### Task 13: End-to-end test and documents

**Files:**
- Test: `backend/tests/dorm/test_e2e.py`
- Modify: `docs/rules/dorm.md`, `docs/TEAM.md`, `docs/PROJECT_STATE.md` (the dorm line in "What Is
  Built")
- Add: `docs/interviews/dorm-office-interview-guide.md` (already written, untracked)

- [ ] **Step 1: Write `test_full_dorm_flow`.** Everything runs through HTTP only, as `admin`, then
  as a created proctor:
  1. import the inventory (2 male blocks, 1 female block, 6 beds per room),
  2. create a proctor for male block 1,
  3. create a cycle and import 20 students (2 batches, 3 departments, both sexes),
  4. generate,
  5. move one student,
  6. approve and publish,
  7. log in as the proctor with the temporary password, list blocks (exactly 1), verify one bed
     `present`,
  8. download the portal export and check its row count equals `placed`.
- [ ] **Step 2: Run it.** Expected: PASS (all the parts exist). Fix any gaps it reveals, in the
  task that owns the code.
- [ ] **Step 3: Update `docs/rules/dorm.md`.** Keep the existing question list. Add a "Working
  rules (from Estifanos Besfat, 2026-12-31; to confirm with the office)" section listing spec §2
  rules 1–9, plus the `TODO(rule)` items from spec §18. In `TEAM.md`, set the dorm module owner
  to Estifanos Besfat.
- [ ] **Step 4: Run the full backend suite.** Expected: all pass. Record the count.
- [ ] **Step 5: Commit** with the messages `test(dorm): add end-to-end dorm flow` and
  `docs(dorm): record working rules and ownership`. Then open the PR for
  `feat/dorm-proctor-exports`.

---

### Task 14: Web: API types, navigation, routes, inventory and proctors pages

Branch: `feat/web-dorm` (Tasks 14–16)

**Files:**
- Modify: `web/openapi.json`, then regenerate `web/src/api/schema.d.ts` with `npm run gen:api`
- Modify: `web/src/App.tsx`, `web/src/components/Layout.tsx`
- Create: `web/src/api/dorm.ts`, `web/src/pages/dorm/DormInventoryPage.tsx`,
  `web/src/pages/dorm/DormProctorsPage.tsx`
- Test: `web/src/test/d1.dorm-inventory-proctors.test.tsx`

**Interfaces:**
- Produces `web/src/api/dorm.ts`: typed wrappers over `apiRequest` for every `/dorm` route, one
  function per route. Names follow the route, e.g. `listBlocks()`, `previewInventory(file)`,
  `confirmInventory(batchId, allowDelete)`, `createProctor(body)`, `resetProctorPassword(userId)`.
  Uploads use the `formData` option. Downloads use `responseType` as `web/src/utils/download.ts`
  does.
- Routes in `App.tsx` under `/staff`:
  - `dorm/inventory` and `dorm/proctors`, with `DORM_ROLES = ["admin", "dorm_officer"]`,
  - `dorm/cycles` and `dorm/cycles/:cycleId` (Task 15),
  - `dorm/proctor`, with `["dorm_proctor"]` (Task 16).
- `Layout.tsx`: replace the Dormitory "coming soon" placeholder with links shown by role. Officers
  see Inventory, Proctors and Allocation cycles. A proctor sees My blocks. Other roles still see
  the placeholder.

- [ ] **Step 1: Refresh the OpenAPI file.** From `backend/`, run
  `.venv/Scripts/python.exe -c "import json; from app.main import app; open('../web/openapi.json','w').write(json.dumps(app.openapi(), indent=2))"`,
  then run `npm run gen:api` from `web/`. Expected: `schema.d.ts` contains `/dorm/blocks`.
- [ ] **Step 2: Write the failing tests.** Mock `fetch` the same way as
  `w2.terms-imports.test.tsx`.
  - `"dorm_officer sees Dormitory links; timetable_officer sees placeholder"`
  - `"inventory upload shows preview errors and confirms"`: the mocked preview has 1 error row with
    the sex-change message. The page shows the message, and Confirm calls the confirm URL.
  - `"blocks without a proctor are flagged"`
  - `"create proctor shows temporary password once"`: after closing the dialog, the password text
    is gone from the page.
  - `"edit proctor blocks sends block_ids"`
  - `"deactivate asks for confirmation"`
- [ ] **Step 3: Run `npm test`.** Expected: the new tests FAIL.
- [ ] **Step 4: Implement the pages.** Reuse the existing design-system components from
  `web/src/components/ui.tsx`. For the upload, preview table and confirm flow, follow
  `web/src/pages/TermsImportsPage.tsx`.
- [ ] **Step 5: Run `npm test` and `npm run build`.** Expected: all pass, and the build succeeds.
- [ ] **Step 6: Commit** with the message `feat(web): add dorm inventory and proctor management pages`.

---

### Task 15: Web: cycles and the allocation review page

**Files:**
- Create: `web/src/pages/dorm/DormCyclesPage.tsx`, `web/src/pages/dorm/DormReviewPage.tsx`
- Test: `web/src/test/d2.dorm-cycles-review.test.tsx`

**Behaviour (spec §14 items 3–4):**
- **Cycles page:**
  - list cycles with their status and a create form (name, academic year, semester),
  - student upload with preview; when `resets_allocation` is true, show the warning "Confirming
    clears the current allocation" before Confirm,
  - a settings form (batch order and department order as comma-separated lists, two toggles),
  - Generate.
- **Review page:**
  - the summary line `"{violations} hard-rule violations · {warnings} warnings · {unplaced} unplaced"`,
  - a warning when `settings_changed_since_run` is true,
  - a block filter,
  - a table with columns Room, Sex, Department(s), Batch, Assigned/Capacity and Status,
  - a room panel with beds and Move, Swap and Unassign actions,
  - the unplaced list with Assign,
  - buttons for Approve (disabled while violations > 0, with a tooltip saying why), Reopen,
    Publish (when the API answers 409 about a published cycle, show a confirm dialog that retries
    with `close_previous=true`) and Close,
  - export downloads,
  - the verification progress table for published cycles.

- [ ] **Step 1: Write the failing tests:**
  - `"approve disabled while violations exist"`,
  - `"publish conflict asks to close previous and retries"`,
  - `"move refusal message is shown"` (mock a 409 with the detail "Bed is already taken."),
  - `"student re-upload warns about clearing allocation"`,
  - `"summary line shows counts"`.
- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run `npm test` and `npm run build`.** Expected: pass.
- [ ] **Step 5: Commit** with the message `feat(web): add dorm cycles and allocation review pages`.

---

### Task 16: Web: proctor page

**Files:**
- Create: `web/src/pages/dorm/DormProctorPage.tsx`
- Test: `web/src/test/d3.dorm-proctor.test.tsx`

**Behaviour:**
- A phone-first layout (one column below 768px).
- My blocks, then rooms, then beds. Each bed shows its occupant (ID, name, department, batch),
  status, Present, Absent and Discrepancy buttons, and an optional note.
- "No published allocation yet." when the API returns `cycle: null`.
- A download button for my notice board.

- [ ] **Step 1: Write the failing tests:**
  - `"shows only returned blocks"`,
  - `"present button posts result and updates status"`,
  - `"present disabled on vacant bed"`,
  - `"empty state without published cycle"`.
- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run `npm test` and `npm run build`.** Expected: pass. Then check by hand at a 375px
  viewport in the browser.
- [ ] **Step 5: Commit** with the message `feat(web): add dorm proctor verification page`. Then
  open the PR for `feat/web-dorm`.
