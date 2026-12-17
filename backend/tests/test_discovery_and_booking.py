from __future__ import annotations

import threading
import uuid
from datetime import UTC, date, datetime, time, timedelta

from fastapi.testclient import TestClient
from sqlalchemy import select

from app.modules.appointments.models import Appointment, AppointmentSlot
from app.modules.appointments.service import expire_stale_requests, send_reminders
from app.modules.notifications.models import Notification
from tests.factories import API, make_ops, register, verified_professional

# Synthetic Kampala coordinates
KAMPALA_CENTRE = (0.3136, 32.5811)
NTINDA = (0.3540, 32.6140)  # ~5.9 km from centre
ENTEBBE = (0.0512, 32.4637)  # ~31.9 km from centre


def _slot(client, pro, hours_from_now=48, minutes=30, types=("in_person", "video")):
    start = datetime.now(UTC).replace(microsecond=0) + timedelta(hours=hours_from_now)
    r = client.post(
        f"{API}/professionals/me/slots",
        headers=pro["h"],
        json={
            "slots": [
                {
                    "starts_at": start.isoformat(),
                    "ends_at": (start + timedelta(minutes=minutes)).isoformat(),
                    "consultation_types": list(types),
                }
            ]
        },
    )
    assert r.status_code == 201, r.text
    return r.json()["created"][0]


def _book(client, patient, slot, key=None, ctype="in_person", **extra):
    return client.post(
        f"{API}/appointments",
        headers={**patient["h"], "Idempotency-Key": key or uuid.uuid4().hex},
        json={
            "patient_id": patient["me"]["patient_profile_id"],
            "slot_id": slot["id"],
            "consultation_type": ctype,
            "acknowledged_request_not_confirmed": True,
            **extra,
        },
    )


# --- discovery -----------------------------------------------------------------------------------------


def test_discovery_only_returns_verified_bookable_professionals(client):
    ops = make_ops(client)
    v = verified_professional(client, ops, display_name="Demo Verified")
    register(client, "professional")  # unverified: must never appear
    r = client.get(f"{API}/discovery/professionals").json()
    assert [x["id"] for x in r["items"]] == [v["profile"]["id"]]
    assert r["items"][0]["verification_status"] == "verified"


def test_geospatial_search_orders_by_distance_and_filters_radius(client):
    ops = make_ops(client)
    near = verified_professional(client, ops, location=NTINDA, display_name="Demo Near")
    far = verified_professional(client, ops, location=ENTEBBE, display_name="Demo Far")
    r = client.get(f"{API}/discovery/professionals", params={"lat": KAMPALA_CENTRE[0], "lng": KAMPALA_CENTRE[1]}).json()
    ids = [x["id"] for x in r["items"]]
    assert ids == [near["profile"]["id"], far["profile"]["id"]]
    d_near, d_far = r["items"][0]["distance_km"], r["items"][1]["distance_km"]
    assert 5 < d_near < 7 and 30 < d_far < 34  # computed by PostGIS on the WGS84 spheroid
    r = client.get(
        f"{API}/discovery/professionals", params={"lat": KAMPALA_CENTRE[0], "lng": KAMPALA_CENTRE[1], "radius_km": 10}
    ).json()
    assert [x["id"] for x in r["items"]] == [near["profile"]["id"]]


def test_filters_specialty_language_availability(client):
    ops = make_ops(client)
    eye = verified_professional(client, ops, specialties=["ophthalmology"], languages=["en", "lg"])
    gp = verified_professional(client, ops, specialties=["general_practice"], languages=["en"])
    q = client.get(f"{API}/discovery/professionals", params={"specialty": "ophthalmology", "language": "lg"}).json()
    assert [x["id"] for x in q["items"]] == [eye["profile"]["id"]]
    _slot(client, gp, hours_from_now=5)
    now = datetime.now(UTC)
    q = client.get(
        f"{API}/discovery/professionals",
        params={"available_from": now.isoformat(), "available_to": (now + timedelta(hours=12)).isoformat()},
    ).json()
    assert [x["id"] for x in q["items"]] == [gp["profile"]["id"]]
    assert q["items"][0]["next_available"] is not None


