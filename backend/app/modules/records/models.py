from __future__ import annotations

import uuid
from datetime import date, datetime

from sqlalchemy import BigInteger, Date, DateTime, ForeignKey, Index, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, Timestamped, UUIDPk
from app.core.types import check_in


class StoredFile(UUIDPk, Base):
    """An encrypted blob in object storage. Never served publicly; downloads go through authorised endpoints."""

    __tablename__ = "stored_files"
    __table_args__ = (check_in("purpose", ["medical_document", "verification_evidence"]),)

    owner_user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    purpose: Mapped[str] = mapped_column(String(30))
    original_filename: Mapped[str] = mapped_column(String(255))
    mime_type: Mapped[str] = mapped_column(String(100))
    size_bytes: Mapped[int] = mapped_column(BigInteger)
    sha256: Mapped[str] = mapped_column(String(64))
    storage_key: Mapped[str] = mapped_column(String(200), unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


DOCUMENT_CATEGORIES = ("lab_report", "medical_report", "prescription", "referral_letter", "discharge_summary", "other")


class MedicalDocument(UUIDPk, Timestamped, Base):
    __tablename__ = "medical_documents"
    __table_args__ = (
        check_in("category", DOCUMENT_CATEGORIES),
        check_in("source", ["patient_upload", "professional_upload"]),
        Index("ix_medical_documents_patient", "patient_id", "created_at"),
    )

    patient_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("patient_profiles.id", ondelete="CASCADE"))
    file_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("stored_files.id"))
    category: Mapped[str] = mapped_column(String(30))
    title: Mapped[str] = mapped_column(String(200))
    document_date: Mapped[date | None] = mapped_column(Date)
    uploaded_by_user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    source: Mapped[str] = mapped_column(String(30))
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ClinicalNote(UUIDPk, Timestamped, Base):
    """Authored by a professional. `signed` notes are the authoritative clinical record and are immutable;
    corrections are new notes referencing `amends_note_id`. AI output never becomes a ClinicalNote directly."""

    __tablename__ = "clinical_notes"
    __table_args__ = (check_in("status", ["draft", "signed"]),)

    appointment_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("appointments.id"), index=True)
    patient_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("patient_profiles.id"), index=True)
    professional_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("professional_profiles.id"))
    body: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(10), server_default="draft")
    signed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    amends_note_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("clinical_notes.id"))
