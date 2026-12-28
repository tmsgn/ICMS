# Timetable rules (confirmed)

Source: timetable office and the BDU sample schedules. Update when anything changes.

- Five teaching days, ten teaching periods per day, Ethiopian clock labels in 2+3 bands. (TO CONFIRM: ten-period day)
- Lab sessions run in G1/G2 group pairs. (TO CONFIRM: lab rooms and projectors)
- Home rooms are a soft preference.
- At most one lab block per half-day.
- No teacher, room, or section double-booked.
- Export is blocked while violations exist.

## Exam scheduling rules
- Confirmed (from BDU mid and final exam practice):
  - **Separate Mid and Final schedules per term:** mid-exam (`90` min default, soft rest-day spacing) and final exam (`180` min default, hard >= 1 free day between exams) are separate schedules in the same term, each with its own exam days, slots, duration, versions, published version, and PDF/Excel export.
  - **Usual time per program and year (editable per faculty & term):** year-level defaults are 2nd year at `8:00` EC (2:00 PM) and 3rd year and above at `2:30` EC (8:30 AM). Faculties may also set per-(program, year) overrides (e.g. `EE:3 -> 2:30`, `CE:3 -> 8:00`); any program/year without an override falls back to the year default. `4:00` EC is reserved for explicit officer exceptions only. There is no morning/afternoon balance preference.
  - **Common exams across different years or programs:** when a common exam spans sections with conflicting usual times (e.g. Year 2 vs Year 3, or 3rd EE at `2:30` vs 3rd CE at `8:00`), the system asks the officer which time to assign instead of guessing.
  - **Finals rest day (hard rule):** every section has at least one free calendar day between its final exams. Only the officer can approve an exception, and every officer exception is shown clearly before publishing.
  - **Early exam before the exam period (officer exception):** an officer may pin an individual exam to a valid **non-Sunday** Ethiopian date strictly before the normal `exam_days` period (when class and teacher agree to take it early). Unpinned exams never use early dates; room clashes, room stability, Sunday exclusion, usual time rules, and calendar rest-day spacing against the first normal exam day are still enforced; and the exam appears chronologically in the schedule, public view, pre-publish Officer Exceptions summary, and PDF/Excel exports clearly marked `(Early exam)`.
  - **One room per section:** each section keeps one room for all its exams whenever capacity allows; if any exam must move rooms, the schedule report shows which exam moved and why.
  - **Exam days — Saturday IS allowed, Sunday is NOT allowed.** Two different exams never share a room automatically (same or overlapping time is blocked in both solver and validator). Room capacity (`seating_ratio = 1.0` default) and common-course synchronization (including cross-department courses sharing a normalized title) are hard rules.
  - **Never silently relax rules:** if a schedule cannot fit, generation fails with actionable diagnostics naming the sections that do not fit and what the officer can change.
  - **BDU sheet validator** handles both mid and final flat BDU sheets: room clashes/overlaps, Sunday dates, missing rest days (finals), unusual exam times per year, and dates outside the exam period.
  - Non-exam courses (e.g. Seminar, Project, Internship, Practicum, Thesis) are excluded by the officer when deriving exams from class offerings; export is blocked while violations exist.
- `TODO(rule)` Exam clock convention: Ethiopian clock (`2:30` = 8:30 AM, `4:00` = 10:00 AM, `8:00` = 2:00 PM) vs Gregorian clock. Configurable setting `use_ethiopian_clock`, safe default `true` (yes).
- `TODO(rule)` Optional fixed/pinned exam date and shift (`fixed_day`, `fixed_slot_code`): used when the faculty fixes a specific common or special exam slot before solving. Safe default unpinned (`null`).
- `TODO(rule)` **Splitting one exam across multiple rooms** (e.g. `GLR-103 & GLR-205` in ECE schedules): deferred open question; each exam currently takes exactly one room.
- `TODO(rule)` **Exams with no room** (e.g. practical/workshop exams such as `Electrical Workshop Practice`): deferred open question; every scheduled exam currently requires a room.
- `TODO(rule)` **Non-standard exam start times** (e.g. `07:45` / `7:45 LT.`): deferred open question; confirm with faculty office whether extra start times outside standard slots should be supported.

## Multi-faculty class engine rules (engineering faculties)
- Confirmed from Civil & Water Resources schedules: Saturday teaching (`working_days` 1..6, default `[1,2,3,4,5]`), multi-type rooms (`room_types`), multiple home rooms per section (`home_rooms`), section-level reserved blocked slots (`reserved_slots`), per-term period time labels (`TimeBlocks.label` always takes priority over defaults), parallel rotating G1/G2 labs (`parallel_lab_key`: exact same day/start/end in different rooms), per-group `one_lab_per_half_day` (`Course A G1` + `Course B G2` in same half-day allowed; 2 labs for same group rejected), and `prac`/`practical` session type.
- `TODO(rule)` **1-period sessions & cross-band sessions in band mode:** `allow_single_period_in_band_mode` defaults to `true` (safe, zero effect on Computing which has no 1-period sessions); `allow_cross_band_sessions` defaults to `false` (preserves strict Computing band alignment). Confirm per faculty with timetable office.
- `TODO(rule)` **Instructor attendance during TA-led labs (`instructor_attends_lab`):** safe default `true` — the main instructor is hard-booked and workload-counted for the full lab unless explicitly marked `false` AND at least one `"ta"` is listed in `teacher_roles`. When `false` with a TA, only the TA(s) are hard-booked while the main instructor stays displayed on section/room schedules. Confirm policy with each faculty office.
