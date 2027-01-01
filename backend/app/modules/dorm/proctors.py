"""Proctor accounts: created, assigned to blocks and managed by the dorm officer."""

from __future__ import annotations

import re
import secrets
from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.audit import log_audit
from app.core.roles import ROLE_DORM_PROCTOR
from app.core.security import User, hash_password

from .allocator import natural_key
from .models import DormBlock, DormProctor, DormProctorBlock, DormVerification
from .schemas import DormNotFound

USERNAME_RE = re.compile(r"^[a-z0-9._-]{3,100}$")  # usernames are lower-cased before matching


class ProctorError(ValueError):
    """Bad input (HTTP 422), or ``duplicate=True`` for a taken username (HTTP 409)."""

    def __init__(self, message: str, *, duplicate: bool = False) -> None:
        super().__init__(message)
        self.duplicate = duplicate


def generate_temp_password() -> str:
    return secrets.token_urlsafe(9)  # 12 URL-safe characters


def _clean_username(username: str) -> str:
    name = (username or "").strip().lower()
    if not USERNAME_RE.fullmatch(name):
        raise ProctorError("Username must be 3-100 characters: letters, digits, '.', '_' or '-'.")
    return name


def _clean_name(full_name: str | None) -> str:
    name = " ".join((full_name or "").split())
    if not name:
        raise ProctorError("Full name is required.")
    if len(name) > 160:
        raise ProctorError("Full name is too long (160 characters at most).")
    return name


def _clean_phone(phone: str | None) -> str | None:
    value = " ".join((phone or "").split()) or None
    if value is not None and len(value) > 40:
        raise ProctorError("Phone is too long (40 characters at most).")
    return value


def _check_blocks(db: Session, block_ids: list[int]) -> list[int]:
    wanted = list(dict.fromkeys(int(b) for b in block_ids))
    found = set(db.scalars(select(DormBlock.id).where(DormBlock.id.in_(wanted)))) if wanted else set()
    missing = [b for b in wanted if b not in found]
    if missing:
        raise ProctorError(f"Unknown block id(s): {', '.join(map(str, missing))}.")
    return wanted


def _get_proctor_user(db: Session, user_id: int) -> User:
    """The guard that keeps every other role out of reach of these routes."""
    user = db.get(User, user_id)
    if user is None or user.role != ROLE_DORM_PROCTOR:
        raise DormNotFound(f"Proctor {user_id} not found.")
    return user


def _set_blocks(db: Session, user_id: int, block_ids: list[int]) -> None:
    db.execute(delete(DormProctorBlock).where(DormProctorBlock.user_id == user_id))
    db.add_all(DormProctorBlock(user_id=user_id, block_id=b) for b in block_ids)


def _audit(db: Session, action: str, user: User, actor_id: int, block_ids: list[int] | None = None) -> None:
    details: dict[str, Any] = {"username": user.username}
    if block_ids is not None:
        details["block_ids"] = block_ids
    log_audit(db, actor_id=actor_id, action=action, entity_type="dorm_proctor",
              entity_id=user.id, details=details)


def create_proctor(db: Session, *, username: str, full_name: str, phone: str | None,
                   block_ids: list[int], actor_id: int) -> tuple[User, str]:
    name = _clean_username(username)
    full = _clean_name(full_name)
    phone = _clean_phone(phone)
    blocks = _check_blocks(db, block_ids)
    if db.scalar(select(User.id).where(func.lower(User.username) == name)) is not None:
        raise ProctorError(f"Username '{name}' is already taken.", duplicate=True)
    password = generate_temp_password()
    user = User(username=name, email=None, password_hash=hash_password(password),
                role=ROLE_DORM_PROCTOR, faculty_id=None, is_active=True)
    db.add(user)
    try:
        db.flush()
    except IntegrityError as exc:  # another request took the name between the check and the insert
        db.rollback()
        raise ProctorError(f"Username '{name}' is already taken.", duplicate=True) from exc
    db.add(DormProctor(user_id=user.id, full_name=full, phone=phone))
    _set_blocks(db, user.id, blocks)
    _audit(db, "dorm_proctor_create", user, actor_id, blocks)
    db.commit()
    db.refresh(user)
    return user, password


