from __future__ import annotations

import enum
import uuid
from datetime import date, datetime

from geoalchemy2 import Geography
from sqlalchemy import Boolean, Date, DateTime, ForeignKey, Index, Integer, Numeric, String, Text, text
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, Timestamped, UUIDPk
from app.core.types import check_in


class VerificationStatus(enum.StrEnum):
    DRAFT = "draft"  # registered, nothing submitted yet
    SUBMITTED = "submitted"
    PENDING_REVIEW = "pending_review"
    INFO_REQUIRED = "info_required"
    VERIFIED = "verified"
    EXPIRED = "expired"
    SUSPENDED = "suspended"
    REJECTED = "rejected"
    REVOKED = "revoked"


class ConsultationType(enum.StrEnum):
    IN_PERSON = "in_person"
    VIDEO = "video"
    AUDIO = "audio"
    HOME_VISIT = "home_visit"
    FACILITY = "facility"


class Regulator(Base):
    """Statutory body that registers/licenses a professional category. Seeded from regulatory research."""

    __tablename__ = "regulators"

    code: Mapped[str] = mapped_column(String(20), primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    categories: Mapped[list[str]] = mapped_column(ARRAY(String(40)))
    website: Mapped[str | None] = mapped_column(String(200))
    verification_method: Mapped[str] = mapped_column(Text)
    research_confidence: Mapped[str] = mapped_column(String(20))  # high | medium | low


class ProfessionalProfile(UUIDPk, Timestamped, Base):
    __tablename__ = "professional_profiles"
    __table_args__ = (
        check_in("verification_status", [s.value for s in VerificationStatus]),
        Index("ix_prof_location", "base_location", postgresql_using="gist"),
        Index("ix_prof_specialties", "specialties", postgresql_using="gin"),
        Index("ix_prof_languages", "languages", postgresql_using="gin"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), unique=True)
    legal_name: Mapped[str] = mapped_column(String(200))
    display_name: Mapped[str] = mapped_column(String(200))
    category: Mapped[str] = mapped_column(String(40), index=True)
    specialties: Mapped[list[str]] = mapped_column(ARRAY(String(60)), server_default="{}")
    bio: Mapped[str | None] = mapped_column(Text)
    years_experience: Mapped[int | None] = mapped_column(Integer)
    languages: Mapped[list[str]] = mapped_column(ARRAY(String(10)), server_default="{en}")
    consultation_types: Mapped[list[str]] = mapped_column(ARRAY(String(20)), server_default="{}")
    fee_amount: Mapped[int | None] = mapped_column(Integer)  # whole currency units (UGX has no minor unit)
    fee_currency: Mapped[str] = mapped_column(String(3), server_default="UGX")
    home_visit_radius_km: Mapped[float | None] = mapped_column(Numeric(6, 2))
    base_location = mapped_column(Geography("POINT", srid=4326, spatial_index=False), nullable=True)
    service_area_text: Mapped[str | None] = mapped_column(String(200))
    district: Mapped[str | None] = mapped_column(String(100))
    verification_status: Mapped[str] = mapped_column(String(20), server_default="draft", index=True)
    verified_until: Mapped[date | None] = mapped_column(Date)
    accepting_bookings: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))

    @property
    def is_bookable(self) -> bool:
        return self.verification_status == VerificationStatus.VERIFIED and self.accepting_bookings


class Qualification(UUIDPk, Timestamped, Base):
    __tablename__ = "professional_qualifications"

    professional_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("professional_profiles.id", ondelete="CASCADE"), index=True
    )
    title: Mapped[str] = mapped_column(String(200))
    institution: Mapped[str] = mapped_column(String(200))
    year_awarded: Mapped[int | None] = mapped_column(Integer)
    evidence_file_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("stored_files.id"))


class Licence(UUIDPk, Timestamped, Base):
    __tablename__ = "professional_licences"
    __table_args__ = (Index("ix_licence_expiry", "expires_on"),)

    professional_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("professional_profiles.id", ondelete="CASCADE"), index=True
    )
    regulator_code: Mapped[str] = mapped_column(ForeignKey("regulators.code"))
    registration_number: Mapped[str] = mapped_column(String(80))
    licence_number: Mapped[str | None] = mapped_column(String(80))
    issued_on: Mapped[date | None] = mapped_column(Date)
    expires_on: Mapped[date] = mapped_column(Date)
    evidence_file_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("stored_files.id"))
    reviewer_confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
