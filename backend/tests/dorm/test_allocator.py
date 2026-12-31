"""Ordered-fill allocator: pure function tests (spec section 9)."""

from __future__ import annotations

import random

import pytest

from app.modules.dorm.allocator import (
    AllocationSettings,
    BedIn,
    StudentIn,
    allocate,
    department_key,
    natural_key,
    ordered_batches,
    ordered_departments,
)

_bed_ids = iter(range(1, 1_000_000))
_room_ids = iter(range(1, 1_000_000))


def beds(block: str, sex: str, rooms: int, per_room: int, order: int = 0,
         block_id: int | None = None, labels: list[str] | None = None) -> list[BedIn]:
    """Beds for one block: ``rooms`` rooms named R1.., each with ``per_room`` beds labelled 1..n."""
    bid = block_id if block_id is not None else order + 100
    out = []
    for r in range(1, rooms + 1):
        room_id = next(_room_ids)
        for label in labels or [str(i) for i in range(1, per_room + 1)]:
            out.append(BedIn(bed_id=next(_bed_ids), room_id=room_id, block_id=bid, block_code=block,
                             block_sex=sex, block_order=order, room_code=f"R{r}", room_order=r,
                             bed_label=label))
    return out


_cs_ids = iter(range(1, 1_000_000))


def students(n: int, sex: str, batch: str, dept: str, start_id: int) -> list[StudentIn]:
    return [StudentIn(cycle_student_id=next(_cs_ids), student_id=f"BDU{start_id + i:07d}", sex=sex,
                      batch=batch, department=dept) for i in range(n)]


def where(result, all_beds):
    """cycle_student_id -> BedIn for every placement."""
    by_id = {b.bed_id: b for b in all_beds}
    return {p.cycle_student_id: by_id[p.bed_id] for p in result.placements}


def basis_of(result):
    return {p.cycle_student_id: p.basis for p in result.placements}


def assert_valid(result, studs, all_beds):
    """Invariants every result must hold: no student or bed used twice, sexes never mix."""
    placed = [p.cycle_student_id for p in result.placements]
    used = [p.bed_id for p in result.placements]
    assert len(placed) == len(set(placed))
    assert len(used) == len(set(used))
    unplaced = {u.cycle_student_id for u in result.unplaced}
    assert not unplaced & set(placed)
    assert set(placed) | unplaced == {s.cycle_student_id for s in studs}
    sex = {s.cycle_student_id: s.sex for s in studs}
    for cs, bed in where(result, all_beds).items():
        assert bed.block_sex == sex[cs]


S = AllocationSettings()


# ------------------------------------------------------------------ the plan's tests


def test_sexes_never_mix():
    f, m = students(3, "F", "2016", "SE", 1), students(3, "M", "2016", "SE", 100)
    b = beds("A", "F", 1, 6, order=1) + beds("B", "M", 1, 6, order=2)
    r = allocate(f + m, b, S)
    assert_valid(r, f + m, b)
    assert len(r.placements) == 6 and not r.unplaced


def test_department_continues_in_same_block():
    se, cs = students(4, "M", "2016", "SE", 1), students(4, "M", "2016", "CS", 100)
    b = beds("A", "M", 2, 6, order=1)
    r = allocate(se + cs, b, S)
    w, basis = where(r, b), basis_of(r)
    # CS sorts before SE alphabetically: CS fills R1 beds 1-4, SE takes R1 beds 5-6 and R2 beds 1-2
    assert [(w[s.cycle_student_id].room_code, w[s.cycle_student_id].bed_label) for s in cs] == [
        ("R1", "1"), ("R1", "2"), ("R1", "3"), ("R1", "4")]
    assert [(w[s.cycle_student_id].room_code, w[s.cycle_student_id].bed_label) for s in se] == [
        ("R1", "5"), ("R1", "6"), ("R2", "1"), ("R2", "2")]
    assert {basis[s.cycle_student_id] for s in cs + se[:2]} == {"department_mix"}
    assert {basis[s.cycle_student_id] for s in se[2:]} == {"grouped"}


