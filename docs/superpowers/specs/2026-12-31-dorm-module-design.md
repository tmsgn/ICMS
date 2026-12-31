# Dorm module design

Date: 2026-12-31
Owner: Estifanos Besfat (dorm module)
Status: approved by owner 2026-12-31 (with proctor account management added)

## 1. Intent

BDU's dormitory office currently allocates students to rooms by hand from student lists and posts
the results on a notice board. Proctors check occupancy on paper. The dorm module replaces that
with:

- an **allocation the dorm administrator can run in minutes**, which fills dorms the way the office
  already does (in order, grouped by sex, batch and department),
- a **review and approval step** before anything is published,
- a **proctor screen** for recording physical occupancy checks bed by bed,
- **exports** for the BDU student portal and the notice board.

It is one of the three ICMS modules (see `AGENTS.md`). It shares only the `students` table with the
other modules.

## 2. Where the rules come from

The allocation rules below come from the module owner (Estifanos Besfat, 2026-12-31) and the RAD
(`ICMS_RAD_Submission_Ready.docx`, section 2.1.3, FR-D01 to FR-D15, BR-D01 to BR-D06). They have
**not yet been confirmed by the dorm office** (STOP GATE A). So:

- `docs/rules/dorm.md` records each rule with its source and "to confirm with the office".
- Every rule that might change is a **cycle setting with a safe default**, so the office interview
  can change behaviour without code changes (AGENTS.md rule 8).

Confirmed by the owner:

1. Each dorm block is permanently for male or female students.
2. Students are grouped by sex, then batch, then department.
3. Blocks are filled in order. There is no "this block belongs to this department" plan.
4. When a department runs out partway through a block, the next department **of the same batch**
   continues from the next free bed.
5. A new batch **starts in a fresh block**.
6. Everyone gets a bed if possible. Students without a bed go on a report for the administrator.
7. Batch comes from a column in the student list, not from the student ID.
8. Student IDs look like `bdu1601234` and are normalised by `core.student_id.normalise()`.
9. Students have no accounts. They learn their placement from the portal export and the
   notice-board list. The administrator handles room-change requests (in version 2).

From the RAD:

- Rooms hold six students (stored per room as `capacity`, so a different size is just data).
- One allocation per semester ("allocation cycle").
- Approval is blocked while a hard rule is broken (capacity, sex).
- Bed statuses: assigned, verified, vacant, unavailable.
- Only a proctor's physical check makes a bed "verified". An absent student is marked absent and is
  never automatically reassigned.
- Students with missing sex or eligibility data are blocked and reported.
- The pilot covers one dorm block, but the design must work for many blocks.

## 3. Goals, non-goals, anti-goals

