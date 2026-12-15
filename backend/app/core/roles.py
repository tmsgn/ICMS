"""Role constants and FastAPI RBAC dependency (AGENTS.md rule 5)."""

from __future__ import annotations

from collections.abc import Callable

from fastapi import Depends, HTTPException, status

from .security import CurrentUser, get_current_user

ROLE_ADMIN = "admin"
ROLE_TIMETABLE_OFFICER = "timetable_officer"
ROLE_DORM_OFFICER = "dorm_officer"
ROLE_CAFETERIA_OFFICER = "cafeteria_officer"
ROLE_CAFETERIA_GATE = "cafeteria_gate"

ALL_ROLES: tuple[str, ...] = (
    ROLE_ADMIN,
    ROLE_TIMETABLE_OFFICER,
    ROLE_DORM_OFFICER,
    ROLE_CAFETERIA_OFFICER,
    ROLE_CAFETERIA_GATE,
)


def require_roles(*roles: str) -> Callable[..., CurrentUser]:
    """Return a FastAPI dependency that allows only the explicitly listed roles.

    - Returns 401 when unauthenticated or token is invalid/expired.
    - Returns 403 when authenticated with a role not in ``roles``.
    - ``admin`` passes ONLY when ``"admin"`` is explicitly included in ``roles``.
    """
    if not roles:
        raise ValueError("require_roles() requires at least one role.")
    unknown = [role for role in roles if role not in ALL_ROLES]
    if unknown:
        raise ValueError(f"Unknown role(s) passed to require_roles: {unknown}")
    allowed = frozenset(roles)

    def _dependency(user: CurrentUser = Depends(get_current_user)) -> CurrentUser:
        if user.role not in allowed:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Role '{user.role}' is not permitted for this action.",
            )
        return user

    return _dependency
