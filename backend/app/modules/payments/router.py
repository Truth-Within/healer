"""Payments. Amounts come from the appointment's recorded fee, never from the client.

A successful payment does not confirm an appointment: acceptance is the professional's decision and is tracked
separately. Final payment status only changes through a provider webhook with a valid signature; every webhook
event is stored once (idempotent) for reconciliation.
"""

from __future__ import annotations

import json
import secrets
import uuid
from datetime import datetime, timedelta
from typing import Literal

from fastapi import APIRouter, Depends, Header, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.db import get_db, session_factory, utcnow
from app.core.deps import Principal, get_principal, require_roles
from app.core.errors import AppError, Conflict, NotFound, Unauthorized
from app.core.ratelimit import enforce
from app.core.schemas import ORMModel
from app.core.security import hmac_sha256_hex
from app.modules.appointments import service as appts
from app.modules.appointments.models import ACTIVE_APPOINTMENT_STATUSES, Appointment
from app.modules.audit.service import record
from app.modules.identity.models import Role
from app.modules.notifications.service import notify
from app.modules.payments.models import Payment, PaymentEvent, Refund
from app.modules.payments.providers import get_provider

router = APIRouter(prefix="/payments", tags=["payments"])
ops_router = APIRouter(prefix="/ops/payments", tags=["payments"])

OPS = (Role.OPS_ADMIN, Role.OPS_SUPPORT)


class PaymentIn(BaseModel):
    appointment_id: uuid.UUID
    method: Literal["sandbox", "mtn_momo", "airtel_money", "card"]
    payer_phone: str | None = Field(default=None, max_length=20)


class PaymentOut(ORMModel):
    id: uuid.UUID
    appointment_id: uuid.UUID | None
    amount: int
    currency: str
    method: str
    provider: str
    environment: str
    status: str
    provider_reference: str
    failure_reason: str | None
    refunded_amount: int
    created_at: datetime


