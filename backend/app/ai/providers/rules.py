"""Deterministic offline provider ("Basic assistant").

It recognises a small set of navigation intents with keyword rules and formats tool results into plain text.
It never generates medical content: information comes only from the curated knowledge base. The UI labels
responses from this provider as coming from the basic assistant, not a language model.
"""

from __future__ import annotations

import json
import re
import uuid
from datetime import timedelta
from typing import Any

from app.ai.providers.base import Completion, ToolCall, ToolSpec, TurnContext
from app.core.db import utcnow

_CATEGORY_WORDS = {
    "dentist": "dentist",
    "dental": "dentist",
    "tooth": "dentist",
    "teeth": "dentist",
    "nurse": "nurse",
    "midwife": "midwife",
    "physio": "physiotherapist",
    "physiotherapist": "physiotherapist",
    "optometrist": "optometrist",
    "eye test": "optometrist",
    "clinical officer": "clinical_officer",
    "doctor": "medical_doctor",
    "physician": "medical_doctor",
    "gp": "medical_doctor",
}
_SPECIALTY_WORDS = {
    "paediatric": "paediatrics",
    "pediatric": "paediatrics",
    "child doctor": "paediatrics",
    "children": "paediatrics",
    "gynae": "obstetrics_gynaecology",
    "gyne": "obstetrics_gynaecology",
    "pregnan": "obstetrics_gynaecology",
    "antenatal": "obstetrics_gynaecology",
    "skin": "dermatology",
    "dermatolog": "dermatology",
    "heart": "cardiology",
    "cardio": "cardiology",
    "mental health": "psychiatry",
    "psychiatr": "psychiatry",
    "eye": "ophthalmology",
    "ear": "ent",
    "nose": "ent",
    "throat": "ent",
    "bone": "orthopaedics",
    "orthop": "orthopaedics",
    "nutrition": "nutrition",
    "diet": "nutrition",
    "general practi": "general_practice",
    "family doctor": "family_medicine",
}
_CTYPE_WORDS = {
    "video": "video",
    "online": "video",
    "phone call": "audio",
    "audio": "audio",
    "call": "audio",
    "in person": "in_person",
    "in-person": "in_person",
    "clinic visit": "in_person",
}
_FACILITY_WORDS = {
    "hospital": "hospital",
    "clinic": "clinic",
    "laboratory": "laboratory",
    "lab ": "laboratory",
    "diagnostic": "diagnostic_centre",
    "scan": "diagnostic_centre",
    "x-ray": "diagnostic_centre",
    "health centre": "health_centre",
    "health center": "health_centre",
}

HELP = (
    "I'm the HEALER basic assistant. I can help you:\n"
    '• find verified professionals — e.g. "find a paediatrician for a video consultation"\n'
    '• see open times — "availability for option 1"\n'
    '• request an appointment — "book time 2" (you confirm before anything is sent)\n'
    '• check or cancel bookings — "my appointments", "cancel 1"\n'
    '• find verified facilities — "hospitals near me"\n'
    '• read general information — "what is a CBC?"\n'
    "I can't diagnose or give treatment advice. If this is an emergency, call 112 or go to the nearest "
    "emergency department."
)

_NUM = re.compile(r"\b(?:option|number|no\.?|time|slot|#)?\s*(\d{1,2})\b")


def _number(text: str) -> int | None:
    m = _NUM.search(text)
    return int(m.group(1)) if m else None


def _first(text: str, table: dict[str, str]) -> str | None:
    for word, value in table.items():
        if re.search(r"\b" + re.escape(word), text):
            return value
    return None


def _call(name: str, args: dict[str, Any]) -> Completion:
    return Completion(text="", tool_calls=[ToolCall(f"rules_{uuid.uuid4().hex[:12]}", name, args)], model="rules")


def _text(text: str) -> Completion:
    return Completion(text=text, model="rules")


