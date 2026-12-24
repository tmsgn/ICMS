"""Staff authentication: users table, bcrypt password hashing, and JWT tokens."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

import bcrypt
import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import Boolean, DateTime, ForeignKey, Index, Integer, String, delete, func, select, text
from sqlalchemy.orm import Mapped, Session, mapped_column

from .config import settings
from .db import Base, get_db

JWT_ALGORITHM = "HS256"
_bearer = HTTPBearer(auto_error=False)
# Precomputed dummy bcrypt hash so unknown-username logins perform the same
# password-verification work as wrong-password logins.
DUMMY_PASSWORD_HASH: str = bcrypt.hashpw(b"icms-dummy-timing-guard", bcrypt.gensalt()).decode("utf-8")


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class User(Base):
    __tablename__ = "users"
    __table_args__ = (
        # Portable partial unique index: unique email when not null.
        Index(
            "uq_users_email_not_null",
            "email",
            unique=True,
            postgresql_where=text("email IS NOT NULL"),
            sqlite_where=text("email IS NOT NULL"),
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    username: Mapped[str] = mapped_column(String(100), unique=True, nullable=False, index=True)
    email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[str] = mapped_column(String(50), nullable=False, index=True)
    faculty_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("faculties.id", ondelete="SET NULL"), nullable=True, index=True
    )
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )


class LoginAttempt(Base):
    """Database-backed failed login attempts for per-username throttling."""

    __tablename__ = "login_attempts"
    __table_args__ = (
        Index("ix_login_attempts_username_attempted_at", "username", "attempted_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    username: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    attempted_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, index=True
    )


def is_login_throttled(db: Session, username: str) -> bool:
    """True when ``username`` reached ``LOGIN_MAX_ATTEMPTS`` within the window."""
    cutoff = _utcnow() - timedelta(minutes=settings.LOGIN_WINDOW_MINUTES)
    count = db.scalar(
        select(func.count(LoginAttempt.id)).where(
            LoginAttempt.username == username.casefold(),
            LoginAttempt.attempted_at >= cutoff,
        )
    )
    return int(count or 0) >= settings.LOGIN_MAX_ATTEMPTS


def record_failed_login(db: Session, username: str) -> None:
    db.add(LoginAttempt(username=username.casefold(), attempted_at=_utcnow()))
    db.flush()


def clear_failed_logins(db: Session, username: str) -> None:
    db.execute(delete(LoginAttempt).where(LoginAttempt.username == username.casefold()))
    db.flush()


@dataclass(frozen=True)
class CurrentUser:
    """Authenticated staff identity injected by auth/role dependencies."""

    id: int
    role: str
    username: str
    faculty_id: int | None = None


def hash_password(password: str) -> str:
    if not password:
        raise ValueError("Password cannot be empty.")
    hashed = bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt())
    return hashed.decode("utf-8")


def verify_password(password: str, password_hash: str) -> bool:
    if not password or not password_hash:
        return False
    try:
        return bcrypt.checkpw(password.encode("utf-8"), password_hash.encode("utf-8"))
    except ValueError:
        return False


def create_access_token(
    user: User | CurrentUser,
    *,
    expires_minutes: int | None = None,
    secret: str | None = None,
) -> str:
    minutes = (
        settings.JWT_EXPIRE_MINUTES
        if expires_minutes is None
        else int(expires_minutes)
    )
    now = _utcnow()
    payload: dict[str, Any] = {
        "sub": str(user.id),
        "username": user.username,
        "role": user.role,
        "faculty_id": getattr(user, "faculty_id", None),
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=minutes)).timestamp()),
    }
    return jwt.encode(payload, secret or settings.JWT_SECRET, algorithm=JWT_ALGORITHM)


def decode_access_token(token: str, *, secret: str | None = None) -> dict[str, Any]:
    return jwt.decode(
        token,
        secret or settings.JWT_SECRET,
        algorithms=[JWT_ALGORITHM],
    )


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
    db: Session = Depends(get_db),
) -> CurrentUser:
    """Validate Bearer JWT and confirm the staff user still exists and is active."""
    if credentials is None or not credentials.credentials:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    try:
        payload = decode_access_token(credentials.credentials)
        user_id = int(payload["sub"])
    except (jwt.PyJWTError, KeyError, ValueError, TypeError) as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired authentication token.",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc

    user = db.scalar(select(User).where(User.id == user_id))
    if user is None or not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User account is inactive or no longer exists.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return CurrentUser(
        id=user.id,
        role=user.role,
        username=user.username,
        faculty_id=user.faculty_id,
    )
