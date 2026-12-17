from __future__ import annotations

import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.deps import Principal, get_principal
from app.core.schemas import ORMModel
from app.modules.notifications import service
from app.modules.notifications.models import Notification

router = APIRouter(prefix="/notifications", tags=["notifications"])


class NotificationOut(ORMModel):
    id: uuid.UUID
    kind: str
    title: str
    body: str
    data: dict
    read_at: datetime | None
    created_at: datetime


class NotificationList(BaseModel):
    items: list[NotificationOut]
    unread: int


class MarkRead(BaseModel):
    ids: list[uuid.UUID] | None = None


@router.get("", response_model=NotificationList)
def list_notifications(limit: int = Query(30, ge=1, le=100), offset: int = Query(0, ge=0), unread_only: bool = False,
                       p: Principal = Depends(get_principal), db: Session = Depends(get_db)):
    items = service.list_for_user(db, p.id, limit, offset, unread_only)
    unread = db.execute(select(func.count()).where(Notification.user_id == p.id,
                                                   Notification.read_at.is_(None))).scalar_one()
    return NotificationList(items=[NotificationOut.model_validate(n) for n in items], unread=unread)


@router.post("/read")
def mark_read(body: MarkRead, p: Principal = Depends(get_principal), db: Session = Depends(get_db)):
    return {"updated": service.mark_read(db, p.id, body.ids)}
