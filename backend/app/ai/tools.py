"""Controlled backend tools for Healer AI.

Every tool runs as the signed-in user through the same domain services and authorisation checks as the app.
The model never receives database access, coordinates or other users' data. Consequential tools (booking,
cancelling, rescheduling) do NOT act: they create a pending action that the user must confirm through
POST /ai/actions/{id}/confirm, where the backend re-validates everything before executing.
"""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from pypdf import PdfReader
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai import knowledge, labs
from app.ai.models import AIConversation, AIToolExecution
from app.ai.providers.base import ToolSpec
from app.core.config import get_settings
from app.core.db import utcnow
from app.core.errors import AppError, Forbidden, NotFound
from app.modules.appointments import service as appts
from app.modules.appointments.models import ACTIVE_APPOINTMENT_STATUSES, Appointment, AppointmentSlot, SlotStatus
from app.modules.discovery import service as discovery
from app.modules.facilities.models import Facility, FacilityService
from app.modules.identity.models import User
from app.modules.notifications.models import Reminder
from app.modules.patients.access import accessible_patient_ids, assert_can_act_for_patient, has_active_consent
from app.modules.patients.models import PatientProfile
from app.modules.professionals.models import ProfessionalProfile, VerificationStatus
from app.modules.professionals.service import CATEGORY_LABELS, PROFESSIONAL_CATEGORIES, SPECIALTIES
from app.modules.records.models import MedicalDocument, StoredFile
from app.modules.records.storage import read_file

CONSEQUENTIAL = {"create_appointment_request", "cancel_appointment", "reschedule_appointment"}
BOOKABLE_BY_AI = ["in_person", "video", "audio", "facility"]  # home visits need an address flow in the app


@dataclass
class ToolEnv:
    db: Session
    user: User
    conversation: AIConversation
    location: tuple[float, float] | None
    cards: list[dict[str, Any]] = field(default_factory=list)
    known_names: set[str] = field(default_factory=set)
    backend_confirmed_status: bool = False
    pending_ids: list[uuid.UUID] = field(default_factory=list)


class ToolDenied(Exception):
    pass


def _local(dt: datetime) -> str:
    return dt.astimezone(appts.LOCAL_TZ).strftime("%a %d %b %Y, %H:%M (EAT)")


def _fee(amount: int | None, currency: str | None) -> str | None:
    return f"{currency or 'UGX'} {amount:,}" if amount is not None else None


def _uuid(value: Any, label: str) -> uuid.UUID:
    try:
        return uuid.UUID(str(value))
    except ValueError as exc:
        raise AppError(f"Invalid {label}", code="invalid_argument") from exc


def _default_patient(env: ToolEnv, patient_id: Any = None) -> uuid.UUID:
    if patient_id:
        return _uuid(patient_id, "patient_id")
    if env.conversation.acting_for_patient_id:
        return env.conversation.acting_for_patient_id
    ids = accessible_patient_ids(env.db, env.user.id)
    own = env.db.execute(select(PatientProfile.id).where(PatientProfile.user_id == env.user.id)).scalar_one_or_none()
    if own:
        return own
    if ids:
        return ids[0]
    raise AppError("Create your patient profile before booking", code="patient_profile_required")


def _state(env: ToolEnv) -> dict[str, Any]:
    st = dict(env.conversation.state or {})
    return st


def _save_state(env: ToolEnv, **updates: Any) -> None:
    st = _state(env)
    st.update(updates)
    env.conversation.state = st  # reassign so SQLAlchemy persists the JSONB change


def _remember_names(env: ToolEnv, names: list[str]) -> None:
    env.known_names.update(names)
    st = _state(env)
    _save_state(env, known_names=sorted(set(st.get("known_names", [])) | set(names))[-50:])


# --- discovery --------------------------------------------------------------------------------------------


