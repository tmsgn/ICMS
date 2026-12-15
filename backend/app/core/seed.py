"""Seed one initial staff user per role (passwords from env or generated once).

Run from ``backend/``:
    python -m app.core.seed
"""

from __future__ import annotations

import os
import secrets

from sqlalchemy import select
from sqlalchemy.orm import Session

from .db import SessionLocal
from .roles import ALL_ROLES
from .security import User, hash_password


def seed_users(db: Session) -> list[tuple[str, str, str | None]]:
    """Ensure one user exists per role.

    Returns ``(username, role, plaintext_password_or_None)``. Existing users are
    left untouched (password is ``None``). For new users, reads
    ``SEED_PASSWORD_<ROLE_UPPER>`` from the environment or generates a strong
    one-time random password.
    """
    results: list[tuple[str, str, str | None]] = []
    for role in ALL_ROLES:
        username = role
        existing = db.scalar(select(User).where(User.username == username))
        if existing is not None:
            results.append((username, role, None))
            continue
        env_key = f"SEED_PASSWORD_{role.upper()}"
        password = os.environ.get(env_key) or secrets.token_urlsafe(16)
        user = User(
            username=username,
            email=None,
            password_hash=hash_password(password),
            role=role,
            is_active=True,
        )
        db.add(user)
        results.append((username, role, password))
    db.commit()
    return results


def main() -> None:
    db = SessionLocal()
    try:
        rows = seed_users(db)
        for username, role, password in rows:
            if password is None:
                print(f"[seed] {username} ({role}): already exists")
            else:
                print(f"[seed] {username} ({role}): CREATED — password={password}")
    finally:
        db.close()


if __name__ == "__main__":
    main()
