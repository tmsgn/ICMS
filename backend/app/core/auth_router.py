"""Authentication HTTP routes: POST /auth/login and GET /auth/me."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from .audit import log_audit
from .db import get_db
from .faculties import Faculty
from .security import (
    DUMMY_PASSWORD_HASH,
    CurrentUser,
    User,
    clear_failed_logins,
    create_access_token,
    get_current_user,
    is_login_throttled,
    record_failed_login,
    verify_password,
)

router = APIRouter(prefix="/auth", tags=["auth"])


class LoginRequest(BaseModel):
    username: str
    password: str


class LoginResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: dict[str, object]


class MeResponse(BaseModel):
    id: int
    username: str
    role: str
    faculty_id: int | None = None
    faculty_code: str | None = None
    faculty_name: str | None = None


def _faculty_fields(db: Session, faculty_id: int | None) -> dict[str, object]:
    if faculty_id is None:
        return {"faculty_id": None, "faculty_code": None, "faculty_name": None}
    faculty = db.get(Faculty, faculty_id)
    if faculty is None:
        return {"faculty_id": faculty_id, "faculty_code": None, "faculty_name": None}
    return {
        "faculty_id": faculty.id,
        "faculty_code": faculty.code,
        "faculty_name": faculty.name,
    }


@router.post("/login", response_model=LoginResponse)
def login(payload: LoginRequest, db: Session = Depends(get_db)) -> LoginResponse:
    username = payload.username.strip()

    if is_login_throttled(db, username):
        log_audit(
            db,
            actor_id=None,
            action="login_throttled",
            entity_type="user",
            entity_id=username,
            details={"username": username, "reason": "too_many_attempts"},
        )
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many failed login attempts. Please try again later.",
        )

    user = db.scalar(select(User).where(User.username == username))

    # Perform constant-behavior bcrypt check even when username does not exist
    # so unknown username and wrong password behave identically.
    candidate_hash = user.password_hash if user is not None else DUMMY_PASSWORD_HASH
    password_ok = verify_password(payload.password, candidate_hash)

    if user is None or not password_ok:
        record_failed_login(db, username)
        log_audit(
            db,
            actor_id=user.id if user is not None else None,
            action="login_failed",
            entity_type="user",
            entity_id=user.id if user is not None else username,
            details={"username": username, "reason": "invalid_credentials"},
        )
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid username or password.",
        )

    if not user.is_active:
        record_failed_login(db, username)
        log_audit(
            db,
            actor_id=user.id,
            action="login_failed",
            entity_type="user",
            entity_id=user.id,
            details={"username": username, "reason": "inactive_user"},
        )
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid username or password.",
        )

    clear_failed_logins(db, username)
    token = create_access_token(user)
    log_audit(
        db,
        actor_id=user.id,
        action="login_success",
        entity_type="user",
        entity_id=user.id,
        details={"username": user.username, "role": user.role},
    )
    db.commit()
    return LoginResponse(
        access_token=token,
        user={
            "id": user.id,
            "username": user.username,
            "role": user.role,
            **_faculty_fields(db, user.faculty_id),
        },
    )


@router.get("/me", response_model=MeResponse)
def me(
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> MeResponse:
    return MeResponse(
        id=user.id,
        username=user.username,
        role=user.role,
        **_faculty_fields(db, user.faculty_id),
    )