def search_verified_professionals(env: ToolEnv, args: dict[str, Any]) -> dict[str, Any]:
    category = args.get("category")
    specialty = args.get("specialty")
    if category and category not in PROFESSIONAL_CATEGORIES:
        category = None
    if specialty and specialty not in SPECIALTIES:
        specialty = None
    near = env.location if args.get("near_me", True) else None
    hits, total = discovery.search_professionals(
        env.db,
        category=category,
        specialty=specialty,
        language=args.get("language"),
        consultation_type=args.get("consultation_type"),
        max_fee=args.get("max_fee"),
        near=near,
        radius_km=args.get("radius_km") or (50 if near else None),
        text=args.get("query"),
        limit=5,
    )
    results = [
        {
            "option": i + 1,
            "professional_id": str(h.profile.id),
            "name": h.profile.display_name,
            "category": CATEGORY_LABELS.get(h.profile.category, h.profile.category),
            "specialties": h.profile.specialties or [],
            "consultation_types": h.profile.consultation_types or [],
            "fee": _fee(h.profile.fee_amount, h.profile.fee_currency),
            "distance_km": h.distance_km,
            "next_available": _local(h.next_available) if h.next_available else None,
            "verified": True,
        }
        for i, h in enumerate(hits)
    ]
    _remember_names(env, [r["name"] for r in results])
    _save_state(env, last_professionals=[{"id": r["professional_id"], "name": r["name"]} for r in results])
    env.cards.append({"type": "professionals", "items": results})
    return {
        "results": results,
        "total_matches": total,
        "location_used": near is not None,
        "note": "Only verified professionals accepting bookings are included. Fees are set by professionals.",
    }


