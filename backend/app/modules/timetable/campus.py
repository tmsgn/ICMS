"""Campus-wide shared resource helpers (rooms, lecturers, publish locks).

Keeps canonical room matching, exact vs. similar-name lecturer matching (NEVER
auto-merging similar-but-non-exact names), and cross-faculty publish locking
outside ``engine/`` so the pure engine stays free of database imports.
"""

from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
from difflib import SequenceMatcher
import re
import threading
from typing import Any, Iterator

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.core.faculties import Faculty

from .models import (
    TTCampusLecturer,
    TTCampusPublishLock,
    TTCampusRoom,
    TTExamInvigilator,
    TTTeacher,
    TTTerm,
)

_TITLE_PREFIXES = (
    "professor",
    "prof",
    "doctor",
    "dr",
    "engineer",
    "engr",
    "eng",
    "miss",
    "mrs",
    "ms",
    "mr",
    "ato",
    "w/ro",
    "w/rt",
    "wro",
    "wrt",
    "rev",
)
_TITLE_RE = re.compile(
    r"^(?:(?:" + "|".join(re.escape(t) for t in _TITLE_PREFIXES) + r")\.?\s+)+",
    re.IGNORECASE,
)

_SQLITE_LOCKS_GUARD = threading.Lock()
_SQLITE_PUBLISH_LOCKS: dict[str, threading.Lock] = {}


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def canonical_room_code(raw: str) -> str:
    """Return canonical uppercase alphanumeric room code (e.g. ``'NDB-5' -> 'NDB5'``)."""
    return re.sub(r"[^A-Z0-9]", "", (raw or "").strip().upper())


def normalize_lecturer_name(raw: str) -> str:
    """Normalize a lecturer/invigilator name for exact comparison.

    Lowercases, strips common academic/Ethiopian titles (Dr., Prof., Mr., Ms.,
    Mrs., Eng., Ato, W/ro, W/rt), removes punctuation, and collapses whitespace.
    """
    text_val = (raw or "").strip()
    text_val = _TITLE_RE.sub("", text_val)
    text_val = text_val.lower()
    text_val = re.sub(r"[^\w\s]", " ", text_val)
    text_val = text_val.replace("_", " ")
    return " ".join(text_val.split())


def _canonical_tokens_no_leading_zeros(norm: str) -> list[str]:
    out: list[str] = []
    for tok in norm.split():
        if tok.isdigit():
            out.append(str(int(tok)))
        else:
            out.append(tok)
    return out


def _clean_staff_id(staff_id: str | None) -> str | None:
    if staff_id is None:
        return None
    cleaned = staff_id.strip()
    return cleaned or None


def get_or_create_campus_room(
    db: Session,
    *,
    code: str,
    display_name: str = "",
    building: str = "",
    capacity: int = 0,
    room_type: str = "",
    room_types: list[str] | tuple[str, ...] = (),
    features: list[str] | tuple[str, ...] = (),
) -> TTCampusRoom:
    """Get or create a ``TTCampusRoom`` matched strictly by ``canonical_room_code``."""
    clean_code = " ".join((code or "").strip().split())
    canon = canonical_room_code(clean_code) or clean_code.upper()

    def _merge_types(existing_list: list[str] | None, primary: str, extras: list[str] | tuple[str, ...]) -> list[str]:
        out: list[str] = []
        seen: set[str] = set()
        for raw in (*(existing_list or ()), primary, *extras):
            val = str(raw or "").strip()[:64]
            if val and val.casefold() not in seen:
                seen.add(val.casefold())
                out.append(val)
        return out

    existing = db.scalar(
        select(TTCampusRoom).where(TTCampusRoom.canonical_code == canon[:64])
    )
    if existing is not None:
        if not existing.display_name and display_name:
            existing.display_name = display_name.strip()[:150]
        if not existing.building and building:
            existing.building = building.strip()[:150]
        if not existing.room_type and room_type:
            existing.room_type = room_type.strip()[:64]
        merged_types = _merge_types(existing.room_types, existing.room_type or room_type, room_types)
        if merged_types != (existing.room_types or []):
            existing.room_types = merged_types
        if int(capacity or 0) > existing.capacity:
            existing.capacity = int(capacity)
        if features:
            seen = {str(f).casefold() for f in (existing.features or [])}
            merged = list(existing.features or [])
            for f in features:
                if str(f).casefold() not in seen:
                    merged.append(str(f))
                    seen.add(str(f).casefold())
            existing.features = merged
        existing.updated_at = _utcnow()
        db.flush()
        return existing

    clean_type = (room_type or "").strip()[:64]
    room = TTCampusRoom(
        canonical_code=canon[:64],
        code=clean_code[:64],
        display_name=(display_name or "").strip()[:150],
        building=(building or "").strip()[:150],
        capacity=max(0, int(capacity or 0)),
        room_type=clean_type,
        room_types=_merge_types([], clean_type, room_types),
        features=[str(f) for f in (features or ())],
    )
    db.add(room)
    db.flush()
    return room


