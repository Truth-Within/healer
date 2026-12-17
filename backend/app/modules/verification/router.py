from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Literal

from fastapi import APIRouter, Depends, Query
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.deps import Principal, require_roles
from app.core.errors import Forbidden, NotFound
from app.core.schemas import ORMModel, Page
from app.modules.audit.service import record
from app.modules.facilities.models import Facility, FacilityMember
from app.modules.identity.models import Role
from app.modules.professionals.models import Licence, ProfessionalProfile, Qualification
from app.modules.professionals.service import require_own_profile
from app.modules.records.models import StoredFile
from app.modules.records.storage import read_file
from app.modules.verification import service
from app.modules.verification.models import VerificationCase

router = APIRouter(tags=["verification"])
REVIEWERS = (Role.OPS_VERIFIER, Role.OPS_ADMIN)


class VerificationEventOut(ORMModel):
    action: str
    from_status: str | None
    to_status: str
    note: str | None
    created_at: datetime


class CaseOut(ORMModel):
    id: uuid.UUID
    subject_type: str
    subject_id: uuid.UUID
    status: str
    decision_reason: str | None
    decided_at: datetime | None
    valid_until: date | None
    checks: dict
    created_at: datetime


class CaseWithEvents(CaseOut):
    events: list[VerificationEventOut]


class QueueItem(CaseOut):
    subject_name: str
    subject_category: str
    reviewer_user_id: uuid.UUID | None


class NoteBody(BaseModel):
    note: str = Field(min_length=3, max_length=2000)


class ApproveBody(BaseModel):
    checks: dict[str, bool]
    valid_until: date
    note: str | None = Field(default=None, max_length=2000)


class StatusBody(BaseModel):
    reason: str = Field(min_length=3, max_length=2000)


def _history(db, stype, sid) -> list[CaseWithEvents]:
    return [
        CaseWithEvents(
            **CaseOut.model_validate(c).model_dump(), events=[VerificationEventOut.model_validate(e) for e in evs]
        )
        for c, evs in service.history(db, stype, sid)
    ]


# --- subject-facing -----------------------------------------------------------------------------


@router.post("/professionals/me/verification/submit", response_model=CaseOut, status_code=201)
def submit_professional(p: Principal = Depends(require_roles(Role.PROFESSIONAL)), db: Session = Depends(get_db)):
    prof = require_own_profile(db, p.id)
    return service.submit(db, "professional", prof.id, p.id)


@router.get("/professionals/me/verification", response_model=list[CaseWithEvents])
def my_professional_history(p: Principal = Depends(require_roles(Role.PROFESSIONAL)), db: Session = Depends(get_db)):
    return _history(db, "professional", require_own_profile(db, p.id).id)


def _require_facility_admin(db: Session, p: Principal, facility_id: uuid.UUID) -> None:
    m = db.get(FacilityMember, (facility_id, p.id))
    if m is None or m.member_role != "facility_admin":
        raise Forbidden("Facility administrator access required")


@router.post("/facilities/{facility_id}/verification/submit", response_model=CaseOut, status_code=201)
def submit_facility(
    facility_id: uuid.UUID, p: Principal = Depends(require_roles(Role.FACILITY_ADMIN)), db: Session = Depends(get_db)
):
    _require_facility_admin(db, p, facility_id)
    return service.submit(db, "facility", facility_id, p.id)


@router.get("/facilities/{facility_id}/verification", response_model=list[CaseWithEvents])
def facility_history(
    facility_id: uuid.UUID, p: Principal = Depends(require_roles(Role.FACILITY_ADMIN)), db: Session = Depends(get_db)
):
    _require_facility_admin(db, p, facility_id)
    return _history(db, "facility", facility_id)


# --- operations ---------------------------------------------------------------------------------


