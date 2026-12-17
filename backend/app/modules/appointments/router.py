from __future__ import annotations

import uuid
from datetime import date, datetime, time, timedelta
from typing import Literal

from fastapi import APIRouter, Depends, Header, Query
from pydantic import BaseModel, Field, HttpUrl
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.db import get_db, utcnow
from app.core.deps import Principal, get_principal, require_roles
from app.core.errors import AppError, NotFound
from app.core.ratelimit import enforce
from app.core.schemas import GeoPoint, ORMModel, Page
from app.modules.appointments import service
from app.modules.appointments.models import Appointment, AppointmentEvent, AppointmentSlot, WaitlistEntry
from app.modules.audit.service import record
from app.modules.facilities.models import Facility, FacilityMember
from app.modules.identity.models import Role
from app.modules.patients.access import accessible_patient_ids
from app.modules.patients.models import PatientProfile
from app.modules.payments.models import Payment
from app.modules.professionals.models import ProfessionalProfile
from app.modules.professionals.service import CATEGORY_LABELS, get_profile, require_own_profile

router = APIRouter(tags=["appointments"])

STATUS_LABELS = {
    "requested": "Requested — awaiting confirmation",
    "change_proposed": "New time proposed",
    "confirmed": "Confirmed",
    "declined": "Declined",
    "cancelled": "Cancelled",
    "completed": "Completed",
    "no_show": "Missed",
    "expired": "Expired (no response)",
}


class SlotIn(BaseModel):
    starts_at: datetime
    ends_at: datetime
    consultation_types: list[str]
    facility_id: uuid.UUID | None = None


class SlotsCreate(BaseModel):
    slots: list[SlotIn] = Field(min_length=1, max_length=100)


class SlotsGenerate(BaseModel):
    from_date: date
    to_date: date
    weekdays: list[int] = Field(min_length=1, description="0=Monday … 6=Sunday")
    start_time: time
    end_time: time
    slot_minutes: int = Field(ge=5, le=240)
    consultation_types: list[str]
    facility_id: uuid.UUID | None = None


class SlotOut(ORMModel):
    id: uuid.UUID
    professional_id: uuid.UUID
    facility_id: uuid.UUID | None
    starts_at: datetime
    ends_at: datetime
    consultation_types: list[str]
    status: str


class SlotsCreated(BaseModel):
    created: list[SlotOut]
    skipped_overlaps: int


class BookingRequest(BaseModel):
    patient_id: uuid.UUID
    slot_id: uuid.UUID
    consultation_type: str
    reason: str | None = Field(default=None, max_length=1000)
    home_visit_address: str | None = Field(default=None, max_length=300)
    home_visit_location: GeoPoint | None = None
    confirm_fee: int | None = Field(default=None, description="The fee the patient saw and accepted")
    acknowledged_request_not_confirmed: bool = Field(
        description="Patient acknowledges a request is not confirmed until the professional accepts"
    )


class RespondBody(BaseModel):
    action: Literal["confirm", "decline", "propose"]
    note: str | None = Field(default=None, max_length=500)
    proposed_slot_id: uuid.UUID | None = None
    meeting_link: HttpUrl | None = None


class CancelBody(BaseModel):
    reason: str | None = Field(default=None, max_length=500)


class RescheduleBody(BaseModel):
    new_slot_id: uuid.UUID


class ProposalAnswer(BaseModel):
    accept: bool


class OutcomeBody(BaseModel):
    outcome: Literal["completed", "no_show"]


class AppointmentEventOut(ORMModel):
    from_status: str | None
    to_status: str
    note: str | None
    created_at: datetime


class AppointmentOut(BaseModel):
    id: uuid.UUID
    status: str
    status_label: str
    patient_id: uuid.UUID
    patient_name: str
    professional_id: uuid.UUID
    professional_name: str
    professional_category: str
    starts_at: datetime
    ends_at: datetime
    proposed_starts_at: datetime | None
    proposed_slot_id: uuid.UUID | None
    consultation_type: str
    reason: str | None
    fee_amount: int | None
    fee_currency: str
    facility_name: str | None
    meeting_link: str | None
    home_visit_address: str | None
    response_note: str | None
    cancellation_reason: str | None
    created_via: str
    created_at: datetime
    payment_status: str | None
    viewer_side: str
    events: list[AppointmentEventOut] = []


class WaitlistIn(BaseModel):
    patient_id: uuid.UUID
    professional_id: uuid.UUID
    earliest: datetime
    latest: datetime


class WaitlistOut(ORMModel):
    id: uuid.UUID
    patient_id: uuid.UUID
    professional_id: uuid.UUID
    earliest: datetime
    latest: datetime
    status: str


