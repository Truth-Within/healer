from __future__ import annotations

import uuid
from datetime import date, datetime, timedelta

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.db import get_db, utcnow
from app.core.deps import Principal, get_principal
from app.core.errors import AppError, Conflict, Forbidden, NotFound
from app.core.schemas import GeoPoint, Ok, ORMModel
from app.modules.audit.service import record
from app.modules.consent.models import CONSENT_SCOPES, ConsentRecord, GranteeType
from app.modules.facilities.models import Facility
from app.modules.family.models import CARE_SCOPES, Authority, CareRelationship, RelationshipStatus
from app.modules.identity.models import User
from app.modules.identity.service import find_user
from app.modules.notifications.service import notify
from app.modules.patients.access import (
    accessible_patient_ids,
    assert_can_act_for_patient,
    own_patient_profile,
)
from app.modules.patients.models import PatientProfile, SavedAddress
from app.modules.professionals.models import ProfessionalProfile

router = APIRouter(prefix="/patients", tags=["patients"])
family_router = APIRouter(prefix="/family", tags=["family"])
consent_router = APIRouter(prefix="/consents", tags=["consent"])


# --- schemas ----------------------------------------------------------------------------------------------


class PatientOut(ORMModel):
    id: uuid.UUID
    full_name: str
    date_of_birth: date | None
    sex: str | None
    phone: str | None
    preferred_language: str
    district: str | None
    emergency_contact_name: str | None
    emergency_contact_phone: str | None
    accessibility_needs: dict
    has_own_account: bool
    relationship: str  # self | guardian_of_minor | authorized_representative


class PatientUpdate(BaseModel):
    full_name: str | None = Field(default=None, min_length=2, max_length=200)
    date_of_birth: date | None = None
    sex: str | None = Field(default=None, pattern="^(female|male|intersex|prefer_not_to_say)$")
    phone: str | None = Field(default=None, max_length=20)
    preferred_language: str | None = Field(default=None, max_length=10)
    district: str | None = Field(default=None, max_length=100)
    emergency_contact_name: str | None = Field(default=None, max_length=200)
    emergency_contact_phone: str | None = Field(default=None, max_length=20)
    accessibility_needs: dict | None = None


class AddressIn(BaseModel):
    label: str = Field(min_length=1, max_length=60)
    address_text: str = Field(min_length=3, max_length=300)
    location: GeoPoint | None = None
    is_default: bool = False


class AddressOut(BaseModel):
    id: uuid.UUID
    label: str
    address_text: str
    location: GeoPoint | None
    is_default: bool


class DependantIn(BaseModel):
    full_name: str = Field(min_length=2, max_length=200)
    date_of_birth: date
    relationship_label: str = Field(pattern="^(parent|guardian)$", default="parent")
    sex: str | None = Field(default=None, pattern="^(female|male|intersex|prefer_not_to_say)$")


class RepresentativeInvite(BaseModel):
    identifier: str = Field(min_length=3, max_length=200, description="Email or phone of the caregiver's account")
    relationship_label: str = Field(pattern="^(parent|child|spouse|sibling|other)$")
    scopes: list[str] = Field(min_length=1)


class CareRelOut(BaseModel):
    id: uuid.UUID
    patient_id: uuid.UUID
    patient_name: str
    caregiver_user_id: uuid.UUID
    caregiver_name: str
    relationship_label: str
    authority: str
    status: str
    scopes: list[str]
    created_at: datetime


class ConsentIn(BaseModel):
    patient_id: uuid.UUID
    grantee_type: GranteeType
    grantee_id: uuid.UUID | None = None
    purpose: str = Field(min_length=3, max_length=200)
    scopes: list[str] = Field(min_length=1)
    duration_days: int | None = Field(default=30, ge=1, le=3650)


class ConsentOut(ORMModel):
    id: uuid.UUID
    patient_id: uuid.UUID
    grantee_type: str
    grantee_id: uuid.UUID | None
    grantee_name: str | None = None
    purpose: str
    scopes: list[str]
    granted_at: datetime
    expires_at: datetime | None
    revoked_at: datetime | None
    active: bool = False


