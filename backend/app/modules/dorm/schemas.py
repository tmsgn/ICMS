"""Request/response models and the module's error types."""

from __future__ import annotations

from fastapi import HTTPException, status
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class DormStateError(ValueError):
    """The change is refused in the current state (HTTP 409).

    A ValueError so that core's generic import routes also answer 409 instead of 500.
    """


class DormNotFound(Exception):
    """The object does not exist, or is not reachable through this route (HTTP 404)."""


def raise_http(exc: Exception) -> None:
    """Map a dorm error to its HTTP status. Re-raises anything else unchanged."""
    if isinstance(exc, DormNotFound):
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc) or "Not found.") from exc
    if isinstance(exc, DormStateError):
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    raise exc


class AvailabilityPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    is_available: bool


class ProctorCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    username: str
    full_name: str
    phone: str | None = None
    block_ids: list[int] = []


class ProctorUpdate(BaseModel):
    """Only the fields sent change; send ``phone: null`` to clear the phone."""

    model_config = ConfigDict(extra="forbid")
    full_name: str | None = None
    phone: str | None = None
    block_ids: list[int] | None = None


class CycleCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str
    academic_year: str
    semester: str


class StudentRef(BaseModel):
    model_config = ConfigDict(extra="forbid")
    cycle_student_id: int


class StudentBed(BaseModel):
    model_config = ConfigDict(extra="forbid")
    cycle_student_id: int
    bed_id: int


class SwapBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    first_id: int
    second_id: int


class VerifyBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    result: Literal["present", "absent", "discrepancy"]
    note: str | None = Field(default=None, max_length=2000)   # trimmed, then checked against 500