class RulesProvider:
    name = "rules"

    def available(self) -> bool:
        return True

    def complete(
        self, system: str, transcript: list[dict[str, Any]], tools: list[ToolSpec], ctx: TurnContext
    ) -> Completion:
        last = transcript[-1]
        if last["role"] == "tool":
            return _text(self._format(last["results"]))
        return self._intent(last["text"], ctx)

    # --- intent recognition ----------------------------------------------------------------------------
    def _intent(self, raw: str, ctx: TurnContext) -> Completion:  # noqa: C901 - flat rule list
        t = f" {raw.lower().strip()} "
        st = ctx.state
        n = _number(t)

        m = re.search(r"remind me (?:in|after) (\d{1,3}) (hour|day|week)s? to (.+)", t)
        if m:
            qty, unit, what = int(m.group(1)), m.group(2), m.group(3).strip(" .?!")
            delta = {"hour": timedelta(hours=qty), "day": timedelta(days=qty), "week": timedelta(weeks=qty)}[unit]
            return _call(
                "create_follow_up_reminder", {"title": what[:200], "remind_at": (utcnow() + delta).isoformat()}
            )
        if re.search(r"\b(cancel)\b", t):
            appts = st.get("last_appointments") or []
            if n and 0 < n <= len(appts):
                return _call("cancel_appointment", {"appointment_id": appts[n - 1]})
            if len(appts) == 1 and not n:
                return _call("cancel_appointment", {"appointment_id": appts[0]})
            return _call("get_booking_status", {})
        if re.search(r"\b(book|request|reserve)\b", t) and st.get("last_slots"):
            slots = st["last_slots"]
            idx = (n or 1) - 1
            if 0 <= idx < len(slots):
                args: dict[str, Any] = {"slot_id": slots[idx]["slot_id"]}
                ctype = _first(t, _CTYPE_WORDS)
                if ctype:
                    args["consultation_type"] = ctype
                elif len(slots[idx].get("types") or []) == 1:
                    args["consultation_type"] = slots[idx]["types"][0]
                return _call("create_appointment_request", args)
        if re.search(r"\b(availab|open times|times|slots|when can|schedule for)", t) and st.get("last_professionals"):
            profs = st["last_professionals"]
            idx = (n or 1) - 1
            if 0 <= idx < len(profs):
                args = {"professional_id": profs[idx]["id"]}
                ctype = _first(t, _CTYPE_WORDS)
                if ctype:
                    args["consultation_type"] = ctype
                return _call("get_professional_availability", args)
        if re.search(r"\b(my appointments?|my bookings?|booking status|upcoming|status)\b", t):
            return _call("get_booking_status", {})
        if re.search(r"\b(my (lab|test)? ?results?|my reports?|my documents?|lab report)\b", t):
            docs = st.get("last_documents") or []
            if n and 0 < n <= len(docs) and re.search(r"\b(explain|read|open)\b", t):
                return _call("explain_lab_report", {"document_id": docs[n - 1]})
            return _call("get_patient_authorized_records", {})
        if re.search(r"\bexplain (report|document|result) ?(\d+)?", t) and st.get("last_documents"):
            docs = st["last_documents"]
            idx = (n or 1) - 1
            if 0 <= idx < len(docs):
                return _call("explain_lab_report", {"document_id": docs[idx]})
        m = re.search(r"\b(?:what is|what's|what are|explain|tell me about|meaning of)\s+(?:an? |the )?(.+)", t)
        if m and not _first(t, _FACILITY_WORDS):
            return _call("get_medical_information", {"topic": m.group(1).strip(" ?.!")})
        fac = _first(t, _FACILITY_WORDS)
        if fac and not _first(t, _CATEGORY_WORDS):
            return _call("find_nearby_facilities", {"category": fac})
        spec, cat = _first(t, _SPECIALTY_WORDS), _first(t, _CATEGORY_WORDS)
        if spec or cat or re.search(r"\b(find|book|appointment|see a|consult|need a)\b", t):
            args = {"near_me": ctx.has_location}
            if spec:
                args["specialty"] = spec
            if cat:
                args["category"] = cat
            elif spec:
                args["category"] = "medical_doctor"
            ctype = _first(t, _CTYPE_WORDS)
            if ctype:
                args["consultation_type"] = ctype
            return _call("search_verified_professionals", args)
        return _text(HELP)

    # --- formatting tool results -----------------------------------------------------------------------
    def _format(self, results: list[Any]) -> str:
        parts = []
        for r in results:
            data = json.loads(r.content)
            if r.is_error:
                parts.append(f"I couldn't do that: {str(data.get('error', 'something went wrong')).rstrip('.')}.")
                continue
            parts.append(_FORMATTERS.get(r.name, lambda d: "Done.")(data))
        return "\n\n".join(parts)


def _fmt_professionals(d: dict[str, Any]) -> str:
    if not d["results"]:
        return (
            "I couldn't find a verified professional matching that right now. Try a different specialty or "
            "consultation type, or widen the area."
        )
    lines = ["Here are verified professionals who are accepting bookings:"]
    for p in d["results"]:
        bits = [p["category"]]
        if p.get("distance_km") is not None:
            bits.append(f"{p['distance_km']} km away")
        if p.get("fee"):
            bits.append(f"fee {p['fee']}")
        if p.get("next_available"):
            bits.append(f"next opening {p['next_available']}")
        lines.append(f"{p['option']}. {p['name']} — " + ", ".join(bits))
    lines.append('Say "availability for option 1" to see open times.')
    return "\n".join(lines)