MINOR_AGE = 18


def is_minor(dob: date | None) -> bool:
    if dob is None:
        return False
    today = date.today()
    age = today.year - dob.year - ((today.month, today.day) < (dob.month, dob.day))
    return age < MINOR_AGE


def _patient_out(db: Session, p: PatientProfile, viewer: uuid.UUID) -> PatientOut:
    if p.user_id == viewer:
        rel = "self"
    else:
        cr = db.execute(
            select(CareRelationship).where(
                CareRelationship.caregiver_user_id == viewer,
                CareRelationship.patient_id == p.id,
                CareRelationship.status == RelationshipStatus.ACTIVE,
            )
        ).scalar_one_or_none()
        rel = cr.authority if cr else "none"
    return PatientOut(
        id=p.id,
        full_name=p.full_name,
        date_of_birth=p.date_of_birth,
        sex=p.sex,
        phone=p.phone,
        preferred_language=p.preferred_language,
        district=p.district,
        emergency_contact_name=p.emergency_contact_name,
        emergency_contact_phone=p.emergency_contact_phone,
        accessibility_needs=p.accessibility_needs or {},
        has_own_account=p.user_id is not None,
        relationship=rel,
    )


# --- patient profiles ---------------------------------------------------------------------------------------


@router.get("", response_model=list[PatientOut], summary="Patients I can act for (myself and family)")
def list_patients(p: Principal = Depends(get_principal), db: Session = Depends(get_db)):
    ids = accessible_patient_ids(db, p.id)
    rows = db.execute(select(PatientProfile).where(PatientProfile.id.in_(ids))).scalars().all() if ids else []
    return sorted((_patient_out(db, x, p.id) for x in rows), key=lambda o: (o.relationship != "self", o.full_name))


@router.get("/{patient_id}", response_model=PatientOut)
def get_patient(patient_id: uuid.UUID, p: Principal = Depends(get_principal), db: Session = Depends(get_db)):
    pat = assert_can_act_for_patient(db, p.user, patient_id, "appointments")
    return _patient_out(db, pat, p.id)


@router.patch("/{patient_id}", response_model=PatientOut)
def update_patient(
    patient_id: uuid.UUID, body: PatientUpdate, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
):
    pat = assert_can_act_for_patient(db, p.user, patient_id, "appointments")
    if pat.user_id not in (None, p.id):
        raise Forbidden("Adults manage their own profile details")
    for k, v in body.model_dump(exclude_unset=True).items():
        setattr(pat, k, v)
    record(
        db,
        "patient.updated",
        "patient",
        pat.id,
        actor_id=p.id,
        patient_id=pat.id,
        details={"fields": sorted(body.model_fields_set)},
    )
    db.flush()
    return _patient_out(db, pat, p.id)


def _addr_out(a: SavedAddress) -> AddressOut:
    return AddressOut(
        id=a.id,
        label=a.label,
        address_text=a.address_text,
        location=GeoPoint.from_geography(a.location),
        is_default=a.is_default,
    )


@router.get("/{patient_id}/addresses", response_model=list[AddressOut])
def list_addresses(patient_id: uuid.UUID, p: Principal = Depends(get_principal), db: Session = Depends(get_db)):
    assert_can_act_for_patient(db, p.user, patient_id, "appointments")
    rows = db.execute(select(SavedAddress).where(SavedAddress.patient_id == patient_id)).scalars()
    return [_addr_out(a) for a in rows]


@router.post("/{patient_id}/addresses", response_model=AddressOut, status_code=201)
def add_address(
    patient_id: uuid.UUID, body: AddressIn, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
):
    assert_can_act_for_patient(db, p.user, patient_id, "appointments")
    if body.is_default:
        for a in db.execute(select(SavedAddress).where(SavedAddress.patient_id == patient_id)).scalars():
            a.is_default = False
    a = SavedAddress(
        patient_id=patient_id,
        label=body.label,
        address_text=body.address_text,
        location=body.location.wkt() if body.location else None,
        is_default=body.is_default,
    )
    db.add(a)
    db.flush()
    return _addr_out(a)