def _similarity_score_and_reason(incoming_norm: str, candidate_norm: str) -> tuple[float, str] | None:
    """Return ``(score, reason)`` if two non-identical normalized names look similar."""
    if not incoming_norm or not candidate_norm or incoming_norm == candidate_norm:
        return None

    in_tokens = incoming_norm.split()
    ca_tokens = candidate_norm.split()

    # 1. Numeric variant (e.g. "instructor 001" vs "instructor 1")
    in_nz = _canonical_tokens_no_leading_zeros(incoming_norm)
    ca_nz = _canonical_tokens_no_leading_zeros(candidate_norm)
    if in_nz == ca_nz:
        return 0.96, "numeric_variant"

    # 2. Initials match (e.g. "alpha b" vs "alpha beta", "a beta" vs "alpha beta")
    if len(in_tokens) == len(ca_tokens) and len(in_tokens) >= 2:
        exact_matches = 0
        initial_matches = 0
        ok = True
        for a, b in zip(in_tokens, ca_tokens):
            if a == b:
                exact_matches += 1
            elif (len(a) == 1 and b.startswith(a)) or (len(b) == 1 and a.startswith(b)):
                initial_matches += 1
            else:
                ok = False
                break
        if ok and initial_matches >= 1 and exact_matches >= 1:
            return 0.90, "initials_match"

        # 3. Surname + first initial (or first name + surname initial)
        if in_tokens[-1] == ca_tokens[-1] and in_tokens[0][0] == ca_tokens[0][0]:
            return 0.86, "surname_first_initial"

    # 4. Token subset (at least 2 tokens in common and smaller is subset of larger)
    in_set = set(in_tokens)
    ca_set = set(ca_tokens)
    if len(in_set) >= 2 and len(ca_set) >= 2 and (in_set < ca_set or ca_set < in_set):
        return 0.84, "token_subset"

    # 5. Character similarity via SequenceMatcher >= 0.80
    ratio = SequenceMatcher(None, incoming_norm, candidate_norm).ratio()
    if ratio >= 0.80:
        return round(ratio, 3), "similar_spelling"

    return None


def _lecturer_faculties_map(
    db: Session, campus_lecturer_ids: list[int]
) -> dict[int, tuple[set[int], list[str]]]:
    """Return ``{campus_lecturer_id: (faculty_ids, sorted_faculty_names)}``."""
    if not campus_lecturer_ids:
        return {}
    id_set = set(campus_lecturer_ids)
    fac_ids: dict[int, set[int]] = {cid: set() for cid in id_set}
    fac_names: dict[int, set[str]] = {cid: set() for cid in id_set}

    t_rows = db.execute(
        select(TTTeacher.campus_lecturer_id, TTTerm.faculty_id, Faculty.name)
        .join(TTTerm, TTTerm.id == TTTeacher.term_id)
        .join(Faculty, Faculty.id == TTTerm.faculty_id)
        .where(TTTeacher.campus_lecturer_id.in_(id_set))
    ).all()
    for cid, fid, fname in t_rows:
        if cid is not None:
            fac_ids[int(cid)].add(int(fid))
            fac_names[int(cid)].add(str(fname))

    i_rows = db.execute(
        select(TTExamInvigilator.campus_lecturer_id, TTTerm.faculty_id, Faculty.name)
        .join(TTTerm, TTTerm.id == TTExamInvigilator.term_id)
        .join(Faculty, Faculty.id == TTTerm.faculty_id)
        .where(TTExamInvigilator.campus_lecturer_id.in_(id_set))
    ).all()
    for cid, fid, fname in i_rows:
        if cid is not None:
            fac_ids[int(cid)].add(int(fid))
            fac_names[int(cid)].add(str(fname))

    return {
        cid: (fac_ids[cid], sorted(fac_names[cid]))
        for cid in id_set
    }


