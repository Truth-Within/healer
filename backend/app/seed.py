"""Synthetic demonstration data for local development (python -m app.cli seed-demo).

Every person, facility and licence here is fictional. Names start with "Demo" and profiles say they are synthetic.
Verification records are marked as seeded so they can never be mistaken for a real review.
"""

from __future__ import annotations

import os
import secrets
from datetime import date, datetime, timedelta

from sqlalchemy import select

from app.core.db import session_factory, utcnow
from app.core.geo import make_point
from app.modules.appointments.models import AppointmentSlot
from app.modules.appointments.service import LOCAL_TZ
from app.modules.facilities.models import Facility, FacilityService
from app.modules.identity.models import Role, User
from app.modules.identity.service import create_user
from app.modules.patients.models import PatientProfile
from app.modules.professionals.models import ProfessionalProfile
from app.modules.verification.models import VerificationCase

SYNTHETIC = "Synthetic demonstration profile — not a real health professional."

PROFESSIONALS = [
    (
        "Demo Dr. Amara Nansubuga",
        "medical_doctor",
        ["general_practice"],
        (0.3136, 32.5811),
        ["in_person", "video"],
        50000,
    ),
    (
        "Demo Dr. Peter Okello",
        "medical_doctor",
        ["paediatrics"],
        (0.3540, 32.6140),
        ["in_person", "video", "audio"],
        80000,
    ),
    ("Demo Nurse Grace Atim", "nurse", ["nursing_care"], (0.3301, 32.5710), ["home_visit", "audio"], 40000),
    ("Demo Dr. Samuel Mugisha", "dentist", ["dentistry"], (0.3476, 32.5825), ["in_person"], 60000),
]
FACILITIES = [
    ("Demo Kampala Family Clinic", "clinic", (0.3170, 32.5800), ["General consultation", "Child immunisation"]),
    ("Demo Ntinda Diagnostic Centre", "diagnostic_centre", (0.3550, 32.6120), ["Full blood count", "Ultrasound"]),
]


def seed() -> dict:
    password = os.environ.get("HEALER_DEMO_PASSWORD") or f"Demo-{secrets.token_urlsafe(9)}!"
    db = session_factory()()
    try:
        if db.execute(select(User).where(User.email == "demo.patient@example.com")).first():
            return {"status": "already seeded"}
        admin = create_user(
            db,
            full_name="Demo Ops Admin",
            password=password,
            email="demo.ops@example.com",
            phone=None,
            roles=[Role.OPS_ADMIN, Role.OPS_VERIFIER],
        )
        patient = create_user(
            db,
            full_name="Demo Patient",
            password=password,
            email="demo.patient@example.com",
            phone=None,
            roles=[Role.PATIENT],
        )
        db.add(
            PatientProfile(
                user_id=patient.id, created_by_user_id=patient.id, full_name="Demo Patient", district="Kampala"
            )
        )
        today = date.today()
        for i, (name, cat, specs, loc, types, fee) in enumerate(PROFESSIONALS):
            u = create_user(
                db,
                full_name=name,
                password=password,
                email=f"demo.pro{i + 1}@example.com",
                phone=None,
                roles=[Role.PROFESSIONAL],
            )
            prof = ProfessionalProfile(
                user_id=u.id,
                legal_name=name,
                display_name=name,
                category=cat,
                specialties=specs,
                bio=SYNTHETIC,
                languages=["en"],
                consultation_types=types,
                fee_amount=fee,
                base_location=make_point(*loc),
                district="Kampala",
                home_visit_radius_km=10 if "home_visit" in types else None,
                verification_status="verified",
                verified_until=today + timedelta(days=180),
                accepting_bookings=True,
            )
            db.add(prof)
            db.flush()
            db.add(
                VerificationCase(
                    subject_type="professional",
                    subject_id=prof.id,
                    status="verified",
                    reviewer_user_id=admin.id,
                    decided_at=utcnow(),
                    decision_reason="SEEDED DEMO DATA — no real verification performed",
                    valid_until=today + timedelta(days=180),
                    checks={"seeded_demo": True},
                )
            )
            for d in range(1, 8):
                day = today + timedelta(days=d)
                for hour in (9, 10, 11, 14, 15):
                    start = datetime(day.year, day.month, day.day, hour, tzinfo=LOCAL_TZ)
                    db.add(
                        AppointmentSlot(
                            professional_id=prof.id,
                            starts_at=start,
                            ends_at=start + timedelta(minutes=30),
                            consultation_types=types,
                        )
                    )
        for name, cat, loc, services in FACILITIES:
            f = Facility(
                name=name,
                legal_name=f"{name} (synthetic)",
                category=cat,
                address="Synthetic address, Kampala",
                district="Kampala",
                location=make_point(*loc),
                description="Synthetic demonstration facility.",
                verification_status="verified",
                verified_until=today + timedelta(days=180),
                created_by_user_id=admin.id,
            )
            db.add(f)
            db.flush()
            db.add(
                VerificationCase(
                    subject_type="facility",
                    subject_id=f.id,
                    status="verified",
                    reviewer_user_id=admin.id,
                    decided_at=utcnow(),
                    decision_reason="SEEDED DEMO DATA — no real verification performed",
                    valid_until=today + timedelta(days=180),
                    checks={"seeded_demo": True},
                )
            )
            for s in services:
                db.add(FacilityService(facility_id=f.id, name=s))
        db.commit()
        return {
            "status": "seeded",
            "password": password if "HEALER_DEMO_PASSWORD" not in os.environ else "(from env)",
            "accounts": ["demo.ops@example.com", "demo.patient@example.com"]
            + [f"demo.pro{i + 1}@example.com" for i in range(len(PROFESSIONALS))],
        }
    finally:
        db.close()
