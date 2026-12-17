from __future__ import annotations

import uuid
from datetime import date, datetime

from sqlalchemy import Date, DateTime, ForeignKey, Index, String, Text, func, text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, Timestamped, UUIDPk
from app.core.types import check_in
from app.modules.professionals.models import VerificationStatus


class VerificationCase(UUIDPk, Timestamped, Base):
    """One review of a professional or facility. A subject may have many cases over time (reverification)."""

    __tablename__ = "verification_cases"
    __table_args__ = (
        check_in("subject_type", ["professional", "facility"]),
        check_in("status", [s.value for s in VerificationStatus]),
        Index(
            "uq_verification_open_case",
            "subject_type",
            "subject_id",
            unique=True,
            postgresql_where=text("status IN ('submitted','pending_review','info_required')"),
        ),
    )

    subject_type: Mapped[str] = mapped_column(String(20))
    subject_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), index=True)
    status: Mapped[str] = mapped_column(String(20))
    reviewer_user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    decision_reason: Mapped[str | None] = mapped_column(Text)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    valid_until: Mapped[date | None] = mapped_column(Date)
    checks: Mapped[dict] = mapped_column(
        # reviewer checklist: identity, qualification, registration, licence_validity, scope, affiliation
        JSONB,
        server_default=text("'{}'::jsonb"),
    )


class VerificationEvent(UUIDPk, Base):
    __tablename__ = "verification_events"

    case_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("verification_cases.id", ondelete="CASCADE"), index=True)
    actor_user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    action: Mapped[str] = mapped_column(String(40))
    from_status: Mapped[str | None] = mapped_column(String(20))
    to_status: Mapped[str] = mapped_column(String(20))
    note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