def test_new_batch_starts_fresh_block():
    a, b_ = students(3, "M", "2016", "SE", 1), students(3, "M", "2017", "SE", 100)
    b = beds("A", "M", 1, 6, order=1) + beds("B", "M", 1, 6, order=2)
    w = where(allocate(a + b_, b, S), b)
    assert {w[s.cycle_student_id].block_code for s in a} == {"A"}
    assert {w[s.cycle_student_id].block_code for s in b_} == {"B"}


def test_fresh_block_off_continues_same_block():
    a, b_ = students(3, "M", "2016", "SE", 1), students(3, "M", "2017", "SE", 100)
    b = beds("A", "M", 1, 6, order=1) + beds("B", "M", 1, 6, order=2)
    w = where(allocate(a + b_, b, AllocationSettings(fresh_block_per_batch=False)), b)
    assert {w[s.cycle_student_id].block_code for s in a + b_} == {"A"}


def test_overflow_uses_empty_rooms_first():
    a, b_ = students(1, "M", "2016", "SE", 1), students(3, "M", "2017", "SE", 100)
    b = beds("A", "M", 2, 2, order=1)
    r = allocate(a + b_, b, S)
    w, basis = where(r, b), basis_of(r)
    assert (w[a[0].cycle_student_id].room_code, w[a[0].cycle_student_id].bed_label) == ("R1", "1")
    assert [(w[s.cycle_student_id].room_code, w[s.cycle_student_id].bed_label) for s in b_] == [
        ("R2", "1"), ("R2", "2"), ("R1", "2")]
    assert {basis[s.cycle_student_id] for s in b_} == {"batch_overflow"}
    assert basis[a[0].cycle_student_id] == "grouped"


def test_overflow_off_reports_unplaced():
    a, b_ = students(1, "M", "2016", "SE", 1), students(3, "M", "2017", "SE", 100)
    b = beds("A", "M", 2, 2, order=1)
    r = allocate(a + b_, b, AllocationSettings(allow_batch_overflow=False))
    assert len(r.placements) == 1
    assert [u.reason for u in r.unplaced] == ["No free bed in male blocks (batch 2017)"] * 3


def test_more_students_than_beds():
    st = students(8, "M", "2016", "SE", 1)
    b = beds("A", "M", 1, 6, order=1)
    r = allocate(st, b, S)
    assert len(r.placements) == 6
    assert {u.cycle_student_id for u in r.unplaced} == {st[6].cycle_student_id, st[7].cycle_student_id}


def test_no_block_for_sex():
    st = students(2, "F", "2016", "SE", 1)
    r = allocate(st, beds("A", "M", 1, 6, order=1), S)
    assert not r.placements and len(r.unplaced) == 2
    assert all("female" in u.reason for u in r.unplaced)


def test_natural_bed_order():
    st = students(10, "M", "2016", "SE", 1)
    labels = [str(i) for i in range(1, 11)]
    random.Random(4).shuffle(labels)
    b = beds("A", "M", 1, 10, order=1, labels=labels)
    w = where(allocate(st, b, S), b)
    assert [w[s.cycle_student_id].bed_label for s in st] == [str(i) for i in range(1, 11)]


def test_department_spelling_variants_group():
    a = students(2, "M", "2016", "Software Engineering", 1)
    b_ = students(2, "M", "2016", "software engineering ", 100)
    b = beds("A", "M", 1, 6, order=1)
    r = allocate(a + b_, b, S)
    assert set(basis_of(r).values()) == {"grouped"}
    # ordered as one department: by student ID, not split by spelling
    w = where(r, b)
    assert [w[s.cycle_student_id].bed_label for s in a + b_] == ["1", "2", "3", "4"]


def test_explicit_orders():
    a16 = students(2, "M", "2016", "SE", 1)
    se17, cs17 = students(2, "M", "2017", "SE", 100), students(2, "M", "2017", "CS", 200)
    b = beds("A", "M", 1, 6, order=1) + beds("B", "M", 1, 6, order=2)
    r = allocate(a16 + se17 + cs17, b,
                 AllocationSettings(batch_order=("2017",), department_order=("SE",)))
    w = where(r, b)
    assert {w[s.cycle_student_id].block_code for s in se17 + cs17} == {"A"}
    assert {w[s.cycle_student_id].block_code for s in a16} == {"B"}
    # SE is listed first, so SE comes before CS even though C < S
    assert [w[s.cycle_student_id].bed_label for s in se17 + cs17] == ["1", "2", "3", "4"]


