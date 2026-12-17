from __future__ import annotations

import uuid
from datetime import date

from fastapi import APIRouter, Depends
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.db import get_db, utcnow
from app.core.deps import Principal, get_principal, require_roles
from app.core.errors import AppError, Conflict, Forbidden, NotFound
from app.core.schemas import GeoPoint, Ok, ORMModel
from app.modules.audit.service import record
from app.modules.facilities.models import (
    Facility,
    FacilityAffiliation,
    FacilityCategory,
    FacilityMember,
    FacilityService,
)
from app.modules.identity.models import Role, User
from app.modules.identity.service import grant_role
from app.modules.notifications.service import notify
from app.modules.professionals.models import ProfessionalProfile, VerificationStatus
from app.modules.professionals.service import require_own_profile

router = APIRouter(prefix="/facilities", tags=["facilities"])

DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")


class Hours(BaseModel):
    open: str = Field(pattern=r"^\d{2}:\d{2}$")
    close: str = Field(pattern=r"^\d{2}:\d{2}$")


class FacilityIn(BaseModel):
    name: str = Field(min_length=2, max_length=200)
    legal_name: str = Field(min_length=2, max_length=200)
    category: FacilityCategory
    licence_number: str | None = Field(default=None, max_length=80)
    licensing_body: str | None = Field(default=None, max_length=120)
    licence_expires_on: date | None = None
    address: str = Field(min_length=3, max_length=300)
    district: str | None = Field(default=None, max_length=100)
    location: GeoPoint | None = None
    phone: str | None = Field(default=None, max_length=20)
    email: EmailStr | None = None
    operating_hours: dict[str, Hours | None] = Field(default_factory=dict)
    description: str | None = Field(default=None, max_length=2000)


class FacilityUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=200)
    licence_number: str | None = Field(default=None, max_length=80)
    licensing_body: str | None = Field(default=None, max_length=120)
    licence_expires_on: date | None = None
    address: str | None = Field(default=None, min_length=3, max_length=300)
    district: str | None = Field(default=None, max_length=100)
    location: GeoPoint | None = None
    phone: str | None = Field(default=None, max_length=20)
    email: EmailStr | None = None
    operating_hours: dict[str, Hours | None] | None = None
    description: str | None = Field(default=None, max_length=2000)


class ServiceIn(BaseModel):
    name: str = Field(min_length=2, max_length=200)
    department: str | None = Field(default=None, max_length=120)
    description: str | None = Field(default=None, max_length=1000)
    price_amount: int | None = Field(default=None, ge=0)
    is_available: bool = True


class ServiceOut(ORMModel):
    id: uuid.UUID
    name: str
    department: str | None
    description: str | None
    price_amount: int | None
    price_currency: str
    is_available: bool


class FacilityOut(BaseModel):
    id: uuid.UUID
    name: str
    category: str
    address: str
    district: str | None
    location: GeoPoint | None
    phone: str | None
    email: str | None
    operating_hours: dict
    description: str | None
    verification_status: str
    verified_until: date | None
    services: list[ServiceOut]
    distance_km: float | None = None


class FacilityAdminOut(FacilityOut):
    legal_name: str
    licence_number: str | None
    licensing_body: str | None
    licence_expires_on: date | None


class MemberIn(BaseModel):
    email: EmailStr
    member_role: str = Field(pattern="^(facility_admin|facility_staff)$")


class AffiliationIn(BaseModel):
    professional_id: uuid.UUID
    position: str | None = Field(default=None, max_length=120)


class FacilityAffiliationOut(BaseModel):
    id: uuid.UUID
    facility_id: uuid.UUID
    facility_name: str
    professional_id: uuid.UUID
    professional_name: str
    position: str | None
    facility_confirmed: bool
    professional_confirmed: bool
    active: bool


def _hours(h: dict) -> dict:
    bad = set(h) - set(DAYS)
    if bad:
        raise AppError("Unknown day in operating hours", code="invalid_hours")
    return {k: (v.model_dump() if hasattr(v, "model_dump") else v) for k, v in h.items()}


def serialize(db: Session, f: Facility, admin: bool = False, distance_km: float | None = None):
    services = (
        db.execute(select(FacilityService).where(FacilityService.facility_id == f.id).order_by(FacilityService.name))
        .scalars()
        .all()
    )
    loc = GeoPoint.from_geography(f.location)
    data = dict(
        id=f.id,
        name=f.name,
        category=f.category,
        address=f.address,
        district=f.district,
        location=loc,
        phone=f.phone,
        email=f.email,
        operating_hours=f.operating_hours or {},
        description=f.description,
        verification_status=f.verification_status,
        verified_until=f.verified_until,
        services=[ServiceOut.model_validate(x) for x in services if admin or x.is_available],
        distance_km=distance_km,
    )
    if admin:
        return FacilityAdminOut(
            **data,
            legal_name=f.legal_name,
            licence_number=f.licence_number,
            licensing_body=f.licensing_body,
            licence_expires_on=f.licence_expires_on,
        )
    return FacilityOut(**data)


