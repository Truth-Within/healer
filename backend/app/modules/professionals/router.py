from __future__ import annotations

import uuid
from datetime import date

from fastapi import APIRouter, Depends, File, Form, UploadFile
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.deps import Principal, require_roles
from app.core.errors import AppError, NotFound
from app.modules.facilities.models import Facility, FacilityAffiliation
from app.modules.identity.models import OPS_ROLES, Role
from app.modules.professionals import schemas as s
from app.modules.professionals import service
from app.modules.professionals.models import (
    ConsultationType,
    Licence,
    ProfessionalProfile,
    Qualification,
    Regulator,
    VerificationStatus,
)
from app.modules.records.storage import save_file

router = APIRouter(prefix="/professionals", tags=["professionals"])
ref_router = APIRouter(prefix="/reference", tags=["reference"])

LANGUAGE_CODES = {"en", "lg", "sw", "nyn", "luo", "xog", "ach", "fr", "ar"}


def point_of(geog) -> s.GeoPoint | None:
    return s.GeoPoint.from_geography(geog)


def serialize(db: Session, prof: ProfessionalProfile, private: bool = False, **extra):
    licences = (
        db.execute(select(Licence).where(Licence.professional_id == prof.id).order_by(Licence.expires_on.desc()))
        .scalars()
        .all()
    )
    regs = {r.code: r.name for r in db.execute(select(Regulator)).scalars()}
    affs = db.execute(
        select(FacilityAffiliation, Facility.name)
        .join(Facility, Facility.id == FacilityAffiliation.facility_id)
        .where(
            FacilityAffiliation.professional_id == prof.id,
            FacilityAffiliation.facility_confirmed.is_(True),
            FacilityAffiliation.professional_confirmed.is_(True),
            FacilityAffiliation.ended_at.is_(None),
            Facility.verification_status == VerificationStatus.VERIFIED,
        )
    ).all()
    lic_out = [
        s.LicenceOut(
            id=lic.id,
            regulator_code=lic.regulator_code,
            registration_number=lic.registration_number,
            licence_number=lic.licence_number,
            issued_on=lic.issued_on,
            expires_on=lic.expires_on,
            has_evidence=lic.evidence_file_id is not None,
            reviewer_confirmed=lic.reviewer_confirmed_at is not None,
        )
        for lic in licences
        if private or lic.reviewer_confirmed_at is not None
    ]
    data = dict(
        id=prof.id,
        display_name=prof.display_name,
        category=prof.category,
        category_label=service.CATEGORY_LABELS.get(prof.category, prof.category),
        specialties=prof.specialties or [],
        bio=prof.bio,
        years_experience=prof.years_experience,
        languages=prof.languages or [],
        consultation_types=prof.consultation_types or [],
        fee_amount=prof.fee_amount,
        fee_currency=prof.fee_currency,
        district=prof.district,
        service_area_text=prof.service_area_text,
        home_visit_radius_km=float(prof.home_visit_radius_km) if prof.home_visit_radius_km is not None else None,
        verification_status=prof.verification_status,
        verified_until=prof.verified_until,
        accepting_bookings=prof.is_bookable,
        regulators=sorted(
            {
                regs.get(lic.regulator_code, lic.regulator_code)
                for lic in licences
                if private or lic.reviewer_confirmed_at
            }
        ),
        licences=lic_out,
        affiliations=[
            s.ProfessionalAffiliationOut(facility_id=a.facility_id, facility_name=name, position=a.position)
            for a, name in affs
        ],
        **extra,
    )
    if private:
        quals = db.execute(select(Qualification).where(Qualification.professional_id == prof.id)).scalars().all()
        return s.ProfessionalPrivate(
            **data,
            legal_name=prof.legal_name,
            location=point_of(prof.base_location),
            qualifications=[
                s.QualificationOut(
                    id=q.id,
                    title=q.title,
                    institution=q.institution,
                    year_awarded=q.year_awarded,
                    has_evidence=q.evidence_file_id is not None,
                )
                for q in quals
            ],
        )
    return s.ProfessionalPublic(**data)


@router.get("/me", response_model=s.ProfessionalPrivate)
def my_profile(p: Principal = Depends(require_roles(Role.PROFESSIONAL)), db: Session = Depends(get_db)):
    return serialize(db, service.require_own_profile(db, p.id), private=True)


@router.patch("/me", response_model=s.ProfessionalPrivate)
def update_profile(
    body: s.ProfessionalUpdate, p: Principal = Depends(require_roles(Role.PROFESSIONAL)), db: Session = Depends(get_db)
):
    prof = service.require_own_profile(db, p.id)
    data = body.model_dump(exclude_unset=True)
    if "specialties" in data and data["specialties"] is not None:
        prof.specialties = service.validate_specialties(data.pop("specialties"))
    if "languages" in data and data["languages"] is not None:
        bad = set(data["languages"]) - LANGUAGE_CODES
        if bad:
            raise AppError("Unknown language code", code="invalid_language", details={"invalid": sorted(bad)})
        prof.languages = sorted(set(data.pop("languages")))
    if "consultation_types" in data and data["consultation_types"] is not None:
        allowed = {c.value for c in ConsultationType}
        bad = set(data["consultation_types"]) - allowed
        if bad:
            raise AppError("Unknown consultation type", code="invalid_consultation_type")
        prof.consultation_types = sorted(set(data.pop("consultation_types")))
    if "location" in data:
        loc = data.pop("location")
        prof.base_location = s.GeoPoint(**loc).wkt() if loc else None
    if data.get("accepting_bookings") and prof.verification_status != VerificationStatus.VERIFIED:
        raise AppError("Only verified professionals can accept bookings", code="not_verified")
    for k, v in data.items():
        setattr(prof, k, v)
    if "home_visit" in (prof.consultation_types or []) and not (prof.home_visit_radius_km and prof.base_location):
        raise AppError("Home visits require a base location and a travel radius", code="home_visit_incomplete")
    db.flush()
    return serialize(db, prof, private=True)


