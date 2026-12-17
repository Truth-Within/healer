"""Notifications: in-app records plus outbox entries for external channels."""

from __future__ import annotations

import uuid

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.db import utcnow
from app.modules.identity.models import User
from app.modules.notifications.models import Notification, OutboundMessage


def notify(
    db: Session,
    user_id: uuid.UUID,
    kind: str,
    title: str,
    body: str,
    data: dict | None = None,
    *,
    external: bool = True,
) -> Notification:
    """Create an in-app notification and, per the user's preferences, queue email/SMS copies.

    Bodies must stay free of clinical detail: external channels are not end-to-end secure."""
    n = Notification(user_id=user_id, kind=kind, title=title, body=body, data=data or {})
    db.add(n)
    if external:
        user = db.get(User, user_id)
        if user is not None:
            prefs = user.notification_prefs or {}
            if user.email and user.email_verified_at and prefs.get("email", True):
                db.add(
                    OutboundMessage(
                        user_id=user.id, channel="email", recipient=user.email, subject=f"HEALER: {title}", body=body
                    )
                )
            if user.phone and user.phone_verified_at and prefs.get("sms", False):
                db.add(OutboundMessage(user_id=user.id, channel="sms", recipient=user.phone, body=f"HEALER: {title}"))
    return n


def queue_code(db: Session, user: User, channel: str, recipient: str, code: str, purpose_text: str) -> None:
    body = f"Your HEALER {purpose_text} code is {code}. It expires in 15 minutes. Never share it with anyone."
    db.add(
        OutboundMessage(
            user_id=user.id, channel=channel, recipient=recipient, subject=f"HEALER {purpose_text} code", body=body
        )
    )


def list_for_user(db: Session, user_id: uuid.UUID, limit: int, offset: int, unread_only: bool = False):
    q = select(Notification).where(Notification.user_id == user_id)
    if unread_only:
        q = q.where(Notification.read_at.is_(None))
    return db.execute(q.order_by(Notification.created_at.desc()).limit(limit).offset(offset)).scalars().all()


def mark_read(db: Session, user_id: uuid.UUID, ids: list[uuid.UUID] | None) -> int:
    q = update(Notification).where(Notification.user_id == user_id, Notification.read_at.is_(None))
    if ids:
        q = q.where(Notification.id.in_(ids))
    return db.execute(q.values(read_at=utcnow())).rowcount or 0