def serialize(db: Session, a: Appointment, side: str, with_events: bool = False) -> AppointmentOut:
    slot = db.get(AppointmentSlot, a.slot_id)
    proposed = db.get(AppointmentSlot, a.proposed_slot_id) if a.proposed_slot_id else None
    prof = db.get(ProfessionalProfile, a.professional_id)
    pat = db.get(PatientProfile, a.patient_id)
    fac = db.get(Facility, a.facility_id) if a.facility_id else None
    pay = db.execute(
        select(Payment.status).where(Payment.appointment_id == a.id).order_by(Payment.created_at.desc()).limit(1)
    ).scalar()
    events = []
    if with_events:
        events = [
            AppointmentEventOut.model_validate(e)
            for e in db.execute(
                select(AppointmentEvent)
                .where(AppointmentEvent.appointment_id == a.id)
                .order_by(AppointmentEvent.created_at)
            ).scalars()
        ]
    assert slot and prof and pat
    return AppointmentOut(
        id=a.id,
        status=a.status,
        status_label=STATUS_LABELS.get(a.status, a.status),
        patient_id=a.patient_id,
        patient_name=pat.full_name,
        professional_id=prof.id,
        professional_name=prof.display_name,
        professional_category=CATEGORY_LABELS.get(prof.category, prof.category),
        starts_at=slot.starts_at,
        ends_at=slot.ends_at,
        proposed_starts_at=proposed.starts_at if proposed else None,
        proposed_slot_id=a.proposed_slot_id,
        consultation_type=a.consultation_type,
        reason=a.reason,
        fee_amount=a.fee_amount,
        fee_currency=a.fee_currency,
        facility_name=fac.name if fac else None,
        meeting_link=a.meeting_link if a.status == "confirmed" else None,
        home_visit_address=a.home_visit_address,
        response_note=a.response_note,
        cancellation_reason=a.cancellation_reason,
        created_via=a.created_via,
        created_at=a.created_at,
        payment_status=pay,
        viewer_side=side,
        events=events,
    )


# --- slots ---------------------------------------------------------------------------------------------


@router.post("/professionals/me/slots", response_model=SlotsCreated, status_code=201)
def create_slots(
    body: SlotsCreate, p: Principal = Depends(require_roles(Role.PROFESSIONAL)), db: Session = Depends(get_db)
):
    prof = require_own_profile(db, p.id)
    specs = [service.SlotSpec(s.starts_at, s.ends_at, s.consultation_types, s.facility_id) for s in body.slots]
    _check_facilities(db, prof, specs)
    created, skipped = service.create_slots(db, prof, specs, skip_overlaps=False)
    return SlotsCreated(created=[SlotOut.model_validate(s) for s in created], skipped_overlaps=skipped)


@router.post("/professionals/me/slots/generate", response_model=SlotsCreated, status_code=201)
def generate_slots(
    body: SlotsGenerate, p: Principal = Depends(require_roles(Role.PROFESSIONAL)), db: Session = Depends(get_db)
):
    prof = require_own_profile(db, p.id)
    if any(d < 0 or d > 6 for d in body.weekdays) or body.end_time <= body.start_time:
        raise AppError("Invalid working hours", code="invalid_hours")
    specs = service.generate_specs(
        body.from_date,
        body.to_date,
        body.weekdays,
        body.start_time,
        body.end_time,
        body.slot_minutes,
        body.consultation_types,
        body.facility_id,
    )
    _check_facilities(db, prof, specs)
    created, skipped = service.create_slots(db, prof, specs, skip_overlaps=True)
    return SlotsCreated(created=[SlotOut.model_validate(s) for s in created], skipped_overlaps=skipped)


def _check_facilities(db: Session, prof: ProfessionalProfile, specs: list[service.SlotSpec]) -> None:
    from app.modules.facilities.models import FacilityAffiliation

    for fid in {s.facility_id for s in specs if s.facility_id}:
        aff = db.execute(
            select(FacilityAffiliation).where(
                FacilityAffiliation.facility_id == fid, FacilityAffiliation.professional_id == prof.id
            )
        ).scalar_one_or_none()
        if aff is None or not aff.is_active:
            raise AppError(
                "You can only add slots at facilities you are actively affiliated with", code="not_affiliated"
            )


@router.get("/professionals/me/slots", response_model=list[SlotOut])
def my_slots(
    start: datetime | None = None,
    end: datetime | None = None,
    p: Principal = Depends(require_roles(Role.PROFESSIONAL)),
    db: Session = Depends(get_db),
):
    prof = require_own_profile(db, p.id)
    start = start or utcnow() - timedelta(days=1)
    end = end or start + timedelta(days=30)
    rows = db.execute(
        select(AppointmentSlot)
        .where(
            AppointmentSlot.professional_id == prof.id,
            AppointmentSlot.starts_at >= start,
            AppointmentSlot.starts_at < end,
        )
        .order_by(AppointmentSlot.starts_at)
        .limit(500)
    ).scalars()
    return [SlotOut.model_validate(s) for s in rows]


