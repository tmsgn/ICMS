"""Import all core SQLAlchemy models so Alembic discovers every core table."""

from .audit import AuditLog
from .faculties import Faculty
from .imports import ImportBatch
from .security import LoginAttempt, User
from .students import Student

__all__ = ["AuditLog", "Faculty", "ImportBatch", "LoginAttempt", "Student", "User"]
