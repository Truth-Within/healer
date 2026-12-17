from __future__ import annotations

import enum
import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Index, String, func
from sqlalchemy.dialects.postgresql import ARRAY, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, UUIDPk
from app.core.types import check_in


class GranteeType(enum.StrEnum):
    PROFESSIONAL = "professional"
    FACILITY = "facility"
    AI_ASSISTANT = "ai_assistant"  # permission for Healer AI to read specific record data for the patient


CONSENT_SCOPES = ("documents", "clinical_notes", "profile", "appointment_history")


class ConsentRecord(UUIDPk, Base):
    """What a patient authorised: who, purpose, scope, duration, and revocation."""

    __tablename__ = "consent_records"
    __table_args__ = (
        check_in("grantee_type", [g.value for g in GranteeType]),
        Index("ix_consent_lookup", "patient_id", "grantee_type", "grantee_id"),
    )

    patient_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("patient_profiles.id", ondelete="CASCADE"))
    grantee_type: Mapped[str] = mapped_column(String(20))
    grantee_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))  # null for ai_assistant
    purpose: Mapped[str] = mapped_column(String(200))
    scopes: Mapped[list[str]] = mapped_column(ARRAY(String(30)))
    granted_by_user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    granted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_by_user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
