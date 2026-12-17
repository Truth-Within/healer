"""Secure messages between a patient side and the professional, scoped to one appointment.

Message bodies are never copied into email or SMS notifications.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.db import get_db, utcnow
from app.core.deps import Principal, get_principal
from app.core.errors import AppError, NotFound
from app.core.ratelimit import enforce
from app.core.schemas import ORMModel
from app.modules.appointments import service as appts
from app.modules.appointments.models import Appointment, AppointmentSlot, AppointmentStatus
from app.modules.messaging.models import Message
from app.modules.notifications.service import notify
from app.modules.professionals.models import ProfessionalProfile

router = APIRouter(tags=["messaging"])

OPEN_STATUSES = (
    AppointmentStatus.REQUESTED,
    AppointmentStatus.CHANGE_PROPOSED,
    AppointmentStatus.CONFIRMED,
    AppointmentStatus.COMPLETED,
)
FOLLOW_UP_WINDOW = timedelta(days=14)


class AppointmentMessageIn(BaseModel):
    body: str = Field(min_length=1, max_length=4000)


class AppointmentMessageOut(ORMModel):
    id: uuid.UUID
    sender_user_id: uuid.UUID
    body: str
    created_at: datetime
    read_at: datetime | None


def _appointment(db: Session, p: Principal, appointment_id: uuid.UUID) -> tuple[Appointment, str]:
    appt = db.get(Appointment, appointment_id)
    if appt is None:
        raise NotFound("Appointment not found")
    return appt, appts.assert_participant(db, p.user, appt)


@router.get("/appointments/{appointment_id}/messages", response_model=list[AppointmentMessageOut])
def list_messages(
    appointment_id: uuid.UUID, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> list[Message]:
    appt, _ = _appointment(db, p, appointment_id)
    db.execute(
        update(Message)
        .where(Message.appointment_id == appt.id, Message.sender_user_id != p.id, Message.read_at.is_(None))
        .values(read_at=utcnow())
    )
    return list(
        db.execute(select(Message).where(Message.appointment_id == appt.id).order_by(Message.created_at)).scalars()
    )


@router.post("/appointments/{appointment_id}/messages", response_model=AppointmentMessageOut, status_code=201)
def send_message(
    appointment_id: uuid.UUID,
    body: AppointmentMessageIn,
    p: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> Message:
    enforce(f"msg:{p.id}", 60, 3600)
    appt, side = _appointment(db, p, appointment_id)
    if appt.status not in OPEN_STATUSES:
        raise AppError("Messaging is closed for this appointment", code="messaging_closed")
    if appt.status == AppointmentStatus.COMPLETED:
        slot = db.get(AppointmentSlot, appt.slot_id)
        if slot and slot.ends_at + FOLLOW_UP_WINDOW < utcnow():
            raise AppError(
                "The follow-up messaging window has ended; please book a new appointment", code="messaging_closed"
            )
    msg = Message(appointment_id=appt.id, sender_user_id=p.id, body=body.body.strip(), created_at=utcnow())
    db.add(msg)
    db.flush()
    if side == "patient":
        prof = db.get(ProfessionalProfile, appt.professional_id)
        targets = {prof.user_id} if prof else set()
    else:
        targets = appts._patient_contacts(db, appt)
    for uid in targets - {p.id}:
        notify(
            db,
            uid,
            "message.new",
            "New secure message",
            "You have a new message about an appointment. Open HEALER to read it.",
            {"appointment_id": str(appt.id)},
        )
    return msg
