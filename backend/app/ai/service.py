"""Healer AI conversation service: safety screening, the gateway turn, output guard, and confirmed actions."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai import gateway, safety
from app.ai.models import AIConversation, AIMessage, AIToolExecution
from app.ai.prompts import SYSTEM_PROMPT, context_block
from app.ai.providers.base import TurnContext
from app.ai.tools import ToolEnv
from app.core.config import get_settings
from app.core.db import utcnow
from app.core.errors import AppError, Conflict, NotFound
from app.core.ratelimit import enforce
from app.modules.appointments import service as appts
from app.modules.audit.service import record
from app.modules.identity.models import User
from app.modules.patients.access import assert_can_act_for_patient
from app.modules.patients.models import PatientProfile

MAX_MESSAGE_CHARS = 2000
HISTORY_MESSAGES = 10


def create_conversation(db: Session, user: User, acting_for_patient_id: uuid.UUID | None) -> AIConversation:
    if acting_for_patient_id:
        assert_can_act_for_patient(db, user, acting_for_patient_id, "appointments")
    conv = AIConversation(user_id=user.id, acting_for_patient_id=acting_for_patient_id)
    db.add(conv)
    db.flush()
    return conv


def get_conversation(db: Session, user: User, conversation_id: uuid.UUID, lock: bool = False) -> AIConversation:
    conv = db.get(AIConversation, conversation_id, with_for_update=lock)
    if conv is None or conv.user_id != user.id:
        raise NotFound("Conversation not found")
    return conv


def _history(db: Session, conv: AIConversation) -> list[dict[str, Any]]:
    rows = list(
        db.execute(
            select(AIMessage)
            .where(AIMessage.conversation_id == conv.id, AIMessage.role.in_(["user", "assistant"]))
            .order_by(AIMessage.created_at.desc())
            .limit(HISTORY_MESSAGES)
        ).scalars()
    )[::-1]
    out: list[dict[str, Any]] = []
    for m in rows:
        if out and out[-1]["role"] == m.role:
            out[-1]["text"] += "\n\n" + m.content
        else:
            out.append({"role": m.role, "text": m.content})
    while out and out[0]["role"] != "user":
        out.pop(0)
    if out and out[-1]["role"] == "user":  # unanswered user turn: keep alternation valid
        out.pop()
    return out


def send_message(
    db: Session, user: User, conversation_id: uuid.UUID, text: str, location: tuple[float, float] | None
) -> list[AIMessage]:
    s = get_settings()
    enforce(f"ai:{user.id}", s.ai_messages_per_hour, 3600)
    text = text.strip()
    if not text:
        raise AppError("Message is empty", code="empty_message")
    if len(text) > MAX_MESSAGE_CHARS:
        raise AppError(f"Messages are limited to {MAX_MESSAGE_CHARS} characters", code="message_too_long")
    conv = get_conversation(db, user, conversation_id, lock=True)
    history = _history(db, conv)
    user_msg = AIMessage(conversation_id=conv.id, role="user", content=text)
    db.add(user_msg)
    if conv.title == "New conversation" or not conv.title:
        conv.title = text[:60]

    screen = safety.screen_input(text)
    if screen.emergency:
        reply = AIMessage(
            conversation_id=conv.id,
            role="assistant",
            content=safety.emergency_message(screen),
            provider="safety",
            safety={"emergency": True, "flags": screen.flags},
            attachments={"cards": [{"type": "emergency", "contacts": s.emergency_contacts}]},
        )
        db.add(reply)
        record(
            db,
            "ai.emergency_escalation",
            "ai_conversation",
            conv.id,
            actor_id=user.id,
            patient_id=conv.acting_for_patient_id,
            details={"flags": screen.flags},
        )
        db.flush()
        return [user_msg, reply]

    env = ToolEnv(db=db, user=user, conversation=conv, location=location)
    ctx = TurnContext(state=dict(conv.state or {}), has_location=location is not None)
    system = SYSTEM_PROMPT + context_block(
        has_location=location is not None,
        acting_for_other=_acting_for_other(db, user, conv),
        today=utcnow().astimezone(appts.LOCAL_TZ).date().isoformat(),
    )
    outcome = gateway.run_turn(env, system, history, text, ctx)

    known = set(env.known_names) | set((conv.state or {}).get("known_names", []))
    guard = safety.guard_output(outcome.text, known_names=known, action_confirmed=env.backend_confirmed_status)
    if guard.violations:
        record(
            db,
            "ai.output_blocked",
            "ai_conversation",
            conv.id,
            actor_id=user.id,
            outcome="blocked",
            details={"violations": guard.violations, "provider": outcome.provider},
        )
    reply = AIMessage(
        conversation_id=conv.id,
        role="assistant",
        content=guard.text or gateway.LOOP_LIMIT_TEXT,
        provider=outcome.provider,
        safety={"violations": guard.violations, "refused": outcome.refused, "attempts": outcome.attempts},
        attachments={"cards": list(env.cards), "model": outcome.model},
    )
    db.add(reply)
    db.flush()
    return [user_msg, reply]


def _acting_for_other(db: Session, user: User, conv: AIConversation) -> bool:
    if not conv.acting_for_patient_id:
        return False
    p = db.get(PatientProfile, conv.acting_for_patient_id)
    return bool(p and p.user_id != user.id)


# --- confirmation of consequential actions ----------------------------------------------------------------


def _get_action(db: Session, user: User, action_id: uuid.UUID) -> AIToolExecution:
    ex = db.get(AIToolExecution, action_id, with_for_update=True)
    if ex is None or ex.user_id != user.id:
        raise NotFound("Action not found")
    if ex.status != "pending_confirmation":
        raise Conflict("This action has already been handled", code="action_not_pending")
    if ex.expires_at and ex.expires_at <= utcnow():
        raise AppError(
            "This action expired. Please ask again so the details can be re-checked.", code="action_expired", status=410
        )
    return ex


def confirm_action(db: Session, user: User, action_id: uuid.UUID) -> tuple[AIToolExecution, str]:
    """Execute a pending action as the user. All domain checks run again here; nothing is trusted from the model."""
    ex = _get_action(db, user, action_id)
    a = ex.arguments
    if ex.tool_name == "create_appointment_request":
        appt = appts.request_appointment(
            db,
            user,
            patient_id=uuid.UUID(a["patient_id"]),
            slot_id=uuid.UUID(a["slot_id"]),
            consultation_type=a["consultation_type"],
            idempotency_key=f"ai-{ex.id}",
            reason=a.get("reason"),
            created_via="ai_assistant",
        )
        notice = (
            "Your request was sent. Status: requested — it is not confirmed until the professional accepts. "
            "You'll get a notification when they respond."
        )
    elif ex.tool_name == "cancel_appointment":
        appt = appts.cancel(db, user, uuid.UUID(a["appointment_id"]), a.get("reason") or "Cancelled via Healer AI")
        notice = "The appointment was cancelled."
    elif ex.tool_name == "reschedule_appointment":
        appt = appts.reschedule(
            db, user, uuid.UUID(a["appointment_id"]), uuid.UUID(a["new_slot_id"]), idempotency_key=f"ai-{ex.id}"
        )
        notice = (
            "A request for the new time was sent and the old appointment was cancelled. The new time is not "
            "confirmed until the professional accepts."
        )
    else:  # pragma: no cover - only consequential tools create pending actions
        raise AppError("Unsupported action", code="unsupported_action")
    ex.status, ex.decided_at = "confirmed", utcnow()
    ex.result = {"appointment_id": str(appt.id), "appointment_status": appt.status}
    db.add(
        AIMessage(
            conversation_id=ex.conversation_id,
            role="system_notice",
            content=notice,
            attachments={"action_id": str(ex.id), "appointment_id": str(appt.id), "appointment_status": appt.status},
        )
    )
    record(
        db,
        "ai.action_confirmed",
        "ai_tool_execution",
        ex.id,
        actor_id=user.id,
        details={"tool": ex.tool_name, "appointment_id": str(appt.id)},
    )
    return ex, notice


def reject_action(db: Session, user: User, action_id: uuid.UUID) -> AIToolExecution:
    ex = _get_action(db, user, action_id)
    ex.status, ex.decided_at = "rejected", utcnow()
    db.add(
        AIMessage(
            conversation_id=ex.conversation_id,
            role="system_notice",
            content="Okay — nothing was sent or changed.",
            attachments={"action_id": str(ex.id)},
        )
    )
    return ex