def test_numeric_batches_sort_numerically():
    nine, ten = students(1, "M", "9", "SE", 1), students(1, "M", "10", "SE", 100)
    b = beds("A", "M", 1, 1, order=1) + beds("B", "M", 1, 1, order=2)
    w = where(allocate(ten + nine, b, S), b)
    assert w[nine[0].cycle_student_id].block_code == "A"
    assert w[ten[0].cycle_student_id].block_code == "B"


def test_deterministic():
    st = (students(5, "M", "2016", "SE", 1) + students(4, "M", "2017", "CS", 100)
          + students(3, "F", "2016", "SE", 200))
    b = beds("A", "M", 2, 3, order=1) + beds("B", "M", 1, 2, order=2) + beds("C", "F", 1, 2, order=3)
    first = allocate(st, b, S)
    rng = random.Random(7)
    for _ in range(5):
        s2, b2 = st[:], b[:]
        rng.shuffle(s2)
        rng.shuffle(b2)
        again = allocate(s2, b2, S)
        assert sorted(again.placements, key=lambda p: p.cycle_student_id) == sorted(
            first.placements, key=lambda p: p.cycle_student_id)
        assert sorted(again.unplaced, key=lambda u: u.cycle_student_id) == sorted(
            first.unplaced, key=lambda u: u.cycle_student_id)


def test_summary_counts():
    st = students(5, "M", "2016", "SE", 1) + students(2, "F", "2017", "SE", 100)
    r = allocate(st, beds("A", "M", 1, 4, order=1), S)
    s = r.summary
    assert s["total_students"] == 7 and s["placed"] == 4 and s["unplaced"] == 3
    assert s["placed"] + s["unplaced"] == s["total_students"]
    assert {(g["sex"], g["batch"], g["students"], g["placed"]) for g in s["groups"]} == {
        ("M", "2016", 5, 4), ("F", "2017", 2, 0)}
    assert s["settings"]["fresh_block_per_batch"] is True


# ------------------------------------------------------------------ extra edge cases


def test_empty_inputs():
    r = allocate([], [], S)
    assert r.placements == () and r.unplaced == ()
    assert r.summary["total_students"] == 0
    r = allocate([], beds("A", "M", 1, 2, order=1), S)
    assert r.placements == ()


def test_duplicate_inputs_are_rejected():
    st = students(1, "M", "2016", "SE", 1)
    b = beds("A", "M", 1, 2, order=1)
    with pytest.raises(ValueError):
        allocate(st + st, b, S)
    with pytest.raises(ValueError):
        allocate(st, b + b[:1], S)


def test_blocks_ordered_by_sort_order_then_natural_code():
    st = students(3, "M", "2016", "SE", 1) + students(1, "M", "2017", "SE", 100) \
        + students(1, "M", "2018", "SE", 200)
    b = (beds("B10", "M", 1, 3, order=0, block_id=1) + beds("B2", "M", 1, 3, order=0, block_id=2)
         + beds("Z", "M", 1, 3, order=-1, block_id=3))
    w = where(allocate(st, b, S), b)
    # Z has the lowest sort_order; then B2 before B10 (natural order, not "B10" < "B2")
    assert w[st[0].cycle_student_id].block_code == "Z"
    assert w[st[3].cycle_student_id].block_code == "B2"
    assert w[st[4].cycle_student_id].block_code == "B10"


def test_overflow_prefers_empty_rooms_across_all_blocks_and_never_crosses_sex():
    a16 = students(3, "M", "2016", "SE", 1)        # fills A/R1 (3 beds), A/R2 empty
    a17 = students(2, "M", "2017", "SE", 100)      # fills B/R1 1-2, B/R1 bed 3 left
    a18 = students(4, "M", "2018", "SE", 200)      # no fresh block left -> overflow
    f = students(1, "F", "2016", "SE", 300)        # female block untouched by male overflow
    b = beds("A", "M", 2, 3, order=1) + beds("B", "M", 1, 3, order=2) + beds("F1", "F", 1, 3, order=3)
    r = allocate(a16 + a17 + a18 + f, b, S)
    assert_valid(r, a16 + a17 + a18 + f, b)
    w = where(r, b)
    spots = [(w[s.cycle_student_id].block_code, w[s.cycle_student_id].room_code,
              w[s.cycle_student_id].bed_label) for s in a18 if s.cycle_student_id in w]
    # empty room A/R2 first (3 beds), then the partly filled B/R1 bed 3
    assert spots == [("A", "R2", "1"), ("A", "R2", "2"), ("A", "R2", "3"), ("B", "R1", "3")]
    assert w[f[0].cycle_student_id].block_code == "F1"


