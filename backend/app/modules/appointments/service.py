"""Appointment slots and the booking lifecycle.

Invariants:
- A request is not a confirmed appointment. Only the professional's confirmation makes it `confirmed`.
- One active appointment per slot and no overlapping slots per professional (DB-enforced, see ADR-004).
- Every state change writes an AppointmentEvent, an audit event and notifications.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import any_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.db import utcnow
from app.core.errors import AppError, Conflict, NotFound
from app.core.geo import make_point
from app.modules.appointments.models import (
    ACTIVE_APPOINTMENT_STATUSES,
    Appointment,
    AppointmentEvent,
    AppointmentSlot,
    AppointmentStatus,
    SlotStatus,
    WaitlistEntry,
)
from app.modules.audit.service import record
from app.modules.discovery.service import within_service_radius
from app.modules.identity.models import User
from app.modules.notifications.service import notify
from app.modules.patients.access import accessible_patient_ids, assert_can_act_for_patient
from app.modules.patients.models import PatientProfile
from app.modules.professionals.models import ConsultationType, ProfessionalProfile

AS = AppointmentStatus
LOCAL_TZ = ZoneInfo("Africa/Kampala")
MIN_LEAD = timedelta(minutes=10)
MAX_SLOT_MINUTES = 240
MAX_GENERATED_SLOTS = 500


# --- slots ----------------------------------------------------------------------------------------------


@dataclass
class SlotSpec:
    starts_at: datetime
    ends_at: datetime
    consultation_types: list[str]
    facility_id: uuid.UUID | None = None


def _validate_types(prof: ProfessionalProfile, types: list[str]) -> list[str]:
    allowed = {c.value for c in ConsultationType}
    types = sorted(set(types))
    if not types or set(types) - allowed:
        raise AppError("Invalid consultation types", code="invalid_consultation_type")
    missing = set(types) - set(prof.consultation_types or [])
    if missing:
        raise AppError(
            "Add these consultation types to your profile first",
            code="consultation_type_not_offered",
            details={"missing": sorted(missing)},
        )
    return types


def _overlaps(db: Session, prof_id: uuid.UUID, start: datetime, end: datetime) -> bool:
    return (
        db.execute(
            select(AppointmentSlot.id)
            .where(
                AppointmentSlot.professional_id == prof_id,
                AppointmentSlot.status != SlotStatus.BLOCKED,
                AppointmentSlot.starts_at < end,
                AppointmentSlot.ends_at > start,
            )
            .limit(1)
        ).first()
        is not None
    )


def create_slots(
    db: Session, prof: ProfessionalProfile, specs: list[SlotSpec], skip_overlaps: bool
) -> tuple[list[AppointmentSlot], int]:
    now = utcnow()
    created, skipped = [], 0
    for spec in specs:
        if spec.starts_at.tzinfo is None:
            raise AppError("Times must include a timezone", code="naive_datetime")
        if spec.ends_at <= spec.starts_at or spec.ends_at - spec.starts_at > timedelta(minutes=MAX_SLOT_MINUTES):
            raise AppError("Slot length must be between 1 and 240 minutes", code="invalid_slot")
        if spec.starts_at < now:
            raise AppError("Slots must be in the future", code="slot_in_past")
        types = _validate_types(prof, spec.consultation_types)
        if _overlaps(db, prof.id, spec.starts_at, spec.ends_at):
            if skip_overlaps:
                skipped += 1
                continue
            raise Conflict("This slot overlaps an existing slot", code="slot_overlap")
        slot = AppointmentSlot(
            professional_id=prof.id,
            facility_id=spec.facility_id,
            starts_at=spec.starts_at,
            ends_at=spec.ends_at,
            consultation_types=types,
            status=SlotStatus.OPEN,
        )
        db.add(slot)
        created.append(slot)
    try:
        db.flush()
    except IntegrityError as exc:
        raise Conflict("This slot overlaps an existing slot", code="slot_overlap") from exc
    for slot in created:
        _notify_waitlist(db, slot)
    return created, skipped


def generate_specs(
    from_date: date,
    to_date: date,
    weekdays: list[int],
    start: time,
    end: time,
    minutes: int,
    types: list[str],
    facility_id: uuid.UUID | None,
) -> list[SlotSpec]:
    """Weekly working hours (local Africa/Kampala time) → concrete slots. weekdays: 0=Mon … 6=Sun."""
    if to_date < from_date or (to_date - from_date).days > 92:
        raise AppError("Generate at most 92 days at a time", code="invalid_range")
    if not (5 <= minutes <= MAX_SLOT_MINUTES):
        raise AppError("Slot length must be between 5 and 240 minutes", code="invalid_slot")
    specs: list[SlotSpec] = []
    d = from_date
    while d <= to_date:
        if d.weekday() in weekdays:
            cur = datetime.combine(d, start, LOCAL_TZ)
            stop = datetime.combine(d, end, LOCAL_TZ)
            while cur + timedelta(minutes=minutes) <= stop:
                specs.append(SlotSpec(cur, cur + timedelta(minutes=minutes), types, facility_id))
                cur += timedelta(minutes=minutes)
        d += timedelta(days=1)
    if len(specs) > MAX_GENERATED_SLOTS:
        raise AppError(f"That would create more than {MAX_GENERATED_SLOTS} slots", code="too_many_slots")
    return [s for s in specs if s.starts_at > utcnow()]


def open_slots(
    db: Session,
    prof_id: uuid.UUID,
    start: datetime,
    end: datetime,
    consultation_type: str | None = None,
    limit: int = 50,
) -> list[AppointmentSlot]:
    q = select(AppointmentSlot).where(
        AppointmentSlot.professional_id == prof_id,
        AppointmentSlot.status == SlotStatus.OPEN,
        AppointmentSlot.starts_at > max(start, utcnow() + MIN_LEAD),
        AppointmentSlot.starts_at < end,
    )
    if consultation_type:
        q = q.where(consultation_type == any_(AppointmentSlot.consultation_types))
    return list(db.execute(q.order_by(AppointmentSlot.starts_at).limit(limit)).scalars())


def block_slot(db: Session, prof: ProfessionalProfile, slot_id: uuid.UUID) -> AppointmentSlot:
    slot = db.get(AppointmentSlot, slot_id, with_for_update=True)
    if slot is None or slot.professional_id != prof.id:
        raise NotFound("Slot not found")
    if slot.status != SlotStatus.OPEN:
        raise Conflict("Only open slots can be removed; cancel the appointment instead", code="slot_not_open")
    slot.status = SlotStatus.BLOCKED
    return slot


# --- booking ---------------------------------------------------------------------------------------------


def _event(db: Session, appt: Appointment, actor: uuid.UUID | None, to: str, note: str | None = None) -> None:
    db.add(
        AppointmentEvent(appointment_id=appt.id, actor_user_id=actor, from_status=appt.status, to_status=to, note=note)
    )
    record(
        db,
        f"appointment.{to}",
        "appointment",
        appt.id,
        actor_id=actor,
        actor_type="user" if actor else "system",
        patient_id=appt.patient_id,
        details={"from": appt.status},
    )
    appt.status = to


def _when(slot: AppointmentSlot) -> str:
    return slot.starts_at.astimezone(LOCAL_TZ).strftime("%a %d %b %Y, %H:%M (EAT)")


def _patient_contacts(db: Session, appt: Appointment) -> set[uuid.UUID]:
    """Users to notify about a patient's appointment: the booker and the patient's own account."""
    users = {appt.booked_by_user_id}
    patient = db.get(PatientProfile, appt.patient_id)
    if patient and patient.user_id:
        users.add(patient.user_id)
    return users


def request_appointment(
    db: Session,
    user: User,
    *,
    patient_id: uuid.UUID,
    slot_id: uuid.UUID,
    consultation_type: str,
    idempotency_key: str,
    reason: str | None = None,
    home_visit_address: str | None = None,
    home_visit_location: tuple[float, float] | None = None,
    created_via: str = "app",
) -> Appointment:
    assert_can_act_for_patient(db, user, patient_id, "appointments")
    existing = db.execute(
        select(Appointment).where(
            Appointment.booked_by_user_id == user.id, Appointment.idempotency_key == idempotency_key
        )
    ).scalar_one_or_none()
    if existing is not None:
        if existing.slot_id != slot_id or existing.patient_id != patient_id:
            raise Conflict("Idempotency key was already used for a different booking", code="idempotency_mismatch")
        return existing

    slot = db.get(AppointmentSlot, slot_id, with_for_update=True)
    if slot is None:
        raise NotFound("Slot not found")
    prof = db.get(ProfessionalProfile, slot.professional_id)
    assert prof is not None
    if not prof.is_bookable:
        raise AppError("This professional is not currently accepting bookings", code="professional_unavailable")
    if prof.user_id == user.id:
        raise AppError("You cannot book an appointment with yourself", code="self_booking")
    if slot.status != SlotStatus.OPEN:
        raise Conflict("This time is no longer available", code="slot_unavailable")
    if slot.starts_at <= utcnow() + MIN_LEAD:
        raise AppError("This time is too soon to book", code="slot_too_soon")
    if consultation_type not in slot.consultation_types or consultation_type not in (prof.consultation_types or []):
        raise AppError("This consultation type is not offered for this slot", code="consultation_type_not_offered")

    hv_loc = None
    if consultation_type == ConsultationType.HOME_VISIT:
        if not home_visit_address or not home_visit_location:
            raise AppError("Home visits need an address and map location", code="home_visit_location_required")
        ok, dist = within_service_radius(db, prof, *home_visit_location)
        if not ok:
            raise AppError(
                "This address is outside the professional's home-visit area",
                code="outside_service_area",
                details={"distance_km": dist, "radius_km": float(prof.home_visit_radius_km or 0)},
            )
        hv_loc = make_point(*home_visit_location)

    appt = Appointment(
        patient_id=patient_id,
        booked_by_user_id=user.id,
        professional_id=prof.id,
        slot_id=slot.id,
        facility_id=slot.facility_id,
        consultation_type=consultation_type,
        status=AS.REQUESTED,
        reason=(reason or "").strip()[:1000] or None,
        fee_amount=prof.fee_amount,
        fee_currency=prof.fee_currency,
        home_visit_address=home_visit_address,
        home_visit_location=hv_loc,
        idempotency_key=idempotency_key,
        created_via=created_via,
    )
    db.add(appt)
    slot.status = SlotStatus.HELD
    try:
        db.flush()
    except IntegrityError as exc:
        raise Conflict("This time is no longer available", code="slot_unavailable") from exc
    db.add(AppointmentEvent(appointment_id=appt.id, actor_user_id=user.id, from_status=None, to_status=AS.REQUESTED))
    record(
        db,
        "appointment.requested",
        "appointment",
        appt.id,
        actor_id=user.id,
        patient_id=patient_id,
        details={"via": created_via, "type": consultation_type},
    )
    notify(
        db,
        prof.user_id,
        "appointment.requested",
        "New appointment request",
        f"New {consultation_type.replace('_', ' ')} request for {_when(slot)}. Please confirm or decline.",
        {"appointment_id": str(appt.id)},
    )
    for uid in _patient_contacts(db, appt):
        notify(
            db,
            uid,
            "appointment.requested",
            "Appointment requested — awaiting confirmation",
            f"Your request with {prof.display_name} for {_when(slot)} was sent. It is not confirmed until the "
            "professional accepts.",
            {"appointment_id": str(appt.id)},
            external=False,
        )
    return appt


def _get_for_update(db: Session, appointment_id: uuid.UUID) -> Appointment:
    appt = db.get(Appointment, appointment_id, with_for_update=True)
    if appt is None:
        raise NotFound("Appointment not found")
    return appt


def _require_professional(db: Session, user: User, appt: Appointment) -> ProfessionalProfile:
    prof = db.get(ProfessionalProfile, appt.professional_id)
    if prof is None or prof.user_id != user.id:
        raise NotFound("Appointment not found")
    return prof


def is_patient_side(db: Session, user: User, appt: Appointment) -> bool:
    return appt.booked_by_user_id == user.id or appt.patient_id in accessible_patient_ids(db, user.id, "appointments")


def assert_participant(db: Session, user: User, appt: Appointment) -> str:
    if is_patient_side(db, user, appt):
        return "patient"
    prof = db.get(ProfessionalProfile, appt.professional_id)
    if prof and prof.user_id == user.id:
        return "professional"
    raise NotFound("Appointment not found")


def respond(
    db: Session,
    user: User,
    appointment_id: uuid.UUID,
    action: str,
    note: str | None = None,
    proposed_slot_id: uuid.UUID | None = None,
    meeting_link: str | None = None,
) -> Appointment:
    appt = _get_for_update(db, appointment_id)
    prof = _require_professional(db, user, appt)
    if appt.status != AS.REQUESTED:
        raise Conflict("Only pending requests can be answered", code="invalid_transition")
    slot = db.get(AppointmentSlot, appt.slot_id, with_for_update=True)
    assert slot is not None
    appt.responded_at, appt.response_note = utcnow(), note
    contacts = _patient_contacts(db, appt)
    if action == "confirm":
        if not prof.is_bookable:
            raise AppError("Your account is not currently able to accept bookings", code="professional_unavailable")
        if slot.starts_at <= utcnow():
            raise AppError("This appointment time has passed", code="slot_in_past")
        if meeting_link:
            appt.meeting_link = meeting_link
        slot.status = SlotStatus.BOOKED
        _event(db, appt, user.id, AS.CONFIRMED, note)
        for uid in contacts:
            notify(
                db,
                uid,
                "appointment.confirmed",
                "Appointment confirmed",
                f"{prof.display_name} confirmed your appointment on {_when(slot)}.",
                {"appointment_id": str(appt.id)},
            )
    elif action == "decline":
        slot.status = SlotStatus.OPEN
        _event(db, appt, user.id, AS.DECLINED, note)
        for uid in contacts:
            notify(
                db,
                uid,
                "appointment.declined",
                "Appointment request declined",
                f"{prof.display_name} could not accept the request for {_when(slot)}. You can choose another time.",
                {"appointment_id": str(appt.id)},
            )
        _notify_waitlist(db, slot)
    elif action == "propose":
        if proposed_slot_id is None:
            raise AppError("Choose an alternative slot", code="proposed_slot_required")
        new = db.get(AppointmentSlot, proposed_slot_id, with_for_update=True)
        if (
            new is None
            or new.professional_id != prof.id
            or new.status != SlotStatus.OPEN
            or appt.consultation_type not in new.consultation_types
            or new.starts_at <= utcnow() + MIN_LEAD
        ):
            raise AppError("The proposed slot is not available", code="proposed_slot_invalid")
        new.status = SlotStatus.HELD
        appt.proposed_slot_id = new.id
        _event(db, appt, user.id, AS.CHANGE_PROPOSED, note)
        for uid in contacts:
            notify(
                db,
                uid,
                "appointment.change_proposed",
                "A different time was proposed",
                f"{prof.display_name} proposed {_when(new)} instead. Please accept or decline.",
                {"appointment_id": str(appt.id)},
            )
    else:
        raise AppError("Unknown action", code="invalid_action")
    return appt


def answer_proposal(db: Session, user: User, appointment_id: uuid.UUID, accept: bool) -> Appointment:
    appt = _get_for_update(db, appointment_id)
    if not is_patient_side(db, user, appt):
        raise NotFound("Appointment not found")
    if appt.status != AS.CHANGE_PROPOSED or appt.proposed_slot_id is None:
        raise Conflict("There is no pending proposal", code="invalid_transition")
    old = db.get(AppointmentSlot, appt.slot_id, with_for_update=True)
    new = db.get(AppointmentSlot, appt.proposed_slot_id, with_for_update=True)
    assert old is not None and new is not None
    prof = db.get(ProfessionalProfile, appt.professional_id)
    assert prof is not None
    if accept:
        old.status, new.status = SlotStatus.OPEN, SlotStatus.BOOKED
        appt.slot_id, appt.proposed_slot_id = new.id, None
        db.flush()
        _event(db, appt, user.id, AS.CONFIRMED, "Patient accepted proposed time")
        notify(
            db,
            prof.user_id,
            "appointment.confirmed",
            "Proposed time accepted",
            f"The patient accepted {_when(new)}.",
            {"appointment_id": str(appt.id)},
        )
    else:
        old.status, new.status = SlotStatus.OPEN, SlotStatus.OPEN
        appt.proposed_slot_id = None
        appt.cancelled_by_user_id, appt.cancellation_reason = user.id, "Proposed time declined"
        _event(db, appt, user.id, AS.CANCELLED, "Patient declined proposed time")
        notify(
            db,
            prof.user_id,
            "appointment.cancelled",
            "Proposed time declined",
            "The patient declined the proposed time.",
            {"appointment_id": str(appt.id)},
        )
        _notify_waitlist(db, old)
    return appt


def cancel(db: Session, user: User, appointment_id: uuid.UUID, reason: str | None) -> Appointment:
    appt = _get_for_update(db, appointment_id)
    side = assert_participant(db, user, appt)
    if appt.status not in ACTIVE_APPOINTMENT_STATUSES:
        raise Conflict("This appointment cannot be cancelled", code="invalid_transition")
    slot = db.get(AppointmentSlot, appt.slot_id, with_for_update=True)
    assert slot is not None
    if slot.starts_at <= utcnow():
        raise AppError(
            "Appointments that have started cannot be cancelled; contact support", code="appointment_started"
        )
    # A professional's cancellation withdraws that time; a patient's frees it for others.
    slot.status = SlotStatus.BLOCKED if side == "professional" else SlotStatus.OPEN
    if appt.proposed_slot_id:
        proposed = db.get(AppointmentSlot, appt.proposed_slot_id, with_for_update=True)
        if proposed:
            proposed.status = SlotStatus.OPEN
        appt.proposed_slot_id = None
    appt.cancelled_by_user_id, appt.cancellation_reason = user.id, (reason or "")[:500] or None
    _event(db, appt, user.id, AS.CANCELLED, reason)
    prof = db.get(ProfessionalProfile, appt.professional_id)
    assert prof is not None
    targets = {prof.user_id} if side == "patient" else _patient_contacts(db, appt)
    for uid in targets:
        notify(
            db,
            uid,
            "appointment.cancelled",
            "Appointment cancelled",
            f"The appointment on {_when(slot)} was cancelled by the {side}.",
            {"appointment_id": str(appt.id)},
        )
    if side == "patient":
        _notify_waitlist(db, slot)
    return appt


def reschedule(
    db: Session, user: User, appointment_id: uuid.UUID, new_slot_id: uuid.UUID, idempotency_key: str
) -> Appointment:
    """Patient-initiated: request the new slot and cancel the old appointment atomically."""
    old = _get_for_update(db, appointment_id)
    if not is_patient_side(db, user, old):
        raise NotFound("Appointment not found")
    if old.status not in ACTIVE_APPOINTMENT_STATUSES:
        raise Conflict("This appointment cannot be rescheduled", code="invalid_transition")
    new_slot = db.get(AppointmentSlot, new_slot_id)
    if new_slot is None or new_slot.professional_id != old.professional_id:
        raise AppError("Choose another time with the same professional", code="invalid_slot")
    new = request_appointment(
        db,
        user,
        patient_id=old.patient_id,
        slot_id=new_slot_id,
        consultation_type=old.consultation_type,
        idempotency_key=idempotency_key,
        reason=old.reason,
        home_visit_address=old.home_visit_address,
        home_visit_location=None if old.consultation_type != "home_visit" else _coords(old),
        created_via=old.created_via,
    )
    cancel(db, user, old.id, f"Rescheduled to appointment {new.id}")
    return new


def _coords(appt: Appointment) -> tuple[float, float] | None:
    from app.core.geo import point_coords

    return point_coords(appt.home_visit_location)


def mark_outcome(db: Session, user: User, appointment_id: uuid.UUID, outcome: str) -> Appointment:
    appt = _get_for_update(db, appointment_id)
    _require_professional(db, user, appt)
    if appt.status != AS.CONFIRMED:
        raise Conflict("Only confirmed appointments can be completed or marked as no-show", code="invalid_transition")
    slot = db.get(AppointmentSlot, appt.slot_id)
    assert slot is not None
    if slot.starts_at > utcnow():
        raise AppError("This appointment has not started yet", code="appointment_not_started")
    if outcome == "completed":
        appt.completed_at = utcnow()
        _event(db, appt, user.id, AS.COMPLETED)
    elif outcome == "no_show":
        _event(db, appt, user.id, AS.NO_SHOW)
        for uid in _patient_contacts(db, appt):
            notify(
                db,
                uid,
                "appointment.no_show",
                "Missed appointment recorded",
                "The professional recorded that this appointment was missed. If this is wrong, contact support.",
                {"appointment_id": str(appt.id)},
            )
    else:
        raise AppError("Unknown outcome", code="invalid_action")
    return appt


# --- waitlist -------------------------------------------------------------------------------------------


def join_waitlist(
    db: Session, user: User, patient_id: uuid.UUID, prof_id: uuid.UUID, earliest: datetime, latest: datetime
) -> WaitlistEntry:
    assert_can_act_for_patient(db, user, patient_id, "appointments")
    prof = db.get(ProfessionalProfile, prof_id)
    if prof is None or not prof.is_bookable:
        raise AppError("This professional is not accepting bookings", code="professional_unavailable")
    if latest <= earliest or latest <= utcnow():
        raise AppError("Choose a future time window", code="invalid_window")
    entry = WaitlistEntry(
        patient_id=patient_id,
        requested_by_user_id=user.id,
        professional_id=prof_id,
        earliest=earliest,
        latest=latest,
        status="waiting",
    )
    db.add(entry)
    db.flush()
    return entry


def _notify_waitlist(db: Session, slot: AppointmentSlot) -> None:
    if slot.status != SlotStatus.OPEN or slot.starts_at <= utcnow():
        return
    entries = (
        db.execute(
            select(WaitlistEntry)
            .where(
                WaitlistEntry.professional_id == slot.professional_id,
                WaitlistEntry.status == "waiting",
                WaitlistEntry.earliest <= slot.starts_at,
                WaitlistEntry.latest >= slot.starts_at,
            )
            .order_by(WaitlistEntry.created_at)
            .limit(5)
        )
        .scalars()
        .all()
    )
    for e in entries:
        e.status, e.notified_at = "notified", utcnow()
        notify(
            db,
            e.requested_by_user_id,
            "waitlist.slot_available",
            "An earlier time is available",
            f"A time opened on {_when(slot)}. Book soon — it is first come, first served.",
            {"slot_id": str(slot.id), "professional_id": str(slot.professional_id)},
        )


# --- worker sweeps ----------------------------------------------------------------------------------------


def expire_stale_requests(db: Session) -> int:
    now = utcnow()
    rows = (
        db.execute(
            select(Appointment)
            .join(AppointmentSlot, AppointmentSlot.id == Appointment.slot_id)
            .where(Appointment.status.in_([AS.REQUESTED, AS.CHANGE_PROPOSED]), AppointmentSlot.starts_at <= now)
            .with_for_update(of=Appointment)
        )
        .scalars()
        .all()
    )
    for appt in rows:
        for sid in filter(None, (appt.slot_id, appt.proposed_slot_id)):
            s = db.get(AppointmentSlot, sid)
            if s and s.status == SlotStatus.HELD:
                s.status = SlotStatus.OPEN
        _event(db, appt, None, AS.EXPIRED, "No response before the appointment time")
        for uid in _patient_contacts(db, appt):
            notify(
                db,
                uid,
                "appointment.expired",
                "Appointment request expired",
                "The professional did not respond in time. Please choose another time.",
                {"appointment_id": str(appt.id)},
            )
    return len(rows)


def send_reminders(db: Session, within: timedelta = timedelta(hours=24)) -> int:
    now = utcnow()
    rows = db.execute(
        select(Appointment, AppointmentSlot)
        .join(AppointmentSlot, AppointmentSlot.id == Appointment.slot_id)
        .where(
            Appointment.status == AS.CONFIRMED,
            Appointment.reminder_sent_at.is_(None),
            AppointmentSlot.starts_at > now,
            AppointmentSlot.starts_at <= now + within,
        )
    ).all()
    for appt, slot in rows:
        appt.reminder_sent_at = now
        prof = db.get(ProfessionalProfile, appt.professional_id)
        for uid in _patient_contacts(db, appt):
            user = db.get(User, uid)
            if user and (user.notification_prefs or {}).get("appointment_reminders", True):
                notify(
                    db,
                    uid,
                    "appointment.reminder",
                    "Appointment reminder",
                    f"Reminder: appointment with {prof.display_name if prof else 'your professional'} on "
                    f"{_when(slot)}.",
                    {"appointment_id": str(appt.id)},
                )
        if prof:
            notify(
                db,
                prof.user_id,
                "appointment.reminder",
                "Upcoming appointment",
                f"You have an appointment on {_when(slot)}.",
                {"appointment_id": str(appt.id)},
                external=False,
            )
    return len(rows)
