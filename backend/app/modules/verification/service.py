"""Verification state machine for professionals and facilities.

Only this module changes `verification_status`. Every transition writes a VerificationEvent and an audit event.
"""

from __future__ import annotations

import uuid
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.db import utcnow
from app.core.errors import AppError, Conflict, NotFound
from app.modules.audit.service import record
from app.modules.facilities.models import Facility
from app.modules.notifications.service import notify
from app.modules.professionals.models import Licence, ProfessionalProfile, VerificationStatus
from app.modules.professionals.service import VERIFICATION_DISABLED_CATEGORIES
from app.modules.verification.models import VerificationCase, VerificationEvent

VS = VerificationStatus
OPEN = (VS.SUBMITTED, VS.PENDING_REVIEW, VS.INFO_REQUIRED)
PROFESSIONAL_CHECKS = ("identity", "qualification", "registration", "licence_validity", "scope_of_practice")
FACILITY_CHECKS = ("legal_entity", "facility_licence", "licence_validity", "location", "services_scope")


def _subject(db: Session, subject_type: str, subject_id: uuid.UUID) -> ProfessionalProfile | Facility:
    model = ProfessionalProfile if subject_type == "professional" else Facility
    obj = db.get(model, subject_id)
    if obj is None:
        raise NotFound(f"{subject_type.title()} not found")
    return obj


def _owner_user_ids(db: Session, subject_type: str, subject) -> list[uuid.UUID]:
    if subject_type == "professional":
        return [subject.user_id]
    from app.modules.facilities.models import FacilityMember

    return list(
        db.execute(
            select(FacilityMember.user_id).where(
                FacilityMember.facility_id == subject.id, FacilityMember.member_role == "facility_admin"
            )
        ).scalars()
    )


def _event(db: Session, case: VerificationCase, actor: uuid.UUID | None, action: str, to: str, note: str | None):
    db.add(
        VerificationEvent(
            case_id=case.id, actor_user_id=actor, action=action, from_status=case.status, to_status=to, note=note
        )
    )
    record(
        db,
        f"verification.{action}",
        case.subject_type,
        case.subject_id,
        actor_id=actor,
        actor_type="user" if actor else "system",
        details={"case_id": str(case.id), "to": to},
    )
    case.status = to


def _set_subject_status(subject, status: str, valid_until: date | None = None) -> None:
    subject.verification_status = status
    if status == VS.VERIFIED:
        subject.verified_until = valid_until
    if isinstance(subject, ProfessionalProfile) and status != VS.VERIFIED:
        subject.accepting_bookings = False


def open_case(db: Session, subject_type: str, subject_id: uuid.UUID) -> VerificationCase | None:
    return db.execute(
        select(VerificationCase).where(
            VerificationCase.subject_type == subject_type,
            VerificationCase.subject_id == subject_id,
            VerificationCase.status.in_(OPEN),
        )
    ).scalar_one_or_none()


def submit(db: Session, subject_type: str, subject_id: uuid.UUID, actor_id: uuid.UUID) -> VerificationCase:
    subject = _subject(db, subject_type, subject_id)
    today = date.today()
    if subject_type == "professional":
        if subject.category in VERIFICATION_DISABLED_CATEGORIES:
            raise AppError(
                "Verification for this professional category is not yet available while regulatory "
                "requirements are confirmed",
                code="category_not_verifiable",
            )
        licences = db.execute(select(Licence).where(Licence.professional_id == subject_id)).scalars().all()
        if not any(lic.expires_on >= today and lic.evidence_file_id for lic in licences):
            raise AppError(
                "Add at least one current practising licence with evidence before submitting", code="licence_required"
            )
    else:
        if not (subject.licence_number and subject.licence_expires_on and subject.licence_expires_on >= today):
            raise AppError(
                "Add the facility's current licence number and expiry date before submitting", code="licence_required"
            )
    if subject.verification_status in (VS.SUSPENDED, VS.REVOKED):
        raise AppError("This account is suspended or revoked; contact HEALER Operations", code="not_allowed")

    case = open_case(db, subject_type, subject_id)
    if case is not None:
        if case.status != VS.INFO_REQUIRED:
            raise Conflict("A verification request is already under review", code="already_submitted")
        _event(db, case, actor_id, "resubmitted", VS.PENDING_REVIEW, None)
        _set_subject_status(subject, VS.PENDING_REVIEW)
        return case
    case = VerificationCase(subject_type=subject_type, subject_id=subject_id, status=VS.SUBMITTED, checks={})
    db.add(case)
    db.flush()
    db.add(
        VerificationEvent(
            case_id=case.id, actor_user_id=actor_id, action="submitted", from_status=None, to_status=VS.SUBMITTED
        )
    )
    record(db, "verification.submitted", subject_type, subject_id, actor_id=actor_id)
    # Reverification of a verified subject keeps the current badge until a decision is made.
    if subject.verification_status != VS.VERIFIED:
        _set_subject_status(subject, VS.SUBMITTED)
    return case


