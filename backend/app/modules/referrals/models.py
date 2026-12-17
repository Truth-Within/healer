from __future__ import annotations

import uuid

from sqlalchemy import CheckConstraint, ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, Timestamped, UUIDPk
from app.core.types import check_in


class Referral(UUIDPk, Timestamped, Base):
    __tablename__ = "referrals"
    __table_args__ = (
        check_in("status", ["sent", "accepted", "declined", "completed", "cancelled"]),
        CheckConstraint("to_professional_id IS NOT NULL OR to_facility_id IS NOT NULL", name="has_target"),
    )

    patient_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("patient_profiles.id"), index=True)
    from_professional_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("professional_profiles.id"), index=True)
    to_professional_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("professional_profiles.id"), index=True)
    to_facility_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("facilities.id"), index=True)
    source_appointment_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("appointments.id"))
    reason: Mapped[str] = mapped_column(Text)
    urgency: Mapped[str] = mapped_column(String(20), server_default="routine")
    status: Mapped[str] = mapped_column(String(20), server_default="sent")
    response_note: Mapped[str | None] = mapped_column(String(500))