def test_facility_search_by_service_and_distance(client, db):
    admin = register(client)
    ops = make_ops(client)
    r = client.post(
        f"{API}/facilities",
        headers=admin["h"],
        json={
            "name": "Demo Lab",
            "legal_name": "Demo Lab Ltd",
            "category": "laboratory",
            "address": "Ntinda",
            "location": {"lat": NTINDA[0], "lng": NTINDA[1]},
            "licence_number": "L-1",
            "licence_expires_on": (date.today() + timedelta(days=200)).isoformat(),
        },
    )
    fid = r.json()["id"]
    client.post(
        f"{API}/facilities/{fid}/services",
        headers=admin["h"],
        json={"name": "Full blood count", "department": "Haematology"},
    )
    case = client.post(f"{API}/facilities/{fid}/verification/submit", headers=admin["h"]).json()
    client.post(f"{API}/ops/verification/cases/{case['id']}/start", headers=ops["h"])
    checks = {k: True for k in ("legal_entity", "facility_licence", "licence_validity", "location", "services_scope")}
    client.post(
        f"{API}/ops/verification/cases/{case['id']}/approve",
        headers=ops["h"],
        json={"checks": checks, "valid_until": (date.today() + timedelta(days=100)).isoformat()},
    )
    r = client.get(
        f"{API}/discovery/facilities", params={"service": "blood", "lat": KAMPALA_CENTRE[0], "lng": KAMPALA_CENTRE[1]}
    ).json()
    assert r["total"] == 1 and 5 < r["items"][0]["distance_km"] < 7
    assert client.get(f"{API}/discovery/facilities", params={"service": "x-ray"}).json()["total"] == 0


# --- booking lifecycle ---------------------------------------------------------------------------------


def test_booking_request_is_not_confirmed_until_professional_accepts(client):
    pro = verified_professional(client)
    pat = register(client)
    slot = _slot(client, pro)
    r = _book(client, pat, slot, confirm_fee=50000)
    assert r.status_code == 201, r.text
    appt = r.json()
    assert appt["status"] == "requested" and "awaiting confirmation" in appt["status_label"]
    # the slot is no longer offered
    avail = client.get(f"{API}/professionals/{pro['profile']['id']}/availability").json()
    assert slot["id"] not in [s["id"] for s in avail]
    # professional sees it and confirms
    pending = client.get(
        f"{API}/professionals/me/appointments", headers=pro["h"], params={"status": "requested"}
    ).json()
    assert pending["total"] == 1
    r = client.post(
        f"{API}/appointments/{appt['id']}/respond",
        headers=pro["h"],
        json={"action": "confirm", "meeting_link": "https://meet.example.com/demo"},
    )
    assert r.json()["status"] == "confirmed"
    detail = client.get(f"{API}/appointments/{appt['id']}", headers=pat["h"]).json()
    assert [e["to_status"] for e in detail["events"]] == ["requested", "confirmed"]
    notes = client.get(f"{API}/notifications", headers=pat["h"]).json()["items"]
    assert any(n["kind"] == "appointment.confirmed" for n in notes)


def test_requires_acknowledgement_and_current_fee(client):
    pro = verified_professional(client, fee=40000)
    pat = register(client)
    slot = _slot(client, pro)
    r = client.post(
        f"{API}/appointments",
        headers={**pat["h"], "Idempotency-Key": uuid.uuid4().hex},
        json={
            "patient_id": pat["me"]["patient_profile_id"],
            "slot_id": slot["id"],
            "consultation_type": "in_person",
            "acknowledged_request_not_confirmed": False,
        },
    )
    assert r.json()["error"]["code"] == "acknowledgement_required"
    r = _book(client, pat, slot, confirm_fee=10000)
    assert r.json()["error"]["code"] == "fee_changed"


def test_double_booking_prevented_sequentially(client):
    pro = verified_professional(client)
    a, b = register(client), register(client)
    slot = _slot(client, pro)
    assert _book(client, a, slot).status_code == 201
    r = _book(client, b, slot)
    assert r.status_code == 409 and r.json()["error"]["code"] == "slot_unavailable"


def test_double_booking_prevented_under_concurrency(client):
    from app.main import app

    pro = verified_professional(client)
    patients = [register(client) for _ in range(6)]
    slot = _slot(client, pro)
    results: list[int] = []
    barrier = threading.Barrier(len(patients))

    def attempt(pat):
        c = TestClient(app)
        barrier.wait()
        results.append(_book(c, pat, slot).status_code)

    threads = [threading.Thread(target=attempt, args=(p,)) for p in patients]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(results).count(201) == 1, results
    assert all(code in (201, 409) for code in results), results


def test_overlapping_slots_rejected_by_database(client):
    pro = verified_professional(client)
    _slot(client, pro, hours_from_now=30, minutes=60)
    start = datetime.now(UTC).replace(microsecond=0) + timedelta(hours=30, minutes=30)
    r = client.post(
        f"{API}/professionals/me/slots",
        headers=pro["h"],
        json={
            "slots": [
                {
                    "starts_at": start.isoformat(),
                    "ends_at": (start + timedelta(minutes=30)).isoformat(),
                    "consultation_types": ["in_person"],
                }
            ]
        },
    )
    assert r.status_code == 409 and r.json()["error"]["code"] == "slot_overlap"