def find_similar_campus_lecturers(
    db: Session,
    incoming_name: str,
    *,
    staff_id: str | None = None,
    exclude_faculty_id: int | None = None,
) -> dict[str, Any]:
    """Check ``tt_campus_lecturers`` for exact or similar matches.

    Returns ``{exact_match, match_type, candidates}`` where:
      - ``exact_match`` is a ``TTCampusLecturer`` ONLY on exact ``staff_id`` or
        exact ``normalized_name`` (without conflicting non-null ``staff_id``).
      - ``candidates`` lists similar-but-non-exact lecturers requiring explicit
        officer confirmation before linking or creating a new record.
    """
    cleaned_staff = _clean_staff_id(staff_id)
    norm = normalize_lecturer_name(incoming_name)

    # 1. Exact staff_id match
    if cleaned_staff is not None:
        exact_staff = db.scalar(
            select(TTCampusLecturer).where(TTCampusLecturer.staff_id == cleaned_staff)
        )
        if exact_staff is not None:
            return {
                "exact_match": exact_staff,
                "match_type": "exact_staff_id",
                "candidates": [],
            }

    # 2. Exact normalized_name match (only auto-linkable if no conflicting staff_id)
    if norm:
        exact_rows = list(
            db.scalars(
                select(TTCampusLecturer)
                .where(TTCampusLecturer.normalized_name == norm)
                .order_by(TTCampusLecturer.id)
            )
        )
        for row in exact_rows:
            if cleaned_staff is None or row.staff_id is None or row.staff_id == cleaned_staff:
                return {
                    "exact_match": row,
                    "match_type": "exact_name",
                    "candidates": [],
                }

    # 3. Similar candidates (NEVER auto-linked!)
    all_lecturers = list(db.scalars(select(TTCampusLecturer).order_by(TTCampusLecturer.id)))
    scored: list[tuple[float, str, TTCampusLecturer]] = []
    for lec in all_lecturers:
        if norm and lec.normalized_name == norm:
            # Same normalized name with conflicting non-null staff_id -> surface as candidate
            scored.append((0.99, "exact_name_different_staff_id", lec))
            continue
        hit = _similarity_score_and_reason(norm, lec.normalized_name)
        if hit is not None:
            scored.append((hit[0], hit[1], lec))

    if not scored:
        return {"exact_match": None, "match_type": None, "candidates": []}

    fac_map = _lecturer_faculties_map(db, [lec.id for _s, _r, lec in scored])
    scored.sort(key=lambda item: (-item[0], item[2].canonical_name.casefold(), item[2].id))

    candidates: list[dict[str, Any]] = []
    for score, reason, lec in scored:
        f_ids, f_names = fac_map.get(lec.id, (set(), []))
        if exclude_faculty_id is not None and f_ids and f_ids == {int(exclude_faculty_id)}:
            continue
        candidates.append(
            {
                "campus_lecturer_id": lec.id,
                "canonical_name": lec.canonical_name,
                "title": lec.title,
                "staff_id": lec.staff_id,
                "faculties": f_names,
                "score": score,
                "reason": reason,
            }
        )

    return {"exact_match": None, "match_type": None, "candidates": candidates[:3]}