@router.get("/ops/verification/cases", response_model=Page[QueueItem])
def queue(
    status: list[str] = Query(default=["submitted", "pending_review", "info_required"]),
    subject_type: Literal["professional", "facility"] | None = None,
    limit: int = Query(25, ge=1, le=100),
    offset: int = Query(0, ge=0),
    p: Principal = Depends(require_roles(*REVIEWERS)),
    db: Session = Depends(get_db),
):
    q = select(VerificationCase).where(VerificationCase.status.in_(status))
    if subject_type:
        q = q.where(VerificationCase.subject_type == subject_type)
    total = db.execute(select(func.count()).select_from(q.subquery())).scalar_one()
    cases = db.execute(q.order_by(VerificationCase.created_at).limit(limit).offset(offset)).scalars().all()
    items = []
    for c in cases:
        if c.subject_type == "professional":
            subj = db.get(ProfessionalProfile, c.subject_id)
            name, cat = (subj.legal_name, subj.category) if subj else ("?", "?")
        else:
            subj = db.get(Facility, c.subject_id)
            name, cat = (subj.name, subj.category) if subj else ("?", "?")
        items.append(
            QueueItem(
                **CaseOut.model_validate(c).model_dump(),
                subject_name=name,
                subject_category=cat,
                reviewer_user_id=c.reviewer_user_id,
            )
        )
    return Page(items=items, total=total, limit=limit, offset=offset)


@router.get("/ops/verification/cases/{case_id}", response_model=CaseWithEvents)
def case_detail(case_id: uuid.UUID, p: Principal = Depends(require_roles(*REVIEWERS)), db: Session = Depends(get_db)):
    c = db.get(VerificationCase, case_id)
    if c is None:
        raise NotFound("Case not found")
    record(db, "verification.case_viewed", c.subject_type, c.subject_id, actor_id=p.id)
    return next(h for h in _history(db, c.subject_type, c.subject_id) if h.id == c.id)


@router.get("/ops/verification/evidence/{file_id}")
def evidence(file_id: uuid.UUID, p: Principal = Depends(require_roles(*REVIEWERS)), db: Session = Depends(get_db)):
    sf = db.get(StoredFile, file_id)
    if sf is None or sf.purpose != "verification_evidence" or sf.deleted_at:
        raise NotFound("File not found")
    linked = (
        db.execute(select(Licence.id).where(Licence.evidence_file_id == file_id)).first()
        or db.execute(select(Qualification.id).where(Qualification.evidence_file_id == file_id)).first()
    )
    if not linked:
        raise NotFound("File not found")
    record(db, "verification.evidence_viewed", "file", file_id, actor_id=p.id)
    return Response(
        read_file(sf),
        media_type=sf.mime_type,
        headers={"content-disposition": f'attachment; filename="{sf.original_filename}"'},
    )


@router.post("/ops/verification/cases/{case_id}/start", response_model=CaseOut)
def start(case_id: uuid.UUID, p: Principal = Depends(require_roles(*REVIEWERS)), db: Session = Depends(get_db)):
    return service.start_review(db, case_id, p.id)


@router.post("/ops/verification/cases/{case_id}/request-info", response_model=CaseOut)
def request_info(
    case_id: uuid.UUID, body: NoteBody, p: Principal = Depends(require_roles(*REVIEWERS)), db: Session = Depends(get_db)
):
    return service.request_info(db, case_id, p.id, body.note)


@router.post("/ops/verification/cases/{case_id}/approve", response_model=CaseOut)
def approve(
    case_id: uuid.UUID,
    body: ApproveBody,
    p: Principal = Depends(require_roles(*REVIEWERS)),
    db: Session = Depends(get_db),
):
    return service.approve(db, case_id, p.id, body.checks, body.valid_until, body.note)


@router.post("/ops/verification/cases/{case_id}/reject", response_model=CaseOut)
def reject(
    case_id: uuid.UUID,
    body: StatusBody,
    p: Principal = Depends(require_roles(*REVIEWERS)),
    db: Session = Depends(get_db),
):
    return service.reject(db, case_id, p.id, body.reason)


@router.post("/ops/verification/{subject_type}/{subject_id}/{action}", response_model=CaseOut)
def change_status(
    subject_type: Literal["professional", "facility"],
    subject_id: uuid.UUID,
    action: Literal["suspend", "reinstate", "revoke"],
    body: StatusBody,
    p: Principal = Depends(require_roles(*REVIEWERS)),
    db: Session = Depends(get_db),
):
    fn = {"suspend": service.suspend, "reinstate": service.reinstate, "revoke": service.revoke}[action]
    return fn(db, subject_type, subject_id, p.id, body.reason)


@router.get("/ops/verification/{subject_type}/{subject_id}/history", response_model=list[CaseWithEvents])
def subject_history(
    subject_type: Literal["professional", "facility"],
    subject_id: uuid.UUID,
    p: Principal = Depends(require_roles(*REVIEWERS)),
    db: Session = Depends(get_db),
):
    return _history(db, subject_type, subject_id)
