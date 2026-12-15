"""Generic preview-then-commit import framework (AGENTS.md rule 6).

Modules register an importer implementing ``parse``, ``validate``, and ``apply``.
Uploading a file creates an ``import_batches`` row in ``preview`` status with a
row-by-row report (errors, duplicates, changed values, counts) stored server-side.
Nothing is written to domain tables until ``confirm`` is called.
"""

from __future__ import annotations

import csv
from dataclasses import dataclass
from datetime import datetime, timezone
from io import BytesIO, StringIO
from typing import Any, Protocol, runtime_checkable

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from openpyxl import load_workbook
from sqlalchemy import DateTime, Integer, String, select
from sqlalchemy.orm import Mapped, Session, mapped_column

from .audit import log_audit
from .db import Base, JSONBVariant, get_db
from .roles import ROLE_ADMIN, require_roles
from .security import CurrentUser
from .student_id import normalise as normalise_student_id
from .students import Student, StudentRepository


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class ImportBatch(Base):
    __tablename__ = "import_batches"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    kind: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    uploaded_by: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="preview", index=True)
    counts: Mapped[dict[str, Any]] = mapped_column(JSONBVariant, nullable=False, default=dict)
    preview_payload: Mapped[dict[str, Any] | None] = mapped_column(JSONBVariant, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
    committed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


@dataclass(frozen=True)
class ImportIssue:
    row: int
    column: str
    message: str

    def as_dict(self) -> dict[str, object]:
        return {"row": self.row, "column": self.column, "message": self.message}


@runtime_checkable
class Importer(Protocol):
    """Contract implemented by every module importer registered with core."""

    kind: str

    def parse(self, file_bytes: bytes, filename: str) -> list[dict[str, Any]]:
        """Parse uploaded bytes into raw row dicts (1-indexed ``_row`` optional)."""
        ...

    def validate(self, row: dict[str, Any]) -> list[ImportIssue]:
        """Validate one parsed row and return zero or more issues."""
        ...

    def apply(
        self,
        db: Session,
        rows: list[dict[str, Any]],
        batch: ImportBatch,
        *,
        allow_delete: bool = False,
    ) -> dict[str, int]:
        """Persist validated rows inside the caller's transaction and return counts."""
        ...


_REGISTRY: dict[str, Importer] = {}


def register_importer(importer: Importer) -> None:
    """Register an importer by its ``kind`` identifier."""
    kind = importer.kind.strip().lower()
    if not kind:
        raise ValueError("Importer kind must be a non-empty string.")
    _REGISTRY[kind] = importer


def get_importer(kind: str) -> Importer:
    key = kind.strip().lower()
    importer = _REGISTRY.get(key)
    if importer is None:
        raise KeyError(f"No importer registered for kind {kind!r}.")
    return importer


def list_importers() -> tuple[str, ...]:
    return tuple(sorted(_REGISTRY))


def create_preview(
    db: Session,
    *,
    kind: str,
    file_bytes: bytes,
    filename: str,
    uploaded_by: int | None,
) -> dict[str, Any]:
    """Parse and validate an upload, persisting ONLY the preview batch (never domain rows)."""
    importer = get_importer(kind)
    raw_rows = importer.parse(file_bytes, filename)

    errors: list[dict[str, object]] = []
    duplicates: list[dict[str, object]] = []
    valid_rows: list[dict[str, Any]] = []
    seen_keys: dict[str, int] = {}
    row_key_fn = getattr(importer, "row_key", None)

    for idx, row in enumerate(raw_rows, start=2):
        row_num = int(row.get("_row", idx))
        row_issues = importer.validate(row)
        if row_issues:
            for issue in row_issues:
                errors.append(
                    ImportIssue(
                        row=issue.row or row_num,
                        column=issue.column,
                        message=issue.message,
                    ).as_dict()
                )
            continue

        if callable(row_key_fn):
            key = row_key_fn(row)
            if key is not None:
                if key in seen_keys:
                    duplicates.append(
                        {
                            "row": row_num,
                            "key": key,
                            "first_row": seen_keys[key],
                            "message": f"Duplicate entry '{key}' (first seen on row {seen_keys[key]}).",
                        }
                    )
                    continue
                seen_keys[key] = row_num

        valid_rows.append(row)

    diff_fn = getattr(importer, "diff", None)
    changed_values: list[dict[str, Any]] = []
    new_count = len(valid_rows)
    updated_count = 0
    unchanged_count = 0
    if callable(diff_fn):
        diff_result = diff_fn(db, valid_rows)
        changed_values = list(diff_result.get("changed_values", []))
        new_count = int(diff_result.get("new", 0))
        updated_count = int(diff_result.get("updated", 0))
        unchanged_count = int(diff_result.get("unchanged", 0))

    counts = {
        "total_rows": len(raw_rows),
        "valid_rows": len(valid_rows),
        "error_rows": len({e["row"] for e in errors}),
        "error_count": len(errors),
        "duplicate_rows": len(duplicates),
        "new": new_count,
        "updated": updated_count,
        "unchanged": unchanged_count,
    }

    batch = ImportBatch(
        kind=importer.kind,
        filename=filename,
        uploaded_by=uploaded_by,
        status="preview",
        counts=counts,
        preview_payload={"valid_rows": valid_rows},
    )
    db.add(batch)
    db.commit()
    db.refresh(batch)

    return {
        "batch_id": batch.id,
        "kind": batch.kind,
        "filename": batch.filename,
        "status": batch.status,
        "counts": counts,
        "errors": errors,
        "duplicates": duplicates,
        "changed_values": changed_values,
    }


def confirm_preview(
    db: Session,
    *,
    batch_id: int,
    actor_id: int | None,
    allow_delete: bool = False,
) -> dict[str, Any]:
    """Commit a previously created preview batch into domain tables and write an audit log."""
    batch = db.get(ImportBatch, batch_id)
    if batch is None:
        raise LookupError(f"Import batch {batch_id} not found.")
    if batch.status != "preview":
        raise ValueError(
            f"Import batch {batch_id} cannot be confirmed (current status: {batch.status!r})."
        )

    importer = get_importer(batch.kind)
    valid_rows = list((batch.preview_payload or {}).get("valid_rows", []))
    applied_counts = importer.apply(db, valid_rows, batch, allow_delete=allow_delete)

    merged_counts = {**(batch.counts or {}), **applied_counts}
    batch.counts = merged_counts
    batch.status = "committed"
    batch.committed_at = _utcnow()
    batch.preview_payload = None

    log_audit(
        db,
        actor_id=actor_id,
        action="import_commit",
        entity_type=batch.kind,
        entity_id=batch.id,
        details={
            "filename": batch.filename,
            "allow_delete": allow_delete,
            "counts": merged_counts,
        },
    )
    db.commit()
    db.refresh(batch)

    return {
        "batch_id": batch.id,
        "kind": batch.kind,
        "filename": batch.filename,
        "status": batch.status,
        "counts": batch.counts,
        "committed_at": batch.committed_at.isoformat() if batch.committed_at else None,
    }


def cancel_preview(
    db: Session,
    *,
    batch_id: int,
    actor_id: int | None,
) -> dict[str, Any]:
    """Cancel a pending preview batch without modifying domain tables."""
    batch = db.get(ImportBatch, batch_id)
    if batch is None:
        raise LookupError(f"Import batch {batch_id} not found.")
    if batch.status != "preview":
        raise ValueError(
            f"Import batch {batch_id} cannot be cancelled (current status: {batch.status!r})."
        )
    batch.status = "cancelled"
    batch.preview_payload = None
    log_audit(
        db,
        actor_id=actor_id,
        action="import_cancel",
        entity_type=batch.kind,
        entity_id=batch.id,
        details={"filename": batch.filename},
    )
    db.commit()
    db.refresh(batch)
    return {"batch_id": batch.id, "kind": batch.kind, "status": batch.status}


# ------------------------------------------------------------------ student-list importer


def _clean_header(value: object) -> str:
    return " ".join(str(value or "").strip().casefold().split()).replace(" ", "_")


class StudentListImporter:
    """First built-in user of ``core.imports``: imports the shared ``students`` table."""

    kind = "students"

    def parse(self, file_bytes: bytes, filename: str) -> list[dict[str, Any]]:
        lower = filename.lower()
        if lower.endswith(".csv"):
            return self._parse_csv(file_bytes)
        if lower.endswith(".xlsx"):
            return self._parse_xlsx(file_bytes)
        raise ValueError("Unsupported file type: upload a .xlsx or .csv file.")

    def _parse_csv(self, file_bytes: bytes) -> list[dict[str, Any]]:
        text = file_bytes.decode("utf-8-sig")
        reader = csv.reader(StringIO(text))
        all_rows = list(reader)
        return self._rows_from_table(all_rows)

    def _parse_xlsx(self, file_bytes: bytes) -> list[dict[str, Any]]:
        wb = load_workbook(BytesIO(file_bytes), data_only=True)
        ws = wb.active
        all_rows = [list(row) for row in ws.iter_rows(values_only=True)]
        return self._rows_from_table(all_rows)

    def _rows_from_table(self, all_rows: list[list[Any]]) -> list[dict[str, Any]]:
        if not all_rows:
            return []
        headers = [_clean_header(cell) for cell in all_rows[0]]
        if "student_id" not in headers:
            raise ValueError("Required column 'student_id' is missing.")
        parsed: list[dict[str, Any]] = []
        for row_num, raw_row in enumerate(all_rows[1:], start=2):
            if not any(cell is not None and str(cell).strip() != "" for cell in raw_row):
                continue
            item: dict[str, Any] = {"_row": row_num}
            for idx, header in enumerate(headers):
                if not header:
                    continue
                item[header] = raw_row[idx] if idx < len(raw_row) else None
            parsed.append(item)
        return parsed

    def validate(self, row: dict[str, Any]) -> list[ImportIssue]:
        row_num = int(row.get("_row", 0))
        issues: list[ImportIssue] = []
        raw_id = row.get("student_id")
        try:
            row["student_id"] = normalise_student_id(raw_id)
        except ValueError as exc:
            issues.append(ImportIssue(row=row_num, column="student_id", message=str(exc)))
        for field in ("full_name", "department"):
            val = row.get(field)
            row[field] = str(val).strip() if val is not None and str(val).strip() else None
        return issues

    def row_key(self, row: dict[str, Any]) -> str | None:
        val = row.get("student_id")
        return str(val) if val else None

    def diff(self, db: Session, rows: list[dict[str, Any]]) -> dict[str, Any]:
        existing_map = {
            s.student_id: s for s in db.scalars(select(Student))
        }
        changed_values: list[dict[str, Any]] = []
        new_count = 0
        updated_count = 0
        unchanged_count = 0
        for row in rows:
            sid = str(row["student_id"])
            existing = existing_map.get(sid)
            if existing is None:
                new_count += 1
                continue
            changes: dict[str, dict[str, object]] = {}
            for field in ("full_name", "department"):
                incoming = row.get(field)
                current = getattr(existing, field)
                if incoming is not None and incoming != current:
                    changes[field] = {"old": current, "new": incoming}
            if changes:
                updated_count += 1
                changed_values.append(
                    {"row": row.get("_row"), "student_id": sid, "changes": changes}
                )
            else:
                unchanged_count += 1
        return {
            "new": new_count,
            "updated": updated_count,
            "unchanged": unchanged_count,
            "changed_values": changed_values,
        }

    def apply(
        self,
        db: Session,
        rows: list[dict[str, Any]],
        batch: ImportBatch,
        *,
        allow_delete: bool = False,
    ) -> dict[str, int]:
        del batch  # reserved for modules linking entities to import_batch_id
        created = 0
        updated = 0
        unchanged = 0
        seen_ids: set[str] = set()
        for row in rows:
            student, outcome = StudentRepository.upsert(
                db,
                student_id=row["student_id"],
                full_name=row.get("full_name"),
                department=row.get("department"),
            )
            seen_ids.add(student.student_id)
            if outcome == "created":
                created += 1
            elif outcome == "updated":
                updated += 1
            else:
                unchanged += 1

        deleted = 0
        if allow_delete:
            for existing in db.scalars(select(Student)):
                if existing.student_id not in seen_ids:
                    db.delete(existing)
                    deleted += 1
            db.flush()

        return {
            "created": created,
            "updated": updated,
            "unchanged": unchanged,
            "deleted": deleted,
        }


register_importer(StudentListImporter())

# ------------------------------------------------------------------ admin-only student import routes

router = APIRouter(prefix="/imports", tags=["imports"])


@router.post("/students/preview")
async def preview_students_import(
    file: UploadFile = File(...),
    user: CurrentUser = Depends(require_roles(ROLE_ADMIN)),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    raw = await file.read()
    if not raw:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Uploaded file is empty.",
        )
    try:
        return create_preview(
            db,
            kind="students",
            file_bytes=raw,
            filename=file.filename or "upload.xlsx",
            uploaded_by=user.id,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc


@router.post("/students/{batch_id}/confirm")
def confirm_students_import(
    batch_id: int,
    allow_delete: bool = Query(default=False),
    user: CurrentUser = Depends(require_roles(ROLE_ADMIN)),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    try:
        return confirm_preview(
            db,
            batch_id=batch_id,
            actor_id=user.id,
            allow_delete=allow_delete,
        )
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc


@router.post("/students/{batch_id}/cancel")
def cancel_students_import(
    batch_id: int,
    user: CurrentUser = Depends(require_roles(ROLE_ADMIN)),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    try:
        return cancel_preview(db, batch_id=batch_id, actor_id=user.id)
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc


@router.get("/students/batches")
def list_student_import_batches(
    _user: CurrentUser = Depends(require_roles(ROLE_ADMIN)),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    batches = db.scalars(
        select(ImportBatch)
        .where(ImportBatch.kind == "students")
        .order_by(ImportBatch.id.desc())
    )
    return [
        {
            "batch_id": b.id,
            "kind": b.kind,
            "filename": b.filename,
            "uploaded_by": b.uploaded_by,
            "status": b.status,
            "counts": b.counts,
            "created_at": b.created_at.isoformat() if b.created_at else None,
            "committed_at": b.committed_at.isoformat() if b.committed_at else None,
        }
        for b in batches
    ]