@router.delete("/{patient_id}/addresses/{address_id}", response_model=Ok)
def delete_address(
    patient_id: uuid.UUID, address_id: uuid.UUID, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
):
    assert_can_act_for_patient(db, p.user, patient_id, "appointments")
    a = db.get(SavedAddress, address_id)
    if a is None or a.patient_id != patient_id:
        raise NotFound("Address not found")
    db.delete(a)
    return Ok()


# --- family -------------------------------------------------------------------------------------------------


def _rel_out(db: Session, r: CareRelationship) -> CareRelOut:
    pat = db.get(PatientProfile, r.patient_id)
    cg = db.get(User, r.caregiver_user_id)
    return CareRelOut(
        id=r.id,
        patient_id=r.patient_id,
        patient_name=pat.full_name if pat else "?",
        caregiver_user_id=r.caregiver_user_id,
        caregiver_name=cg.full_name if cg else "?",
        relationship_label=r.relationship_label,
        authority=r.authority,
        status=r.status,
        scopes=r.scopes,
        created_at=r.created_at,
    )


@family_router.post(
    "/dependants",
    response_model=CareRelOut,
    status_code=201,
    summary="Add a child (under 18) whom you are the parent or legal guardian of",
)
def add_dependant(body: DependantIn, p: Principal = Depends(get_principal), db: Session = Depends(get_db)):
    if not is_minor(body.date_of_birth):
        raise AppError(
            "Adults must create their own account and invite you as an authorised representative",
            code="adult_requires_consent",
        )
    if body.date_of_birth > date.today():
        raise AppError("Date of birth cannot be in the future", code="invalid_dob")
    pat = PatientProfile(
        user_id=None,
        created_by_user_id=p.id,
        full_name=body.full_name,
        date_of_birth=body.date_of_birth,
        sex=body.sex,
        preferred_language=p.user.preferred_language,
    )
    db.add(pat)
    db.flush()
    rel = CareRelationship(
        caregiver_user_id=p.id,
        patient_id=pat.id,
        relationship_label=body.relationship_label,
        authority=Authority.GUARDIAN_OF_MINOR,
        status=RelationshipStatus.ACTIVE,
        scopes=list(CARE_SCOPES),
        accepted_at=utcnow(),
    )
    db.add(rel)
    db.flush()
    record(
        db,
        "family.dependant_added",
        "patient",
        pat.id,
        actor_id=p.id,
        patient_id=pat.id,
        details={"attestation": "caller attested parental/guardian responsibility"},
    )
    return _rel_out(db, rel)


@family_router.post(
    "/representatives",
    response_model=CareRelOut,
    status_code=201,
    summary="As an adult patient, authorise another account holder to help manage your care",
)
def invite_representative(
    body: RepresentativeInvite, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
):
    me = own_patient_profile(db, p.id)
    if me is None:
        raise Forbidden("Only patients can authorise representatives")
    bad = set(body.scopes) - set(CARE_SCOPES)
    if bad:
        raise AppError("Unknown scope", code="invalid_scope", details={"allowed": list(CARE_SCOPES)})
    caregiver = find_user(db, body.identifier)
    if caregiver is None or caregiver.id == p.id:
        raise NotFound("No other HEALER account matches that email or phone")
    exists = db.execute(
        select(CareRelationship).where(
            CareRelationship.caregiver_user_id == caregiver.id,
            CareRelationship.patient_id == me.id,
            CareRelationship.status != RelationshipStatus.REVOKED,
        )
    ).first()
    if exists:
        raise Conflict("This person already has access or a pending invitation")
    # The patient (data subject) is granting access, so it is active immediately.
    rel = CareRelationship(
        caregiver_user_id=caregiver.id,
        patient_id=me.id,
        relationship_label=body.relationship_label,
        authority=Authority.AUTHORIZED_REPRESENTATIVE,
        status=RelationshipStatus.ACTIVE,
        scopes=sorted(set(body.scopes)),
        accepted_at=utcnow(),
    )
    db.add(rel)
    db.flush()
    notify(
        db,
        caregiver.id,
        "family.access_granted",
        "You can now help manage someone's care",
        f"{me.full_name} has authorised you on HEALER. You can see this in Family.",
        {"relationship_id": str(rel.id)},
    )
    record(
        db,
        "family.representative_authorised",
        "care_relationship",
        rel.id,
        actor_id=p.id,
        patient_id=me.id,
        details={"scopes": rel.scopes},
    )
    return _rel_out(db, rel)


