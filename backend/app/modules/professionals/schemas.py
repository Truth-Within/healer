from __future__ import annotations

import uuid
from datetime import date

from pydantic import BaseModel, Field

from app.core.schemas import GeoPoint, ORMModel


class LicenceOut(ORMModel):
    id: uuid.UUID
    regulator_code: str
    registration_number: str
    licence_number: str | None
    issued_on: date | None
    expires_on: date
    has_evidence: bool
    reviewer_confirmed: bool


class QualificationOut(ORMModel):
    id: uuid.UUID
    title: str
    institution: str
    year_awarded: int | None
    has_evidence: bool


class ProfessionalAffiliationOut(BaseModel):
    facility_id: uuid.UUID
    facility_name: str
    position: str | None


class ProfessionalPublic(BaseModel):
    id: uuid.UUID
    display_name: str
    category: str
    category_label: str
    specialties: list[str]
    bio: str | None
    years_experience: int | None
    languages: list[str]
    consultation_types: list[str]
    fee_amount: int | None
    fee_currency: str
    district: str | None
    service_area_text: str | None
    home_visit_radius_km: float | None
    verification_status: str
    verified_until: date | None
    accepting_bookings: bool
    regulators: list[str]
    licences: list[LicenceOut]
    affiliations: list[ProfessionalAffiliationOut]
    distance_km: float | None = None
    next_available: str | None = None


class ProfessionalPrivate(ProfessionalPublic):
    legal_name: str
    location: GeoPoint | None
    qualifications: list[QualificationOut]


class ProfessionalUpdate(BaseModel):
    display_name: str | None = Field(default=None, min_length=2, max_length=200)
    specialties: list[str] | None = Field(default=None, max_length=10)
    bio: str | None = Field(default=None, max_length=2000)
    years_experience: int | None = Field(default=None, ge=0, le=70)
    languages: list[str] | None = Field(default=None, max_length=10)
    consultation_types: list[str] | None = None
    fee_amount: int | None = Field(default=None, ge=0, le=10_000_000)
    district: str | None = Field(default=None, max_length=100)
    service_area_text: str | None = Field(default=None, max_length=200)
    home_visit_radius_km: float | None = Field(default=None, ge=0, le=100)
    location: GeoPoint | None = None
    accepting_bookings: bool | None = None
