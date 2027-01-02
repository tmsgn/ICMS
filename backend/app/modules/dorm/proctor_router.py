"""Dorm proctor routes (``/dorm/proctor``). Every route uses require_roles(ROLE_DORM_PROCTOR)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import Response
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.roles import ROLE_DORM_PROCTOR, require_roles
from app.core.security import CurrentUser

from . import exports, verification
from .proctors import proctor_block_ids
from .schemas import DormStateError, VerifyBody, raise_http
from .service import published_cycle

proctor_router = APIRouter(prefix="/dorm/proctor", tags=["dorm-proctor"])
proctor = require_roles(ROLE_DORM_PROCTOR)


def _forbidden(exc: Exception) -> HTTPException:
    return HTTPException(status.HTTP_403_FORBIDDEN, str(exc))


@proctor_router.get("/blocks")
def my_blocks(user: CurrentUser = Depends(proctor), db: Session = Depends(get_db)) -> dict[str, Any]:
    return verification.proctor_blocks(db, user)


@proctor_router.get("/blocks/{block_id}")
def my_block(block_id: int, user: CurrentUser = Depends(proctor), db: Session = Depends(get_db)) -> dict[str, Any]:
    try:
        return verification.proctor_block_detail(db, user, block_id)
    except verification.ProctorForbidden as exc:
        raise _forbidden(exc) from exc


@proctor_router.post("/beds/{bed_id}/verify")
def verify_bed(bed_id: int, body: VerifyBody, user: CurrentUser = Depends(proctor),
               db: Session = Depends(get_db)) -> dict[str, Any]:
    try:
        return verification.record_verification(db, user, bed_id=bed_id, result=body.result, note=body.note)
    except verification.ProctorForbidden as exc:
        raise _forbidden(exc) from exc
    except DormStateError as exc:
        db.rollback()
        raise_http(exc)
    except ValueError as exc:
        db.rollback()
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc


@proctor_router.get("/notice-board")
def my_notice_board(user: CurrentUser = Depends(proctor), db: Session = Depends(get_db)) -> Response:
    cycle = published_cycle(db)
    if cycle is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "No published allocation yet.")
    pdf = exports.export_notice_board_pdf(db, cycle, proctor_block_ids(db, user.id))
    return Response(pdf, media_type="application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="dorm-notice-board-{cycle.id}.pdf"'})