**Goals (version 1, the RAD's "High" requirements):**

- FR-D01: maintain blocks, rooms, beds, capacities and availability.
- FR-D02: import the eligible students for a cycle.
- FR-D03 to FR-D06: automatic allocation that respects sex blocks, grouping and capacity.
- FR-D07: rule checks, warnings and an unplaced-student report.
- FR-D08: review with manual move, swap, assign and unassign, then approve and publish.
- FR-D09 (as decided): portal export file and printable notice-board list.
- FR-D10 and FR-D11: proctor occupancy verification and bed statuses.
- Proctor account management by the dorm administrator: create, edit, assign blocks, reset the
  password, deactivate (owner requirement).
- Audit log entries for import commits, allocation runs, manual changes, approval, publication and
  verification.

**Non-goals (version 2 or later):**

- FR-D12 room-change requests, FR-D13 incidents, FR-D14 room assets, FR-D15 reports beyond the
  exports listed here.
- Student self-service, student accounts and a public "find my room" page. That page would let
  anyone look up anyone's room.
- Direct integration with the BDU portal. Version 1 produces a file only.
- An optimisation solver for allocation.

**Anti-goals (a failure even if it works):**

- Inventing allocation rules that neither the owner nor the office gave.
- Silently reassigning a student a proctor marked absent.
- Publishing an allocation that puts a student in a wrong-sex block or overfills a room.
- An allocation the office can't explain. Every placement must follow from the stated order.
- Editing timetable or cafeteria code.

## 4. Approaches considered

| Approach | Trade-off | Decision |
|---|---|---|
| **A. Ordered fill.** Sort students, walk the beds in a fixed order and place them one after another. | Copies how the office works today. The same input gives the same result every time, it is easy to explain, and it is instant for thousands of students. It can't weigh competing preferences, but none have been given. | **Chosen** |
| B. CP-SAT optimisation, as in the timetable module. | Could balance soft preferences, but the rules are ordering rules, not trade-offs. Results are harder to explain to the office, slower, and add complexity with no benefit. | Rejected |
| C. Administrator plans which block goes to which department, then the system fills it. | More control, but an extra setup step every semester, and the owner confirmed the office fills in order. | Rejected |

If the office interview reveals real trade-offs (such as "keep friends together where possible"),
the allocator is a pure function behind one interface and can be swapped for a solver later.

## 5. Users and permissions

| Role | Who | Can do |
|---|---|---|
| `dorm_officer` (existing) | Dorm administrator | Everything in the dorm module except proctor verification |
| `admin` (existing) | System admin | Same as `dorm_officer` (listed explicitly in `require_roles`) |
| `dorm_proctor` (**new**) | One proctor per block (a proctor may have several blocks) | Read the published allocation for **their own blocks only**, and record verifications |

- Adding `dorm_proctor` changes `backend/app/core/roles.py` and the web role labels. This is a core
  change and needs a teammate's review (CONTRIBUTING.md).
- Which blocks a proctor covers is stored in the dorm module (`dorm_proctor_blocks`), not in core.
- The existing seed script creates one user per role, so a `dorm_proctor` demo account appears
  automatically.

### Proctor account management (owner requirement, 2026-12-31)

The dorm administrator (`dorm_officer`, and `admin`) manages proctor accounts from the dashboard:

- **Create** a proctor: username, full name (stored in the dorm module's `dorm_proctors` profile
  table), optional phone, and the blocks they cover. The system generates a temporary password and
  shows it **once**, for the administrator to hand to the proctor. It is never stored in plain text
  or shown again.
- **List** proctors with their blocks, active state and last verification time.
- **Edit** a proctor's full name, phone and **block assignment**. A proctor may cover several
  blocks, and a block may have more than one proctor. A block with no proctor is flagged in the
  inventory view.
- **Reset password**: generates a new temporary password and shows it once.
- **Deactivate or reactivate**. Core already refuses login and existing tokens for inactive users.
  Accounts are never deleted, so their verification history keeps its author.

Safety rules:

- These routes create and change **only users with role `dorm_proctor`**. The dorm administrator
  can't create, edit or see accounts with any other role. Tests prove this.
- Usernames must be unique across all users.
- Every create, edit, reset, deactivate and reactivate is written to the audit log (without the
  password).
- Passwords are hashed with core's `hash_password()`. The dorm module writes to the core `users`
  table only through a small helper that forces `role = dorm_proctor`.
- Proctors changing their own password is a core login feature and is out of scope here. Until it
  exists, the administrator resets the password.

## 6. Data model

All tables use the `dorm_` prefix and are created in one Alembic migration (next free number,
currently `0011`). Students are rows in the shared `students` table, upserted through
`StudentRepository`.

**Inventory (long-lived, independent of cycles)**

- `dorm_blocks`: `id`, `code` (unique, e.g. `B12`), `name`, `sex` (`M`/`F`), `sort_order`,
  `is_active`.
- `dorm_rooms`: `id`, `block_id`, `code` (e.g. `204`), `floor` (nullable), `capacity`,
  `is_available`, `sort_order`. Unique (`block_id`, `code`).
- `dorm_beds`: `id`, `room_id`, `label` (`1`..`n`), `is_available`. Unique (`room_id`, `label`).
  Beds are created from `capacity` when rooms are imported.
- `dorm_proctors`: `user_id` (unique FK `users.id`), `full_name`, `phone`, timestamps. This is the
  proctor profile. The login itself is the core `users` row.
- `dorm_proctor_blocks`: `user_id`, `block_id`. Unique pair.

**Per cycle**

- `dorm_cycles`: `id`, `name` (e.g. `2019 E.C. Semester 1`), `academic_year`, `semester`,
  `status`, `settings` (JSON), `last_run` (JSON summary of the last allocation run), `created_by`,
  `approved_by`, `approved_at`, `published_at`, timestamps.
- `dorm_cycle_students`: `id`, `cycle_id`, `student_pk` (FK `students.id`), `sex`, `batch`,
  `department`, `status` (`regular` or `excluded`). Unique (`cycle_id`, `student_pk`).
- `dorm_allocations`: `id`, `cycle_id`, `cycle_student_id`, `bed_id`, `basis` (`grouped`,
  `department_mix`, `batch_overflow` or `manual`), timestamps. Unique (`cycle_id`, `bed_id`) and
  (`cycle_id`, `cycle_student_id`).
- `dorm_verifications`: `id`, `cycle_id`, `bed_id`, `result` (`present`, `absent` or
  `discrepancy`), `note`, `verified_by`, `verified_at`. Append-only. The latest row per bed counts.

**Bed status shown to users (FR-D11)**, derived rather than stored:

- `unavailable`: the bed, its room or its block is unavailable or inactive.
- `vacant`: no allocation in this cycle.
- `assigned`: allocated, with no `present` verification as the latest result.
- `verified`: the latest verification is `present`.

Proctor results `absent` and `discrepancy` show as `assigned` plus a flag and the note.

## 7. Cycle lifecycle

```
draft ──generate──▶ generated ──approve──▶ approved ──publish──▶ published ──close──▶ closed
  ▲                   │  ▲                    │
  └─ student import ──┘  └──── reopen ────────┘
```

- **draft**: cycle created. Students can be imported and settings changed.
- **generated**: an allocation run exists. The administrator reviews it, can make manual changes
  and can run it again. Importing students again resets the cycle to draft and clears allocations,
  after a warning.
- **approved**: only possible with **zero hard violations**. Nothing can be edited.
  **Reopen** returns the cycle to generated.
- **published**: visible to proctors and exportable. Allocations are frozen in version 1 (room
  changes come in version 2). At most one cycle is published at a time. Publishing a new cycle
  closes the previous one after confirmation.
- **closed**: read-only history.

The RAD's "UnderReview" state is folded into **generated** because reviewing means viewing the
generated result. Its "Verified" state is tracked per bed, not per cycle. Its "ChangeRequested"
state belongs to version 2.

## 8. Imports (preview, then commit, using `core.imports`)

**Inventory import** (`dorm_inventory`, roles `dorm_officer` and `admin`): one row per room.

| Column | Required | Notes |
|---|---|---|
| `block_code` | yes | e.g. `B12` |
| `block_name` | no | defaults to the code |
| `sex` | yes | `M`, `F`, `Male` or `Female`, case-insensitive |
| `room` | yes | room code |
| `floor` | no | |
| `capacity` | no | defaults to the `default_room_capacity` setting (6) |
| `available` | no | `yes`/`no`, default yes |

- Row order sets `sort_order` for blocks (first appearance) and rooms.
- If a row gives a different sex for an existing block, it is a preview **error**, because sex
  blocks never change.
- A lower capacity removes beds only if they are unallocated in every non-closed cycle. Otherwise it
  is an error.
- Re-import adds and updates. It never deletes unless the officer ticks "allow delete". Even then a
  room that has allocations in a non-closed cycle can't be deleted.

**Student import** (per cycle, roles `dorm_officer` and `admin`):

| Column | Required | Notes |
|---|---|---|
| `student_id` | yes | normalised by core |
| `full_name` | yes | |
| `sex` | yes | as above |
| `batch` | yes | text, e.g. `2016` |
| `department` | yes | text, trimmed, compared case-insensitively |
| `status` | no | `regular` (default) or `excluded` |

- Rows with errors (bad ID, missing sex, batch or department, a duplicate ID in the file) are shown in
  the preview and **skipped** on commit. This is how the RAD's "missing data blocks the record" works.
- Commit upserts `students` (ID, name, department) and replaces the cycle's student list with the
  file's valid rows.
- Student import runs on cycle-scoped routes (`/dorm/cycles/{id}/students/import/...`) that reuse
  the core preview and confirm functions, as the timetable module does for terms.

## 9. Allocation algorithm (ordered fill)

A pure function, `allocate(students, blocks, settings) -> AllocationResult`, has no database access
and is fully unit-tested. Inputs contain only available beds in available rooms of active blocks.

For **each sex** separately:

1. **Blocks** for that sex are ordered by `sort_order`, then `code`. Within a block, rooms are
   ordered by `sort_order`, then `code`. Within a room, beds are ordered by label.
2. **Students** with status `regular` are ordered by:
   - batch, following `settings.batch_order` (default: ascending, numeric when every batch is
     numeric, otherwise alphabetical),
   - then department, following `settings.department_order` (default: alphabetical; departments
     not in the list go after it, alphabetically),
   - then student ID.
3. **Each batch starts in a fresh block**, meaning the next block with no students yet. Its students
   fill beds one after another across rooms and then into the next fresh block. When a department
   runs out, the next department of the same batch continues from the next free bed, so a room may
   hold two departments where one ends and the next begins.
4. When a batch ends partway through a block, the rest of that block stays empty for now, and the
   next batch starts in the next fresh block.
5. **Overflow:** if a batch runs out of fresh blocks and `settings.allow_batch_overflow` is on
   (default **on**, because everyone gets a bed if possible), its remaining students go into the
   leftover beds of earlier blocks. Completely empty rooms are used first, then partly filled
   rooms, in block and room order. These placements get basis `batch_overflow`.
6. Anyone still without a bed goes on the **unplaced list** with a reason, e.g. "No free bed in
   male blocks (batch 2017)".

**Basis per placement:**
- `grouped`: the room holds a single department and batch.
- `department_mix`: the room holds more than one department of the same batch.
- `batch_overflow`: placed by step 5.
- `manual`: placed or moved by the administrator.

**Hard rules.** Any violation blocks approval. They are checked after every run and every manual
change:

- no room holds more students than available beds,
- every student is in a block matching their sex,
- no student is placed twice and no bed is used twice,
- no student is in an unavailable bed, room or block.

**Warnings** do not block approval. They appear in the review summary:

- rooms with mixed departments,
- rooms or blocks with mixed batches (overflow),
- unplaced students,
- students with status `excluded`, listed for information.

The run summary (counts per sex and batch, unplaced count, warnings, and the settings used) is stored
in `dorm_cycles.last_run`. Running the allocation again replaces all of the cycle's allocations,
including manual ones, after confirmation.

**Settings** (per cycle, with defaults). The room capacity default (6) is not a cycle setting. It
belongs to the inventory import (section 8).

| Setting | Default | Meaning |
|---|---|---|
| `batch_order` | ascending | Explicit list of batch values, or empty for the default |
| `department_order` | alphabetical | Explicit list, or empty for the default |
| `fresh_block_per_batch` | on | Owner rule 5. Off means batches continue in the same block. |
| `allow_batch_overflow` | on | Step 5 |

## 10. Review and manual changes

While the cycle is `generated`, the administrator can:

- **move** a student to an empty bed,
- **swap** two students,
- **unassign** a student, who moves to the unplaced list,
- **assign** an unplaced student to an empty bed.

Every change is checked against the hard rules first. A wrong-sex block or an unavailable bed is
refused with a plain reason. Accepted changes get basis `manual` and are written to the audit log.

## 11. Proctor verification

For the **published** cycle, a proctor sees only their own blocks: rooms, then beds, each with its
occupant (ID, name, department, batch) and current status. For each bed, the proctor records
`present`, `absent` or `discrepancy`, with an optional note, for example "someone not on the list
is sleeping here". Results are append-only, so the history stays. Nothing is reassigned
automatically. The administrator sees verification progress per block (verified, absent,
discrepancy and unchecked counts).

## 12. Exports

- **Portal export** (Excel): `student_id`, `full_name`, `sex`, `batch`, `department`, `block`,
  `room`, `bed`. The real portal format is unknown. This is a `TODO(rule)` until ICT provides a
  template, and the column layout lives in one function.
- **Notice-board list** (PDF, using ReportLab, which the backend already uses): one section per
  block, rooms in order, with occupants' ID, name and department.
- **Unplaced report** (Excel): students without a bed and the reason.
- Exports are available for `approved` and `published` cycles. A proctor can download the
  notice-board PDF for their own blocks.

## 13. API sketch

All routes are under `/dorm`. Officer routes allow `dorm_officer` and `admin`. Proctor routes allow
`dorm_proctor` only.

- Inventory: `GET /dorm/blocks` (with rooms, beds and status counts), inventory import
  preview/confirm/cancel, `PATCH` room or bed availability.
- Proctor accounts: `GET/POST /dorm/proctors`, `PATCH /dorm/proctors/{user_id}` (name, phone,
  blocks), `POST /dorm/proctors/{user_id}/reset-password`, `/deactivate`, `/reactivate`.
- Cycles: `GET/POST /dorm/cycles`, `GET /dorm/cycles/{id}`, `PATCH /dorm/cycles/{id}/settings`,
  student import preview/confirm/cancel.
- Allocation: `POST /dorm/cycles/{id}/generate`, `GET /dorm/cycles/{id}/allocation` (per room, with
  summary, violations and warnings), `GET /dorm/cycles/{id}/unplaced`, `POST .../move`, `.../swap`,
  `.../unassign`, `.../assign`.
- Lifecycle: `POST /dorm/cycles/{id}/approve`, `/reopen`, `/publish`, `/close`.
- Exports: `GET /dorm/cycles/{id}/export/portal`, `/export/notice-board`, `/export/unplaced`.
- Proctor: `GET /dorm/proctor/blocks`, `GET /dorm/proctor/blocks/{id}`,
  `POST /dorm/proctor/beds/{bed_id}/verify`.

Every route gets API tests, including 401 and 403 cases. Proctor tests prove a proctor can't read
or verify another proctor's block.

## 14. Web dashboard

New pages live in `web/src/pages/dorm/`. They follow the existing design system and use the typed
API client (`npm run gen:api` after the backend routes exist).

1. **Dorm inventory**: import blocks and rooms with a preview, view blocks, rooms and beds, toggle
   availability. Blocks without a proctor are flagged.
2. **Proctors**: list proctors, create one (with a show-once temporary password dialog), edit name,
   phone and blocks (a multi-select of blocks), reset the
   password, deactivate and reactivate.
3. **Allocation cycles**: create a cycle, import students with a preview, edit settings, generate.
4. **Allocation review** (follows RAD figure 2.10): a summary line ("0 hard-rule violations,
   4 warnings, 12 unplaced"), then a table per block with columns Room, Sex, Department(s), Batch,
   Assigned/Capacity and Status. A room detail panel offers move, swap, unassign and assign. Below
   are the unplaced list and buttons for approve, reopen, publish and export.
5. **Proctor**: a phone-friendly list of my blocks, then rooms, then beds, with Present, Absent and
   Discrepancy buttons and a note field.

The "Dormitory" item in the staff sidebar (currently "coming soon") becomes active for dorm roles.
`App.tsx` and `Layout.tsx` are shared files, so those small edits go in the PR description for
review.

## 15. Testing

- **Allocator unit tests:**
  - sex separation,
  - department continuation inside a batch,
  - a fresh block per batch,
  - overflow on and off,
  - unavailable beds skipped,
  - custom batch and department order,
  - more students than beds (unplaced reasons),
  - determinism: the same input gives the same output.
- **Importer tests:** ID normalisation, sex values, missing columns, duplicates, block sex change
  refused, capacity reduction rules.
- **API tests:** every route, role and permission failure, plus the lifecycle rules (no approve with
  violations, no edits after approval).
- **Proctor account tests:**
  - the dorm administrator creates, edits, resets and deactivates proctors,
  - the temporary password is returned once and only its hash is stored,
  - a deactivated proctor can't log in,
  - the dorm administrator can't create or change users of any other role,
  - a duplicate username is refused,
  - audit entries contain no password.
- **One end-to-end test:** import inventory → create cycle → import students → generate → manual
  move → approve → publish → proctor verify → export.
- **Web:** Vitest tests per page, like the existing `w*.test.tsx` files.
- The full backend suite (`python -m pytest -q` from `backend/`) and `npm test` must pass before each
  PR.

## 16. Prerequisites and team coordination

- Python 3.12 or newer must be installed on the owner's machine (it currently isn't).
- Core changes need a teammate's review: the `dorm_proctor` role in `roles.py`, router registration
  in `app/main.py`, and role labels and routes in the web app.
- Fill in `docs/TEAM.md`: dorm module, owner Estifanos Besfat.
- Work lands as several short branches and PRs (CONTRIBUTING.md), not one big branch.

## 17. Left to the builder

- Exact Pydantic schemas, response shapes and file layout inside `backend/app/modules/dorm/`.
- How the review table pages through large blocks.
- PDF styling (follow the timetable export's look).
- Exact wording of messages and warnings (plain language, as in the timetable module).

## 18. Open questions for the dorm office (become `TODO(rule)`)

- The exact upload format of the BDU student portal.
- Whether all rooms hold six.
- Which batch fills first (the default is ascending batch).
- Whether a batch should take leftover beds in another batch's block when beds run short (the
  default is yes).
- The eligibility rule beyond "regular students".
