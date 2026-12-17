from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Index, Integer, String, func, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, Timestamped, UUIDPk
from app.core.types import check_in

PAYMENT_STATUSES = ("initiated", "pending", "succeeded", "failed", "cancelled", "refunded", "partially_refunded")


class Payment(UUIDPk, Timestamped, Base):
    """A payment attempt. Payment status is independent of appointment acceptance."""

    __tablename__ = "payments"
    __table_args__ = (
        check_in("status", PAYMENT_STATUSES),
        check_in("environment", ["sandbox", "live"]),
        Index("uq_payment_idempotency", "payer_user_id", "idempotency_key", unique=True),
        Index("uq_payment_provider_ref", "provider", "provider_reference", unique=True),
    )

    appointment_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("appointments.id"), index=True)
    payer_user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    amount: Mapped[int] = mapped_column(Integer)
    currency: Mapped[str] = mapped_column(String(3))
    method: Mapped[str] = mapped_column(String(30))  # mtn_momo | airtel_money | card | bank | sandbox
    provider: Mapped[str] = mapped_column(String(30))
    environment: Mapped[str] = mapped_column(String(10))
    status: Mapped[str] = mapped_column(String(20), server_default="initiated")
    provider_reference: Mapped[str] = mapped_column(String(100))
    idempotency_key: Mapped[str] = mapped_column(String(80))
    payer_phone: Mapped[str | None] = mapped_column(String(20))
    failure_reason: Mapped[str | None] = mapped_column(String(300))
    refunded_amount: Mapped[int] = mapped_column(Integer, server_default="0")
    reconciled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class PaymentEvent(UUIDPk, Base):
    """Every provider callback, stored once (unique per provider event id) for idempotency and reconciliation."""

    __tablename__ = "payment_events"
    __table_args__ = (Index("uq_payment_event", "provider", "provider_event_id", unique=True),)

    payment_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("payments.id"), index=True)
    provider: Mapped[str] = mapped_column(String(30))
    provider_event_id: Mapped[str] = mapped_column(String(100))
    event_type: Mapped[str] = mapped_column(String(40))
    signature_valid: Mapped[bool] = mapped_column(Boolean)
    payload: Mapped[dict] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Refund(UUIDPk, Timestamped, Base):
    __tablename__ = "refunds"
    __table_args__ = (check_in("status", ["requested", "approved", "processed", "rejected"]),)

    payment_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("payments.id"), index=True)
    amount: Mapped[int] = mapped_column(Integer)
    reason: Mapped[str] = mapped_column(String(300))
    status: Mapped[str] = mapped_column(String(20), server_default="requested")
    requested_by_user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    decided_by_user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
