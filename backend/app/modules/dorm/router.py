"""Dorm officer routes (``/dorm``). Every route uses require_roles(ROLE_ADMIN, ROLE_DORM_OFFICER)."""

from __future__ import annotations

from fastapi import APIRouter

router = APIRouter(prefix="/dorm", tags=["dorm"])
