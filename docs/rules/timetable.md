# Timetable rules (confirmed)

Source: timetable office and the BDU sample schedules. Update when anything changes.

- Five teaching days, ten teaching periods per day, Ethiopian clock labels in 2+3 bands. (TO CONFIRM: ten-period day)
- Lab sessions run in G1/G2 group pairs. (TO CONFIRM: lab rooms and projectors)
- Home rooms are a soft preference.
- At most one lab block per half-day.
- No teacher, room, or section double-booked.
- Export is blocked while violations exist.

## Exam scheduling rules
- Confirmed (from BDU mid-exam practice): one exam per section per day; common courses synchronized across sections; room clash and capacity checks enforced; export blocked while violations exist.
- `TODO(rule)` Exam clock convention: Ethiopian clock (`2:30` = 8:30 AM, `4:00` = 10:00 AM, `8:00` = 2:00 PM) vs Gregorian clock. Configurable setting `use_ethiopian_clock`, safe default `true` (yes).
- `TODO(rule)` Default exam duration when only a start time is provided: configurable setting `exam_duration_minutes`, safe default `180` minutes.
- `TODO(rule)` Whether two sections may share one large room simultaneously during the same exam slot: configurable setting `allow_shared_room`, safe default `false` (no).
- `TODO(rule)` Exam seating capacity ratio (e.g., 1.0 = full room capacity, 2.0 = half seating / alternating desks): configurable setting `seating_ratio`, safe default `1.0`.
- `TODO(rule)` Per-year shift assignment (e.g., Year 2 afternoon vs Year 3+ morning): optional per-exam `allowed_slots`, safe default unrestricted (empty).
- `TODO(rule)` Minimum rest days between a section's exams: configurable setting `min_rest_days` (and `min_rest_days_hard`), safe default `0` (soft consecutive-day avoidance only).