def get_case(db: Session, case_id: uuid.UUID) -> VerificationCase:
    case = db.get(VerificationCase, case_id, with_for_update=True)
    if case is None:
        raise NotFound("Verification case not found")
    return case


def start_review(db: Session, case_id: uuid.UUID, reviewer_id: uuid.UUID) -> VerificationCase:
    case = get_case(db, case_id)
    if case.status not in (VS.SUBMITTED, VS.PENDING_REVIEW):
        raise Conflict("Case is not awaiting review", code="invalid_transition")
    case.reviewer_user_id = reviewer_id
    if case.status == VS.SUBMITTED:
        _event(db, case, reviewer_id, "review_started", VS.PENDING_REVIEW, None)
        subject = _subject(db, case.subject_type, case.subject_id)
        if subject.verification_status != VS.VERIFIED:
            _set_subject_status(subject, VS.PENDING_REVIEW)
    return case


def request_info(db: Session, case_id: uuid.UUID, reviewer_id: uuid.UUID, note: str) -> VerificationCase:
    case = get_case(db, case_id)
    if case.status != VS.PENDING_REVIEW:
        raise Conflict("Only cases under review can request information", code="invalid_transition")
    _event(db, case, reviewer_id, "info_requested", VS.INFO_REQUIRED, note)
    subject = _subject(db, case.subject_type, case.subject_id)
    if subject.verification_status != VS.VERIFIED:
        _set_subject_status(subject, VS.INFO_REQUIRED)
    for uid in _owner_user_ids(db, case.subject_type, subject):
        notify(
            db,
            uid,
            "verification.info_required",
            "More information needed for verification",
            "A HEALER reviewer needs more information. Open your verification page for details.",
            {"case_id": str(case.id)},
        )
    return case


def approve(
    db: Session,
    case_id: uuid.UUID,
    reviewer_id: uuid.UUID,
    checks: dict[str, bool],
    valid_until: date,
    note: str | None,
) -> VerificationCase:
    case = get_case(db, case_id)
    if case.status != VS.PENDING_REVIEW:
        raise Conflict("Only cases under review can be approved", code="invalid_transition")
    if case.reviewer_user_id is not None and case.reviewer_user_id != reviewer_id:
        raise Conflict("This case is assigned to another reviewer", code="assigned_elsewhere")
    required = PROFESSIONAL_CHECKS if case.subject_type == "professional" else FACILITY_CHECKS
    missing = [c for c in required if not checks.get(c)]
    if missing:
        raise AppError(
            "All verification checks must be confirmed before approval",
            code="checks_incomplete",
            details={"missing": missing},
        )
    if valid_until <= date.today():
        raise AppError("Verification must be valid into the future", code="invalid_valid_until")
    subject = _subject(db, case.subject_type, case.subject_id)
    if case.subject_type == "professional":
        licences = (
            db.execute(select(Licence).where(Licence.professional_id == subject.id, Licence.expires_on >= date.today()))
            .scalars()
            .all()
        )
        if not licences:
            raise AppError("No current licence on file", code="licence_required")
        latest_expiry = max(lic.expires_on for lic in licences)
        if valid_until > latest_expiry:
            raise AppError(
                "Verification cannot outlast the practising licence",
                code="invalid_valid_until",
                details={"licence_expires_on": latest_expiry.isoformat()},
            )
        for lic in licences:
            lic.reviewer_confirmed_at = utcnow()
    elif subject.licence_expires_on and valid_until > subject.licence_expires_on:
        raise AppError("Verification cannot outlast the facility licence", code="invalid_valid_until")
    case.checks = checks
    case.decision_reason = note
    case.decided_at = utcnow()
    case.valid_until = valid_until
    case.reviewer_user_id = reviewer_id
    _event(db, case, reviewer_id, "approved", VS.VERIFIED, note)
    _set_subject_status(subject, VS.VERIFIED, valid_until)
    for uid in _owner_user_ids(db, case.subject_type, subject):
        notify(
            db,
            uid,
            "verification.approved",
            "Verification approved",
            f"Your HEALER verification is approved until {valid_until.isoformat()}.",
            {"case_id": str(case.id)},
        )
    return case