@router.delete("/professionals/me/slots/{slot_id}", response_model=SlotOut)
def remove_slot(
    slot_id: uuid.UUID, p: Principal = Depends(require_roles(Role.PROFESSIONAL)), db: Session = Depends(get_db)
):
    return service.block_slot(db, require_own_profile(db, p.id), slot_id)


@router.get(
    "/professionals/{professional_id}/availability",
    response_model=list[SlotOut],
    summary="Open, bookable slots (real availability only)",
)
def availability(
    professional_id: uuid.UUID,
    start: datetime | None = None,
    days: int = Query(14, ge=1, le=60),
    consultation_type: str | None = None,
    db: Session = Depends(get_db),
):
    prof = get_profile(db, professional_id)
    if not prof.is_bookable:
        return []
    start = start or utcnow()
    return [
        SlotOut.model_validate(s)
        for s in service.open_slots(db, prof.id, start, start + timedelta(days=days), consultation_type, limit=200)
    ]


# --- appointments -----------------------------------------------------------------------------------------


@router.post("/appointments", response_model=AppointmentOut, status_code=201)
def book(
    body: BookingRequest,
    idempotency_key: str = Header(..., min_length=8, max_length=80),
    p: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
):
    enforce(f"book:{p.id}", 20, 3600)
    if not body.acknowledged_request_not_confirmed:
        raise AppError(
            "Please confirm you understand the request must be accepted by the professional",
            code="acknowledgement_required",
        )
    slot = db.get(AppointmentSlot, body.slot_id)
    if slot is None:
        raise NotFound("Slot not found")
    prof = db.get(ProfessionalProfile, slot.professional_id)
    if prof and body.confirm_fee is not None and body.confirm_fee != prof.fee_amount:
        raise AppError(
            "The fee has changed since you viewed it. Please review it again.",
            code="fee_changed",
            details={"current_fee": prof.fee_amount},
        )
    appt = service.request_appointment(
        db,
        p.user,
        patient_id=body.patient_id,
        slot_id=body.slot_id,
        consultation_type=body.consultation_type,
        idempotency_key=idempotency_key,
        reason=body.reason,
        home_visit_address=body.home_visit_address,
        home_visit_location=(body.home_visit_location.lat, body.home_visit_location.lng)
        if body.home_visit_location
        else None,
    )
    return serialize(db, appt, "patient")


@router.get("/appointments", response_model=Page[AppointmentOut], summary="Appointments for me and my family")
def my_appointments(
    scope: Literal["upcoming", "past", "all"] = "upcoming",
    patient_id: uuid.UUID | None = None,
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
    p: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
):
    ids = accessible_patient_ids(db, p.id, "appointments")
    if patient_id:
        ids = [i for i in ids if i == patient_id]
    q = (
        select(Appointment)
        .join(AppointmentSlot, AppointmentSlot.id == Appointment.slot_id)
        .where((Appointment.patient_id.in_(ids)) | (Appointment.booked_by_user_id == p.id))
    )
    now = utcnow()
    if scope == "upcoming":
        q = q.where(
            AppointmentSlot.ends_at >= now, Appointment.status.in_(["requested", "change_proposed", "confirmed"])
        )
        q = q.order_by(AppointmentSlot.starts_at)
    elif scope == "past":
        q = q.where(
            (AppointmentSlot.ends_at < now)
            | Appointment.status.in_(["declined", "cancelled", "completed", "no_show", "expired"])
        ).order_by(AppointmentSlot.starts_at.desc())
    else:
        q = q.order_by(AppointmentSlot.starts_at.desc())
    total = db.execute(select(func.count()).select_from(q.subquery())).scalar_one()
    rows = db.execute(q.limit(limit).offset(offset)).scalars().all()
    return Page(items=[serialize(db, a, "patient") for a in rows], total=total, limit=limit, offset=offset)


@router.get("/professionals/me/appointments", response_model=Page[AppointmentOut])
def professional_appointments(
    status: list[str] | None = Query(None),
    day: date | None = None,
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    p: Principal = Depends(require_roles(Role.PROFESSIONAL)),
    db: Session = Depends(get_db),
):
    prof = require_own_profile(db, p.id)
    q = (
        select(Appointment)
        .join(AppointmentSlot, AppointmentSlot.id == Appointment.slot_id)
        .where(Appointment.professional_id == prof.id)
    )
    if status:
        q = q.where(Appointment.status.in_(status))
    if day:
        start = datetime.combine(day, time.min, service.LOCAL_TZ)
        q = q.where(AppointmentSlot.starts_at >= start, AppointmentSlot.starts_at < start + timedelta(days=1))
    total = db.execute(select(func.count()).select_from(q.subquery())).scalar_one()
    rows = db.execute(q.order_by(AppointmentSlot.starts_at).limit(limit).offset(offset)).scalars().all()
    return Page(items=[serialize(db, a, "professional") for a in rows], total=total, limit=limit, offset=offset)


