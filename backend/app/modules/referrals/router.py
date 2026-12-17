"""Professional-to-professional (or facility) referrals, issued from an appointment the referrer conducted."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.deps import Principal, get_principal
from app.core.errors import AppError, Conflict, Forbidden, NotFound
from app.core.schemas import ORMModel
from app.modules.appointments.models import Appointment, AppointmentStatus
from app.modules.audit.service import record
from app.modules.facilities.models import Facility, FacilityMember
from app.modules.notifications.service import notify
from app.modules.patients.access import accessible_patient_ids, professional_for_user
from app.modules.patients.models import PatientProfile
from app.modules.professionals.models import ProfessionalProfile, VerificationStatus
from app.modules.referrals.models import Referral

router = APIRouter(prefix="/referrals", tags=["referrals"])


class ReferralIn(BaseModel):
    source_appointment_id: uuid.UUID
    to_professional_id: uuid.UUID | None = None
    to_facility_id: uuid.UUID | None = None
    reason: str = Field(min_length=5, max_length=4000)
    urgency: Literal["routine", "soon", "urgent"] = "routine"

    @model_validator(mode="after")
    def _one_target(self) -> ReferralIn:
        if bool(self.to_professional_id) == bool(self.to_facility_id):
            raise ValueError("Refer to exactly one professional or facility")
        return self


class ReferralOut(ORMModel):
    id: uuid.UUID
    patient_id: uuid.UUID
    from_professional_id: uuid.UUID
    to_professional_id: uuid.UUID | None
    to_facility_id: uuid.UUID | None
    source_appointment_id: uuid.UUID | None
    reason: str
    urgency: str
    status: str
    response_note: str | None
    created_at: datetime


@router.post("", response_model=ReferralOut, status_code=201)
def create_referral(body: ReferralIn, p: Principal = Depends(get_principal), db: Session = Depends(get_db)):
    prof = professional_for_user(db, p.id)
    if prof is None or prof.verification_status != VerificationStatus.VERIFIED:
        raise Forbidden("Only verified professionals can refer patients")
    appt = db.get(Appointment, body.source_appointment_id)
    if appt is None or appt.professional_id != prof.id:
        raise NotFound("Appointment not found")
    if appt.status not in (AppointmentStatus.CONFIRMED, AppointmentStatus.COMPLETED):
        raise AppError("Referrals are made from confirmed or completed appointments", code="invalid_state")
    notify_users: set[uuid.UUID] = set()
    if body.to_professional_id:
        target = db.get(ProfessionalProfile, body.to_professional_id)
        if target is None or target.verification_status != VerificationStatus.VERIFIED or target.id == prof.id:
            raise AppError("Referrals go to another verified professional", code="invalid_target")
        notify_users.add(target.user_id)
    else:
        fac = db.get(Facility, body.to_facility_id)
        if fac is None or fac.verification_status != VerificationStatus.VERIFIED:
            raise AppError("Referrals go to a verified facility", code="invalid_target")
        notify_users |= set(
            db.execute(select(FacilityMember.user_id).where(FacilityMember.facility_id == fac.id)).scalars()
        )
    ref = Referral(
        patient_id=appt.patient_id,
        from_professional_id=prof.id,
        to_professional_id=body.to_professional_id,
        to_facility_id=body.to_facility_id,
        source_appointment_id=appt.id,
        reason=body.reason,
        urgency=body.urgency,
    )
    db.add(ref)
    db.flush()
    record(db, "referral.sent", "referral", ref.id, actor_id=p.id, patient_id=appt.patient_id)
    for uid in notify_users:
        notify(
            db,
            uid,
            "referral.received",
            "New referral",
            "You received a referral. Open HEALER to review it.",
            {"referral_id": str(ref.id)},
        )
    patient = db.get(PatientProfile, appt.patient_id)
    if patient and patient.user_id:
        notify(
            db,
            patient.user_id,
            "referral.sent",
            "You were referred",
            f"{prof.display_name} referred you for further care. Open HEALER for details.",
            {"referral_id": str(ref.id)},
        )
    return ref


def _viewer_filter(db: Session, p: Principal):
    conds = [Referral.patient_id.in_(accessible_patient_ids(db, p.id))]
    prof = professional_for_user(db, p.id)
    if prof:
        conds += [Referral.from_professional_id == prof.id, Referral.to_professional_id == prof.id]
    facility_ids = list(db.execute(select(FacilityMember.facility_id).where(FacilityMember.user_id == p.id)).scalars())
    if facility_ids:
        conds.append(Referral.to_facility_id.in_(facility_ids))
    return or_(*conds)


@router.get("", response_model=list[ReferralOut])
def list_referrals(p: Principal = Depends(get_principal), db: Session = Depends(get_db)):
    return list(
        db.execute(
            select(Referral).where(_viewer_filter(db, p)).order_by(Referral.created_at.desc()).limit(100)
        ).scalars()
    )


class RespondIn(BaseModel):
    action: Literal["accept", "decline", "complete", "cancel"]
    note: str | None = Field(default=None, max_length=500)


_TRANSITIONS = {
    "accept": ("sent", "accepted"),
    "decline": ("sent", "declined"),
    "complete": ("accepted", "completed"),
    "cancel": ("sent", "cancelled"),
}


@router.post("/{referral_id}/respond", response_model=ReferralOut)
def respond(
    referral_id: uuid.UUID, body: RespondIn, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
):
    ref = db.get(Referral, referral_id, with_for_update=True)
    if ref is None:
        raise NotFound("Referral not found")
    prof = professional_for_user(db, p.id)
    is_sender = prof is not None and ref.from_professional_id == prof.id
    is_receiver = (prof is not None and ref.to_professional_id == prof.id) or (
        ref.to_facility_id is not None
        and db.execute(
            select(FacilityMember.id).where(
                FacilityMember.facility_id == ref.to_facility_id, FacilityMember.user_id == p.id
            )
        ).first()
        is not None
    )
    if not (is_sender or is_receiver):
        raise NotFound("Referral not found")
    if (body.action == "cancel") != is_sender or (body.action != "cancel" and not is_receiver):
        raise Forbidden("You cannot perform this action on the referral")
    frm, to = _TRANSITIONS[body.action]
    if ref.status != frm:
        raise Conflict("The referral is not in a state that allows this", code="invalid_transition")
    ref.status, ref.response_note = to, body.note
    record(db, f"referral.{to}", "referral", ref.id, actor_id=p.id, patient_id=ref.patient_id)
    return ref