def reject(db: Session, case_id: uuid.UUID, reviewer_id: uuid.UUID, reason: str) -> VerificationCase:
    case = get_case(db, case_id)
    if case.status not in (VS.PENDING_REVIEW, VS.INFO_REQUIRED):
        raise Conflict("Case cannot be rejected in its current state", code="invalid_transition")
    case.decision_reason = reason
    case.decided_at = utcnow()
    case.reviewer_user_id = reviewer_id
    _event(db, case, reviewer_id, "rejected", VS.REJECTED, reason)
    subject = _subject(db, case.subject_type, case.subject_id)
    if subject.verification_status != VS.VERIFIED:
        _set_subject_status(subject, VS.REJECTED)
    for uid in _owner_user_ids(db, case.subject_type, subject):
        notify(
            db,
            uid,
            "verification.rejected",
            "Verification not approved",
            "Your verification request was not approved. Open your verification page for the reason.",
            {"case_id": str(case.id)},
        )
    return case


def _status_change(
    db: Session,
    subject_type: str,
    subject_id: uuid.UUID,
    actor: uuid.UUID | None,
    action: str,
    to: str,
    reason: str,
    allowed_from: tuple[str, ...],
) -> VerificationCase:
    subject = _subject(db, subject_type, subject_id)
    if subject.verification_status not in allowed_from:
        raise Conflict(f"Cannot {action} from status '{subject.verification_status}'", code="invalid_transition")
    case = VerificationCase(
        subject_type=subject_type,
        subject_id=subject_id,
        status=subject.verification_status,
        reviewer_user_id=actor,
        decision_reason=reason,
        decided_at=utcnow(),
        checks={},
    )
    db.add(case)
    db.flush()
    _event(db, case, actor, action, to, reason)
    _set_subject_status(subject, to, subject.verified_until)
    for uid in _owner_user_ids(db, subject_type, subject):
        notify(
            db,
            uid,
            f"verification.{action}",
            f"Verification status: {to.replace('_', ' ')}",
            "Your HEALER verification status changed. Contact HEALER Operations if you have questions.",
        )
    return case


def suspend(db, subject_type, subject_id, actor, reason):
    return _status_change(db, subject_type, subject_id, actor, "suspended", VS.SUSPENDED, reason, (VS.VERIFIED,))


def reinstate(db, subject_type, subject_id, actor, reason):
    subject = _subject(db, subject_type, subject_id)
    if not subject.verified_until or subject.verified_until < date.today():
        raise AppError("Verification period has ended; the subject must reverify", code="reverification_required")
    return _status_change(db, subject_type, subject_id, actor, "reinstated", VS.VERIFIED, reason, (VS.SUSPENDED,))


def revoke(db, subject_type, subject_id, actor, reason):
    return _status_change(
        db, subject_type, subject_id, actor, "revoked", VS.REVOKED, reason, (VS.VERIFIED, VS.SUSPENDED, VS.EXPIRED)
    )


def expire_lapsed(db: Session, today: date | None = None) -> int:
    """Worker sweep: verified subjects past `verified_until` become expired and stop accepting bookings."""
    today = today or date.today()
    count = 0
    for model, stype in ((ProfessionalProfile, "professional"), (Facility, "facility")):
        lapsed = (
            db.execute(
                select(model)
                .where(model.verification_status == VS.VERIFIED, model.verified_until < today)
                .with_for_update()
            )
            .scalars()
            .all()
        )
        for subject in lapsed:
            _status_change(
                db, stype, subject.id, None, "expired", VS.EXPIRED, "Verification period ended", (VS.VERIFIED,)
            )
            count += 1
    return count


def history(db: Session, subject_type: str, subject_id: uuid.UUID) -> list[tuple[VerificationCase, list]]:
    cases = (
        db.execute(
            select(VerificationCase)
            .where(VerificationCase.subject_type == subject_type, VerificationCase.subject_id == subject_id)
            .order_by(VerificationCase.created_at.desc())
        )
        .scalars()
        .all()
    )
    out = []
    for c in cases:
        events = (
            db.execute(
                select(VerificationEvent)
                .where(VerificationEvent.case_id == c.id)
                .order_by(VerificationEvent.created_at)
            )
            .scalars()
            .all()
        )
        out.append((c, events))
    return out