@router.post("/me/licences", response_model=s.LicenceOut, status_code=201)
def add_licence(
    regulator_code: str = Form(...),
    registration_number: str = Form(..., min_length=2, max_length=80),
    expires_on: date = Form(...),
    licence_number: str | None = Form(None, max_length=80),
    issued_on: date | None = Form(None),
    evidence: UploadFile = File(...),
    p: Principal = Depends(require_roles(Role.PROFESSIONAL)),
    db: Session = Depends(get_db),
):
    prof = service.require_own_profile(db, p.id)
    reg = db.get(Regulator, regulator_code)
    if reg is None or prof.category not in reg.categories:
        raise AppError("This regulator does not register your professional category", code="regulator_mismatch")
    if issued_on and issued_on > expires_on:
        raise AppError("Issue date must be before expiry date", code="invalid_dates")
    sf = save_file(db, p.id, "verification_evidence", evidence.filename or "licence", evidence.file.read())
    lic = Licence(
        professional_id=prof.id,
        regulator_code=regulator_code,
        registration_number=registration_number,
        licence_number=licence_number,
        issued_on=issued_on,
        expires_on=expires_on,
        evidence_file_id=sf.id,
    )
    db.add(lic)
    db.flush()
    return s.LicenceOut(
        id=lic.id,
        regulator_code=lic.regulator_code,
        registration_number=lic.registration_number,
        licence_number=lic.licence_number,
        issued_on=lic.issued_on,
        expires_on=lic.expires_on,
        has_evidence=True,
        reviewer_confirmed=False,
    )


@router.post("/me/qualifications", response_model=s.QualificationOut, status_code=201)
def add_qualification(
    title: str = Form(..., min_length=2, max_length=200),
    institution: str = Form(..., min_length=2, max_length=200),
    year_awarded: int | None = Form(None, ge=1950, le=2100),
    evidence: UploadFile = File(...),
    p: Principal = Depends(require_roles(Role.PROFESSIONAL)),
    db: Session = Depends(get_db),
):
    prof = service.require_own_profile(db, p.id)
    sf = save_file(db, p.id, "verification_evidence", evidence.filename or "qualification", evidence.file.read())
    q = Qualification(
        professional_id=prof.id, title=title, institution=institution, year_awarded=year_awarded, evidence_file_id=sf.id
    )
    db.add(q)
    db.flush()
    return s.QualificationOut(
        id=q.id, title=q.title, institution=q.institution, year_awarded=q.year_awarded, has_evidence=True
    )


@router.get("/{professional_id}", response_model=s.ProfessionalPublic)
def public_profile(professional_id: uuid.UUID, db: Session = Depends(get_db)):
    prof = service.get_profile(db, professional_id)
    if prof.verification_status != VerificationStatus.VERIFIED:
        raise NotFound("Professional not found")
    return serialize(db, prof)


@router.get("/{professional_id}/review", response_model=s.ProfessionalPrivate)
def review_profile(
    professional_id: uuid.UUID, p: Principal = Depends(require_roles(*OPS_ROLES)), db: Session = Depends(get_db)
):
    return serialize(db, service.get_profile(db, professional_id), private=True)


@ref_router.get("/professional-categories")
def categories(db: Session = Depends(get_db)):
    regs = db.execute(select(Regulator)).scalars().all()
    return [
        {
            "code": c,
            "label": service.CATEGORY_LABELS[c],
            "regulators": [r.code for r in regs if c in r.categories],
            "verification_available": c not in service.VERIFICATION_DISABLED_CATEGORIES,
        }
        for c in sorted(service.PROFESSIONAL_CATEGORIES)
    ]


@ref_router.get("/specialties")
def specialties():
    return sorted(service.SPECIALTIES)


@ref_router.get("/regulators")
def regulators(db: Session = Depends(get_db)):
    return [
        {
            "code": r.code,
            "name": r.name,
            "categories": r.categories,
            "website": r.website,
            "verification_method": r.verification_method,
            "research_confidence": r.research_confidence,
        }
        for r in db.execute(select(Regulator)).scalars()
    ]


@ref_router.get("/languages")
def languages():
    # "validated" reflects whether the interface/AI support has been checked with fluent speakers. Only English is.
    names = {
        "en": "English",
        "lg": "Luganda",
        "sw": "Swahili",
        "nyn": "Runyankole",
        "luo": "Luo",
        "xog": "Lusoga",
        "ach": "Acholi",
    }
    return [{"code": k, "name": v, "validated": k == "en"} for k, v in names.items()]