def test_idempotent_booking(client):
    pro = verified_professional(client)
    pat = register(client)
    slot = _slot(client, pro)
    r1 = _book(client, pat, slot, key="same-key-123")
    r2 = _book(client, pat, slot, key="same-key-123")
    assert r1.status_code == 201 and r2.status_code == 201 and r1.json()["id"] == r2.json()["id"]


def test_decline_frees_slot_and_notifies_waitlist(client):
    pro = verified_professional(client)
    a, waiter = register(client), register(client)
    slot = _slot(client, pro, hours_from_now=50)
    appt = _book(client, a, slot).json()
    now = datetime.now(UTC)
    r = client.post(
        f"{API}/waitlist",
        headers=waiter["h"],
        json={
            "patient_id": waiter["me"]["patient_profile_id"],
            "professional_id": pro["profile"]["id"],
            "earliest": now.isoformat(),
            "latest": (now + timedelta(days=5)).isoformat(),
        },
    )
    assert r.status_code == 201
    r = client.post(
        f"{API}/appointments/{appt['id']}/respond",
        headers=pro["h"],
        json={"action": "decline", "note": "Away that day"},
    )
    assert r.json()["status"] == "declined"
    assert _book(client, waiter, slot).status_code == 201  # freed slot is bookable again
    kinds = [n["kind"] for n in client.get(f"{API}/notifications", headers=waiter["h"]).json()["items"]]
    assert "waitlist.slot_available" in kinds


def test_propose_alternative_and_accept(client):
    pro = verified_professional(client)
    pat = register(client)
    s1, s2 = _slot(client, pro, 40), _slot(client, pro, 64)
    appt = _book(client, pat, s1).json()
    r = client.post(
        f"{API}/appointments/{appt['id']}/respond",
        headers=pro["h"],
        json={"action": "propose", "proposed_slot_id": s2["id"]},
    )
    assert r.json()["status"] == "change_proposed"
    r = client.post(f"{API}/appointments/{appt['id']}/proposal", headers=pat["h"], json={"accept": True})
    body = r.json()
    assert body["status"] == "confirmed" and body["starts_at"].startswith(s2["starts_at"][:16])
    avail = [s["id"] for s in client.get(f"{API}/professionals/{pro['profile']['id']}/availability").json()]
    assert s1["id"] in avail and s2["id"] not in avail


def test_cancellation_by_patient_and_professional(client):
    pro = verified_professional(client)
    pat = register(client)
    s1, s2 = _slot(client, pro, 40), _slot(client, pro, 70)
    a1 = _book(client, pat, s1).json()
    r = client.post(f"{API}/appointments/{a1['id']}/cancel", headers=pat["h"], json={"reason": "Feeling better"})
    assert r.json()["status"] == "cancelled"
    assert s1["id"] in [s["id"] for s in client.get(f"{API}/professionals/{pro['profile']['id']}/availability").json()]
    a2 = _book(client, pat, s2).json()
    client.post(f"{API}/appointments/{a2['id']}/respond", headers=pro["h"], json={"action": "confirm"})
    r = client.post(f"{API}/appointments/{a2['id']}/cancel", headers=pro["h"], json={"reason": "Emergency surgery"})
    assert r.json()["status"] == "cancelled"
    # the professional withdrew that time, so it is not re-offered
    assert s2["id"] not in [
        s["id"] for s in client.get(f"{API}/professionals/{pro['profile']['id']}/availability").json()
    ]
    kinds = [n["kind"] for n in client.get(f"{API}/notifications", headers=pat["h"]).json()["items"]]
    assert "appointment.cancelled" in kinds


def test_reschedule(client):
    pro = verified_professional(client)
    pat = register(client)
    s1, s2 = _slot(client, pro, 40), _slot(client, pro, 80)
    a1 = _book(client, pat, s1).json()
    r = client.post(
        f"{API}/appointments/{a1['id']}/reschedule",
        headers={**pat["h"], "Idempotency-Key": uuid.uuid4().hex},
        json={"new_slot_id": s2["id"]},
    )
    assert r.status_code == 200 and r.json()["status"] == "requested"
    assert client.get(f"{API}/appointments/{a1['id']}", headers=pat["h"]).json()["status"] == "cancelled"


