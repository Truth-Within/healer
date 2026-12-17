from __future__ import annotations

from datetime import date, timedelta

from sqlalchemy import select

from app.modules.professionals.models import ProfessionalProfile
from app.modules.verification.models import VerificationEvent
from app.modules.verification.service import expire_lapsed
from tests.factories import API, PDF, make_ops, register, verified_professional

CHECKS = {k: True for k in ("identity", "qualification", "registration", "licence_validity", "scope_of_practice")}


def _add_licence(client, pro, days=365, regulator="UMDPC"):
    return client.post(
        f"{API}/professionals/me/licences",
        headers=pro["h"],
        data={
            "regulator_code": regulator,
            "registration_number": "REG-1",
            "expires_on": (date.today() + timedelta(days=days)).isoformat(),
        },
        files={"evidence": ("l.pdf", PDF, "application/pdf")},
    )


def test_new_professional_is_not_verified_and_not_public(client):
    pro = register(client, "professional")
    me = client.get(f"{API}/professionals/me", headers=pro["h"]).json()
    assert me["verification_status"] == "draft"
    assert client.get(f"{API}/professionals/{me['id']}").status_code == 404
    r = client.patch(f"{API}/professionals/me", headers=pro["h"], json={"accepting_bookings": True})
    assert r.json()["error"]["code"] == "not_verified"


def test_submit_requires_licence_with_evidence(client):
    pro = register(client, "professional")
    r = client.post(f"{API}/professionals/me/verification/submit", headers=pro["h"])
    assert r.json()["error"]["code"] == "licence_required"


def test_regulator_must_match_category(client):
    pro = register(client, "professional", category="nurse")
    assert _add_licence(client, pro, regulator="UMDPC").json()["error"]["code"] == "regulator_mismatch"
    assert _add_licence(client, pro, regulator="UNMC").status_code == 201


def test_evidence_upload_rejects_executables(client):
    pro = register(client, "professional")
    r = client.post(
        f"{API}/professionals/me/licences",
        headers=pro["h"],
        data={
            "regulator_code": "UMDPC",
            "registration_number": "REG-9",
            "expires_on": (date.today() + timedelta(days=30)).isoformat(),
        },
        files={"evidence": ("x.pdf", b"MZ\x90\x00\x03\x00\x00\x00", "application/pdf")},
    )
    assert r.json()["error"]["code"] == "unsupported_file_type"


def test_full_review_workflow_with_info_request(client, db):
    ops = make_ops(client)
    pro = register(client, "professional")
    _add_licence(client, pro)
    case = client.post(f"{API}/professionals/me/verification/submit", headers=pro["h"]).json()
    assert case["status"] == "submitted"
    assert client.post(f"{API}/professionals/me/verification/submit", headers=pro["h"]).status_code == 409
    client.post(f"{API}/ops/verification/cases/{case['id']}/start", headers=ops["h"])
    r = client.post(
        f"{API}/ops/verification/cases/{case['id']}/request-info",
        headers=ops["h"],
        json={"note": "Please upload the current practising licence page."},
    )
    assert r.json()["status"] == "info_required"
    assert client.get(f"{API}/professionals/me", headers=pro["h"]).json()["verification_status"] == "info_required"
    r = client.post(f"{API}/professionals/me/verification/submit", headers=pro["h"])
    assert r.json()["status"] == "pending_review"
    # incomplete checklist is refused
    r = client.post(
        f"{API}/ops/verification/cases/{case['id']}/approve",
        headers=ops["h"],
        json={"checks": {"identity": True}, "valid_until": (date.today() + timedelta(days=30)).isoformat()},
    )
    assert r.json()["error"]["code"] == "checks_incomplete"
    # cannot outlast the licence
    r = client.post(
        f"{API}/ops/verification/cases/{case['id']}/approve",
        headers=ops["h"],
        json={"checks": CHECKS, "valid_until": (date.today() + timedelta(days=900)).isoformat()},
    )
    assert r.json()["error"]["code"] == "invalid_valid_until"
    r = client.post(
        f"{API}/ops/verification/cases/{case['id']}/approve",
        headers=ops["h"],
        json={"checks": CHECKS, "valid_until": (date.today() + timedelta(days=200)).isoformat()},
    )
    assert r.status_code == 200
    profile = client.get(f"{API}/professionals/me", headers=pro["h"]).json()
    assert profile["verification_status"] == "verified"
    assert profile["licences"][0]["reviewer_confirmed"] is True
    history = client.get(f"{API}/professionals/me/verification", headers=pro["h"]).json()
    actions = [e["action"] for e in history[0]["events"]]
    assert actions == ["submitted", "review_started", "info_requested", "resubmitted", "approved"]
    assert client.get(f"{API}/professionals/{profile['id']}").status_code == 200