def get_professional_availability(env: ToolEnv, args: dict[str, Any]) -> dict[str, Any]:
    pid = _uuid(args.get("professional_id"), "professional_id")
    prof = env.db.get(ProfessionalProfile, pid)
    if prof is None or not prof.is_bookable:
        raise NotFound("That professional is not available for booking")
    days = max(1, min(int(args.get("days") or 7), 30))
    now = utcnow()
    slots = appts.open_slots(env.db, prof.id, now, now + timedelta(days=days), args.get("consultation_type"), limit=8)
    items = [
        {
            "option": i + 1,
            "slot_id": str(s.id),
            "starts_at": _local(s.starts_at),
            "duration_minutes": int((s.ends_at - s.starts_at).total_seconds() // 60),
            "consultation_types": [t for t in s.consultation_types if t in BOOKABLE_BY_AI],
        }
        for i, s in enumerate(slots)
    ]
    _remember_names(env, [prof.display_name])
    _save_state(
        env,
        last_slots=[
            {"slot_id": it["slot_id"], "types": it["consultation_types"], "professional": prof.display_name}
            for it in items
        ],
    )
    env.cards.append(
        {"type": "slots", "professional_id": str(prof.id), "professional": prof.display_name, "items": items}
    )
    return {
        "professional": prof.display_name,
        "fee": _fee(prof.fee_amount, prof.fee_currency),
        "slots": items,
        "note": "These are the professional's open times right now; they can change at any moment.",
    }


def find_nearby_facilities(env: ToolEnv, args: dict[str, Any]) -> dict[str, Any]:
    hits, total = discovery.search_facilities(
        env.db,
        category=args.get("category"),
        service=args.get("service"),
        near=env.location,
        radius_km=args.get("radius_km") or (30 if env.location else None),
        text=args.get("query"),
        limit=5,
    )
    items = [
        {
            "option": i + 1,
            "facility_id": str(h.facility.id),
            "name": h.facility.name,
            "category": h.facility.category,
            "district": h.facility.district,
            "address": h.facility.address,
            "phone": h.facility.phone,
            "distance_km": h.distance_km,
            "verified": True,
        }
        for i, h in enumerate(hits)
    ]
    _save_state(env, last_facilities=[{"id": it["facility_id"], "name": it["name"]} for it in items])
    env.cards.append({"type": "facilities", "items": items})
    return {"results": items, "total_matches": total, "location_used": env.location is not None}


def get_facility_services(env: ToolEnv, args: dict[str, Any]) -> dict[str, Any]:
    fid = _uuid(args.get("facility_id"), "facility_id")
    fac = env.db.get(Facility, fid)
    if fac is None or fac.verification_status != VerificationStatus.VERIFIED:
        raise NotFound("Facility not found")
    rows = env.db.execute(
        select(FacilityService)
        .where(FacilityService.facility_id == fid, FacilityService.is_available.is_(True))
        .order_by(FacilityService.name)
        .limit(30)
    ).scalars()
    services = [
        {"name": s.name, "department": s.department, "price": _fee(s.price_amount, s.price_currency)} for s in rows
    ]
    return {
        "facility": fac.name,
        "services": services,
        "note": "Prices are listed only when the facility has published them.",
    }


# --- bookings ---------------------------------------------------------------------------------------------


def _pending(env: ToolEnv, name: str, args: dict[str, Any], summary: str) -> dict[str, Any]:
    ex = AIToolExecution(
        conversation_id=env.conversation.id,
        user_id=env.user.id,
        tool_name=name,
        arguments=args,
        status="pending_confirmation",
        summary=summary,
        expires_at=utcnow() + timedelta(minutes=get_settings().ai_action_ttl_minutes),
    )
    env.db.add(ex)
    env.db.flush()
    env.pending_ids.append(ex.id)
    env.cards.append(
        {
            "type": "pending_action",
            "action_id": str(ex.id),
            "tool": name,
            "summary": summary,
            "expires_at": ex.expires_at.isoformat() if ex.expires_at else None,
        }
    )
    return {
        "status": "awaiting_user_confirmation",
        "action_id": str(ex.id),
        "summary": summary,
        "instruction": "Nothing has happened yet. Ask the user to review and press Confirm.",
    }


def create_appointment_request(env: ToolEnv, args: dict[str, Any]) -> dict[str, Any]:
    slot_id = _uuid(args.get("slot_id"), "slot_id")
    ctype = args.get("consultation_type")
    patient_id = _default_patient(env, args.get("patient_id"))
    patient = assert_can_act_for_patient(env.db, env.user, patient_id, "appointments")
    slot = env.db.get(AppointmentSlot, slot_id)
    if slot is None or slot.status != SlotStatus.OPEN:
        raise AppError("That time is no longer available", code="slot_unavailable")
    prof = env.db.get(ProfessionalProfile, slot.professional_id)
    if prof is None or not prof.is_bookable:
        raise AppError("This professional is not accepting bookings", code="professional_unavailable")
    if not ctype:
        offered = [t for t in slot.consultation_types if t in BOOKABLE_BY_AI]
        if len(offered) != 1:
            raise AppError(
                "Ask the user which consultation type they want",
                code="consultation_type_required",
                details={"offered": offered},
            )
        ctype = offered[0]
    if ctype == "home_visit":
        raise AppError(
            "Home visits need an address and map pin; ask the user to finish this in the booking screen",
            code="home_visit_not_supported_in_assistant",
        )
    if ctype not in slot.consultation_types:
        raise AppError("This consultation type is not offered for that time", code="consultation_type_not_offered")
    fee = _fee(prof.fee_amount, prof.fee_currency)
    who = "you" if patient.user_id == env.user.id else patient.full_name
    summary = (
        f"Send an appointment REQUEST for {who} with {prof.display_name} ({ctype.replace('_', ' ')}) on "
        f"{_local(slot.starts_at)}."
        + (f" Listed fee: {fee}." if fee else " No fee is listed.")
        + " The professional must accept before it is confirmed."
    )
    _remember_names(env, [prof.display_name])
    clean = {
        "slot_id": str(slot_id),
        "consultation_type": ctype,
        "patient_id": str(patient_id),
        "reason": (args.get("reason") or "")[:500] or None,
    }
    return _pending(env, "create_appointment_request", clean, summary)


def _appointment_view(db: Session, a: Appointment) -> dict[str, Any]:
    slot = db.get(AppointmentSlot, a.slot_id)
    prof = db.get(ProfessionalProfile, a.professional_id)
    return {
        "appointment_id": str(a.id),
        "status": a.status,
        "professional": prof.display_name if prof else None,
        "starts_at": _local(slot.starts_at) if slot else None,
        "consultation_type": a.consultation_type,
        "status_meaning": {
            "requested": "Waiting for the professional to accept; not confirmed yet.",
            "change_proposed": "The professional proposed a different time; the patient must respond.",
            "confirmed": "Confirmed by the professional.",
        }.get(a.status, a.status),
    }


def get_booking_status(env: ToolEnv, args: dict[str, Any]) -> dict[str, Any]:
    ids = accessible_patient_ids(env.db, env.user.id, "appointments")
    q = select(Appointment).where(Appointment.patient_id.in_(ids))
    if args.get("appointment_id"):
        q = q.where(Appointment.id == _uuid(args["appointment_id"], "appointment_id"))
    else:
        q = q.where(Appointment.status.in_(ACTIVE_APPOINTMENT_STATUSES))
    rows = list(env.db.execute(q.order_by(Appointment.created_at.desc()).limit(10)).scalars())
    items = [_appointment_view(env.db, a) | {"option": i + 1} for i, a in enumerate(rows)]
    if any(it["status"] == "confirmed" for it in items):
        env.backend_confirmed_status = True
    _remember_names(env, [it["professional"] for it in items if it["professional"]])
    _save_state(env, last_appointments=[it["appointment_id"] for it in items])
    env.cards.append({"type": "appointments", "items": items})
    return {"appointments": items}


def _own_active_appointment(env: ToolEnv, appointment_id: Any) -> Appointment:
    a = env.db.get(Appointment, _uuid(appointment_id, "appointment_id"))
    if a is None or not appts.is_patient_side(env.db, env.user, a):
        raise NotFound("Appointment not found")
    if a.status not in ACTIVE_APPOINTMENT_STATUSES:
        raise AppError("This appointment can no longer be changed", code="invalid_transition")
    return a


def cancel_appointment(env: ToolEnv, args: dict[str, Any]) -> dict[str, Any]:
    a = _own_active_appointment(env, args.get("appointment_id"))
    view = _appointment_view(env.db, a)
    summary = f"Cancel the appointment with {view['professional']} on {view['starts_at']}."
    return _pending(
        env,
        "cancel_appointment",
        {"appointment_id": str(a.id), "reason": (args.get("reason") or "")[:300] or None},
        summary,
    )


def reschedule_appointment(env: ToolEnv, args: dict[str, Any]) -> dict[str, Any]:
    a = _own_active_appointment(env, args.get("appointment_id"))
    slot = env.db.get(AppointmentSlot, _uuid(args.get("new_slot_id"), "new_slot_id"))
    if slot is None or slot.status != SlotStatus.OPEN or slot.professional_id != a.professional_id:
        raise AppError("Choose an open time with the same professional", code="invalid_slot")
    view = _appointment_view(env.db, a)
    summary = (
        f"Move the appointment with {view['professional']} from {view['starts_at']} to "
        f"{_local(slot.starts_at)}. This sends a new request; the professional must accept it."
    )
    return _pending(env, "reschedule_appointment", {"appointment_id": str(a.id), "new_slot_id": str(slot.id)}, summary)


# --- records (consent-gated) ------------------------------------------------------------------------------


def _assert_ai_document_consent(env: ToolEnv, patient_id: uuid.UUID) -> None:
    assert_can_act_for_patient(env.db, env.user, patient_id, "documents")
    if not has_active_consent(env.db, patient_id, "ai_assistant", None, "documents"):
        raise ToolDenied(
            "The patient has not allowed Healer AI to read their documents. They can turn this on in "
            "Privacy settings (consent for 'Healer AI' with the 'documents' scope)."
        )


def get_patient_authorized_records(env: ToolEnv, args: dict[str, Any]) -> dict[str, Any]:
    patient_id = _default_patient(env, args.get("patient_id"))
    _assert_ai_document_consent(env, patient_id)
    docs = list(
        env.db.execute(
            select(MedicalDocument)
            .where(MedicalDocument.patient_id == patient_id, MedicalDocument.deleted_at.is_(None))
            .order_by(MedicalDocument.created_at.desc())
            .limit(10)
        ).scalars()
    )
    items = [
        {
            "option": i + 1,
            "document_id": str(d.id),
            "title": d.title,
            "category": d.category,
            "date": d.document_date.isoformat() if d.document_date else None,
        }
        for i, d in enumerate(docs)
    ]
    _save_state(env, last_documents=[it["document_id"] for it in items])
    return {"documents": items}


MAX_TEXT_CHARS = 20_000


def _document_text(sf: StoredFile) -> str | None:
    data = read_file(sf)
    if sf.mime_type == "application/pdf":
        import io

        reader = PdfReader(io.BytesIO(data))
        return "\n".join((p.extract_text() or "") for p in reader.pages[:10])[:MAX_TEXT_CHARS]
    if sf.mime_type.startswith("text/"):
        return data.decode("utf-8", errors="replace")[:MAX_TEXT_CHARS]
    return None  # images: no OCR in the MVP


def explain_lab_report(env: ToolEnv, args: dict[str, Any]) -> dict[str, Any]:
    doc = env.db.get(MedicalDocument, _uuid(args.get("document_id"), "document_id"))
    if doc is None or doc.deleted_at is not None:
        raise NotFound("Document not found")
    _assert_ai_document_consent(env, doc.patient_id)
    sf = env.db.get(StoredFile, doc.file_id)
    assert sf is not None
    text = _document_text(sf)
    if text is None:
        return {
            "document": doc.title,
            "values": [],
            "note": "This file is an image; Healer AI cannot read images yet. "
            "Please ask the clinician who ordered the test to explain it.",
        }
    values = labs.parse(text)
    out = []
    for v in values:
        entry = knowledge.lookup(v.name)
        out.append(
            {
                "test": v.name,
                "value": v.value,
                "unit": v.unit,
                "report_reference_range": f"{v.low}-{v.high}",
                "position": v.position,
                "general_information": entry.summary if entry else None,
                "source": f"{entry.source_name} ({entry.source_url})" if entry else None,
            }
        )
    env.cards.append({"type": "lab_values", "document": doc.title, "items": out})
    return {
        "document": doc.title,
        "values": out,
        "rules": "Report only whether each value is below, within or above the report's own range. Do not "
        "diagnose or say what a result means for this person. Recommend discussing results with the "
        "clinician who ordered the test.",
        "unparsed": not values,
    }


# --- reminders and information ----------------------------------------------------------------------------


def create_follow_up_reminder(env: ToolEnv, args: dict[str, Any]) -> dict[str, Any]:
    title = (args.get("title") or "").strip()[:200]
    if not title:
        raise AppError("A reminder needs a title", code="invalid_argument")
    try:
        when = datetime.fromisoformat(str(args.get("remind_at")))
    except ValueError as exc:
        raise AppError("remind_at must be an ISO date-time", code="invalid_argument") from exc
    if when.tzinfo is None:
        when = when.replace(tzinfo=appts.LOCAL_TZ)
    if when <= utcnow() or when > utcnow() + timedelta(days=366):
        raise AppError("Reminders must be in the next 12 months", code="invalid_argument")
    r = Reminder(user_id=env.user.id, title=title, remind_at=when, created_via="ai_assistant")
    env.db.add(r)
    env.db.flush()
    env.cards.append({"type": "reminder", "reminder_id": str(r.id), "title": title, "remind_at": _local(when)})
    return {
        "status": "reminder_created",
        "reminder_id": str(r.id),
        "title": title,
        "remind_at": _local(when),
        "note": "Reminders can be removed in the Reminders screen.",
    }


def get_medical_information(env: ToolEnv, args: dict[str, Any]) -> dict[str, Any]:
    entry = knowledge.lookup(str(args.get("topic") or ""))
    if entry is None:
        return {
            "found": False,
            "note": "No reviewed HEALER information on this topic. Do not provide unsourced "
            "medical facts; suggest speaking with a clinician or booking a consultation.",
        }
    env.cards.append(
        {"type": "information", "title": entry.title, "source_name": entry.source_name, "source_url": entry.source_url}
    )
    return {
        "found": True,
        "title": entry.title,
        "summary": entry.summary,
        "when_to_see_a_professional": entry.see_a_professional,
        "source": entry.source_name,
        "source_url": entry.source_url,
    }


# --- registry ---------------------------------------------------------------------------------------------


def _obj(props: dict[str, Any], required: list[str] | None = None) -> dict[str, Any]:
    return {"type": "object", "properties": props, "required": required or [], "additionalProperties": False}


_ctype = {"type": "string", "enum": ["in_person", "video", "audio", "home_visit", "facility"]}

TOOLS: dict[str, tuple[ToolSpec, Any]] = {
    "search_verified_professionals": (
        ToolSpec(
            "search_verified_professionals",
            "Search HEALER's directory of VERIFIED professionals who accept bookings. Uses the user's shared location "
            "automatically when near_me is true. Never mention professionals not returned by this tool.",
            _obj(
                {
                    "category": {"type": "string", "enum": sorted(PROFESSIONAL_CATEGORIES)},
                    "specialty": {"type": "string", "enum": sorted(SPECIALTIES)},
                    "consultation_type": _ctype,
                    "language": {"type": "string"},
                    "query": {"type": "string", "description": "Name or keyword"},
                    "max_fee": {"type": "integer", "description": "Maximum listed fee in UGX"},
                    "near_me": {"type": "boolean"},
                    "radius_km": {"type": "number"},
                }
            ),
        ),
        search_verified_professionals,
    ),
    "get_professional_availability": (
        ToolSpec(
            "get_professional_availability",
            "List a verified professional's currently open appointment times.",
            _obj(
                {"professional_id": {"type": "string"}, "days": {"type": "integer"}, "consultation_type": _ctype},
                ["professional_id"],
            ),
        ),
        get_professional_availability,
    ),
    "find_nearby_facilities": (
        ToolSpec(
            "find_nearby_facilities",
            "Find verified health facilities, nearest first when the user shared location.",
            _obj(
                {
                    "category": {
                        "type": "string",
                        "enum": ["hospital", "clinic", "laboratory", "diagnostic_centre", "health_centre"],
                    },
                    "service": {"type": "string"},
                    "query": {"type": "string"},
                    "radius_km": {"type": "number"},
                }
            ),
        ),
        find_nearby_facilities,
    ),
    "get_facility_services": (
        ToolSpec(
            "get_facility_services",
            "List the published services of a verified facility.",
            _obj({"facility_id": {"type": "string"}}, ["facility_id"]),
        ),
        get_facility_services,
    ),
    "create_appointment_request": (
        ToolSpec(
            "create_appointment_request",
            "Prepare an appointment REQUEST for an open slot. This does not book anything: it returns an action the "
            "user must confirm, and the professional must then accept.",
            _obj(
                {
                    "slot_id": {"type": "string"},
                    "consultation_type": _ctype,
                    "reason": {"type": "string"},
                    "patient_id": {"type": "string", "description": "Omit for the current patient"},
                },
                ["slot_id"],
            ),
        ),
        create_appointment_request,
    ),
    "get_booking_status": (
        ToolSpec(
            "get_booking_status",
            "Get the user's active appointments (or one by id) with their real status.",
            _obj({"appointment_id": {"type": "string"}}),
        ),
        get_booking_status,
    ),
    "cancel_appointment": (
        ToolSpec(
            "cancel_appointment",
            "Prepare a cancellation the user must confirm.",
            _obj({"appointment_id": {"type": "string"}, "reason": {"type": "string"}}, ["appointment_id"]),
        ),
        cancel_appointment,
    ),
    "reschedule_appointment": (
        ToolSpec(
            "reschedule_appointment",
            "Prepare a move to another open slot with the same professional; user confirms.",
            _obj(
                {"appointment_id": {"type": "string"}, "new_slot_id": {"type": "string"}},
                ["appointment_id", "new_slot_id"],
            ),
        ),
        reschedule_appointment,
    ),
    "get_patient_authorized_records": (
        ToolSpec(
            "get_patient_authorized_records",
            "List the patient's uploaded documents, only if the patient consented to Healer AI reading documents.",
            _obj({"patient_id": {"type": "string"}}),
        ),
        get_patient_authorized_records,
    ),
    "explain_lab_report": (
        ToolSpec(
            "explain_lab_report",
            "Extract values from a lab report the patient consented to share and compare them with the report's own "
            "reference ranges. Returns general information only.",
            _obj({"document_id": {"type": "string"}}, ["document_id"]),
        ),
        explain_lab_report,
    ),
    "create_follow_up_reminder": (
        ToolSpec(
            "create_follow_up_reminder",
            "Create a reminder for the user (local time, Africa/Kampala).",
            _obj(
                {"title": {"type": "string"}, "remind_at": {"type": "string", "description": "ISO 8601 date-time"}},
                ["title", "remind_at"],
            ),
        ),
        create_follow_up_reminder,
    ),
    "get_medical_information": (
        ToolSpec(
            "get_medical_information",
            "Look up reviewed general health information with its source.",
            _obj({"topic": {"type": "string"}}, ["topic"]),
        ),
        get_medical_information,
    ),
}


def specs() -> list[ToolSpec]:
    return [spec for spec, _ in TOOLS.values()]


def run(env: ToolEnv, name: str, args: dict[str, Any]) -> tuple[str, bool, str]:
    """Execute a tool. Returns (json_content, is_error, status) and records the execution."""
    entry = TOOLS.get(name)
    status, is_error = "executed", False
    if entry is None:
        result: dict[str, Any] = {"error": f"Unknown tool {name}"}
        status, is_error = "error", True
    else:
        try:
            with env.db.begin_nested():
                result = entry[1](env, args if isinstance(args, dict) else {})
        except ToolDenied as exc:
            result, status, is_error = {"error": str(exc), "code": "consent_required"}, "denied", True
        except Forbidden as exc:
            result, status, is_error = {"error": exc.message, "code": exc.code}, "denied", True
        except AppError as exc:
            result, status, is_error = {"error": exc.message, "code": exc.code}, "error", True
    if name not in CONSEQUENTIAL or is_error:
        env.db.add(
            AIToolExecution(
                conversation_id=env.conversation.id,
                user_id=env.user.id,
                tool_name=name,
                arguments=args if isinstance(args, dict) else {},
                status=status,
                result={"error": result.get("error")} if is_error else {},
            )
        )
    return json.dumps(result, default=str), is_error, status