def test_other_users_cannot_see_or_change_appointments(client):
    pro = verified_professional(client)
    other_pro = verified_professional(client)
    pat, stranger = register(client), register(client)
    appt = _book(client, pat, _slot(client, pro)).json()
    assert client.get(f"{API}/appointments/{appt['id']}", headers=stranger["h"]).status_code == 404
    assert client.post(f"{API}/appointments/{appt['id']}/cancel", headers=stranger["h"], json={}).status_code == 404
    r = client.post(f"{API}/appointments/{appt['id']}/respond", headers=other_pro["h"], json={"action": "confirm"})
    assert r.status_code == 404
    # a patient cannot book on behalf of someone they have no relationship with
    r = client.post(
        f"{API}/appointments",
        headers={**stranger["h"], "Idempotency-Key": uuid.uuid4().hex},
        json={
            "patient_id": pat["me"]["patient_profile_id"],
            "slot_id": _slot(client, pro, 90)["id"],
            "consultation_type": "in_person",
            "acknowledged_request_not_confirmed": True,
        },
    )
    assert r.status_code == 403


def test_suspended_professional_cannot_receive_bookings(client):
    pro = verified_professional(client)
    slot = _slot(client, pro)
    client.post(
        f"{API}/ops/verification/professional/{pro['profile']['id']}/suspend",
        headers=pro["ops"]["h"],
        json={"reason": "Investigation"},
    )
    r = _book(client, register(client), slot)
    assert r.json()["error"]["code"] == "professional_unavailable"
    assert client.get(f"{API}/professionals/{pro['profile']['id']}/availability").json() == []


def test_home_visit_requires_location_within_radius(client):
    pro = verified_professional(
        client, location=KAMPALA_CENTRE, consultation_types=("in_person", "home_visit"), home_visit_radius_km=10
    )
    pat = register(client)
    slot = _slot(client, pro, types=("home_visit",))
    r = _book(
        client,
        pat,
        slot,
        ctype="home_visit",
        home_visit_address="Entebbe",
        home_visit_location={"lat": ENTEBBE[0], "lng": ENTEBBE[1]},
    )
    assert r.json()["error"]["code"] == "outside_service_area"
    assert 30 < r.json()["error"]["details"]["distance_km"] < 34
    r = _book(
        client,
        pat,
        slot,
        ctype="home_visit",
        home_visit_address="Ntinda",
        home_visit_location={"lat": NTINDA[0], "lng": NTINDA[1]},
    )
    assert r.status_code == 201 and r.json()["status"] == "requested"


def test_generate_weekly_slots(client):
    pro = verified_professional(client)
    start = date.today() + timedelta(days=1)
    r = client.post(
        f"{API}/professionals/me/slots/generate",
        headers=pro["h"],
        json={
            "from_date": start.isoformat(),
            "to_date": (start + timedelta(days=6)).isoformat(),
            "weekdays": [0, 1, 2, 3, 4],
            "start_time": "09:00",
            "end_time": "12:00",
            "slot_minutes": 30,
            "consultation_types": ["in_person"],
        },
    )
    assert r.status_code == 201
    assert len(r.json()["created"]) == 5 * 6
    # regenerating skips overlaps rather than duplicating
    r = client.post(
        f"{API}/professionals/me/slots/generate",
        headers=pro["h"],
        json={
            "from_date": start.isoformat(),
            "to_date": (start + timedelta(days=6)).isoformat(),
            "weekdays": [0, 1, 2, 3, 4],
            "start_time": "09:00",
            "end_time": "12:00",
            "slot_minutes": 30,
            "consultation_types": ["in_person"],
        },
    )
    assert r.json()["created"] == [] and r.json()["skipped_overlaps"] == 30
    _ = time


def test_outcome_requires_start_and_reminders_and_expiry(client, db):
    pro = verified_professional(client)
    pat = register(client)
    s1, s2 = _slot(client, pro, 20), _slot(client, pro, 30)
    a1 = _book(client, pat, s1).json()
    client.post(f"{API}/appointments/{a1['id']}/respond", headers=pro["h"], json={"action": "confirm"})
    r = client.post(f"{API}/appointments/{a1['id']}/outcome", headers=pro["h"], json={"outcome": "completed"})
    assert r.json()["error"]["code"] == "appointment_not_started"
    assert send_reminders(db) == 1
    db.commit()
    assert send_reminders(db) == 0  # only once
    kinds = db.execute(select(Notification.kind)).scalars().all()
    assert "appointment.reminder" in kinds
    # an unanswered request whose time has passed expires
    a2 = _book(client, pat, s2).json()
    slot = db.get(AppointmentSlot, uuid.UUID(s2["id"]))
    slot.starts_at = datetime.now(UTC) - timedelta(minutes=5)
    slot.ends_at = datetime.now(UTC) + timedelta(minutes=25)
    db.commit()
    assert expire_stale_requests(db) == 1
    db.commit()
    assert db.get(Appointment, uuid.UUID(a2["id"])).status == "expired"