def test_rejection_records_reason(client):
    ops = make_ops(client)
    pro = register(client, "professional")
    _add_licence(client, pro)
    case = client.post(f"{API}/professionals/me/verification/submit", headers=pro["h"]).json()
    client.post(f"{API}/ops/verification/cases/{case['id']}/start", headers=ops["h"])
    r = client.post(
        f"{API}/ops/verification/cases/{case['id']}/reject",
        headers=ops["h"],
        json={"reason": "Registration number not found with council"},
    )
    assert r.json()["status"] == "rejected"
    assert client.get(f"{API}/professionals/me", headers=pro["h"]).json()["verification_status"] == "rejected"


def test_suspension_blocks_bookings_and_reinstatement(client):
    pro = verified_professional(client)
    pid = pro["profile"]["id"]
    ops = pro["ops"]
    r = client.post(
        f"{API}/ops/verification/professional/{pid}/suspend",
        headers=ops["h"],
        json={"reason": "Complaint under investigation"},
    )
    assert r.status_code == 200
    me = client.get(f"{API}/professionals/me", headers=pro["h"]).json()
    assert me["verification_status"] == "suspended" and me["accepting_bookings"] is False
    assert client.get(f"{API}/professionals/{pid}").status_code == 404
    r = client.post(
        f"{API}/ops/verification/professional/{pid}/reinstate",
        headers=ops["h"],
        json={"reason": "Investigation closed"},
    )
    assert r.status_code == 200
    assert client.get(f"{API}/professionals/me", headers=pro["h"]).json()["verification_status"] == "verified"


def test_expiry_sweep_moves_to_expired(client, db):
    pro = verified_professional(client)
    prof = db.get(ProfessionalProfile, pro["profile"]["id"])
    prof.verified_until = date.today() - timedelta(days=1)
    db.commit()
    assert expire_lapsed(db) == 1
    db.commit()
    me = client.get(f"{API}/professionals/me", headers=pro["h"]).json()
    assert me["verification_status"] == "expired" and me["accepting_bookings"] is False
    ev = db.execute(select(VerificationEvent).where(VerificationEvent.action == "expired")).scalars().all()
    assert ev and ev[0].actor_user_id is None


def test_pharmacist_verification_disabled_pending_research(client):
    pro = register(client, "professional", category="pharmacist")
    _add_licence(client, pro, regulator="PHARMACY_BOARD")
    r = client.post(f"{API}/professionals/me/verification/submit", headers=pro["h"])
    assert r.json()["error"]["code"] == "category_not_verifiable"


def test_facility_registration_and_verification(client):
    admin = register(client)
    ops = make_ops(client)
    r = client.post(
        f"{API}/facilities",
        headers=admin["h"],
        json={
            "name": "Demo Clinic",
            "legal_name": "Demo Clinic Ltd",
            "category": "clinic",
            "address": "Plot 1, Kampala",
            "location": {"lat": 0.33, "lng": 32.58},
            "operating_hours": {"mon": {"open": "08:00", "close": "17:00"}},
        },
    )
    assert r.status_code == 201
    fid = r.json()["id"]
    assert client.get(f"{API}/facilities/{fid}").status_code == 404  # not public until verified
    h = admin["h"]  # roles are read from the database per request, so the new role applies immediately
    r = client.post(f"{API}/facilities/{fid}/verification/submit", headers=h)
    assert r.json()["error"]["code"] == "licence_required"
    client.patch(
        f"{API}/facilities/{fid}",
        headers=h,
        json={"licence_number": "FAC-001", "licence_expires_on": (date.today() + timedelta(days=365)).isoformat()},
    )
    case = client.post(f"{API}/facilities/{fid}/verification/submit", headers=h).json()
    client.post(f"{API}/ops/verification/cases/{case['id']}/start", headers=ops["h"])
    checks = {k: True for k in ("legal_entity", "facility_licence", "licence_validity", "location", "services_scope")}
    r = client.post(
        f"{API}/ops/verification/cases/{case['id']}/approve",
        headers=ops["h"],
        json={"checks": checks, "valid_until": (date.today() + timedelta(days=300)).isoformat()},
    )
    assert r.status_code == 200
    assert client.get(f"{API}/facilities/{fid}").json()["verification_status"] == "verified"
    # verified facility cannot silently change licence details
    r = client.patch(f"{API}/facilities/{fid}", headers=h, json={"licence_number": "OTHER"})
    assert r.json()["error"]["code"] == "reverification_required"
    # unrelated facility admin cannot manage it
    other = register(client)
    assert client.patch(f"{API}/facilities/{fid}", headers=other["h"], json={"name": "Hijack"}).status_code == 403


