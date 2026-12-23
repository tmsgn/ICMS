# Timetable rules (confirmed)

Source: timetable office and the BDU sample schedules. Update when anything changes.

- Five teaching days, ten teaching periods per day, Ethiopian clock labels in 2+3 bands. (TO CONFIRM: ten-period day)
- Lab sessions run in G1/G2 group pairs. (TO CONFIRM: lab rooms and projectors)
- Home rooms are a soft preference.
- At most one lab block per half-day.
- No teacher, room, or section double-booked.
- Export is blocked while violations exist.

## Exam scheduling rules
- Confirmed (from BDU mid-exam practice): one exam per section per day; common courses synchronized across sections (same date and shift, including cross-department courses sharing the same normalized course title even when course codes differ); two exams never share a room at the same or overlapping time; room clash and capacity checks enforced; export blocked while violations exist.
- Confirmed: non-exam courses (e.g., Seminar, Project, Internship, Practicum, Thesis) are excluded by the officer when deriving exams from class offerings; informal early teacher-administered exams are out of scope.
- Confirmed: **Mid-exam default duration is `90` minutes** (final-exam preset is `180` minutes), configurable per term via `exam_duration_minutes` and overridable per check on BDU sheet validation.
- Confirmed: **Exam days — Saturday IS allowed, Sunday is NOT allowed.** Default exam days never include Sunday, and Sunday Ethiopian dates are rejected/flagged on setup, workbook import, BDU flat-sheet validation, and exam schedule validation.
- Confirmed: **Exam seating capacity uses full hall capacity** (`seating_ratio = 1.0`, still configurable per term for special alternating-desk arrangements).
- `TODO(rule)` Exam clock convention: Ethiopian clock (`2:30` = 8:30 AM, `4:00` = 10:00 AM, `8:00` = 2:00 PM) vs Gregorian clock. Configurable setting `use_ethiopian_clock`, safe default `true` (yes).
- `TODO(rule)` Per-year shift assignment (e.g., Year 2 afternoon vs Year 3+ morning): optional per-exam `allowed_slots` (not fixed/mandatory in BDU mid-exam practice), safe default unrestricted (empty).
- `TODO(rule)` Optional fixed/pinned exam date and shift (`fixed_day`, `fixed_slot_code`): used when the faculty fixes a specific common or special exam slot before solving. Safe default unpinned (`null`).
- `TODO(rule)` Minimum rest days between a section's exams: configurable setting `min_rest_days` (and `min_rest_days_hard`), safe default `0` (soft consecutive-day avoidance only).
