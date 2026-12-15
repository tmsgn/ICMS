"""Authentication HTTP routes: POST /auth/login and GET /auth/me."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from .audit import log_audit
from .db import get_db
from .security import (
    CurrentUser,
    User,
    create_access_token,
    get_current_user,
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


@router.post("/login", response_model=LoginResponse)
def login(payload: LoginRequest, db: Session = Depends(get_db)) -> LoginResponse:
    username = payload.username.strip()
    user = db.scalar(select(User).where(User.username == username))

    if user is None or not verify_password(payload.password, user.password_hash):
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
            detail="User account is inactive.",
        )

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
        user={"id": user.id, "username": user.username, "role": user.role},
    )


@router.get("/me", response_model=MeResponse)
def me(user: CurrentUser = Depends(get_current_user)) -> MeResponse:
    return MeResponse(id=user.id, username=user.username, role=user.role)
