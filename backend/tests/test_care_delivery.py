"""Records, clinical notes, payments (sandbox), messaging, referrals, operations, worker and seed."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import DBAPIError

from app.core.config import get_settings
from app.core.db import session_factory
from app.core.security import hmac_sha256_hex
from app.modules.audit.models import AuditEvent
from app.modules.identity.models import Role
from app.modules.notifications.models import Notification, OutboundMessage, Reminder
from app.modules.payments.models import PaymentEvent
from app.modules.records.models import ClinicalNote
from app.worker import run_once
from tests.factories import API, PDF, make_ops, register, verified_professional


def _confirmed_appointment(client, pro=None, patient=None, hours=48):
    pro = pro or verified_professional(client, display_name="Demo Carer")
    patient = patient or register(client)
    start = datetime.now(UTC).replace(microsecond=0) + timedelta(hours=hours)
    slot = client.post(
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
    ).json()["created"][0]
    r = client.post(
        f"{API}/appointments",
        headers={**patient["h"], "Idempotency-Key": uuid.uuid4().hex},
        json={
            "patient_id": patient["me"]["patient_profile_id"],
            "slot_id": slot["id"],
            "consultation_type": "in_person",
            "acknowledged_request_not_confirmed": True,
        },
    )
    assert r.status_code == 201, r.text
    appt = r.json()
    r = client.post(f"{API}/appointments/{appt['id']}/respond", headers=pro["h"], json={"action": "confirm"})
    assert r.status_code == 200, r.text
    return pro, patient, r.json()


def _count(model, *where):
    db = session_factory()()
    try:
        return db.execute(select(func.count()).select_from(model).where(*where)).scalar_one()
    finally:
        db.close()


# --- records --------------------------------------------------------------------------------------------


def _upload(client, user, patient_id, data=PDF, name="report.pdf"):
    return client.post(
        f"{API}/records/documents",
        headers=user["h"],
        data={"patient_id": patient_id, "category": "lab_report", "title": "Demo report"},
        files={"file": (name, data, "application/octet-stream")},
    )


def test_documents_are_encrypted_and_access_requires_consent(client):
    pro, pat, _ = _confirmed_appointment(client)
    pid = pat["me"]["patient_profile_id"]
    r = _upload(client, pat, pid)
    assert r.status_code == 201, r.text
    doc = r.json()
    assert client.get(f"{API}/records/documents/{doc['id']}/download", headers=pat["h"]).content == PDF
    # Not stored in plaintext on disk.
    import pathlib

    root = pathlib.Path(get_settings().file_storage_dir)
    assert not any(PDF in f.read_bytes() for f in root.rglob("*") if f.is_file())
    # Rejects disguised executables.
    assert _upload(client, pat, pid, b"MZ\x90\x00fake", "x.pdf").json()["error"]["code"] == "unsupported_file_type"

    # Professional without consent: denied and audited.
    assert client.get(f"{API}/records/documents", headers=pro["h"], params={"patient_id": pid}).status_code == 403
    assert _count(AuditEvent, AuditEvent.outcome == "denied", AuditEvent.subject_patient_id == uuid.UUID(pid)) >= 1
    r = client.post(
        f"{API}/consents",
        headers=pat["h"],
        json={
            "patient_id": pid,
            "grantee_type": "professional",
            "grantee_id": pro["profile"]["id"],
            "purpose": "Share my reports",
            "scopes": ["documents"],
            "duration_days": 7,
        },
    )
    assert r.status_code == 201, r.text
    assert len(client.get(f"{API}/records/documents", headers=pro["h"], params={"patient_id": pid}).json()) == 1
    client.post(f"{API}/consents/{r.json()['id']}/revoke", headers=pat["h"])
    assert client.get(f"{API}/records/documents", headers=pro["h"], params={"patient_id": pid}).status_code == 403

    other = register(client)
    assert client.get(f"{API}/records/documents/{doc['id']}/download", headers=other["h"]).status_code == 403
    assert client.delete(f"{API}/records/documents/{doc['id']}", headers=pat["h"]).status_code == 204
    assert client.get(f"{API}/records/documents", headers=pat["h"], params={"patient_id": pid}).json() == []


def test_signed_clinical_notes_are_immutable(client):
    pro, pat, appt = _confirmed_appointment(client)
    pid = pat["me"]["patient_profile_id"]
    note = client.post(
        f"{API}/records/appointments/{appt['id']}/notes", headers=pro["h"], json={"body": "Synthetic note."}
    ).json()
    # Patients do not see drafts.
    assert client.get(f"{API}/records/notes", headers=pat["h"], params={"patient_id": pid}).json() == []
    assert (
        client.patch(
            f"{API}/records/notes/{note['id']}", headers=pro["h"], json={"body": "Synthetic note, edited."}
        ).status_code
        == 200
    )
    assert client.post(f"{API}/records/notes/{note['id']}/sign", headers=pro["h"]).json()["status"] == "signed"
    r = client.patch(f"{API}/records/notes/{note['id']}", headers=pro["h"], json={"body": "tamper"})
    assert r.status_code == 409
    seen = client.get(f"{API}/records/notes", headers=pat["h"], params={"patient_id": pid}).json()
    assert [n["body"] for n in seen] == ["Synthetic note, edited."]
    amend = client.post(
        f"{API}/records/appointments/{appt['id']}/notes",
        headers=pro["h"],
        json={"body": "Correction.", "amends_note_id": note["id"]},
    )
    assert amend.status_code == 201
    # The database itself refuses changes to signed notes.
    db = session_factory()()
    with pytest.raises(DBAPIError, match="immutable"):
        db.execute(text("UPDATE clinical_notes SET body = 'x' WHERE id = :id"), {"id": note["id"]})
    db.rollback()
    db.close()
    assert _count(ClinicalNote) == 2


def test_record_export(client):
    pro, pat, appt = _confirmed_appointment(client)
    pid = pat["me"]["patient_profile_id"]
    _upload(client, pat, pid)
    r = client.get(f"{API}/records/export", headers=pat["h"], params={"patient_id": pid})
    assert r.status_code == 200
    body = r.json()
    assert body["format"] == "healer-export-v1" and len(body["appointments"]) == 1 and len(body["documents"]) == 1
    assert client.get(f"{API}/records/export", headers=pro["h"], params={"patient_id": pid}).status_code == 403


# --- payments -------------------------------------------------------------------------------------------


def _pay(client, pat, appt, key=None, method="sandbox"):
    return client.post(
        f"{API}/payments",
        headers={**pat["h"], "Idempotency-Key": key or uuid.uuid4().hex},
        json={"appointment_id": appt["id"], "method": method},
    )


def test_sandbox_payment_lifecycle_does_not_confirm_appointments(client):
    pro = verified_professional(client, display_name="Demo Payee")
    pat = register(client)
    start = datetime.now(UTC).replace(microsecond=0) + timedelta(hours=30)
    slot = client.post(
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
    ).json()["created"][0]
    appt = client.post(
        f"{API}/appointments",
        headers={**pat["h"], "Idempotency-Key": uuid.uuid4().hex},
        json={
            "patient_id": pat["me"]["patient_profile_id"],
            "slot_id": slot["id"],
            "consultation_type": "in_person",
            "acknowledged_request_not_confirmed": True,
        },
    ).json()
    r = _pay(client, pat, appt, key="pay-key-0001")
    assert r.status_code == 201, r.text
    pay = r.json()
    assert pay["environment"] == "sandbox" and pay["status"] == "pending" and pay["amount"] == 50000
    assert _pay(client, pat, appt, key="pay-key-0001").json()["id"] == pay["id"]  # idempotent
    assert _pay(client, pat, appt).status_code == 409  # one live payment per appointment

    r = client.post(f"{API}/payments/{pay['id']}/sandbox/simulate", headers=pat["h"], json={"outcome": "succeeded"})
    assert r.json()["result"] == "applied"
    assert client.get(f"{API}/payments/{pay['id']}", headers=pat["h"]).json()["status"] == "succeeded"
    # Paying does not confirm the appointment.
    assert client.get(f"{API}/appointments/{appt['id']}", headers=pat["h"]).json()["status"] == "requested"
    db = session_factory()()
    n = db.execute(select(Notification).where(Notification.kind == "payment.succeeded")).scalar_one()
    assert n.body.startswith("SANDBOX TEST") and "does not confirm the appointment" in n.body
    db.close()

    # Duplicate webhook delivery is ignored.
    event = r.json()["event"]
    raw = json.dumps(event).encode()
    sig = hmac_sha256_hex(get_settings().sandbox_webhook_secret, raw)
    r2 = client.post(f"{API}/payments/webhooks/sandbox", content=raw, headers={"X-Healer-Signature": sig})
    assert r2.json()["result"] == "duplicate"
    # Bad signatures are rejected and recorded.
    r3 = client.post(f"{API}/payments/webhooks/sandbox", content=raw, headers={"X-Healer-Signature": "0" * 64})
    assert r3.status_code == 401
    assert _count(PaymentEvent, PaymentEvent.signature_valid.is_(False)) == 1

    # Refund: requested by the payer, decided by an ops admin.
    rf = client.post(
        f"{API}/payments/{pay['id']}/refunds", headers=pat["h"], json={"amount": 20000, "reason": "Changed plans"}
    )
    assert rf.status_code == 201
    assert (
        client.post(
            f"{API}/payments/{pay['id']}/refunds", headers=pat["h"], json={"amount": 999999, "reason": "too much"}
        ).status_code
        == 400
    )
    admin = make_ops(client, Role.OPS_ADMIN)
    d = client.post(f"{API}/ops/payments/refunds/{rf.json()['id']}/decide", headers=admin["h"], json={"approve": True})
    assert d.json()["status"] == "processed"
    p2 = client.get(f"{API}/payments/{pay['id']}", headers=pat["h"]).json()
    assert p2["status"] == "partially_refunded" and p2["refunded_amount"] == 20000
    rec = client.get(f"{API}/ops/payments/reconciliation", headers=admin["h"]).json()
    assert [x["id"] for x in rec["unreconciled"]] == [pay["id"]] and len(rec["invalid_webhooks"]) == 1


def test_unconfigured_providers_are_not_faked(client):
    _, pat, appt = _confirmed_appointment(client)
    r = _pay(client, pat, appt, method="mtn_momo")
    assert r.status_code == 503 and r.json()["error"]["code"] == "integration_not_configured"
    other = register(client)
    assert _pay(client, other, appt).status_code == 404


# --- messaging and referrals ----------------------------------------------------------------------------


def test_appointment_messaging_is_private_to_participants(client):
    pro, pat, appt = _confirmed_appointment(client)
    r = client.post(f"{API}/appointments/{appt['id']}/messages", headers=pat["h"], json={"body": "Synthetic hello"})
    assert r.status_code == 201
    assert (
        client.post(
            f"{API}/appointments/{appt['id']}/messages", headers=pro["h"], json={"body": "Synthetic reply"}
        ).status_code
        == 201
    )
    msgs = client.get(f"{API}/appointments/{appt['id']}/messages", headers=pro["h"]).json()
    assert [m["body"] for m in msgs] == ["Synthetic hello", "Synthetic reply"]
    assert client.get(f"{API}/appointments/{appt['id']}/messages", headers=register(client)["h"]).status_code == 404
    db = session_factory()()
    bodies = db.execute(select(OutboundMessage.body)).scalars().all()
    assert not any("Synthetic hello" in b for b in bodies)  # message text never leaves via email/SMS
    db.close()


def test_referral_flow(client):
    ops = make_ops(client)
    pro, pat, appt = _confirmed_appointment(client, pro=verified_professional(client, ops, display_name="Demo A"))
    target = verified_professional(client, ops, display_name="Demo B", specialties=("cardiology",))
    r = client.post(
        f"{API}/referrals",
        headers=pro["h"],
        json={
            "source_appointment_id": appt["id"],
            "to_professional_id": target["profile"]["id"],
            "reason": "Synthetic referral for review",
            "urgency": "soon",
        },
    )
    assert r.status_code == 201, r.text
    ref = r.json()
    assert [x["id"] for x in client.get(f"{API}/referrals", headers=pat["h"]).json()] == [ref["id"]]
    assert (
        client.post(f"{API}/referrals/{ref['id']}/respond", headers=pro["h"], json={"action": "accept"}).status_code
        == 403
    )
    assert (
        client.post(f"{API}/referrals/{ref['id']}/respond", headers=target["h"], json={"action": "accept"}).json()[
            "status"
        ]
        == "accepted"
    )
    unrelated = verified_professional(client, ops, display_name="Demo C")
    assert (
        client.post(
            f"{API}/referrals",
            headers=unrelated["h"],
            json={
                "source_appointment_id": appt["id"],
                "to_professional_id": target["profile"]["id"],
                "reason": "Not my patient",
            },
        ).status_code
        == 404
    )


# --- operations -----------------------------------------------------------------------------------------


def test_support_incidents_audit_and_roles(client):
    pat = register(client)
    t = client.post(
        f"{API}/support/tickets",
        headers=pat["h"],
        json={"category": "data_request", "subject": "Export my data", "body": "Please help"},
    ).json()
    support = make_ops(client, Role.OPS_SUPPORT)
    admin = make_ops(client, Role.OPS_ADMIN)
    assert client.get(f"{API}/ops/support/tickets", headers=pat["h"]).status_code == 403
    assert client.get(f"{API}/ops/support/tickets", headers=support["h"]).json()["total"] == 1
    assert (
        client.patch(
            f"{API}/ops/support/tickets/{t['id']}", headers=support["h"], json={"status": "resolved"}
        ).status_code
        == 400
    )
    r = client.patch(
        f"{API}/ops/support/tickets/{t['id']}",
        headers=support["h"],
        json={"status": "resolved", "resolution": "Sent export instructions", "assign_to_me": True},
    )
    assert r.json()["status"] == "resolved"

    inc = client.post(
        f"{API}/ops/incidents",
        headers=support["h"],
        json={"kind": "ai_safety", "severity": "high", "title": "Synthetic test incident", "description": "Test"},
    ).json()
    assert client.patch(
        f"{API}/ops/incidents/{inc['id']}", headers=support["h"], json={"status": "resolved", "resolution": "Fixed"}
    ).json()["resolved_at"]

    assert client.get(f"{API}/ops/audit", headers=support["h"]).status_code == 403
    audit = client.get(f"{API}/ops/audit", headers=admin["h"], params={"action": "support."}).json()
    assert {a["action"] for a in audit} >= {"support.ticket_opened", "support.ticket_updated"}

    ov = client.get(f"{API}/ops/analytics/overview", headers=support["h"]).json()
    assert ov["open_incidents"] == {} and ov["users_new"] >= 3

    target = client.get(f"{API}/ops/users", headers=admin["h"], params={"q": pat["email"]}).json()[0]
    r = client.post(
        f"{API}/ops/users/{target['id']}/roles", headers=admin["h"], json={"role": "ops_verifier", "action": "grant"}
    )
    assert "ops_verifier" in r.json()["roles"]
    assert (
        client.post(
            f"{API}/ops/users/{target['id']}/roles",
            headers=admin["h"],
            json={"role": "professional", "action": "grant"},
        ).status_code
        == 400
    )
    me = client.get(f"{API}/me", headers=admin["h"]).json()
    assert (
        client.post(
            f"{API}/ops/users/{me['id']}/roles", headers=admin["h"], json={"role": "ops_admin", "action": "revoke"}
        ).json()["error"]["code"]
        == "self_demotion"
    )
    r = client.post(
        f"{API}/ops/users/{target['id']}/status",
        headers=admin["h"],
        json={"status": "disabled", "reason": "Synthetic test"},
    )
    assert r.json()["status"] == "disabled"
    assert client.get(f"{API}/me", headers=pat["h"]).status_code == 401


# --- worker and seed ------------------------------------------------------------------------------------


def test_worker_delivers_outbox_scrubs_bodies_and_sends_reminders(client):
    pat = register(client)
    r = client.post(
        f"{API}/reminders",
        headers=pat["h"],
        json={"title": "Synthetic follow-up", "remind_at": (datetime.now(UTC) + timedelta(minutes=5)).isoformat()},
    )
    assert r.status_code == 201
    db = session_factory()()
    db.get(Reminder, r.json()["id"]).remind_at = datetime.now(UTC) - timedelta(minutes=1)
    db.commit()
    db.close()
    results = run_once()
    assert results["outbox"] >= 1 and results["reminders"] == 1 and -1 not in results.values()
    db = session_factory()()
    msgs = db.execute(select(OutboundMessage)).scalars().all()
    assert msgs and all(m.status in ("sent", "skipped") for m in msgs)
    assert all(m.body in ("[delivered]", "[not delivered]") for m in msgs)  # codes are not retained
    assert db.execute(select(Notification).where(Notification.kind == "reminder.due")).scalar_one()
    db.close()


def test_seed_creates_only_synthetic_marked_data(client, monkeypatch):
    from app.seed import seed

    monkeypatch.setenv("HEALER_DEMO_PASSWORD", "Synthetic-Pass-2026!")
    out = seed()
    assert out["status"] == "seeded" and seed()["status"] == "already seeded"
    r = client.get(f"{API}/discovery/professionals").json()
    assert r["total"] == 4 and all(p["display_name"].startswith("Demo") for p in r["items"])
    db = session_factory()()
    reasons = db.execute(text("SELECT DISTINCT decision_reason FROM verification_cases")).scalars().all()
    assert reasons == ["SEEDED DEMO DATA — no real verification performed"]
    db.close()
