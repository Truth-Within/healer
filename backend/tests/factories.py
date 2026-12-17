"""Helpers that build synthetic users and data through the public API (and DB where ops actions are needed)."""

from __future__ import annotations

import itertools
import re
import uuid
from datetime import date, timedelta

from sqlalchemy import select

from app.core.db import session_factory
from app.modules.identity.models import Role
from app.modules.identity.service import create_user
from app.modules.notifications.models import OutboundMessage

API = "/api/v1"
PASSWORD = "Synthetic-Pass-2026!"
_counter = itertools.count(1)


def auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def register(client, account_type="patient", category="medical_doctor", **extra) -> dict:
    n = next(_counter)
    body = {
        "account_type": account_type,
        "full_name": f"Demo User {n}",
        "email": f"demo{n}@example.com",
        "password": PASSWORD,
        "accept_terms": True,
        **extra,
    }
    if account_type == "professional":
        body.setdefault("professional_category", category)
    r = client.post(f"{API}/auth/register", json=body)
    assert r.status_code == 201, r.text
    token = r.json()["access_token"]
    me = client.get(f"{API}/me", headers=auth(token)).json()
    return {"token": token, "h": auth(token), "email": body["email"], "me": me}


def latest_code(recipient: str) -> str:
    db = session_factory()()
    try:
        msg = (
            db.execute(
                select(OutboundMessage)
                .where(OutboundMessage.recipient == recipient)
                .order_by(OutboundMessage.created_at.desc())
            )
            .scalars()
            .first()
        )
        assert msg is not None
        return re.search(r"code is (\d{6})", msg.body).group(1)
    finally:
        db.close()


def make_ops(client, role=Role.OPS_VERIFIER) -> dict:
    n = next(_counter)
    db = session_factory()()
    email = f"ops{n}@example.com"
    create_user(db, full_name=f"Demo Ops {n}", password=PASSWORD, email=email, phone=None, roles=[role])
    db.commit()
    db.close()
    r = client.post(f"{API}/auth/login", json={"identifier": email, "password": PASSWORD})
    assert r.status_code == 200, r.text
    return {"h": auth(r.json()["access_token"]), "email": email}


PDF = b"%PDF-1.4\n% synthetic test document\n"


def verified_professional(
    client,
    ops=None,
    category="medical_doctor",
    specialties=("general_practice",),
    languages=("en",),
    location=(0.3476, 32.5825),
    consultation_types=("in_person", "video"),
    fee=50000,
    home_visit_radius_km=None,
    display_name=None,
) -> dict:
    """Register a professional, submit licence evidence and have an ops reviewer approve it."""
    ops = ops or make_ops(client)
    pro = register(client, "professional", category=category)
    regulator = {"medical_doctor": "UMDPC", "dentist": "UMDPC", "nurse": "UNMC", "midwife": "UNMC"}.get(
        category, "AHPC"
    )
    r = client.post(
        f"{API}/professionals/me/licences",
        headers=pro["h"],
        data={
            "regulator_code": regulator,
            "registration_number": f"REG-{uuid.uuid4().hex[:6]}",
            "expires_on": (date.today() + timedelta(days=365)).isoformat(),
        },
        files={"evidence": ("licence.pdf", PDF, "application/pdf")},
    )
    assert r.status_code == 201, r.text
    patch = {
        "specialties": list(specialties),
        "languages": list(languages),
        "consultation_types": list(consultation_types),
        "fee_amount": fee,
        "location": {"lat": location[0], "lng": location[1]},
        "district": "Kampala",
    }
    if display_name:
        patch["display_name"] = display_name
    if home_visit_radius_km:
        patch["home_visit_radius_km"] = home_visit_radius_km
    r = client.patch(f"{API}/professionals/me", headers=pro["h"], json=patch)
    assert r.status_code == 200, r.text
    case = client.post(f"{API}/professionals/me/verification/submit", headers=pro["h"]).json()
    assert client.post(f"{API}/ops/verification/cases/{case['id']}/start", headers=ops["h"]).status_code == 200
    checks = {k: True for k in ("identity", "qualification", "registration", "licence_validity", "scope_of_practice")}
    r = client.post(
        f"{API}/ops/verification/cases/{case['id']}/approve",
        headers=ops["h"],
        json={"checks": checks, "valid_until": (date.today() + timedelta(days=300)).isoformat()},
    )
    assert r.status_code == 200, r.text
    r = client.patch(f"{API}/professionals/me", headers=pro["h"], json={"accepting_bookings": True})
    assert r.status_code == 200, r.text
    pro["profile"] = r.json()
    pro["ops"] = ops
    return pro