def _fmt_slots(d: dict[str, Any]) -> str:
    if not d["slots"]:
        return f"{d['professional']} has no open times in that period. You can join their waitlist in the app."
    lines = [f"Open times with {d['professional']}" + (f" (fee {d['fee']})" if d.get("fee") else "") + ":"]
    for s in d["slots"]:
        types = ", ".join(t.replace("_", " ") for t in s["consultation_types"])
        lines.append(f"{s['option']}. {s['starts_at']} — {types}")
    lines.append('Say "book time 1" to prepare a request. Times can change until the request is sent.')
    return "\n".join(lines)


def _fmt_pending(d: dict[str, Any]) -> str:
    return f"Please review: {d['summary']}\nNothing has been sent yet — press Confirm to go ahead, or Cancel."


def _fmt_appointments(d: dict[str, Any]) -> str:
    if not d["appointments"]:
        return "You have no active appointments."
    lines = ["Your appointments:"]
    for a in d["appointments"]:
        lines.append(f"{a['option']}. {a['professional']} — {a['starts_at']} — {a['status_meaning']}")
    return "\n".join(lines)


def _fmt_facilities(d: dict[str, Any]) -> str:
    if not d["results"]:
        return "I couldn't find a verified facility matching that nearby."
    lines = ["Verified facilities" + (" (nearest first)" if d.get("location_used") else "") + ":"]
    for f in d["results"]:
        dist = f" — {f['distance_km']} km" if f.get("distance_km") is not None else ""
        lines.append(f"{f['option']}. {f['name']} ({f['category'].replace('_', ' ')}), {f['address']}{dist}")
    return "\n".join(lines)


def _fmt_services(d: dict[str, Any]) -> str:
    if not d["services"]:
        return f"{d['facility']} has not published any services yet."
    return f"Services at {d['facility']}:\n" + "\n".join(
        f"• {s['name']}" + (f" — {s['price']}" if s.get("price") else "") for s in d["services"]
    )


def _fmt_documents(d: dict[str, Any]) -> str:
    if not d["documents"]:
        return "There are no documents in this record yet."
    return (
        "Your documents:\n"
        + "\n".join(f"{x['option']}. {x['title']} ({x['category'].replace('_', ' ')})" for x in d["documents"])
        + '\nSay "explain report 1" for a lab report.'
    )


def _fmt_labs(d: dict[str, Any]) -> str:
    if not d["values"]:
        return d.get("note") or (
            "I couldn't read values from this report. Please ask the clinician who ordered the test to explain it."
        )
    word = {
        "below_reference_range": "below the report's range",
        "above_reference_range": "above the report's range",
        "within_reference_range": "within the report's range",
    }
    lines = [f'Values from "{d["document"]}", compared with the ranges printed on the report:']
    for v in d["values"]:
        lines.append(
            f"• {v['test']}: {v['value']} {v['unit']} (range {v['report_reference_range']}) — {word[v['position']]}"
        )
    lines.append(
        "A value outside the range is not automatically a problem, and one inside it doesn't rule one out. "
        "Please discuss these results with the clinician who ordered the test."
    )
    return "\n".join(lines)


def _fmt_reminder(d: dict[str, Any]) -> str:
    return f'Reminder set: "{d["title"]}" on {d["remind_at"]}.'


def _fmt_info(d: dict[str, Any]) -> str:
    if not d["found"]:
        return (
            "I don't have reviewed information on that topic. A clinician can answer this — I can help you find "
            "one if you like."
        )
    return f"{d['title']}: {d['summary']}\n{d['when_to_see_a_professional']}\nSource: {d['source']} — {d['source_url']}"


_FORMATTERS = {
    "search_verified_professionals": _fmt_professionals,
    "get_professional_availability": _fmt_slots,
    "create_appointment_request": _fmt_pending,
    "cancel_appointment": _fmt_pending,
    "reschedule_appointment": _fmt_pending,
    "get_booking_status": _fmt_appointments,
    "find_nearby_facilities": _fmt_facilities,
    "get_facility_services": _fmt_services,
    "get_patient_authorized_records": _fmt_documents,
    "explain_lab_report": _fmt_labs,
    "create_follow_up_reminder": _fmt_reminder,
    "get_medical_information": _fmt_info,
}