_UNSET: Any = object()


def update_proctor(db: Session, user_id: int, *, full_name: str | None = _UNSET, phone: str | None = _UNSET,
                   block_ids: list[int] | None = None, actor_id: int) -> User:
    """Only the arguments passed change. ``phone=None`` clears it; omitting it keeps it."""
    user = _get_proctor_user(db, user_id)
    profile = db.scalar(select(DormProctor).where(DormProctor.user_id == user.id))
    if full_name is not _UNSET:
        full_name = _clean_name(full_name)  # null or blank is refused: the name is required
    if phone is not _UNSET:
        phone = _clean_phone(phone)
    blocks = _check_blocks(db, block_ids) if block_ids is not None else None
    if profile is None:  # a proctor created outside this module (e.g. by a script) has no profile yet
        profile = DormProctor(user_id=user.id, full_name=user.username)
        db.add(profile)
    if full_name is not _UNSET:
        profile.full_name = full_name
    if phone is not _UNSET:
        profile.phone = phone
    if blocks is not None:
        _set_blocks(db, user.id, blocks)
    _audit(db, "dorm_proctor_update", user, actor_id, blocks)
    db.commit()
    db.refresh(user)
    return user


def reset_proctor_password(db: Session, user_id: int, *, actor_id: int) -> str:
    user = _get_proctor_user(db, user_id)
    password = generate_temp_password()
    user.password_hash = hash_password(password)
    _audit(db, "dorm_proctor_reset_password", user, actor_id)
    db.commit()
    return password


def set_proctor_active(db: Session, user_id: int, *, active: bool, actor_id: int) -> User:
    user = _get_proctor_user(db, user_id)
    user.is_active = active
    _audit(db, "dorm_proctor_reactivate" if active else "dorm_proctor_deactivate", user, actor_id)
    db.commit()
    db.refresh(user)
    return user


def proctor_block_ids(db: Session, user_id: int) -> set[int]:
    return set(db.scalars(select(DormProctorBlock.block_id).where(DormProctorBlock.user_id == user_id)))


def list_proctors(db: Session, *, user_id: int | None = None) -> list[dict[str, Any]]:
    """Every dorm_proctor user, with or without a profile. Never includes password data."""
    q = select(User).where(User.role == ROLE_DORM_PROCTOR)
    if user_id is not None:
        q = q.where(User.id == user_id)
    users = list(db.scalars(q.order_by(User.username)))
    ids = [u.id for u in users]
    if not ids:
        return []
    profiles = {p.user_id: p for p in db.scalars(select(DormProctor).where(DormProctor.user_id.in_(ids)))}
    blocks: dict[int, list[DormBlock]] = {}
    for uid, block in db.execute(
            select(DormProctorBlock.user_id, DormBlock)
            .join(DormBlock, DormBlock.id == DormProctorBlock.block_id)
            .where(DormProctorBlock.user_id.in_(ids))).all():
        blocks.setdefault(uid, []).append(block)
    last = dict(db.execute(
        select(DormVerification.verified_by, func.max(DormVerification.verified_at))
        .where(DormVerification.verified_by.in_(ids)).group_by(DormVerification.verified_by)).all())
    out = []
    for u in users:
        p = profiles.get(u.id)
        mine = sorted(blocks.get(u.id, []), key=lambda b: (b.sort_order, natural_key(b.code), b.id))
        seen = last.get(u.id)
        out.append({
            "user_id": u.id, "username": u.username,
            "full_name": p.full_name if p else None, "phone": p.phone if p else None,
            "is_active": u.is_active,
            "blocks": [{"id": b.id, "code": b.code} for b in mine],
            "last_verified_at": seen.isoformat() if seen else None,
        })
    return out