def require_member(db: Session, p: Principal, facility_id: uuid.UUID, admin: bool = False) -> Facility:
    m = db.get(FacilityMember, (facility_id, p.id))
    if m is None or (admin and m.member_role != "facility_admin"):
        raise Forbidden("You are not a member of this facility" if m is None else "Facility administrator required")
    f = db.get(Facility, facility_id)
    assert f is not None
    return f


@router.post("", response_model=FacilityAdminOut, status_code=201)
def register_facility(body: FacilityIn, p: Principal = Depends(get_principal), db: Session = Depends(get_db)):
    f = Facility(
        name=body.name,
        legal_name=body.legal_name,
        category=body.category,
        licence_number=body.licence_number,
        licensing_body=body.licensing_body,
        licence_expires_on=body.licence_expires_on,
        address=body.address,
        district=body.district,
        location=body.location.wkt() if body.location else None,
        phone=body.phone,
        email=str(body.email) if body.email else None,
        operating_hours=_hours(body.operating_hours),
        description=body.description,
        created_by_user_id=p.id,
    )
    db.add(f)
    db.flush()
    db.add(FacilityMember(facility_id=f.id, user_id=p.id, member_role="facility_admin"))
    grant_role(db, p.user, Role.FACILITY_ADMIN, p.id)
    record(db, "facility.registered", "facility", f.id, actor_id=p.id)
    return serialize(db, f, admin=True)


@router.get("/mine", response_model=list[FacilityAdminOut])
def my_facilities(p: Principal = Depends(get_principal), db: Session = Depends(get_db)):
    fs = (
        db.execute(
            select(Facility)
            .join(FacilityMember, FacilityMember.facility_id == Facility.id)
            .where(FacilityMember.user_id == p.id)
        )
        .scalars()
        .all()
    )
    return [serialize(db, f, admin=True) for f in fs]


@router.get("/{facility_id}", response_model=FacilityOut)
def facility_detail(facility_id: uuid.UUID, db: Session = Depends(get_db)):
    f = db.get(Facility, facility_id)
    if f is None or f.verification_status != VerificationStatus.VERIFIED:
        raise NotFound("Facility not found")
    return serialize(db, f)


@router.get("/{facility_id}/manage", response_model=FacilityAdminOut)
def manage_detail(facility_id: uuid.UUID, p: Principal = Depends(get_principal), db: Session = Depends(get_db)):
    return serialize(db, require_member(db, p, facility_id), admin=True)


@router.patch("/{facility_id}", response_model=FacilityAdminOut)
def update_facility(
    facility_id: uuid.UUID, body: FacilityUpdate, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
):
    f = require_member(db, p, facility_id, admin=True)
    data = body.model_dump(exclude_unset=True)
    licence_fields = {"licence_number", "licensing_body", "licence_expires_on"}
    if f.verification_status == VerificationStatus.VERIFIED and licence_fields & data.keys():
        raise AppError(
            "Licence details of a verified facility change only through reverification", code="reverification_required"
        )
    if "location" in data:
        loc = data.pop("location")
        f.location = GeoPoint(**loc).wkt() if loc else None
    if "operating_hours" in data and data["operating_hours"] is not None:
        f.operating_hours = _hours(data.pop("operating_hours"))
    for k, v in data.items():
        setattr(f, k, str(v) if k == "email" and v else v)
    record(db, "facility.updated", "facility", f.id, actor_id=p.id, details={"fields": sorted(body.model_fields_set)})
    db.flush()
    return serialize(db, f, admin=True)


@router.post("/{facility_id}/services", response_model=ServiceOut, status_code=201)
def add_service(
    facility_id: uuid.UUID, body: ServiceIn, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
):
    require_member(db, p, facility_id, admin=True)
    svc = FacilityService(facility_id=facility_id, **body.model_dump())
    db.add(svc)
    db.flush()
    return svc


@router.patch("/{facility_id}/services/{service_id}", response_model=ServiceOut)
def update_service(
    facility_id: uuid.UUID,
    service_id: uuid.UUID,
    body: ServiceIn,
    p: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
):
    require_member(db, p, facility_id, admin=True)
    svc = db.get(FacilityService, service_id)
    if svc is None or svc.facility_id != facility_id:
        raise NotFound("Service not found")
    for k, v in body.model_dump().items():
        setattr(svc, k, v)
    return svc


