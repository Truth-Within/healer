"""Healer Operations: support tickets (incl. booking disputes and data requests), incidents, audit search,
analytics, and account/role administration. Every administrative change is audited."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta
from typing import Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.db import get_db, utcnow
from app.core.deps import Principal, get_principal, require_roles
from app.core.errors import AppError, NotFound
from app.core.schemas import ORMModel, Page
from app.modules.appointments.models import Appointment
from app.modules.audit.models import AuditEvent
from app.modules.audit.service import record
from app.modules.facilities.models import Facility
from app.modules.identity.models import OPS_ROLES, Role, User, UserStatus
from app.modules.identity.service import grant_role, revoke_all_sessions
from app.modules.notifications.service import notify
from app.modules.ops.models import Incident, SupportTicket
from app.modules.payments.models import Payment
from app.modules.professionals.models import ProfessionalProfile
from app.modules.verification.models import VerificationCase

router = APIRouter(tags=["operations"])

ANY_OPS = tuple(OPS_ROLES)
SUPPORT = (Role.OPS_SUPPORT, Role.OPS_ADMIN)

# --- support tickets ----------------------------------------------------------------------------------------


class TicketIn(BaseModel):
    category: Literal["general", "booking_dispute", "payment", "account", "data_request", "verification"]
    subject: str = Field(min_length=3, max_length=200)
    body: str = Field(min_length=3, max_length=5000)
    related_appointment_id: uuid.UUID | None = None


class TicketOut(ORMModel):
    id: uuid.UUID
    user_id: uuid.UUID
    category: str
    subject: str
    body: str
    status: str
    assigned_to_user_id: uuid.UUID | None
    related_appointment_id: uuid.UUID | None
    resolution: str | None
    created_at: datetime


@router.post("/support/tickets", response_model=TicketOut, status_code=201)
def open_ticket(body: TicketIn, p: Principal = Depends(get_principal), db: Session = Depends(get_db)):
    if body.related_appointment_id:
        from app.modules.appointments.service import assert_participant

        appt = db.get(Appointment, body.related_appointment_id)
        if appt is None:
            raise NotFound("Appointment not found")
        assert_participant(db, p.user, appt)
    t = SupportTicket(user_id=p.id, **body.model_dump())
    db.add(t)
    db.flush()
    record(db, "support.ticket_opened", "support_ticket", t.id, actor_id=p.id, details={"category": t.category})
    return t


@router.get("/support/tickets", response_model=list[TicketOut])
def my_tickets(p: Principal = Depends(get_principal), db: Session = Depends(get_db)):
    return list(
        db.execute(
            select(SupportTicket).where(SupportTicket.user_id == p.id).order_by(SupportTicket.created_at.desc())
        ).scalars()
    )


@router.get("/ops/support/tickets", response_model=Page[TicketOut])
def ops_tickets(
    status: str | None = "open",
    category: str | None = None,
    limit: int = Query(50, le=200),
    offset: int = 0,
    _: Principal = Depends(require_roles(*SUPPORT)),
    db: Session = Depends(get_db),
):
    q = select(SupportTicket)
    if status:
        q = q.where(SupportTicket.status == status)
    if category:
        q = q.where(SupportTicket.category == category)
    total = db.execute(select(func.count()).select_from(q.subquery())).scalar_one()
    items = db.execute(q.order_by(SupportTicket.created_at).limit(limit).offset(offset)).scalars().all()
    return {"items": items, "total": total, "limit": limit, "offset": offset}


class TicketUpdate(BaseModel):
    status: Literal["open", "in_progress", "waiting_on_user", "resolved", "closed"] | None = None
    assign_to_me: bool = False
    resolution: str | None = Field(default=None, max_length=5000)


@router.patch("/ops/support/tickets/{ticket_id}", response_model=TicketOut)
def update_ticket(
    ticket_id: uuid.UUID,
    body: TicketUpdate,
    p: Principal = Depends(require_roles(*SUPPORT)),
    db: Session = Depends(get_db),
):
    t = db.get(SupportTicket, ticket_id, with_for_update=True)
    if t is None:
        raise NotFound("Ticket not found")
    if body.assign_to_me:
        t.assigned_to_user_id = p.id
    if body.resolution is not None:
        t.resolution = body.resolution
    if body.status:
        if body.status == "resolved" and not (t.resolution or "").strip():
            raise AppError("Add a resolution before resolving", code="resolution_required")
        t.status = body.status
        notify(
            db,
            t.user_id,
            "support.ticket_updated",
            "Support request updated",
            f'Your request "{t.subject[:60]}" is now {body.status.replace("_", " ")}.',
            {"ticket_id": str(t.id)},
        )
    record(db, "support.ticket_updated", "support_ticket", t.id, actor_id=p.id, details={"status": t.status})
    return t


# --- incidents -------------------------------------------------------------------------------------------


class IncidentIn(BaseModel):
    kind: Literal["clinical_safety", "privacy", "security", "operational", "ai_safety", "fraud"]
    severity: Literal["low", "medium", "high", "critical"]
    title: str = Field(min_length=3, max_length=200)
    description: str = Field(min_length=3, max_length=10000)
    related_resource: str | None = Field(default=None, max_length=100)


class IncidentOut(ORMModel):
    id: uuid.UUID
    kind: str
    severity: str
    title: str
    description: str
    status: str
    reported_by_user_id: uuid.UUID | None
    assigned_to_user_id: uuid.UUID | None
    related_resource: str | None
    resolution: str | None
    resolved_at: datetime | None
    created_at: datetime


class IncidentUpdate(BaseModel):
    status: Literal["open", "investigating", "resolved", "closed"] | None = None
    severity: Literal["low", "medium", "high", "critical"] | None = None
    assign_to_me: bool = False
    resolution: str | None = Field(default=None, max_length=10000)


@router.post("/ops/incidents", response_model=IncidentOut, status_code=201)
def report_incident(body: IncidentIn, p: Principal = Depends(require_roles(*ANY_OPS)), db: Session = Depends(get_db)):
    inc = Incident(**body.model_dump(), reported_by_user_id=p.id)
    db.add(inc)
    db.flush()
    record(
        db,
        "ops.incident_reported",
        "incident",
        inc.id,
        actor_id=p.id,
        details={"kind": inc.kind, "severity": inc.severity},
    )
    return inc


@router.get("/ops/incidents", response_model=list[IncidentOut])
def list_incidents(
    status: str | None = None, _: Principal = Depends(require_roles(*ANY_OPS)), db: Session = Depends(get_db)
):
    q = select(Incident)
    if status:
        q = q.where(Incident.status == status)
    return list(db.execute(q.order_by(Incident.created_at.desc()).limit(200)).scalars())


@router.patch("/ops/incidents/{incident_id}", response_model=IncidentOut)
def update_incident(
    incident_id: uuid.UUID,
    body: IncidentUpdate,
    p: Principal = Depends(require_roles(*ANY_OPS)),
    db: Session = Depends(get_db),
):
    inc = db.get(Incident, incident_id, with_for_update=True)
    if inc is None:
        raise NotFound("Incident not found")
    if body.assign_to_me:
        inc.assigned_to_user_id = p.id
    if body.severity:
        inc.severity = body.severity
    if body.resolution is not None:
        inc.resolution = body.resolution
    if body.status:
        if body.status in ("resolved", "closed") and not (inc.resolution or "").strip():
            raise AppError("Record a resolution first", code="resolution_required")
        inc.status = body.status
        if body.status == "resolved":
            inc.resolved_at = utcnow()
    record(
        db,
        "ops.incident_updated",
        "incident",
        inc.id,
        actor_id=p.id,
        details={"status": inc.status, "severity": inc.severity},
    )
    return inc


# --- audit search ----------------------------------------------------------------------------------------


class AuditOut(ORMModel):
    id: int
    occurred_at: datetime
    actor_user_id: uuid.UUID | None
    actor_type: str
    action: str
    resource_type: str
    resource_id: str | None
    subject_patient_id: uuid.UUID | None
    outcome: str
    request_id: str | None
    details: dict


@router.get("/ops/audit", response_model=list[AuditOut])
def search_audit(
    actor_user_id: uuid.UUID | None = None,
    patient_id: uuid.UUID | None = None,
    action: str | None = None,
    outcome: str | None = None,
    since: datetime | None = None,
    limit: int = Query(100, le=500),
    p: Principal = Depends(require_roles(Role.OPS_ADMIN)),
    db: Session = Depends(get_db),
):
    q = select(AuditEvent)
    if actor_user_id:
        q = q.where(AuditEvent.actor_user_id == actor_user_id)
    if patient_id:
        q = q.where(AuditEvent.subject_patient_id == patient_id)
    if action:
        q = q.where(AuditEvent.action.like(f"{action[:60]}%"))
    if outcome:
        q = q.where(AuditEvent.outcome == outcome)
    if since:
        q = q.where(AuditEvent.occurred_at >= since)
    rows = list(db.execute(q.order_by(AuditEvent.id.desc()).limit(limit)).scalars())
    # Searching the audit log is itself audited.
    record(
        db,
        "ops.audit_searched",
        "audit",
        None,
        actor_id=p.id,
        details={"patient_id": str(patient_id) if patient_id else None, "action": action},
    )
    return rows


# --- analytics (aggregate counts only) ------------------------------------------------------------------


@router.get("/ops/analytics/overview")
def overview(
    days: int = Query(30, ge=1, le=365), _: Principal = Depends(require_roles(*ANY_OPS)), db: Session = Depends(get_db)
) -> dict:
    since = utcnow() - timedelta(days=days)

    def by(col, model, *where):
        return {
            k: v for k, v in db.execute(select(col, func.count()).select_from(model).where(*where).group_by(col)).all()
        }

    return {
        "since": since.isoformat(),
        "users_new": db.execute(select(func.count()).select_from(User).where(User.created_at >= since)).scalar_one(),
        "professionals_by_status": by(ProfessionalProfile.verification_status, ProfessionalProfile),
        "facilities_by_status": by(Facility.verification_status, Facility),
        "verification_queue": by(
            VerificationCase.status,
            VerificationCase,
            VerificationCase.status.in_(["submitted", "pending_review", "info_required"]),
        ),
        "appointments_by_status": by(Appointment.status, Appointment, Appointment.created_at >= since),
        "appointments_via_ai": db.execute(
            select(func.count())
            .select_from(Appointment)
            .where(Appointment.created_at >= since, Appointment.created_via == "ai_assistant")
        ).scalar_one(),
        "payments_by_status": by(Payment.status, Payment, Payment.created_at >= since),
        "open_tickets": by(SupportTicket.category, SupportTicket, SupportTicket.status.in_(["open", "in_progress"])),
        "open_incidents": by(Incident.severity, Incident, Incident.status.in_(["open", "investigating"])),
    }


# --- accounts and roles ---------------------------------------------------------------------------------


class UserSummary(ORMModel):
    id: uuid.UUID
    full_name: str
    email: str | None
    phone: str | None
    status: str
    created_at: datetime
    roles: list[str]


def _summary(u: User) -> UserSummary:
    return UserSummary(
        id=u.id,
        full_name=u.full_name,
        email=u.email,
        phone=u.phone,
        status=u.status,
        created_at=u.created_at,
        roles=sorted(r.role for r in u.roles),
    )


@router.get("/ops/users", response_model=list[UserSummary])
def find_users(
    q: str = Query(min_length=3, max_length=100),
    p: Principal = Depends(require_roles(*SUPPORT)),
    db: Session = Depends(get_db),
):
    like = f"%{q}%"
    rows = db.execute(
        select(User).where((User.email.ilike(like)) | (User.phone.ilike(like)) | (User.full_name.ilike(like))).limit(25)
    ).scalars()
    record(db, "ops.user_search", "user", None, actor_id=p.id)
    return [_summary(u) for u in rows]


class RoleChange(BaseModel):
    role: Role
    action: Literal["grant", "revoke"]


@router.post("/ops/users/{user_id}/roles", response_model=UserSummary)
def change_role(
    user_id: uuid.UUID,
    body: RoleChange,
    p: Principal = Depends(require_roles(Role.OPS_ADMIN)),
    db: Session = Depends(get_db),
):
    u = db.get(User, user_id)
    if u is None:
        raise NotFound("User not found")
    if body.role not in OPS_ROLES:
        raise AppError(
            "Only operations roles are managed here; other roles follow account workflows", code="role_not_managed"
        )
    if body.action == "grant":
        grant_role(db, u, body.role, p.id)
    else:
        if u.id == p.id and body.role == Role.OPS_ADMIN:
            raise AppError("You cannot remove your own admin role", code="self_demotion")
        for r in list(u.roles):
            if r.role == body.role:
                u.roles.remove(r)
                db.delete(r)
        record(db, "identity.role_revoked", "user", u.id, actor_id=p.id, details={"role": body.role})
        revoke_all_sessions(db, u.id)
    db.flush()
    db.refresh(u)
    return _summary(u)


class StatusChange(BaseModel):
    status: Literal["active", "disabled"]
    reason: str = Field(min_length=3, max_length=300)


@router.post("/ops/users/{user_id}/status", response_model=UserSummary)
def change_status(
    user_id: uuid.UUID,
    body: StatusChange,
    p: Principal = Depends(require_roles(Role.OPS_ADMIN)),
    db: Session = Depends(get_db),
):
    u = db.get(User, user_id)
    if u is None:
        raise NotFound("User not found")
    if u.id == p.id:
        raise AppError("You cannot change your own account status", code="self_action")
    u.status = UserStatus.ACTIVE if body.status == "active" else UserStatus.DISABLED
    if body.status == "disabled":
        revoke_all_sessions(db, u.id)
    record(db, f"identity.user_{body.status}", "user", u.id, actor_id=p.id, details={"reason": body.reason})
    return _summary(u)
