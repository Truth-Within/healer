from __future__ import annotations

import uuid

from sqlalchemy import any_, select
from sqlalchemy.orm import Session

from app.core.errors import AppError, Forbidden, NotFound
from app.modules.professionals.models import ProfessionalProfile, Regulator

PROFESSIONAL_CATEGORIES = {
    "medical_doctor",
    "dentist",
    "nurse",
    "midwife",
    "clinical_officer",
    "laboratory_professional",
    "radiographer",
    "physiotherapist",
    "occupational_therapist",
    "anaesthetic_officer",
    "optometrist",
    "pharmacist",
}
# Categories whose regulator mapping is not yet confirmed cannot be verified (see regulatory research).
VERIFICATION_DISABLED_CATEGORIES = {"pharmacist"}

CATEGORY_LABELS = {
    "medical_doctor": "Medical doctor",
    "dentist": "Dentist",
    "nurse": "Nurse",
    "midwife": "Midwife",
    "clinical_officer": "Clinical officer",
    "laboratory_professional": "Laboratory professional",
    "radiographer": "Radiographer",
    "physiotherapist": "Physiotherapist",
    "occupational_therapist": "Occupational therapist",
    "anaesthetic_officer": "Anaesthetic officer",
    "optometrist": "Optometrist",
    "pharmacist": "Pharmacist",
}

SPECIALTIES = {
    "general_practice",
    "family_medicine",
    "internal_medicine",
    "paediatrics",
    "obstetrics_gynaecology",
    "general_surgery",
    "orthopaedics",
    "ophthalmology",
    "ent",
    "dermatology",
    "psychiatry",
    "cardiology",
    "neurology",
    "urology",
    "oncology",
    "dentistry",
    "orthodontics",
    "physiotherapy",
    "nursing_care",
    "midwifery",
    "laboratory_diagnostics",
    "radiology",
    "optometry",
    "nutrition",
    "public_health",
}


def get_profile(db: Session, professional_id: uuid.UUID) -> ProfessionalProfile:
    prof = db.get(ProfessionalProfile, professional_id)
    if prof is None:
        raise NotFound("Professional not found")
    return prof


def require_own_profile(db: Session, user_id: uuid.UUID) -> ProfessionalProfile:
    prof = db.execute(select(ProfessionalProfile).where(ProfessionalProfile.user_id == user_id)).scalar_one_or_none()
    if prof is None:
        raise Forbidden("A professional profile is required")
    return prof


def regulator_for_category(db: Session, category: str) -> list[Regulator]:
    return list(db.execute(select(Regulator).where(category == any_(Regulator.categories))).scalars())


def validate_specialties(values: list[str]) -> list[str]:
    bad = [v for v in values if v not in SPECIALTIES]
    if bad:
        raise AppError("Unknown specialty", code="invalid_specialty", details={"invalid": bad})
    return sorted(set(values))
