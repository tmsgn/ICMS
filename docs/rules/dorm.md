# Dorm rules

STATUS: NOT CONFIRMED by the dorm office (STOP GATE A). The dorm module is built on the owner's
working rules below. Each one that might change is a cycle setting or a `TODO(rule)` in the code, so
the office interview can change behaviour with little or no code change. Interview guide:
`docs/interviews/dorm-office-interview-guide.md`.

## Questions for the office

Fill each answer from the office, with the date and name of the person.

- Who decides allocation and on what criteria:
- When allocation happens (per year / semester):
- Capacity structure (blocks, floors, rooms, beds per room, male / female blocks):
- Who is placed together on purpose / never together:
- Special cases (disabled, reserved rooms, swaps):
- Current file or list used today (attach an anonymised sample to docs/sample_data/):
- Format the BDU student portal accepts for the upload:
- Room change process:
- Who will test our system:

## Working rules (from Estifanos Besfat, 2026-12-31; to confirm with the office)

1. Each dorm block is permanently for male or female students.
2. Students are grouped by sex, then batch, then department.
3. Blocks are filled in order. There is no "this block belongs to this department" plan.
4. When a department runs out partway through a block, the next department of the same batch
   continues from the next free bed.
5. A new batch starts in a fresh block.
6. Everyone gets a bed if possible (leftover students overflow to empty rooms first). Students
   without a bed go on a report for the administrator.
7. Batch comes from a column in the student list, not from the student ID.
8. Student IDs look like `bdu1601234` and are normalised by `core.student_id.normalise()`.
9. Students have no accounts. They learn their placement from the portal export and the
   notice-board list. The administrator handles room-change requests (version 2).

Also from the RAD (section 2.1.3): rooms hold six students (stored per room as `capacity`); one
allocation per semester; approval is blocked while a hard rule (capacity, sex) is broken; only a
proctor's physical check makes a bed "verified", and an absent student is never reassigned
automatically.

## Open items (`TODO(rule)` in the code)

- The exact upload format of the BDU student portal (`PORTAL_COLUMNS` in `exports.py`).
- Whether all rooms hold six (`DEFAULT_ROOM_CAPACITY` in `models.py`), and the largest room
  (`MAX_ROOM_CAPACITY = 50` in `importers.py`).
- Which batch fills first (default: ascending batch; cycle setting `batch_order`).
- Whether a batch takes leftover beds in another batch's block when beds run short (default: yes;
  cycle setting `allow_batch_overflow`).
- The eligibility rule beyond "regular students" (today: the student list's `status` column).
- Whether names in Ge'ez script appear on lists: the notice-board PDF font (Helvetica) has no Ethiopic
  characters (`exports.py`).
- The placement label for a room holding two batches of one department when "fresh block per batch"
  is off (reported as `department_mix`).

## Builder's calls where the rules are silent

- Approving a cycle with unplaced students is allowed; it shows as a warning.
- Re-importing inventory with a blank cell keeps the current value; defaults apply to new rooms only.
- Beds or rooms still linked to a closed cycle's history are switched off instead of deleted.
- A proctor may record a discrepancy on an empty bed (for example, someone not on the list sleeps
  there); it counts under "discrepancy" in the block's progress. Present and absent need a student.