@router.get("/facilities/{facility_id}/appointments", response_model=Page[AppointmentOut], tags=["facilities"])
def facility_appointments(
    facility_id: uuid.UUID,
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    p: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
):
    if db.get(FacilityMember, (facility_id, p.id)) is None:
        raise NotFound("Facility not found")
    q = (
        select(Appointment)
        .join(AppointmentSlot, AppointmentSlot.id == Appointment.slot_id)
        .where(Appointment.facility_id == facility_id, AppointmentSlot.starts_at >= utcnow() - timedelta(days=1))
    )
    total = db.execute(select(func.count()).select_from(q.subquery())).scalar_one()
    rows = db.execute(q.order_by(AppointmentSlot.starts_at).limit(limit).offset(offset)).scalars().all()
    record(db, "facility.appointments_viewed", "facility", facility_id, actor_id=p.id)
    return Page(items=[serialize(db, a, "facility") for a in rows], total=total, limit=limit, offset=offset)


@router.get("/appointments/{appointment_id}", response_model=AppointmentOut)
def appointment_detail(appointment_id: uuid.UUID, p: Principal = Depends(get_principal), db: Session = Depends(get_db)):
    a = db.get(Appointment, appointment_id)
    if a is None:
        raise NotFound("Appointment not found")
    side = service.assert_participant(db, p.user, a)
    return serialize(db, a, side, with_events=True)


@router.post("/appointments/{appointment_id}/respond", response_model=AppointmentOut)
def respond(
    appointment_id: uuid.UUID,
    body: RespondBody,
    p: Principal = Depends(require_roles(Role.PROFESSIONAL)),
    db: Session = Depends(get_db),
):
    a = service.respond(
        db,
        p.user,
        appointment_id,
        body.action,
        body.note,
        body.proposed_slot_id,
        str(body.meeting_link) if body.meeting_link else None,
    )
    return serialize(db, a, "professional")


@router.post("/appointments/{appointment_id}/proposal", response_model=AppointmentOut)
def answer_proposal(
    appointment_id: uuid.UUID,
    body: ProposalAnswer,
    p: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
):
    return serialize(db, service.answer_proposal(db, p.user, appointment_id, body.accept), "patient")


@router.post("/appointments/{appointment_id}/cancel", response_model=AppointmentOut)
def cancel(
    appointment_id: uuid.UUID, body: CancelBody, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
):
    a = service.cancel(db, p.user, appointment_id, body.reason)
    return serialize(db, a, service.assert_participant(db, p.user, a))


@router.post("/appointments/{appointment_id}/reschedule", response_model=AppointmentOut)
def reschedule(
    appointment_id: uuid.UUID,
    body: RescheduleBody,
    idempotency_key: str = Header(..., min_length=8, max_length=80),
    p: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
):
    return serialize(db, service.reschedule(db, p.user, appointment_id, body.new_slot_id, idempotency_key), "patient")


@router.post("/appointments/{appointment_id}/outcome", response_model=AppointmentOut)
def outcome(
    appointment_id: uuid.UUID,
    body: OutcomeBody,
    p: Principal = Depends(require_roles(Role.PROFESSIONAL)),
    db: Session = Depends(get_db),
):
    return serialize(db, service.mark_outcome(db, p.user, appointment_id, body.outcome), "professional")


@router.post("/waitlist", response_model=WaitlistOut, status_code=201)
def join_waitlist(body: WaitlistIn, p: Principal = Depends(get_principal), db: Session = Depends(get_db)):
    return service.join_waitlist(db, p.user, body.patient_id, body.professional_id, body.earliest, body.latest)


@router.get("/waitlist", response_model=list[WaitlistOut])
def my_waitlist(p: Principal = Depends(get_principal), db: Session = Depends(get_db)):
    return list(
        db.execute(
            select(WaitlistEntry)
            .where(WaitlistEntry.requested_by_user_id == p.id)
            .order_by(WaitlistEntry.created_at.desc())
        ).scalars()
    )


@router.post("/waitlist/{entry_id}/cancel", response_model=WaitlistOut)
def leave_waitlist(entry_id: uuid.UUID, p: Principal = Depends(get_principal), db: Session = Depends(get_db)):
    e = db.get(WaitlistEntry, entry_id)
    if e is None or e.requested_by_user_id != p.id:
        raise NotFound("Waitlist entry not found")
    e.status = "cancelled"
    return e