@family_router.post(
    "/request-access",
    response_model=CareRelOut,
    status_code=201,
    summary="Ask an adult patient to authorise you; they must accept",
)
def request_access(body: RepresentativeInvite, p: Principal = Depends(get_principal), db: Session = Depends(get_db)):
    target_user = find_user(db, body.identifier)
    target = own_patient_profile(db, target_user.id) if target_user else None
    if target is None or target_user is None or target_user.id == p.id:
        raise NotFound("No patient account matches that email or phone")
    bad = set(body.scopes) - set(CARE_SCOPES)
    if bad:
        raise AppError("Unknown scope", code="invalid_scope")
    exists = db.execute(
        select(CareRelationship).where(
            CareRelationship.caregiver_user_id == p.id,
            CareRelationship.patient_id == target.id,
            CareRelationship.status != RelationshipStatus.REVOKED,
        )
    ).first()
    if exists:
        raise Conflict("You already have access or a pending request")
    rel = CareRelationship(
        caregiver_user_id=p.id,
        patient_id=target.id,
        relationship_label=body.relationship_label,
        authority=Authority.AUTHORIZED_REPRESENTATIVE,
        status=RelationshipStatus.PENDING,
        scopes=sorted(set(body.scopes)),
    )
    db.add(rel)
    db.flush()
    notify(
        db,
        target_user.id,
        "family.access_requested",
        "Someone asked to help manage your care",
        f"{p.user.full_name} asked for access on HEALER. Nothing is shared unless you accept.",
        {"relationship_id": str(rel.id)},
    )
    return _rel_out(db, rel)


@family_router.get("", response_model=list[CareRelOut], summary="Relationships where I am caregiver or patient")
def list_family(p: Principal = Depends(get_principal), db: Session = Depends(get_db)):
    me = own_patient_profile(db, p.id)
    q = select(CareRelationship).where(CareRelationship.status != RelationshipStatus.REVOKED)
    rows = db.execute(
        q.where((CareRelationship.caregiver_user_id == p.id) | (CareRelationship.patient_id == (me.id if me else None)))
    ).scalars()
    return [_rel_out(db, r) for r in rows]


@family_router.post("/{relationship_id}/accept", response_model=CareRelOut)
def accept(relationship_id: uuid.UUID, p: Principal = Depends(get_principal), db: Session = Depends(get_db)):
    rel = db.get(CareRelationship, relationship_id)
    me = own_patient_profile(db, p.id)
    if rel is None or me is None or rel.patient_id != me.id:
        raise NotFound("Request not found")
    if rel.status != RelationshipStatus.PENDING:
        raise Conflict("Request is not pending")
    rel.status, rel.accepted_at = RelationshipStatus.ACTIVE, utcnow()
    record(db, "family.access_accepted", "care_relationship", rel.id, actor_id=p.id, patient_id=me.id)
    notify(
        db,
        rel.caregiver_user_id,
        "family.access_accepted",
        "Access accepted",
        f"{me.full_name} accepted your request on HEALER.",
    )
    return _rel_out(db, rel)


@family_router.post("/{relationship_id}/revoke", response_model=CareRelOut)
def revoke(relationship_id: uuid.UUID, p: Principal = Depends(get_principal), db: Session = Depends(get_db)):
    rel = db.get(CareRelationship, relationship_id)
    me = own_patient_profile(db, p.id)
    if rel is None or (rel.caregiver_user_id != p.id and (me is None or rel.patient_id != me.id)):
        raise NotFound("Relationship not found")
    if rel.authority == Authority.GUARDIAN_OF_MINOR and rel.caregiver_user_id == p.id:
        others = db.execute(
            select(CareRelationship).where(
                CareRelationship.patient_id == rel.patient_id,
                CareRelationship.id != rel.id,
                CareRelationship.status == RelationshipStatus.ACTIVE,
            )
        ).first()
        if not others:
            raise AppError(
                "A child must keep at least one guardian. Contact support to transfer guardianship.",
                code="last_guardian",
            )
    rel.status, rel.revoked_at, rel.revoked_by_user_id = RelationshipStatus.REVOKED, utcnow(), p.id
    record(db, "family.access_revoked", "care_relationship", rel.id, actor_id=p.id, patient_id=rel.patient_id)
    return _rel_out(db, rel)


