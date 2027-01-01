"""Request/response models and the module's error types."""

from __future__ import annotations

from fastapi import HTTPException, status
from pydantic import BaseModel, ConfigDict


class DormStateError(Exception):
    """The change is refused in the current state (HTTP 409)."""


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
