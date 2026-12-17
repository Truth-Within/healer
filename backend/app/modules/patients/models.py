from __future__ import annotations

import uuid
from datetime import date

from geoalchemy2 import Geography
from sqlalchemy import Boolean, Date, ForeignKey, Index, String, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, Timestamped, UUIDPk


class PatientProfile(UUIDPk, Timestamped, Base):
    """A person who receives care. `user_id` is null for dependants without their own account
    (e.g. a young child), who are managed through a guardian CareRelationship."""

    __tablename__ = "patient_profiles"

    user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), unique=True)
    created_by_user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    full_name: Mapped[str] = mapped_column(String(200))
    date_of_birth: Mapped[date | None] = mapped_column(Date)
    sex: Mapped[str | None] = mapped_column(String(20))  # optional; collected only where clinically justified
    phone: Mapped[str | None] = mapped_column(String(20))
    preferred_language: Mapped[str] = mapped_column(String(10), server_default="en")
    district: Mapped[str | None] = mapped_column(String(100))
    emergency_contact_name: Mapped[str | None] = mapped_column(String(200))
    emergency_contact_phone: Mapped[str | None] = mapped_column(String(20))
    accessibility_needs: Mapped[dict] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))


class SavedAddress(UUIDPk, Timestamped, Base):
    __tablename__ = "saved_addresses"
    __table_args__ = (Index("ix_addresses_location", "location", postgresql_using="gist"),)

    patient_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("patient_profiles.id", ondelete="CASCADE"), index=True)
    label: Mapped[str] = mapped_column(String(60))
    address_text: Mapped[str] = mapped_column(String(300))
    location = mapped_column(Geography("POINT", srid=4326, spatial_index=False), nullable=True)
    is_default: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
