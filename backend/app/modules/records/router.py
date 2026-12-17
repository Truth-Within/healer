"""Health records: encrypted documents, professional clinical notes and patient data export.

Access rules:
- Patient side (the patient or an authorised caregiver with the right scope) manages their documents.
- A verified professional sees documents or signed notes only with the patient's active consent for that scope.
- Signed clinical notes are immutable (enforced in the service and by a database trigger); corrections are new
  notes that reference the note they amend. AI output never becomes a clinical note.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime

from fastapi import APIRouter, Depends, File, Form, Query, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.core.db import get_db, utcnow
from app.core.deps import Principal, get_principal
from app.core.errors import AppError, Conflict, Forbidden, NotFound
from app.core.schemas import ORMModel
from app.modules.appointments.models import Appointment, AppointmentStatus
from app.modules.audit.service import record
from app.modules.consent.models import ConsentRecord
from app.modules.identity.models import User
from app.modules.notifications.service import notify
from app.modules.patients.access import (
    accessible_patient_ids,
    assert_can_act_for_patient,
    assert_professional_consent,
    has_active_consent,
    professional_for_user,
)
from app.modules.patients.models import PatientProfile
from app.modules.records.models import DOCUMENT_CATEGORIES, ClinicalNote, MedicalDocument, StoredFile
from app.modules.records.storage import read_file, save_file

router = APIRouter(prefix="/records", tags=["records"])


class DocumentOut(ORMModel):
    id: uuid.UUID
    patient_id: uuid.UUID
    category: str
    title: str
    document_date: date | None
    source: str
    created_at: datetime


def _patient_side(db: Session, user: User, patient_id: uuid.UUID, scope: str) -> bool:
    return patient_id in accessible_patient_ids(db, user.id, scope)


def _authorise_documents(db: Session, user: User, patient_id: uuid.UUID) -> str:
    """Returns 'patient' or 'professional'; raises (and audits) otherwise."""
    if db.get(PatientProfile, patient_id) is None:
        raise NotFound("Patient not found")
    if _patient_side(db, user, patient_id, "documents"):
        return "patient"
    assert_professional_consent(db, user, patient_id, "documents")
    return "professional"


@router.post("/documents", response_model=DocumentOut, status_code=201)
async def upload_document(
    patient_id: uuid.UUID = Form(...),
    category: str = Form(...),
    title: str = Form(..., min_length=2, max_length=200),
    document_date: date | None = Form(None),
    file: UploadFile = File(...),
    p: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> MedicalDocument:
    if category not in DOCUMENT_CATEGORIES:
        raise AppError("Unknown document category", code="invalid_category")
    side = _authorise_documents(db, p.user, patient_id)
    data = await file.read()
    sf = save_file(db, p.id, "medical_document", file.filename or "document", data)
    doc = MedicalDocument(
        patient_id=patient_id,
        file_id=sf.id,
        category=category,
        title=title.strip(),
        document_date=document_date,
        uploaded_by_user_id=p.id,
        source=f"{side}_upload",
    )
    db.add(doc)
    db.flush()
    record(
        db,
        "record.document_uploaded",
        "medical_document",
        doc.id,
        actor_id=p.id,
        patient_id=patient_id,
        details={"category": category, "source": doc.source},
        ip=p.ip,
    )
    return doc


@router.get("/documents", response_model=list[DocumentOut])
def list_documents(
    patient_id: uuid.UUID, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> list[MedicalDocument]:
    side = _authorise_documents(db, p.user, patient_id)
    if side == "professional":
        record(db, "record.documents_listed", "patient", patient_id, actor_id=p.id, patient_id=patient_id, ip=p.ip)
    return list(
        db.execute(
            select(MedicalDocument)
            .where(MedicalDocument.patient_id == patient_id, MedicalDocument.deleted_at.is_(None))
            .order_by(MedicalDocument.created_at.desc())
        ).scalars()
    )


def _document(db: Session, document_id: uuid.UUID) -> MedicalDocument:
    doc = db.get(MedicalDocument, document_id)
    if doc is None or doc.deleted_at is not None:
        raise NotFound("Document not found")
    return doc


@router.get("/documents/{document_id}/download")
def download_document(
    document_id: uuid.UUID, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> Response:
    doc = _document(db, document_id)
    _authorise_documents(db, p.user, doc.patient_id)
    sf = db.get(StoredFile, doc.file_id)
    assert sf is not None
    record(
        db, "record.document_downloaded", "medical_document", doc.id, actor_id=p.id, patient_id=doc.patient_id, ip=p.ip
    )
    safe = sf.original_filename.replace('"', "")
    return Response(
        read_file(sf),
        media_type=sf.mime_type,
        headers={
            "Content-Disposition": f'attachment; filename="{safe}"',
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.delete("/documents/{document_id}", status_code=204)
def delete_document(
    document_id: uuid.UUID, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> None:
    doc = _document(db, document_id)
    if not _patient_side(db, p.user, doc.patient_id, "documents"):
        raise NotFound("Document not found")
    doc.deleted_at = utcnow()
    record(db, "record.document_deleted", "medical_document", doc.id, actor_id=p.id, patient_id=doc.patient_id, ip=p.ip)


# --- clinical notes -------------------------------------------------------------------------------------


class NoteIn(BaseModel):
    body: str = Field(min_length=1, max_length=20000)
    amends_note_id: uuid.UUID | None = None


class NotePatch(BaseModel):
    body: str = Field(min_length=1, max_length=20000)


class NoteOut(ORMModel):
    id: uuid.UUID
    appointment_id: uuid.UUID
    patient_id: uuid.UUID
    professional_id: uuid.UUID
    body: str
    status: str
    signed_at: datetime | None
    amends_note_id: uuid.UUID | None
    created_at: datetime


NOTE_ALLOWED_STATUSES = (AppointmentStatus.CONFIRMED, AppointmentStatus.COMPLETED, AppointmentStatus.NO_SHOW)


@router.post("/appointments/{appointment_id}/notes", response_model=NoteOut, status_code=201)
def create_note(
    appointment_id: uuid.UUID, body: NoteIn, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> ClinicalNote:
    appt = db.get(Appointment, appointment_id)
    if appt is None:
        raise NotFound("Appointment not found")
    prof = professional_for_user(db, p.id)
    if prof is None or prof.id != appt.professional_id:
        raise NotFound("Appointment not found")
    if prof.verification_status != "verified":
        raise Forbidden("Only verified professionals can write clinical notes")
    if appt.status not in NOTE_ALLOWED_STATUSES:
        raise AppError("Notes can be written for confirmed or completed appointments", code="invalid_state")
    if body.amends_note_id:
        orig = db.get(ClinicalNote, body.amends_note_id)
        if orig is None or orig.appointment_id != appt.id or orig.status != "signed":
            raise AppError("Amendments must reference a signed note for this appointment", code="invalid_amendment")
    note = ClinicalNote(
        appointment_id=appt.id,
        patient_id=appt.patient_id,
        professional_id=prof.id,
        body=body.body,
        amends_note_id=body.amends_note_id,
    )
    db.add(note)
    db.flush()
    record(db, "record.note_created", "clinical_note", note.id, actor_id=p.id, patient_id=appt.patient_id, ip=p.ip)
    return note


def _own_note(db: Session, user: User, note_id: uuid.UUID) -> ClinicalNote:
    note = db.get(ClinicalNote, note_id, with_for_update=True)
    prof = professional_for_user(db, user.id)
    if note is None or prof is None or note.professional_id != prof.id:
        raise NotFound("Note not found")
    return note


@router.patch("/notes/{note_id}", response_model=NoteOut)
def edit_note(
    note_id: uuid.UUID, body: NotePatch, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> ClinicalNote:
    note = _own_note(db, p.user, note_id)
    if note.status == "signed":
        raise Conflict("Signed notes cannot be changed; write an amendment instead", code="note_signed")
    note.body = body.body
    return note


@router.post("/notes/{note_id}/sign", response_model=NoteOut)
def sign_note(note_id: uuid.UUID, p: Principal = Depends(get_principal), db: Session = Depends(get_db)) -> ClinicalNote:
    note = _own_note(db, p.user, note_id)
    if note.status == "signed":
        raise Conflict("This note is already signed", code="note_signed")
    note.status, note.signed_at = "signed", utcnow()
    record(db, "record.note_signed", "clinical_note", note.id, actor_id=p.id, patient_id=note.patient_id, ip=p.ip)
    patient = db.get(PatientProfile, note.patient_id)
    if patient and patient.user_id:
        notify(
            db,
            patient.user_id,
            "record.note_signed",
            "A visit note was added to your record",
            "Your professional added a visit note. Open HEALER to read it.",
            {"note_id": str(note.id)},
            external=False,
        )
    return note


@router.get("/notes", response_model=list[NoteOut])
def list_notes(
    patient_id: uuid.UUID, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> list[ClinicalNote]:
    if db.get(PatientProfile, patient_id) is None:
        raise NotFound("Patient not found")
    q = select(ClinicalNote).where(ClinicalNote.patient_id == patient_id)
    if _patient_side(db, p.user, patient_id, "documents"):
        q = q.where(ClinicalNote.status == "signed")
    else:
        prof = professional_for_user(db, p.id)
        consented = (
            prof is not None
            and prof.verification_status == "verified"
            and has_active_consent(db, patient_id, "professional", prof.id, "clinical_notes")
        )
        authored = (
            prof is not None
            and db.execute(
                select(ClinicalNote.id)
                .where(ClinicalNote.patient_id == patient_id, ClinicalNote.professional_id == prof.id)
                .limit(1)
            ).first()
        )
        if prof is None or not (consented or authored):
            assert_professional_consent(db, p.user, patient_id, "clinical_notes")  # audits and raises
            raise Forbidden("Not authorised")  # pragma: no cover
        own = ClinicalNote.professional_id == prof.id
        q = q.where(or_(own, ClinicalNote.status == "signed") if consented else own)
        record(db, "record.notes_listed", "patient", patient_id, actor_id=p.id, patient_id=patient_id, ip=p.ip)
    return list(db.execute(q.order_by(ClinicalNote.created_at)).scalars())


# --- export (data portability) --------------------------------------------------------------------------


@router.get("/export")
def export_record(
    patient_id: uuid.UUID = Query(...), p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> dict:
    patient = assert_can_act_for_patient(db, p.user, patient_id, "documents")
    appointments = (
        db.execute(select(Appointment).where(Appointment.patient_id == patient_id).order_by(Appointment.created_at))
        .scalars()
        .all()
    )
    docs = (
        db.execute(
            select(MedicalDocument).where(
                MedicalDocument.patient_id == patient_id, MedicalDocument.deleted_at.is_(None)
            )
        )
        .scalars()
        .all()
    )
    notes = (
        db.execute(select(ClinicalNote).where(ClinicalNote.patient_id == patient_id, ClinicalNote.status == "signed"))
        .scalars()
        .all()
    )
    consents = db.execute(select(ConsentRecord).where(ConsentRecord.patient_id == patient_id)).scalars().all()
    record(db, "record.exported", "patient", patient_id, actor_id=p.id, patient_id=patient_id, ip=p.ip)
    return {
        "generated_at": utcnow().isoformat(),
        "format": "healer-export-v1",
        "patient": {
            "id": str(patient.id),
            "full_name": patient.full_name,
            "date_of_birth": patient.date_of_birth.isoformat() if patient.date_of_birth else None,
            "district": patient.district,
            "preferred_language": patient.preferred_language,
        },
        "appointments": [
            {
                "id": str(a.id),
                "status": a.status,
                "consultation_type": a.consultation_type,
                "professional_id": str(a.professional_id),
                "created_at": a.created_at.isoformat(),
                "reason": a.reason,
            }
            for a in appointments
        ],
        "documents": [
            {
                "id": str(d.id),
                "title": d.title,
                "category": d.category,
                "document_date": d.document_date.isoformat() if d.document_date else None,
                "download": f"/api/v1/records/documents/{d.id}/download",
            }
            for d in docs
        ],
        "clinical_notes": [
            {
                "id": str(n.id),
                "appointment_id": str(n.appointment_id),
                "body": n.body,
                "signed_at": n.signed_at.isoformat() if n.signed_at else None,
                "amends_note_id": str(n.amends_note_id) if n.amends_note_id else None,
            }
            for n in notes
        ],
        "consents": [
            {
                "grantee_type": c.grantee_type,
                "grantee_id": str(c.grantee_id) if c.grantee_id else None,
                "scopes": c.scopes,
                "granted_at": c.granted_at.isoformat(),
                "revoked_at": c.revoked_at.isoformat() if c.revoked_at else None,
            }
            for c in consents
        ],
    }