def test_family_dependant_and_adult_consent(client):
    parent = register(client)
    r = client.post(
        f"{API}/family/dependants",
        headers=parent["h"],
        json={"full_name": "Demo Child", "date_of_birth": (date.today() - timedelta(days=365 * 5)).isoformat()},
    )
    assert r.status_code == 201
    child_id = r.json()["patient_id"]
    ids = [x["id"] for x in client.get(f"{API}/patients", headers=parent["h"]).json()]
    assert child_id in ids
    # an adult cannot be added as a dependant
    r = client.post(
        f"{API}/family/dependants", headers=parent["h"], json={"full_name": "Demo Adult", "date_of_birth": "1970-01-01"}
    )
    assert r.json()["error"]["code"] == "adult_requires_consent"
    # requesting access to another adult grants nothing until they accept
    adult = register(client)
    r = client.post(
        f"{API}/family/request-access",
        headers=parent["h"],
        json={"identifier": adult["email"], "relationship_label": "parent", "scopes": ["appointments"]},
    )
    assert r.json()["status"] == "pending"
    adult_pid = adult["me"]["patient_profile_id"]
    assert client.get(f"{API}/patients/{adult_pid}", headers=parent["h"]).status_code == 403
    client.post(f"{API}/family/{r.json()['id']}/accept", headers=adult["h"])
    assert client.get(f"{API}/patients/{adult_pid}", headers=parent["h"]).status_code == 200
    # scope is enforced: no documents scope was granted
    assert client.get(f"{API}/consents", params={"patient_id": adult_pid}, headers=parent["h"]).status_code == 403
    # the adult revokes
    rels = client.get(f"{API}/family", headers=adult["h"]).json()
    client.post(f"{API}/family/{rels[0]['id']}/revoke", headers=adult["h"])
    assert client.get(f"{API}/patients/{adult_pid}", headers=parent["h"]).status_code == 403


def test_patient_cannot_access_another_patient(client):
    a = register(client)
    b = register(client)
    assert client.get(f"{API}/patients/{b['me']['patient_profile_id']}", headers=a["h"]).status_code == 403


def test_consent_grant_and_revoke(client):
    pro = verified_professional(client)
    pat = register(client)
    pid = pat["me"]["patient_profile_id"]
    r = client.post(
        f"{API}/consents",
        headers=pat["h"],
        json={
            "patient_id": pid,
            "grantee_type": "professional",
            "grantee_id": pro["profile"]["id"],
            "purpose": "Review my lab report",
            "scopes": ["documents"],
            "duration_days": 7,
        },
    )
    assert r.status_code == 201 and r.json()["active"] is True
    r = client.post(f"{API}/consents/{r.json()['id']}/revoke", headers=pat["h"])
    assert r.json()["active"] is False
    # cannot consent to an unverified professional
    unverified = register(client, "professional")
    r = client.post(
        f"{API}/consents",
        headers=pat["h"],
        json={
            "patient_id": pid,
            "grantee_type": "professional",
            "grantee_id": unverified["me"]["professional_id"],
            "purpose": "x x x",
            "scopes": ["documents"],
        },
    )
    assert r.json()["error"]["code"] == "invalid_grantee"
