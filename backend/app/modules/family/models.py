from __future__ import annotations

import enum
import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Index, String, text
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, Timestamped, UUIDPk
from app.core.types import check_in


class Authority(enum.StrEnum):
    GUARDIAN_OF_MINOR = "guardian_of_minor"
    AUTHORIZED_REPRESENTATIVE = "authorized_representative"


class RelationshipStatus(enum.StrEnum):
    PENDING = "pending"  # awaiting acceptance by the adult patient
    ACTIVE = "active"
    REVOKED = "revoked"


CARE_SCOPES = ("appointments", "documents", "reminders", "messaging")


class CareRelationship(UUIDPk, Timestamped, Base):
    """Lets `caregiver_user_id` act for `patient_id` within `scopes`.

    - guardian_of_minor: created with a dependant profile whose date of birth shows a minor.
    - authorized_representative: an adult patient explicitly accepts (status pending -> active).
    Naming someone as "family" never grants access on its own.
    """

    __tablename__ = "care_relationships"
    __table_args__ = (
        check_in("authority", [a.value for a in Authority]),
        check_in("status", [s.value for s in RelationshipStatus]),
        Index(
            "uq_care_rel_active",
            "caregiver_user_id",
            "patient_id",
            unique=True,
            postgresql_where=text("status <> 'revoked'"),
        ),
    )

    caregiver_user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    patient_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("patient_profiles.id", ondelete="CASCADE"), index=True)
    relationship_label: Mapped[str] = mapped_column(String(40))  # parent, child, spouse, sibling, other
    authority: Mapped[str] = mapped_column(String(40))
    status: Mapped[str] = mapped_column(String(20))
    scopes: Mapped[list[str]] = mapped_column(ARRAY(String(30)))
    accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_by_user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
