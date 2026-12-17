from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Index, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, Timestamped, UUIDPk
from app.core.types import check_in


class Incident(UUIDPk, Timestamped, Base):
    __tablename__ = "incidents"
    __table_args__ = (
        check_in("kind", ["clinical_safety", "privacy", "security", "operational", "ai_safety", "fraud"]),
        check_in("severity", ["low", "medium", "high", "critical"]),
        check_in("status", ["open", "investigating", "resolved", "closed"]),
        Index("ix_incidents_status", "status", "severity"),
    )

    kind: Mapped[str] = mapped_column(String(30))
    severity: Mapped[str] = mapped_column(String(10))
    title: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20), server_default="open")
    reported_by_user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    assigned_to_user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    related_resource: Mapped[str | None] = mapped_column(String(100))
    resolution: Mapped[str | None] = mapped_column(Text)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class SupportTicket(UUIDPk, Timestamped, Base):
    __tablename__ = "support_tickets"
    __table_args__ = (
        check_in("category", ["general", "booking_dispute", "payment", "account", "data_request", "verification"]),
        check_in("status", ["open", "in_progress", "waiting_on_user", "resolved", "closed"]),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), index=True)
    category: Mapped[str] = mapped_column(String(30))
    subject: Mapped[str] = mapped_column(String(200))
    body: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20), server_default="open")
    assigned_to_user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    related_appointment_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("appointments.id"))
    resolution: Mapped[str | None] = mapped_column(Text)
