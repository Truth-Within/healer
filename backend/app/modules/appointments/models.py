from __future__ import annotations

import enum
import uuid
from datetime import datetime

from geoalchemy2 import Geography
from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, Integer, String, Text, func, text
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, Timestamped, UUIDPk
from app.core.types import check_in


class SlotStatus(enum.StrEnum):
    OPEN = "open"
    HELD = "held"  # an appointment request is pending professional response
    BOOKED = "booked"
    BLOCKED = "blocked"  # withdrawn by the professional


class AppointmentStatus(enum.StrEnum):
    REQUESTED = "requested"  # NOT a confirmed appointment
    CHANGE_PROPOSED = "change_proposed"
    CONFIRMED = "confirmed"
    DECLINED = "declined"
    CANCELLED = "cancelled"
    COMPLETED = "completed"
    NO_SHOW = "no_show"
    EXPIRED = "expired"


ACTIVE_APPOINTMENT_STATUSES = (
    AppointmentStatus.REQUESTED,
    AppointmentStatus.CHANGE_PROPOSED,
    AppointmentStatus.CONFIRMED,
)


class AppointmentSlot(UUIDPk, Timestamped, Base):
    __tablename__ = "appointment_slots"
    __table_args__ = (
        check_in("status", [s.value for s in SlotStatus]),
        CheckConstraint("ends_at > starts_at", name="slot_time_order"),
        Index("ix_slots_prof_start", "professional_id", "starts_at"),
        # An exclusion constraint preventing overlapping non-blocked slots per professional is added in the
        # migration (requires btree_gist).
    )

    professional_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("professional_profiles.id", ondelete="CASCADE"))
    facility_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("facilities.id"))
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    ends_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    consultation_types: Mapped[list[str]] = mapped_column(ARRAY(String(20)))
    status: Mapped[str] = mapped_column(String(20), server_default="open")


class Appointment(UUIDPk, Timestamped, Base):
    __tablename__ = "appointments"
    __table_args__ = (
        check_in("status", [s.value for s in AppointmentStatus]),
        check_in("consultation_type", ["in_person", "video", "audio", "home_visit", "facility"]),
        # Database-level double-booking guard: one active appointment per slot.
        Index(
            "uq_appointment_active_slot",
            "slot_id",
            unique=True,
            postgresql_where=text("status IN ('requested','change_proposed','confirmed')"),
        ),
        Index("uq_appointment_idempotency", "booked_by_user_id", "idempotency_key", unique=True),
        Index("ix_appointments_patient", "patient_id", "created_at"),
        Index("ix_appointments_professional", "professional_id", "status"),
    )

    patient_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("patient_profiles.id"))
    booked_by_user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    professional_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("professional_profiles.id"))
    slot_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("appointment_slots.id"))
    proposed_slot_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("appointment_slots.id"))
    facility_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("facilities.id"))
    consultation_type: Mapped[str] = mapped_column(String(20))
    status: Mapped[str] = mapped_column(String(20), server_default="requested")
    reason: Mapped[str | None] = mapped_column(String(1000))  # patient-supplied; not a clinical record
    fee_amount: Mapped[int | None] = mapped_column(Integer)
    fee_currency: Mapped[str] = mapped_column(String(3), server_default="UGX")
    home_visit_address: Mapped[str | None] = mapped_column(String(300))
    home_visit_location = mapped_column(Geography("POINT", srid=4326, spatial_index=False), nullable=True)
    meeting_link: Mapped[str | None] = mapped_column(String(500))  # supplied by the professional
    idempotency_key: Mapped[str] = mapped_column(String(80))
    responded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    response_note: Mapped[str | None] = mapped_column(String(500))
    cancelled_by_user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    cancellation_reason: Mapped[str | None] = mapped_column(String(500))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    reminder_sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_via: Mapped[str] = mapped_column(String(20), server_default="app")  # app | ai_assistant


class AppointmentEvent(UUIDPk, Base):
    __tablename__ = "appointment_events"

    appointment_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("appointments.id", ondelete="CASCADE"), index=True)
    actor_user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    from_status: Mapped[str | None] = mapped_column(String(20))
    to_status: Mapped[str] = mapped_column(String(20))
    note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class WaitlistEntry(UUIDPk, Timestamped, Base):
    __tablename__ = "waitlist_entries"
    __table_args__ = (
        check_in("status", ["waiting", "notified", "fulfilled", "cancelled"]),
        Index("ix_waitlist_prof", "professional_id", "status"),
    )

    patient_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("patient_profiles.id", ondelete="CASCADE"))
    requested_by_user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    professional_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("professional_profiles.id", ondelete="CASCADE"))
    earliest: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    latest: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(20), server_default="waiting")
    notified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
