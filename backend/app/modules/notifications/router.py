from __future__ import annotations

import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.db import get_db, utcnow
from app.core.deps import Principal, get_principal
from app.core.errors import AppError, NotFound
from app.core.schemas import ORMModel
from app.modules.notifications import service
from app.modules.notifications.models import Notification, Reminder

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


# --- reminders ------------------------------------------------------------------------------------------

reminders_router = APIRouter(prefix="/reminders", tags=["notifications"])


class ReminderIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    remind_at: datetime


class ReminderOut(ORMModel):
    id: uuid.UUID
    title: str
    remind_at: datetime
    created_via: str
    sent_at: datetime | None


@reminders_router.get("", response_model=list[ReminderOut])
def list_reminders(p: Principal = Depends(get_principal), db: Session = Depends(get_db)):
    return list(db.execute(select(Reminder).where(Reminder.user_id == p.id, Reminder.cancelled_at.is_(None))
                           .order_by(Reminder.remind_at)).scalars())


@reminders_router.post("", response_model=ReminderOut, status_code=201)
def create_reminder(body: ReminderIn, p: Principal = Depends(get_principal), db: Session = Depends(get_db)):
    if body.remind_at.tzinfo is None or body.remind_at <= utcnow():
        raise AppError("Choose a future time with a timezone", code="invalid_time")
    r = Reminder(user_id=p.id, title=body.title, remind_at=body.remind_at)
    db.add(r)
    db.flush()
    return r


@reminders_router.delete("/{reminder_id}", status_code=204)
def cancel_reminder(reminder_id: uuid.UUID, p: Principal = Depends(get_principal), db: Session = Depends(get_db)):
    r = db.get(Reminder, reminder_id)
    if r is None or r.user_id != p.id:
        raise NotFound("Reminder not found")
    r.cancelled_at = utcnow()
