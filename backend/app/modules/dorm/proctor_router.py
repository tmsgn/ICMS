"""Dorm proctor routes (``/dorm/proctor``). Every route uses require_roles(ROLE_DORM_PROCTOR)."""

from __future__ import annotations

from fastapi import APIRouter

proctor_router = APIRouter(prefix="/dorm/proctor", tags=["dorm-proctor"])
