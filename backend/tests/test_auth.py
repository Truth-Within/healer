from __future__ import annotations

import pyotp
from sqlalchemy import select, text

from app.modules.audit.models import AuditEvent
from tests.factories import API, PASSWORD, auth, latest_code, make_ops, register


def test_health(client):
    assert client.get(f"{API}/health").json() == {"status": "ok"}
    ready = client.get(f"{API}/health/ready").json()
    assert ready["database"] == "ok" and ready["postgis"]


def test_register_creates_patient_profile_and_login(client):
    u = register(client)
    me = u["me"]
    assert me["roles"] == ["patient"]
    assert me["patient_profile_id"] is not None
    assert me["email_verified"] is False
    r = client.post(f"{API}/auth/login", json={"identifier": u["email"].upper(), "password": PASSWORD})
    assert r.status_code == 200
    assert "healer_refresh" in r.cookies


def test_register_requires_terms_and_strong_password(client):
    base = {"account_type": "patient", "full_name": "Demo Weak", "email": "weak@example.com"}
    r = client.post(f"{API}/auth/register", json={**base, "password": "Synthetic-Pass-2026!", "accept_terms": False})
    assert r.json()["error"]["code"] == "terms_required"
    r = client.post(f"{API}/auth/register", json={**base, "password": "password123", "accept_terms": True})
    assert r.status_code == 400 and r.json()["error"]["code"] == "weak_password"


def test_duplicate_email_rejected(client):
    u = register(client)
    r = client.post(f"{API}/auth/register", json={"account_type": "patient", "full_name": "Dup",
                                                   "email": u["email"], "password": PASSWORD, "accept_terms": True})
    assert r.status_code == 409


def test_phone_registration_normalises_ugandan_numbers(client):
    r = client.post(f"{API}/auth/register", json={"account_type": "patient", "full_name": "Demo Phone",
                                                   "phone": "0772 123 456", "password": PASSWORD,
                                                   "accept_terms": True})
    assert r.status_code == 201
    r = client.post(f"{API}/auth/login", json={"identifier": "+256772123456", "password": PASSWORD})
    assert r.status_code == 200


def test_invalid_credentials_and_lockout(client):
    u = register(client)
    for _ in range(5):
        r = client.post(f"{API}/auth/login", json={"identifier": u["email"], "password": "wrong-password-x"})
        assert r.status_code == 401
    r = client.post(f"{API}/auth/login", json={"identifier": u["email"], "password": PASSWORD})
    assert r.json()["error"]["code"] == "account_locked"


def test_unknown_user_gets_same_error(client):
    r = client.post(f"{API}/auth/login", json={"identifier": "nobody@example.com", "password": "whatever-123"})
    assert r.status_code == 401 and r.json()["error"]["code"] == "invalid_credentials"


def test_email_verification(client):
    u = register(client)
    r = client.post(f"{API}/auth/verification/confirm", headers=u["h"], json={"channel": "email", "code": "000000"})
    assert r.json()["error"]["code"] == "invalid_code"
    code = latest_code(u["email"])
    r = client.post(f"{API}/auth/verification/confirm", headers=u["h"], json={"channel": "email", "code": code})
    assert r.status_code == 200
    assert client.get(f"{API}/me", headers=u["h"]).json()["email_verified"] is True
    # single use
    r = client.post(f"{API}/auth/verification/confirm", headers=u["h"], json={"channel": "email", "code": code})
    assert r.status_code == 400


def test_refresh_rotation_and_reuse_detection(client):
    r = client.post(f"{API}/auth/register", headers={"X-Client": "mobile"},
                    json={"account_type": "patient", "full_name": "Demo Mobile", "email": "mobile@example.com",
                          "password": PASSWORD, "accept_terms": True})
    first = r.json()["refresh_token"]
    assert first
    r2 = client.post(f"{API}/auth/refresh", headers={"X-Client": "mobile"}, json={"refresh_token": first})
    assert r2.status_code == 200
    second = r2.json()["refresh_token"]
    assert second != first
    # Reusing the old token revokes the whole family, including `second`.
    r3 = client.post(f"{API}/auth/refresh", headers={"X-Client": "mobile"}, json={"refresh_token": first})
    assert r3.json()["error"]["code"] == "refresh_reused"
    r4 = client.post(f"{API}/auth/refresh", headers={"X-Client": "mobile"}, json={"refresh_token": second})
    assert r4.status_code == 401
    # the access token's session is revoked too
    assert client.get(f"{API}/me", headers=auth(r2.json()["access_token"])).status_code == 401


