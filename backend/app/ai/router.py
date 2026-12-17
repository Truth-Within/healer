from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.ai import gateway, service
from app.ai.models import AIConversation, AIMessage, AIToolExecution, AIUsage
from app.core.config import get_settings
from app.core.db import get_db, utcnow
from app.core.deps import Principal, get_principal, require_roles
from app.core.schemas import GeoPoint, ORMModel, Page
from app.modules.audit.service import record
from app.modules.identity.models import Role

router = APIRouter(prefix="/ai", tags=["healer-ai"])


class StatusOut(BaseModel):
    mode: str  # "language_model" | "basic"
    providers: list[str]
    disclaimer: str


@router.get("/status", response_model=StatusOut)
def ai_status(_: Principal = Depends(get_principal)) -> StatusOut:
    chain = [p.name for p in gateway.provider_chain()]
    return StatusOut(
        mode="basic" if chain == ["rules"] else "language_model",
        providers=chain,
        disclaimer="Healer AI is not a doctor and does not diagnose. In an emergency call 112 or go to "
        "the nearest emergency department.",
    )


class ConversationIn(BaseModel):
    acting_for_patient_id: uuid.UUID | None = None


class ConversationOut(ORMModel):
    id: uuid.UUID
    title: str
    acting_for_patient_id: uuid.UUID | None
    created_at: datetime


class AIMessageOut(ORMModel):
    id: uuid.UUID
    role: str
    content: str
    provider: str | None
    attachments: dict[str, Any]
    safety: dict[str, Any]
    created_at: datetime


class ConversationDetail(ConversationOut):
    messages: list[AIMessageOut]


class AIMessageIn(BaseModel):
    text: str = Field(min_length=1, max_length=service.MAX_MESSAGE_CHARS)
    location: GeoPoint | None = None  # sent only when the user chose to share it for this message


@router.post("/conversations", response_model=ConversationOut, status_code=201)
def create_conversation(
    body: ConversationIn, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> AIConversation:
    return service.create_conversation(db, p.user, body.acting_for_patient_id)


@router.get("/conversations", response_model=Page[ConversationOut])
def list_conversations(
    limit: int = Query(20, le=100),
    offset: int = 0,
    p: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> dict:
    q = select(AIConversation).where(AIConversation.user_id == p.id)
    total = db.execute(select(func.count()).select_from(q.subquery())).scalar_one()
    items = db.execute(q.order_by(AIConversation.created_at.desc()).limit(limit).offset(offset)).scalars().all()
    return {"items": items, "total": total, "limit": limit, "offset": offset}


@router.get("/conversations/{conversation_id}", response_model=ConversationDetail)
def get_conversation(
    conversation_id: uuid.UUID, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> dict:
    conv = service.get_conversation(db, p.user, conversation_id)
    msgs = (
        db.execute(select(AIMessage).where(AIMessage.conversation_id == conv.id).order_by(AIMessage.created_at))
        .scalars()
        .all()
    )
    return {**ConversationOut.model_validate(conv).model_dump(), "messages": msgs}


@router.delete("/conversations/{conversation_id}", status_code=204)
def delete_conversation(
    conversation_id: uuid.UUID, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> None:
    conv = service.get_conversation(db, p.user, conversation_id)
    record(db, "ai.conversation_deleted", "ai_conversation", conv.id, actor_id=p.id)
    db.delete(conv)


@router.post("/conversations/{conversation_id}/messages", response_model=list[AIMessageOut])
def send_message(
    conversation_id: uuid.UUID, body: AIMessageIn, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> list[AIMessage]:
    loc = (body.location.lat, body.location.lng) if body.location else None
    return service.send_message(db, p.user, conversation_id, body.text, loc)


class ActionOut(BaseModel):
    id: uuid.UUID
    status: str
    summary: str | None
    result: dict[str, Any]
    notice: str | None = None


@router.post("/actions/{action_id}/confirm", response_model=ActionOut)
def confirm_action(
    action_id: uuid.UUID, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> ActionOut:
    ex, notice = service.confirm_action(db, p.user, action_id)
    return ActionOut(id=ex.id, status=ex.status, summary=ex.summary, result=ex.result, notice=notice)


@router.post("/actions/{action_id}/reject", response_model=ActionOut)
def reject_action(
    action_id: uuid.UUID, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> ActionOut:
    ex = service.reject_action(db, p.user, action_id)
    return ActionOut(id=ex.id, status=ex.status, summary=ex.summary, result=ex.result)


# --- operations: usage and cost monitoring (no conversation content) --------------------------------------


class UsageRow(BaseModel):
    provider: str
    model: str
    outcome: str
    calls: int
    input_tokens: int
    output_tokens: int
    cost_usd: float | None
    avg_latency_ms: int


class UsageSummary(BaseModel):
    since: datetime
    rows: list[UsageRow]
    tool_executions: dict[str, int]
    prices_configured: bool


@router.get("/ops/usage", response_model=UsageSummary)
def usage_summary(
    days: int = Query(7, ge=1, le=90),
    _: Principal = Depends(require_roles(Role.OPS_ADMIN, Role.OPS_SUPPORT)),
    db: Session = Depends(get_db),
) -> UsageSummary:
    from datetime import timedelta

    since = utcnow() - timedelta(days=days)
    rows = db.execute(
        select(
            AIUsage.provider,
            AIUsage.model,
            AIUsage.outcome,
            func.count(),
            func.sum(AIUsage.input_tokens),
            func.sum(AIUsage.output_tokens),
            func.sum(AIUsage.cost_usd_micros),
            func.count(AIUsage.cost_usd_micros),
            func.avg(AIUsage.latency_ms),
        )
        .where(AIUsage.created_at >= since)
        .group_by(AIUsage.provider, AIUsage.model, AIUsage.outcome)
    ).all()
    tool_rows = db.execute(
        select(AIToolExecution.status, func.count())
        .where(AIToolExecution.created_at >= since)
        .group_by(AIToolExecution.status)
    ).all()
    return UsageSummary(
        since=since,
        rows=[
            UsageRow(
                provider=r[0],
                model=r[1],
                outcome=r[2],
                calls=r[3],
                input_tokens=int(r[4] or 0),
                output_tokens=int(r[5] or 0),
                cost_usd=(r[6] or 0) / 1e6 if r[7] else None,
                avg_latency_ms=int(r[8] or 0),
            )
            for r in rows
        ],
        tool_executions={r[0]: r[1] for r in tool_rows},
        prices_configured=bool(get_settings().ai_model_prices),
    )