def compute_preview_lecturer_match_candidates(
    db: Session,
    incoming_teachers: list[tuple[str, str | None]],
) -> list[dict[str, Any]]:
    """Return preview match candidates for incoming teachers lacking an exact campus match."""
    results: list[dict[str, Any]] = []
    seen: set[str] = set()
    for name, staff_id in incoming_teachers:
        clean_name = (name or "").strip()
        if not clean_name:
            continue
        key = clean_name.casefold()
        if key in seen:
            continue
        seen.add(key)
        check = find_similar_campus_lecturers(db, clean_name, staff_id=staff_id)
        if check["exact_match"] is None and check["candidates"]:
            results.append(
                {
                    "incoming_name": clean_name,
                    "staff_id": _clean_staff_id(staff_id),
                    "candidates": check["candidates"],
                }
            )
    return results


def create_new_campus_lecturer(
    db: Session,
    *,
    name: str,
    title: str = "",
    staff_id: str | None = None,
) -> TTCampusLecturer:
    clean_name = (name or "").strip()
    norm = normalize_lecturer_name(clean_name) or clean_name.lower()
    cleaned_staff = _clean_staff_id(staff_id)
    row = TTCampusLecturer(
        staff_id=cleaned_staff,
        canonical_name=clean_name[:150],
        normalized_name=norm[:150],
        title=(title or "").strip()[:64],
    )
    db.add(row)
    db.flush()
    return row


def get_or_create_campus_lecturer_exact(
    db: Session,
    *,
    name: str,
    title: str = "",
    staff_id: str | None = None,
) -> TTCampusLecturer:
    """Link only on exact ``staff_id`` or exact ``normalized_name``; else create new."""
    cleaned_staff = _clean_staff_id(staff_id)
    check = find_similar_campus_lecturers(db, name, staff_id=cleaned_staff)
    exact: TTCampusLecturer | None = check["exact_match"]
    if exact is not None:
        if cleaned_staff is not None and exact.staff_id is None:
            exact.staff_id = cleaned_staff
        if not exact.title and title:
            exact.title = title.strip()[:64]
        exact.updated_at = _utcnow()
        db.flush()
        return exact
    return create_new_campus_lecturer(db, name=name, title=title, staff_id=cleaned_staff)


def resolve_lecturer_key(name: str) -> str:
    return (name or "").strip().casefold()


def campus_lock_key(academic_year: str, semester: str) -> str:
    """Normalized key representing one campus-wide ``(academic_year, semester)``."""
    return f"{(academic_year or '').strip().casefold()}|{(semester or '').strip().casefold()}"


def _sqlite_thread_lock(key: str) -> threading.Lock:
    with _SQLITE_LOCKS_GUARD:
        lock = _SQLITE_PUBLISH_LOCKS.get(key)
        if lock is None:
            lock = threading.Lock()
            _SQLITE_PUBLISH_LOCKS[key] = lock
        return lock


@contextmanager
def campus_publish_lock(
    db: Session, academic_year: str, semester: str
) -> Iterator[str]:
    """Acquire a transaction-scoped campus publish lock for ``(academic_year, semester)``.

    - On PostgreSQL: uses ``pg_advisory_xact_lock(hashtext(:key))`` (auto-released
      on commit/rollback; safe across connections and processes).
    - On SQLite: acquires a per-key ``threading.Lock`` and upserts a row in
      ``tt_campus_publish_locks`` inside the active transaction, releasing the
      in-process lock only after the caller finishes (commit or rollback).
    """
    key = campus_lock_key(academic_year, semester)
    bind = db.get_bind()
    dialect = bind.dialect.name if bind is not None else ""

    if dialect == "postgresql":
        db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"), {"key": key})
        yield key
        return

    t_lock = _sqlite_thread_lock(key)
    t_lock.acquire()
    try:
        now = _utcnow()
        existing = db.scalar(
            select(TTCampusPublishLock).where(TTCampusPublishLock.lock_key == key)
        )
        if existing is None:
            db.add(TTCampusPublishLock(lock_key=key, updated_at=now))
        else:
            existing.updated_at = now
        db.flush()
        yield key
    finally:
        t_lock.release()