@router.post("/{facility_id}/members", response_model=Ok, status_code=201)
def add_member(
    facility_id: uuid.UUID, body: MemberIn, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
):
    require_member(db, p, facility_id, admin=True)
    user = db.execute(select(User).where(User.email == str(body.email).lower())).scalar_one_or_none()
    if user is None:
        raise NotFound("No HEALER account uses that email; ask them to register first")
    if db.get(FacilityMember, (facility_id, user.id)):
        raise Conflict("Already a member")
    db.add(FacilityMember(facility_id=facility_id, user_id=user.id, member_role=body.member_role))
    grant_role(db, user, Role(body.member_role), p.id)
    record(
        db,
        "facility.member_added",
        "facility",
        facility_id,
        actor_id=p.id,
        details={"user_id": str(user.id), "role": body.member_role},
    )
    return Ok()


def _aff_out(db: Session, a: FacilityAffiliation) -> FacilityAffiliationOut:
    f = db.get(Facility, a.facility_id)
    prof = db.get(ProfessionalProfile, a.professional_id)
    return FacilityAffiliationOut(
        id=a.id,
        facility_id=a.facility_id,
        facility_name=f.name if f else "?",
        professional_id=a.professional_id,
        professional_name=prof.display_name if prof else "?",
        position=a.position,
        facility_confirmed=a.facility_confirmed,
        professional_confirmed=a.professional_confirmed,
        active=a.is_active,
    )


@router.post("/{facility_id}/affiliations", response_model=FacilityAffiliationOut, status_code=201)
def invite_professional(
    facility_id: uuid.UUID, body: AffiliationIn, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
):
    require_member(db, p, facility_id, admin=True)
    prof = db.get(ProfessionalProfile, body.professional_id)
    if prof is None:
        raise NotFound("Professional not found")
    existing = db.execute(
        select(FacilityAffiliation).where(
            FacilityAffiliation.facility_id == facility_id, FacilityAffiliation.professional_id == prof.id
        )
    ).scalar_one_or_none()
    if existing and existing.ended_at is None:
        raise Conflict("Affiliation already exists")
    a = existing or FacilityAffiliation(facility_id=facility_id, professional_id=prof.id)
    a.facility_confirmed, a.professional_confirmed, a.ended_at, a.position = True, False, None, body.position
    db.add(a)
    db.flush()
    notify(
        db,
        prof.user_id,
        "affiliation.invited",
        "Facility affiliation request",
        "A facility has asked to list you as an affiliated professional. Review it in your dashboard.",
        {"affiliation_id": str(a.id)},
    )
    return _aff_out(db, a)


@router.get("/{facility_id}/affiliations", response_model=list[FacilityAffiliationOut])
def facility_affiliations(facility_id: uuid.UUID, p: Principal = Depends(get_principal), db: Session = Depends(get_db)):
    require_member(db, p, facility_id)
    rows = db.execute(select(FacilityAffiliation).where(FacilityAffiliation.facility_id == facility_id)).scalars()
    return [_aff_out(db, a) for a in rows]


@router.get("/affiliations/mine", response_model=list[FacilityAffiliationOut], tags=["professionals"])
def my_affiliations(p: Principal = Depends(require_roles(Role.PROFESSIONAL)), db: Session = Depends(get_db)):
    prof = require_own_profile(db, p.id)
    rows = db.execute(select(FacilityAffiliation).where(FacilityAffiliation.professional_id == prof.id)).scalars()
    return [_aff_out(db, a) for a in rows]


@router.post("/affiliations/{affiliation_id}/{decision}", response_model=FacilityAffiliationOut, tags=["professionals"])
def respond_affiliation(
    affiliation_id: uuid.UUID,
    decision: str,
    p: Principal = Depends(require_roles(Role.PROFESSIONAL)),
    db: Session = Depends(get_db),
):
    if decision not in ("accept", "end"):
        raise NotFound("Unknown action")
    prof = require_own_profile(db, p.id)
    a = db.get(FacilityAffiliation, affiliation_id)
    if a is None or a.professional_id != prof.id:
        raise NotFound("Affiliation not found")
    if decision == "accept":
        a.professional_confirmed = True
    else:
        a.ended_at = utcnow()
    record(db, f"affiliation.{decision}", "facility_affiliation", a.id, actor_id=p.id)
    return _aff_out(db, a)