@router.post("", response_model=PaymentOut, status_code=201)
def create_payment(
    body: PaymentIn,
    idempotency_key: str = Header(..., alias="Idempotency-Key", min_length=8, max_length=80),
    p: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> Payment:
    enforce(f"pay:{p.id}", 20, 3600)
    existing = db.execute(
        select(Payment).where(Payment.payer_user_id == p.id, Payment.idempotency_key == idempotency_key)
    ).scalar_one_or_none()
    if existing:
        if existing.appointment_id != body.appointment_id:
            raise Conflict("Idempotency key was already used for a different payment", code="idempotency_mismatch")
        return existing
    appt = db.get(Appointment, body.appointment_id, with_for_update=True)
    if appt is None or not appts.is_patient_side(db, p.user, appt):
        raise NotFound("Appointment not found")
    if appt.status not in ACTIVE_APPOINTMENT_STATUSES:
        raise AppError("This appointment can no longer be paid for", code="invalid_state")
    if not appt.fee_amount:
        raise AppError("This appointment has no listed fee", code="no_fee")
    paid = db.execute(
        select(Payment.id).where(Payment.appointment_id == appt.id, Payment.status.in_(["pending", "succeeded"]))
    ).first()
    if paid:
        raise Conflict("A payment for this appointment is already in progress or complete", code="already_paid")
    provider = get_provider(body.method)
    charge = provider.create_charge(appt.fee_amount, appt.fee_currency, body.payer_phone, idempotency_key)
    pay = Payment(
        appointment_id=appt.id,
        payer_user_id=p.id,
        amount=appt.fee_amount,
        currency=appt.fee_currency,
        method=body.method,
        provider=provider.name,
        environment=provider.environment,
        status=charge.status,
        provider_reference=charge.provider_reference,
        idempotency_key=idempotency_key,
        payer_phone=body.payer_phone,
    )
    db.add(pay)
    db.flush()
    record(
        db,
        "payment.initiated",
        "payment",
        pay.id,
        actor_id=p.id,
        patient_id=appt.patient_id,
        details={"provider": provider.name, "environment": provider.environment, "amount": pay.amount},
        ip=p.ip,
    )
    return pay


@router.get("", response_model=list[PaymentOut])
def my_payments(p: Principal = Depends(get_principal), db: Session = Depends(get_db)) -> list[Payment]:
    return list(
        db.execute(
            select(Payment).where(Payment.payer_user_id == p.id).order_by(Payment.created_at.desc()).limit(100)
        ).scalars()
    )


def _own_payment(db: Session, p: Principal, payment_id: uuid.UUID) -> Payment:
    pay = db.get(Payment, payment_id)
    if pay is None or (pay.payer_user_id != p.id and not p.has(*OPS)):
        raise NotFound("Payment not found")
    return pay


@router.get("/{payment_id}", response_model=PaymentOut)
def get_payment(payment_id: uuid.UUID, p: Principal = Depends(get_principal), db: Session = Depends(get_db)):
    return _own_payment(db, p, payment_id)


# --- webhooks ---------------------------------------------------------------------------------------------

FINAL = {"succeeded", "failed", "cancelled"}


def process_event(db: Session, provider_name: str, payload: dict, signature_valid: bool) -> str:
    """Apply one provider event. Returns 'applied', 'duplicate' or 'ignored'."""
    event_id = str(payload.get("event_id") or "")[:100]
    ref = str(payload.get("provider_reference") or "")
    status = payload.get("status")
    if not event_id or not ref:
        raise AppError("Malformed event", code="malformed_event")
    pay = db.execute(
        select(Payment).where(Payment.provider == provider_name, Payment.provider_reference == ref).with_for_update()
    ).scalar_one_or_none()
    try:
        with db.begin_nested():
            db.add(
                PaymentEvent(
                    payment_id=pay.id if pay else None,
                    provider=provider_name,
                    provider_event_id=event_id,
                    event_type=str(status)[:40],
                    signature_valid=signature_valid,
                    payload=payload,
                )
            )
    except IntegrityError:
        return "duplicate"
    if pay is None or status not in FINAL or pay.status != "pending":
        return "ignored"
    pay.status = status
    pay.failure_reason = (payload.get("reason") or None) if status != "succeeded" else None
    record(db, f"payment.{status}", "payment", pay.id, actor_type="system", details={"event_id": event_id})
    if status == "succeeded":
        msg = (
            "Your payment was received. Payment does not confirm the appointment; the professional still needs "
            "to accept it if they have not already."
        )
        if pay.environment == "sandbox":
            msg = "SANDBOX TEST: no real money moved. " + msg
        notify(db, pay.payer_user_id, "payment.succeeded", "Payment received", msg, {"payment_id": str(pay.id)})
    else:
        notify(
            db,
            pay.payer_user_id,
            "payment.failed",
            "Payment not completed",
            "Your payment did not go through. You have not been charged by HEALER.",
            {"payment_id": str(pay.id)},
        )
    return "applied"


@router.post("/webhooks/{provider_name}")
async def webhook(
    provider_name: str,
    request: Request,
    x_healer_signature: str | None = Header(None, alias="X-Healer-Signature"),
    db: Session = Depends(get_db),
) -> dict:
    body = await request.body()
    provider = get_provider(provider_name)
    if not provider.verify_webhook(body, x_healer_signature):
        s = session_factory()()
        try:
            s.add(
                PaymentEvent(
                    provider=provider_name,
                    provider_event_id=f"rejected-{secrets.token_hex(8)}",
                    event_type="invalid_signature",
                    signature_valid=False,
                    payload={},
                )
            )
            s.commit()
        finally:
            s.close()
        raise Unauthorized("Invalid webhook signature")
    try:
        payload = json.loads(body)
    except ValueError as exc:
        raise AppError("Malformed event", code="malformed_event") from exc
    return {"result": process_event(db, provider.name, payload, True)}


class SimulateIn(BaseModel):
    outcome: Literal["succeeded", "failed"]


@router.post("/{payment_id}/sandbox/simulate")
def simulate_sandbox(
    payment_id: uuid.UUID, body: SimulateIn, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> dict:
    """Development helper: emit a correctly signed sandbox webhook. Unavailable in production."""
    if get_settings().environment == "production":
        raise NotFound("Not found")
    pay = _own_payment(db, p, payment_id)
    if pay.environment != "sandbox":
        raise AppError("Only sandbox payments can be simulated", code="not_sandbox")
    payload = {
        "event_id": f"evt_{secrets.token_hex(8)}",
        "provider_reference": pay.provider_reference,
        "status": body.outcome,
        "reason": "Simulated failure" if body.outcome == "failed" else None,
    }
    raw = json.dumps(payload).encode()
    sig = hmac_sha256_hex(get_settings().sandbox_webhook_secret, raw)
    assert get_provider("sandbox").verify_webhook(raw, sig)
    return {"result": process_event(db, "sandbox", payload, True), "event": payload}


# --- refunds ----------------------------------------------------------------------------------------------


class RefundIn(BaseModel):
    amount: int = Field(gt=0)
    reason: str = Field(min_length=3, max_length=300)


class RefundOut(ORMModel):
    id: uuid.UUID
    payment_id: uuid.UUID
    amount: int
    reason: str
    status: str
    created_at: datetime


@router.post("/{payment_id}/refunds", response_model=RefundOut, status_code=201)
def request_refund(
    payment_id: uuid.UUID, body: RefundIn, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> Refund:
    pay = _own_payment(db, p, payment_id)
    if pay.status not in ("succeeded", "partially_refunded"):
        raise AppError("Only completed payments can be refunded", code="invalid_state")
    if body.amount > pay.amount - pay.refunded_amount:
        raise AppError("Refund exceeds the remaining paid amount", code="refund_too_large")
    r = Refund(payment_id=pay.id, amount=body.amount, reason=body.reason, requested_by_user_id=p.id)
    db.add(r)
    db.flush()
    record(db, "payment.refund_requested", "refund", r.id, actor_id=p.id, details={"amount": body.amount})
    return r


class RefundDecision(BaseModel):
    approve: bool


@ops_router.post("/refunds/{refund_id}/decide", response_model=RefundOut)
def decide_refund(
    refund_id: uuid.UUID,
    body: RefundDecision,
    p: Principal = Depends(require_roles(Role.OPS_ADMIN)),
    db: Session = Depends(get_db),
) -> Refund:
    r = db.get(Refund, refund_id, with_for_update=True)
    if r is None:
        raise NotFound("Refund not found")
    if r.status != "requested":
        raise Conflict("Refund already decided", code="already_decided")
    pay = db.get(Payment, r.payment_id, with_for_update=True)
    assert pay is not None
    r.decided_by_user_id = p.id
    if not body.approve:
        r.status = "rejected"
    else:
        if r.amount > pay.amount - pay.refunded_amount:
            raise AppError("Refund exceeds the remaining paid amount", code="refund_too_large")
        get_provider(pay.provider).refund(pay.provider_reference, r.amount)
        r.status = "processed"
        pay.refunded_amount += r.amount
        pay.status = "refunded" if pay.refunded_amount >= pay.amount else "partially_refunded"
        notify(
            db,
            pay.payer_user_id,
            "payment.refunded",
            "Refund processed",
            ("SANDBOX TEST: no real money moved. " if pay.environment == "sandbox" else "")
            + f"A refund of {pay.currency} {r.amount:,} was processed.",
            {"payment_id": str(pay.id)},
        )
    record(db, f"payment.refund_{r.status}", "refund", r.id, actor_id=p.id, details={"amount": r.amount})
    return r


@ops_router.get("/refunds", response_model=list[RefundOut])
def list_refunds(
    status: str = "requested", _: Principal = Depends(require_roles(*OPS)), db: Session = Depends(get_db)
) -> list[Refund]:
    return list(db.execute(select(Refund).where(Refund.status == status).order_by(Refund.created_at)).scalars())


@ops_router.get("/reconciliation")
def reconciliation(
    stale_minutes: int = Query(30, ge=5, le=1440),
    _: Principal = Depends(require_roles(*OPS)),
    db: Session = Depends(get_db),
) -> dict:
    """Payments needing attention: stuck pending, completed but unreconciled, and invalid webhook attempts."""
    cutoff = utcnow() - timedelta(minutes=stale_minutes)
    stale = db.execute(select(Payment).where(Payment.status == "pending", Payment.created_at < cutoff)).scalars()
    unreconciled = db.execute(
        select(Payment).where(
            Payment.status.in_(["succeeded", "refunded", "partially_refunded"]), Payment.reconciled_at.is_(None)
        )
    ).scalars()
    invalid = db.execute(
        select(PaymentEvent)
        .where(PaymentEvent.signature_valid.is_(False))
        .order_by(PaymentEvent.received_at.desc())
        .limit(50)
    ).scalars()
    return {
        "stale_pending": [PaymentOut.model_validate(x).model_dump(mode="json") for x in stale],
        "unreconciled": [PaymentOut.model_validate(x).model_dump(mode="json") for x in unreconciled],
        "invalid_webhooks": [{"provider": e.provider, "received_at": e.received_at.isoformat()} for e in invalid],
    }


@ops_router.post("/{payment_id}/reconcile", response_model=PaymentOut)
def mark_reconciled(
    payment_id: uuid.UUID, p: Principal = Depends(require_roles(Role.OPS_ADMIN)), db: Session = Depends(get_db)
) -> Payment:
    pay = db.get(Payment, payment_id)
    if pay is None:
        raise NotFound("Payment not found")
    pay.reconciled_at = utcnow()
    record(db, "payment.reconciled", "payment", pay.id, actor_id=p.id)
    return pay
