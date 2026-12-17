from __future__ import annotations

import enum
import uuid
from datetime import date, datetime

from geoalchemy2 import Geography
from sqlalchemy import Boolean, Date, DateTime, ForeignKey, Index, Integer, String, Text, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, Timestamped, UUIDPk
from app.core.types import check_in
from app.modules.professionals.models import VerificationStatus


class FacilityCategory(enum.StrEnum):
    HOSPITAL = "hospital"
    CLINIC = "clinic"
    LABORATORY = "laboratory"
    DIAGNOSTIC_CENTRE = "diagnostic_centre"
    HEALTH_CENTRE = "health_centre"
    # Pharmacies are intentionally excluded until their NDA/Pharmacy Board requirements are researched.


class Facility(UUIDPk, Timestamped, Base):
    __tablename__ = "facilities"
    __table_args__ = (
        check_in("category", [c.value for c in FacilityCategory]),
        check_in("verification_status", [s.value for s in VerificationStatus]),
        Index("ix_facility_location", "location", postgresql_using="gist"),
    )

    name: Mapped[str] = mapped_column(String(200))
    legal_name: Mapped[str] = mapped_column(String(200))
    category: Mapped[str] = mapped_column(String(30))
    licence_number: Mapped[str | None] = mapped_column(String(80))
    licensing_body: Mapped[str | None] = mapped_column(String(120))
    licence_expires_on: Mapped[date | None] = mapped_column(Date)
    address: Mapped[str] = mapped_column(String(300))
    district: Mapped[str | None] = mapped_column(String(100))
    location = mapped_column(Geography("POINT", srid=4326, spatial_index=False), nullable=True)
    phone: Mapped[str | None] = mapped_column(String(20))
    email: Mapped[str | None] = mapped_column(String(200))
    operating_hours: Mapped[dict] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    description: Mapped[str | None] = mapped_column(Text)
    verification_status: Mapped[str] = mapped_column(String(20), server_default="draft", index=True)
    verified_until: Mapped[date | None] = mapped_column(Date)
    created_by_user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))


class FacilityService(UUIDPk, Timestamped, Base):
    __tablename__ = "facility_services"

    facility_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("facilities.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(200))
    department: Mapped[str | None] = mapped_column(String(120))
    description: Mapped[str | None] = mapped_column(Text)
    price_amount: Mapped[int | None] = mapped_column(Integer)
    price_currency: Mapped[str] = mapped_column(String(3), server_default="UGX")
    is_available: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))


class FacilityMember(Base):
    __tablename__ = "facility_members"
    __table_args__ = (check_in("member_role", ["facility_admin", "facility_staff"]),)

    facility_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("facilities.id", ondelete="CASCADE"), primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    member_role: Mapped[str] = mapped_column(String(20))
    added_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("now()"))


class FacilityAffiliation(UUIDPk, Timestamped, Base):
    """A professional's affiliation; active only when both the facility and the professional confirm."""

    __tablename__ = "facility_affiliations"
    __table_args__ = (
        Index("uq_affiliation", "facility_id", "professional_id", unique=True),
    )

    facility_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("facilities.id", ondelete="CASCADE"))
    professional_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("professional_profiles.id", ondelete="CASCADE"))
    facility_confirmed: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    professional_confirmed: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    position: Mapped[str | None] = mapped_column(String(120))

    @property
    def is_active(self) -> bool:
        return self.facility_confirmed and self.professional_confirmed and self.ended_at is None