def test_batch_spanning_several_blocks_then_next_batch_gets_next_fresh_block():
    big = students(5, "M", "2016", "SE", 1)
    nxt = students(1, "M", "2017", "SE", 100)
    b = beds("A", "M", 1, 2, order=1) + beds("B", "M", 1, 2, order=2) \
        + beds("C", "M", 1, 2, order=3) + beds("D", "M", 1, 2, order=4)
    w = where(allocate(big + nxt, b, S), b)
    assert [w[s.cycle_student_id].block_code for s in big] == ["A", "A", "B", "B", "C"]
    assert w[nxt[0].cycle_student_id].block_code == "D"   # C has a free bed but was used by 2016


def test_students_within_department_are_ordered_by_id():
    st = students(3, "M", "2016", "SE", 1)
    b = beds("A", "M", 1, 3, order=1)
    w = where(allocate(list(reversed(st)), b, S), b)
    assert [w[s.cycle_student_id].bed_label for s in st] == ["1", "2", "3"]


# ------------------------------------------------------------------ helpers


def test_natural_key():
    assert sorted(["10", "2", "1"], key=natural_key) == ["1", "2", "10"]
    assert sorted(["B10", "B2", "a1"], key=natural_key) == ["a1", "B2", "B10"]
    assert natural_key("") == natural_key("")


def test_department_key():
    assert department_key("  Software   Engineering ") == department_key("software engineering")
    assert department_key("SE") != department_key("CS")


def test_ordered_batches():
    assert ordered_batches(["2017", "9", "2016"], []) == ["9", "2016", "2017"]
    assert ordered_batches(["2017", "2016", "2018"], ["2018"]) == ["2018", "2016", "2017"]
    assert ordered_batches(["b", "A", "10"], []) == ["10", "A", "b"]     # mixed -> casefold text
    assert ordered_batches(["2016"], ["2099", "2016"]) == ["2016"]      # unknown explicit ignored
    assert ordered_batches(["2016", "2016"], []) == ["2016"]


def test_ordered_departments():
    assert ordered_departments(["SE", "cs", "Accounting"], []) == ["accounting", "cs", "se"]
    assert ordered_departments(["SE", "CS", "IT"], ["it", " Se "]) == ["it", "se", "cs"]


# ------------------------------------------------------------------ review follow-ups


def test_batch_order_with_equal_numbers_is_input_order_independent():
    assert ordered_batches(["09", "9"], []) == ordered_batches(["9", "09"], []) == ["09", "9"]
    assert ordered_batches(["\u00b2", "1"], []) == ["1", "\u00b2"]   # superscript is not a number


def test_basis_counts_batch_when_fresh_block_is_off():
    """With batches sharing a room, the room is no longer 'grouped' even for one department."""
    a, b_ = students(2, "M", "2016", "SE", 1), students(2, "M", "2017", "SE", 100)
    b = beds("A", "M", 1, 6, order=1)
    r = allocate(a + b_, b, AllocationSettings(fresh_block_per_batch=False))
    assert set(basis_of(r).values()) == {"department_mix"}


def test_overflow_across_several_batches_keeps_batch_order():
    """Two batches overflow: the earlier batch takes the empty rooms first."""
    a16 = students(1, "M", "2016", "SE", 1)
    a17 = students(2, "M", "2017", "SE", 100)
    a18 = students(2, "M", "2018", "SE", 200)
    b = beds("A", "M", 3, 2, order=1)            # A/R1 used by 2016, R2 and R3 empty
    w = where(allocate(a16 + a17 + a18, b, S), b)
    assert [w[s.cycle_student_id].room_code for s in a17] == ["R2", "R2"]
    assert [w[s.cycle_student_id].room_code for s in a18] == ["R3", "R3"]
