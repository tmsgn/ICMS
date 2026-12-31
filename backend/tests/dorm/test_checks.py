"""Hard-rule checks and review warnings (spec section 9): pure function tests."""

from __future__ import annotations

from app.modules.dorm.checks import PlacedRow, check_hard_rules, compute_warnings

LABELS = {1: "B12-204", 2: "B12-205"}


def row(cs: int, bed: int, room: int = 1, *, sex: str = "M", block_sex: str = "M", batch: str = "2016",
        dept: str = "SE", usable: bool = True, room_beds: int = 6, block: int | None = None) -> PlacedRow:
    return PlacedRow(cycle_student_id=cs, student_sex=sex, batch=batch, department=dept, bed_id=bed,
                     room_id=room, block_sex=block_sex, bed_usable=usable, room_usable_beds=room_beds,
                     block_id=block)


def codes(items) -> list[str]:
    return [i.code for i in items]


def test_clean_rows_have_no_violations():
    rows = [row(1, 1), row(2, 2), row(3, 3, room=2)]
    assert check_hard_rules(rows, labels=LABELS) == []
    assert compute_warnings(rows, 0, 0, labels=LABELS) == []


def test_empty_input():
    assert check_hard_rules([], labels={}) == []
    assert compute_warnings([], 0, 0, labels={}) == []


def test_over_capacity():
    rows = [row(i, i, room_beds=2) for i in range(1, 4)]
    v = check_hard_rules(rows, labels=LABELS)
    assert codes(v) == ["over_capacity"]          # one per room, not one per extra student
    assert v[0].room_id == 1
    assert v[0].message == "Room B12-204 has 3 students but 2 usable beds."


def test_over_capacity_when_beds_became_unusable():
    """A room whose usable beds dropped to 0 still reports capacity, plus each unusable bed."""
    rows = [row(1, 1, usable=False, room_beds=0)]
    assert sorted(codes(check_hard_rules(rows, labels=LABELS))) == ["over_capacity", "unavailable_bed"]


def test_wrong_sex():
    v = check_hard_rules([row(1, 1, sex="F", block_sex="M")], labels=LABELS)
    assert codes(v) == ["wrong_sex"]
    assert v[0].cycle_student_id == 1 and v[0].bed_id == 1
    assert "B12-204" in v[0].message


def test_duplicate_student():
    v = check_hard_rules([row(1, 1), row(1, 2)], labels=LABELS)
    assert codes(v) == ["duplicate_student"]
    assert v[0].cycle_student_id == 1


def test_duplicate_bed():
    v = check_hard_rules([row(1, 1), row(2, 1)], labels=LABELS)
    assert codes(v) == ["duplicate_bed"]
    assert v[0].bed_id == 1


def test_unavailable_bed():
    v = check_hard_rules([row(1, 1, usable=False, room_beds=5)], labels=LABELS)
    assert codes(v) == ["unavailable_bed"]


def test_missing_label_falls_back_to_room_id():
    v = check_hard_rules([row(i, i, room=9, room_beds=1) for i in (1, 2)], labels={})
    assert v[0].message == "Room 9 has 2 students but 1 usable beds."


def test_violations_are_reported_in_a_stable_order():
    rows = [row(2, 5, room=2, sex="F"), row(1, 1, usable=False, room_beds=5), row(1, 3)]
    assert check_hard_rules(rows, labels=LABELS) == check_hard_rules(list(reversed(rows)), labels=LABELS)


def test_mixed_department_warning_once_per_room():
    rows = [row(1, 1, dept="SE"), row(2, 2, dept="CS"), row(3, 3, dept="IT"),
            row(4, 4, room=2, dept="Software Engineering"), row(5, 5, room=2, dept=" software  engineering")]
    w = compute_warnings(rows, 0, 0, labels=LABELS)
    assert codes(w) == ["mixed_department"]        # room 2's spellings are one department
    assert w[0].room_id == 1 and w[0].count == 3


def test_mixed_batch_warning():
    rows = [row(1, 1, batch="2016"), row(2, 2, batch="2017")]
    w = compute_warnings(rows, 0, 0, labels=LABELS)
    assert codes(w) == ["mixed_batch"]
    assert w[0].room_id == 1 and "B12-204" in w[0].message


def test_unplaced_and_excluded_warnings_only_when_nonzero():
    assert compute_warnings([row(1, 1)], 0, 0, labels=LABELS) == []
    w = compute_warnings([row(1, 1)], 3, 2, labels=LABELS)
    assert codes(w) == ["unplaced", "excluded"]
    assert [x.count for x in w] == [3, 2]
    assert w[0].message == "3 students have no bed."
    assert compute_warnings([], 1, 0, labels=LABELS)[0].message == "1 student has no bed."



def test_block_mixed_batch_warning_when_rooms_are_clean():
    """Overflow into an empty room of another batch's block: no room mixes, but the block does."""
    rows = [row(1, 1, room=1, batch="2016", block=7), row(2, 2, room=2, batch="2018", block=7)]
    w = compute_warnings(rows, 0, 0, labels=LABELS, block_labels={7: "B12"})
    assert codes(w) == ["mixed_batch"]
    assert w[0].block_id == 7 and w[0].room_id is None
    assert w[0].message == "Block B12 holds 2 batches."


def test_block_warning_not_repeated_when_a_room_already_mixes():
    rows = [row(1, 1, room=1, batch="2016", block=7), row(2, 2, room=1, batch="2017", block=7)]
    w = compute_warnings(rows, 0, 0, labels=LABELS)
    assert codes(w) == ["mixed_batch"] and w[0].room_id == 1
