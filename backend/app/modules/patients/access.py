"""Attribute-based access policies for patient data. Every check that denies is audited."""

from __future__ import annotations

import uuid

from sqlalchemy import any_, or_, select
from sqlalchemy.orm import Session

from app.core.db import session_factory, utcnow
from app.core.errors import Forbidden, NotFound
from app.modules.audit.service import record_denied
from app.modules.consent.models import ConsentRecord
from app.modules.family.models import CareRelationship, RelationshipStatus
from app.modules.identity.models import User
from app.modules.patients.models import PatientProfile
from app.modules.professionals.models import ProfessionalProfile


def own_patient_profile(db: Session, user_id: uuid.UUID) -> PatientProfile | None:
    return db.execute(select(PatientProfile).where(PatientProfile.user_id == user_id)).scalar_one_or_none()


def accessible_patient_ids(db: Session, user_id: uuid.UUID, scope: str | None = None) -> list[uuid.UUID]:
    ids: list[uuid.UUID] = []
    own = own_patient_profile(db, user_id)
    if own:
        ids.append(own.id)
    q = select(CareRelationship).where(
        CareRelationship.caregiver_user_id == user_id, CareRelationship.status == RelationshipStatus.ACTIVE
    )
    for rel in db.execute(q).scalars():
        if scope is None or scope in rel.scopes:
            ids.append(rel.patient_id)
    return ids


def assert_can_act_for_patient(db: Session, user: User, patient_id: uuid.UUID, scope: str) -> PatientProfile:
    patient = db.get(PatientProfile, patient_id)
    if patient is None:
        raise NotFound("Patient not found")
    if patient_id not in accessible_patient_ids(db, user.id, scope):
        record_denied(
            session_factory(),
            action="patient_access",
            resource_type="patient",
            resource_id=patient_id,
            actor_id=user.id,
            patient_id=patient_id,
            details={"scope": scope},
        )
        raise Forbidden("You are not authorised to act for this patient")
    return patient


def professional_for_user(db: Session, user_id: uuid.UUID) -> ProfessionalProfile | None:
    return db.execute(select(ProfessionalProfile).where(ProfessionalProfile.user_id == user_id)).scalar_one_or_none()


def has_active_consent(
    db: Session, patient_id: uuid.UUID, grantee_type: str, grantee_id: uuid.UUID | None, scope: str
) -> bool:
    now = utcnow()
    q = select(ConsentRecord.id).where(
        ConsentRecord.patient_id == patient_id,
        ConsentRecord.grantee_type == grantee_type,
        ConsentRecord.revoked_at.is_(None),
        or_(ConsentRecord.expires_at.is_(None), ConsentRecord.expires_at > now),
        scope == any_(ConsentRecord.scopes),
    )
    q = (
        q.where(ConsentRecord.grantee_id.is_(None))
        if grantee_id is None
        else q.where(ConsentRecord.grantee_id == grantee_id)
    )
    return db.execute(q.limit(1)).first() is not None


def assert_professional_consent(db: Session, user: User, patient_id: uuid.UUID, scope: str) -> ProfessionalProfile:
    prof = professional_for_user(db, user.id)
    allowed = (
        prof is not None
        and prof.verification_status == "verified"
        and has_active_consent(db, patient_id, "professional", prof.id, scope)
    )
    if not allowed:
        record_denied(
            session_factory(),
            action="professional_patient_access",
            resource_type="patient",
            resource_id=patient_id,
            actor_id=user.id,
            patient_id=patient_id,
            details={"scope": scope},
        )
        raise Forbidden("Patient consent is required for this information")
    assert prof is not None
    return prof