# --- consent ------------------------------------------------------------------------------------------------


def _consent_out(db: Session, c: ConsentRecord) -> ConsentOut:
    name = None
    if c.grantee_type == GranteeType.PROFESSIONAL and c.grantee_id:
        prof = db.get(ProfessionalProfile, c.grantee_id)
        name = prof.display_name if prof else None
    elif c.grantee_type == GranteeType.FACILITY and c.grantee_id:
        f = db.get(Facility, c.grantee_id)
        name = f.name if f else None
    elif c.grantee_type == GranteeType.AI_ASSISTANT:
        name = "Healer AI"
    out = ConsentOut.model_validate(c)
    out.grantee_name = name
    out.active = c.revoked_at is None and (c.expires_at is None or c.expires_at > utcnow())
    return out


@consent_router.post("", response_model=ConsentOut, status_code=201)
def grant_consent(body: ConsentIn, p: Principal = Depends(get_principal), db: Session = Depends(get_db)):
    pat = assert_can_act_for_patient(db, p.user, body.patient_id, "documents")
    bad = set(body.scopes) - set(CONSENT_SCOPES)
    if bad:
        raise AppError("Unknown scope", code="invalid_scope", details={"allowed": list(CONSENT_SCOPES)})
    if body.grantee_type == GranteeType.AI_ASSISTANT:
        if body.grantee_id is not None:
            raise AppError("Healer AI consent has no grantee id", code="invalid_grantee")
    else:
        model = ProfessionalProfile if body.grantee_type == GranteeType.PROFESSIONAL else Facility
        g = db.get(model, body.grantee_id) if body.grantee_id else None
        if g is None or g.verification_status != "verified":
            raise AppError("Consent can only be granted to a verified professional or facility", code="invalid_grantee")
    c = ConsentRecord(
        patient_id=pat.id,
        grantee_type=body.grantee_type,
        grantee_id=body.grantee_id,
        purpose=body.purpose,
        scopes=sorted(set(body.scopes)),
        granted_by_user_id=p.id,
        expires_at=utcnow() + timedelta(days=body.duration_days) if body.duration_days else None,
    )
    db.add(c)
    db.flush()
    record(
        db,
        "consent.granted",
        "consent",
        c.id,
        actor_id=p.id,
        patient_id=pat.id,
        details={"grantee_type": c.grantee_type, "scopes": c.scopes},
    )
    return _consent_out(db, c)


@consent_router.get("", response_model=list[ConsentOut])
def list_consents(patient_id: uuid.UUID, p: Principal = Depends(get_principal), db: Session = Depends(get_db)):
    assert_can_act_for_patient(db, p.user, patient_id, "documents")
    rows = db.execute(
        select(ConsentRecord).where(ConsentRecord.patient_id == patient_id).order_by(ConsentRecord.granted_at.desc())
    ).scalars()
    return [_consent_out(db, c) for c in rows]


@consent_router.post("/{consent_id}/revoke", response_model=ConsentOut)
def revoke_consent(consent_id: uuid.UUID, p: Principal = Depends(get_principal), db: Session = Depends(get_db)):
    c = db.get(ConsentRecord, consent_id)
    if c is None:
        raise NotFound("Consent not found")
    assert_can_act_for_patient(db, p.user, c.patient_id, "documents")
    if c.revoked_at is None:
        c.revoked_at, c.revoked_by_user_id = utcnow(), p.id
        record(db, "consent.revoked", "consent", c.id, actor_id=p.id, patient_id=c.patient_id)
    return _consent_out(db, c)