def test_logout_revokes_access_token(client):
    u = register(client)
    assert client.post(f"{API}/auth/logout", headers=u["h"]).status_code == 200
    assert client.get(f"{API}/me", headers=u["h"]).json()["error"]["code"] == "session_revoked"


def test_tampered_token_rejected(client):
    u = register(client)
    bad = u["token"][:-3] + ("aaa" if not u["token"].endswith("aaa") else "bbb")
    assert client.get(f"{API}/me", headers=auth(bad)).status_code == 401


def test_password_reset_flow_revokes_sessions(client):
    u = register(client)
    assert client.post(f"{API}/auth/password/forgot", json={"identifier": u["email"]}).status_code == 202
    # unknown accounts get the same response (no enumeration)
    assert client.post(f"{API}/auth/password/forgot", json={"identifier": "x@example.com"}).status_code == 202
    code = latest_code(u["email"])
    r = client.post(f"{API}/auth/password/reset",
                    json={"identifier": u["email"], "code": code, "new_password": "Another-Synthetic-9"})
    assert r.status_code == 200
    assert client.get(f"{API}/me", headers=u["h"]).status_code == 401
    assert client.post(f"{API}/auth/login", json={"identifier": u["email"], "password": PASSWORD}).status_code == 401
    assert client.post(f"{API}/auth/login", json={"identifier": u["email"],
                                                  "password": "Another-Synthetic-9"}).status_code == 200


def test_mfa_enrolment_and_login(client):
    u = register(client)
    setup = client.post(f"{API}/auth/mfa/setup", headers=u["h"]).json()
    totp = pyotp.TOTP(setup["secret"])
    assert client.post(f"{API}/auth/mfa/enable", headers=u["h"], json={"code": "000000"}).status_code == 400
    assert client.post(f"{API}/auth/mfa/enable", headers=u["h"], json={"code": totp.now()}).status_code == 200
    r = client.post(f"{API}/auth/login", json={"identifier": u["email"], "password": PASSWORD})
    assert r.json()["error"]["code"] == "mfa_required"
    r = client.post(f"{API}/auth/login", json={"identifier": u["email"], "password": PASSWORD,
                                               "mfa_code": totp.now()})
    assert r.status_code == 200


def test_ordinary_user_cannot_reach_ops_and_denial_is_audited(client, db):
    u = register(client)
    r = client.get(f"{API}/ops/verification/cases", headers=u["h"])
    assert r.status_code == 403
    denied = db.execute(select(AuditEvent).where(AuditEvent.outcome == "denied",
                                                 AuditEvent.action == "role_required")).scalars().all()
    assert denied


def test_ops_accounts_cannot_self_register(client):
    r = client.post(f"{API}/auth/register", json={"account_type": "ops_admin", "full_name": "X",
                                                   "email": "x@example.com", "password": PASSWORD,
                                                   "accept_terms": True})
    assert r.status_code == 422
    ops = make_ops(client)
    assert client.get(f"{API}/ops/verification/cases", headers=ops["h"]).status_code == 200


def test_audit_log_is_append_only(db):
    db.execute(text("INSERT INTO audit_events (action, resource_type) VALUES ('t', 't')"))
    db.commit()
    try:
        db.execute(text("DELETE FROM audit_events"))
        db.commit()
        raise AssertionError("delete should fail")
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        assert "append-only" in str(exc)


def test_profile_preferences_and_deletion_request(client):
    u = register(client)
    r = client.patch(f"{API}/me", headers=u["h"], json={"preferred_language": "lg",
                                                        "accessibility_prefs": {"large_text": True}})
    assert r.status_code == 200 and r.json()["accessibility_prefs"]["large_text"] is True
    assert client.post(f"{API}/me/deletion-request", headers=u["h"]).status_code == 202
    assert client.get(f"{API}/me", headers=u["h"]).json()["status"] == "deletion_requested"
