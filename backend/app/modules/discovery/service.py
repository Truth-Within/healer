"""Deterministic discovery of verified professionals and facilities. Distances are computed by PostGIS only."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime

from geoalchemy2.functions import ST_Distance, ST_DWithin
from sqlalchemy import and_, any_, exists, func, or_, select
from sqlalchemy.orm import Session

from app.core.db import utcnow
from app.core.geo import make_point
from app.modules.appointments.models import AppointmentSlot, SlotStatus
from app.modules.facilities.models import Facility, FacilityService
from app.modules.professionals.models import ProfessionalProfile, VerificationStatus

MAX_RADIUS_KM = 200


@dataclass
class ProfessionalHit:
    profile: ProfessionalProfile
    distance_km: float | None
    next_available: datetime | None


@dataclass
class FacilityHit:
    facility: Facility
    distance_km: float | None


def search_professionals(
    db: Session,
    *,
    category: str | None = None,
    specialty: str | None = None,
    language: str | None = None,
    consultation_type: str | None = None,
    max_fee: int | None = None,
    near: tuple[float, float] | None = None,
    radius_km: float | None = None,
    available_from: datetime | None = None,
    available_to: datetime | None = None,
    text: str | None = None,
    professional_ids: list[uuid.UUID] | None = None,
    limit: int = 20,
    offset: int = 0,
) -> tuple[list[ProfessionalHit], int]:
    P = ProfessionalProfile
    now = utcnow()
    window_start = max(available_from or now, now)
    slot_conds = [
        AppointmentSlot.professional_id == P.id,
        AppointmentSlot.status == SlotStatus.OPEN,
        AppointmentSlot.starts_at > window_start,
    ]
    if available_to:
        slot_conds.append(AppointmentSlot.starts_at < available_to)
    if consultation_type:
        slot_conds.append(consultation_type == any_(AppointmentSlot.consultation_types))
    next_slot = select(func.min(AppointmentSlot.starts_at)).where(and_(*slot_conds)).correlate(P).scalar_subquery()

    conds = [P.verification_status == VerificationStatus.VERIFIED, P.accepting_bookings.is_(True)]
    if category:
        conds.append(P.category == category)
    if specialty:
        conds.append(specialty == any_(P.specialties))
    if language:
        conds.append(language == any_(P.languages))
    if consultation_type:
        conds.append(consultation_type == any_(P.consultation_types))
    if max_fee is not None:
        conds.append(or_(P.fee_amount.is_(None), P.fee_amount <= max_fee))
    if text:
        like = f"%{text.strip()[:60]}%"
        conds.append(or_(P.display_name.ilike(like), P.bio.ilike(like), P.district.ilike(like)))
    if professional_ids is not None:
        conds.append(P.id.in_(professional_ids))
    if available_from or available_to:
        conds.append(exists(select(AppointmentSlot.id).where(and_(*slot_conds))))

    distance = None
    if near:
        origin = make_point(*near)
        distance = (ST_Distance(P.base_location, origin) / 1000.0).label("distance_km")
        conds.append(P.base_location.is_not(None))
        if radius_km:
            conds.append(ST_DWithin(P.base_location, origin, min(radius_km, MAX_RADIUS_KM) * 1000))

    base = select(P.id).where(*conds)
    total = db.execute(select(func.count()).select_from(base.subquery())).scalar_one()
    cols = [P, next_slot.label("next_available")] + ([distance] if distance is not None else [])
    q = select(*cols).where(*conds)
    if distance is not None:
        q = q.order_by(distance.asc(), P.display_name)
    else:
        q = q.order_by(next_slot.asc().nulls_last(), P.display_name)
    rows = db.execute(q.limit(limit).offset(offset)).all()
    hits = [
        ProfessionalHit(
            profile=r[0],
            next_available=r[1],
            distance_km=round(float(r[2]), 2) if distance is not None and r[2] is not None else None,
        )
        for r in rows
    ]
    return hits, total


def search_facilities(
    db: Session,
    *,
    category: str | None = None,
    service: str | None = None,
    near: tuple[float, float] | None = None,
    radius_km: float | None = None,
    text: str | None = None,
    limit: int = 20,
    offset: int = 0,
) -> tuple[list[FacilityHit], int]:
    F = Facility
    conds = [F.verification_status == VerificationStatus.VERIFIED]
    if category:
        conds.append(F.category == category)
    if service:
        like = f"%{service.strip()[:60]}%"
        conds.append(
            exists(
                select(FacilityService.id).where(
                    FacilityService.facility_id == F.id,
                    FacilityService.is_available.is_(True),
                    or_(FacilityService.name.ilike(like), FacilityService.department.ilike(like)),
                )
            )
        )
    if text:
        like = f"%{text.strip()[:60]}%"
        conds.append(or_(F.name.ilike(like), F.district.ilike(like), F.address.ilike(like)))
    distance = None
    if near:
        origin = make_point(*near)
        distance = (ST_Distance(F.location, origin) / 1000.0).label("distance_km")
        conds.append(F.location.is_not(None))
        if radius_km:
            conds.append(ST_DWithin(F.location, origin, min(radius_km, MAX_RADIUS_KM) * 1000))
    total = db.execute(select(func.count()).select_from(select(F.id).where(*conds).subquery())).scalar_one()
    q = select(F, distance) if distance is not None else select(F)
    q = q.where(*conds).order_by(distance.asc() if distance is not None else F.name)
    rows = db.execute(q.limit(limit).offset(offset)).all()
    return [
        FacilityHit(facility=r[0], distance_km=round(float(r[1]), 2) if distance is not None else None) for r in rows
    ], total


def within_service_radius(db: Session, prof: ProfessionalProfile, lat: float, lng: float) -> tuple[bool, float | None]:
    """Home-visit eligibility: is the point within the professional's travel radius? Returns (ok, distance_km)."""
    if prof.base_location is None or not prof.home_visit_radius_km:
        return False, None
    origin = make_point(lat, lng)
    row = db.execute(
        select(
            ST_Distance(ProfessionalProfile.base_location, origin) / 1000.0,
            ST_DWithin(ProfessionalProfile.base_location, origin, float(prof.home_visit_radius_km) * 1000),
        ).where(ProfessionalProfile.id == prof.id)
    ).one()
    return bool(row[1]), round(float(row[0]), 2)
