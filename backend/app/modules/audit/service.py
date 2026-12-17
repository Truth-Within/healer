from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy.orm import Session

from app.core.logging import request_id_var
from app.modules.audit.models import AuditEvent


def record(
    db: Session,
    action: str,
    resource_type: str,
    resource_id: Any = None,
    *,
    actor_id: uuid.UUID | None = None,
    actor_type: str = "user",
    patient_id: uuid.UUID | None = None,
    outcome: str = "success",
    details: dict | None = None,
    ip: str | None = None,
) -> None:
    """Record an audit event in the current transaction. Never put secrets or clinical content in details."""
    db.add(
        AuditEvent(
            actor_user_id=actor_id,
            actor_type=actor_type,
            action=action,
            resource_type=resource_type,
            resource_id=str(resource_id) if resource_id is not None else None,
            subject_patient_id=patient_id,
            outcome=outcome,
            request_id=request_id_var.get(),
            ip_address=ip,
            details=details or {},
        )
    )


def record_denied(db_factory, **kwargs) -> None:
    """Denied-access events must survive the request's rollback, so they use their own transaction."""
    db = db_factory()
    try:
        record(db, outcome="denied", **kwargs)
        db.commit()
    finally:
        db.close()
