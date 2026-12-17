from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Index, Integer, String, Text, func, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, UUIDPk, utcnow
from app.core.types import check_in


class AIConversation(UUIDPk, Base):
    """AI conversations are stored separately from clinical records and never become clinical records."""

    __tablename__ = "ai_conversations"

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    acting_for_patient_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("patient_profiles.id"))
    title: Mapped[str] = mapped_column(String(200), server_default="New conversation")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    state: Mapped[dict] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))  # e.g. last shown options


class AIMessage(UUIDPk, Base):
    __tablename__ = "ai_messages"
    __table_args__ = (
        check_in("role", ["user", "assistant", "system_notice"]),
        Index("ix_ai_messages_conv", "conversation_id", "created_at"),
    )

    conversation_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("ai_conversations.id", ondelete="CASCADE"))
    role: Mapped[str] = mapped_column(String(20))
    content: Mapped[str] = mapped_column(Text)
    safety: Mapped[dict] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    attachments: Mapped[dict] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))  # cards, actions
    provider: Mapped[str | None] = mapped_column(String(30))
    # Python-side default: several messages are written in one transaction, where now() would tie.
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, server_default=func.now())


class AIToolExecution(UUIDPk, Base):
    __tablename__ = "ai_tool_executions"
    __table_args__ = (
        check_in("status", ["executed", "denied", "error", "pending_confirmation", "confirmed", "rejected",
                            "expired"]),
    )

    conversation_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("ai_conversations.id", ondelete="CASCADE"), index=True
    )
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    tool_name: Mapped[str] = mapped_column(String(60))
    arguments: Mapped[dict] = mapped_column(JSONB)
    status: Mapped[str] = mapped_column(String(25))
    summary: Mapped[str | None] = mapped_column(Text)  # human-readable description shown for confirmation
    result: Mapped[dict] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class AIUsage(UUIDPk, Base):
    __tablename__ = "ai_usage"

    conversation_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("ai_conversations.id", ondelete="SET NULL"))
    user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), index=True)
    provider: Mapped[str] = mapped_column(String(30))
    model: Mapped[str] = mapped_column(String(80))
    input_tokens: Mapped[int] = mapped_column(Integer, server_default="0")
    output_tokens: Mapped[int] = mapped_column(Integer, server_default="0")
    cost_usd_micros: Mapped[int | None] = mapped_column(Integer)  # null when no price is configured
    latency_ms: Mapped[int] = mapped_column(Integer)
    outcome: Mapped[str] = mapped_column(String(20))  # ok | error | fallback
    error: Mapped[str | None] = mapped_column(String(300))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


