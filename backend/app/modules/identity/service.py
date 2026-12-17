"""Authentication and account lifecycle."""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass
from datetime import timedelta

import pyotp
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.db import utcnow
from app.core.errors import AppError, Conflict, Unauthorized
from app.core.security import (
    DUMMY_HASH,
    create_access_token,
    decrypt_bytes,
    encrypt_bytes,
    hash_password,
    new_numeric_code,
    new_opaque_token,
    sha256_hex,
    validate_password_strength,
    verify_password,
)
from app.modules.audit.service import record
from app.modules.identity.models import (
    AuthSession,
    CodePurpose,
    OneTimeCode,
    Role,
    User,
    UserRole,
    UserStatus,
)
from app.modules.notifications.service import queue_code

CODE_TTL = timedelta(minutes=15)
MAX_CODE_ATTEMPTS = 5
_E164 = re.compile(r"^\+[1-9]\d{7,14}$")


def normalize_phone(raw: str) -> str:
    """Normalise to E.164. Local Ugandan numbers (07XXXXXXXX) become +2567XXXXXXXX."""
    p = re.sub(r"[\s\-()]", "", raw)
    if re.fullmatch(r"0\d{9}", p):
        p = "+256" + p[1:]
    elif re.fullmatch(r"256\d{9}", p):
        p = "+" + p
    if not _E164.match(p):
        raise AppError("Phone number must be in international format, e.g. +256700000000", code="invalid_phone")
    return p


def normalize_identifier(identifier: str) -> tuple[str, str]:
    identifier = identifier.strip()
    if "@" in identifier:
        return "email", identifier.lower()
    return "phone", normalize_phone(identifier)


def find_user(db: Session, identifier: str) -> User | None:
    try:
        kind, value = normalize_identifier(identifier)
    except AppError:
        return None
    col = User.email if kind == "email" else User.phone
    return db.execute(select(User).where(col == value)).scalar_one_or_none()


def create_user(
    db: Session,
    *,
    full_name: str,
    password: str,
    email: str | None,
    phone: str | None,
    roles: list[str],
    preferred_language: str = "en",
    granted_by: uuid.UUID | None = None,
) -> User:
    if not email and not phone:
        raise AppError("Provide an email address or phone number", code="identifier_required")
    validate_password_strength(password)
    email = email.lower().strip() if email else None
    phone = normalize_phone(phone) if phone else None
    if email and db.execute(select(User.id).where(User.email == email)).first():
        raise Conflict("An account with this email already exists", code="account_exists")
    if phone and db.execute(select(User.id).where(User.phone == phone)).first():
        raise Conflict("An account with this phone number already exists", code="account_exists")
    user = User(
        full_name=full_name.strip(),
        email=email,
        phone=phone,
        password_hash=hash_password(password),
        preferred_language=preferred_language,
    )
    user.roles = [UserRole(role=r, granted_by=granted_by) for r in roles]
    db.add(user)
    db.flush()
    return user


def _issue_code(db: Session, user: User, purpose: CodePurpose) -> str:
    db.execute(
        update(OneTimeCode)
        .where(OneTimeCode.user_id == user.id, OneTimeCode.purpose == purpose, OneTimeCode.used_at.is_(None))
        .values(used_at=utcnow())
    )
    code = new_numeric_code()
    db.add(
        OneTimeCode(
            user_id=user.id, purpose=purpose, code_hash=sha256_hex(f"{user.id}:{code}"), expires_at=utcnow() + CODE_TTL
        )
    )
    return code


def _consume_code(db: Session, user: User, purpose: CodePurpose, code: str) -> bool:
    otc = (
        db.execute(
            select(OneTimeCode)
            .where(OneTimeCode.user_id == user.id, OneTimeCode.purpose == purpose, OneTimeCode.used_at.is_(None))
            .order_by(OneTimeCode.created_at.desc())
            .with_for_update()
        )
        .scalars()
        .first()
    )
    if otc is None or otc.expires_at < utcnow() or otc.attempts >= MAX_CODE_ATTEMPTS:
        return False
    if otc.code_hash != sha256_hex(f"{user.id}:{code.strip()}"):
        otc.attempts += 1
        return False
    otc.used_at = utcnow()
    return True


def send_verification(db: Session, user: User, channel: str) -> None:
    if channel == "email":
        if not user.email or user.email_verified_at:
            return
        code = _issue_code(db, user, CodePurpose.VERIFY_EMAIL)
        queue_code(db, user, "email", user.email, code, "email verification")
    elif channel == "phone":
        if not user.phone or user.phone_verified_at:
            return
        code = _issue_code(db, user, CodePurpose.VERIFY_PHONE)
        queue_code(db, user, "sms", user.phone, code, "phone verification")
    else:
        raise AppError("Unknown channel", code="invalid_channel")


def confirm_verification(db: Session, user: User, channel: str, code: str) -> None:
    purpose = CodePurpose.VERIFY_EMAIL if channel == "email" else CodePurpose.VERIFY_PHONE
    if not _consume_code(db, user, purpose, code):
        raise AppError("The code is invalid or has expired", code="invalid_code")
    if channel == "email":
        user.email_verified_at = utcnow()
    else:
        user.phone_verified_at = utcnow()
    record(db, "identity.verified_" + channel, "user", user.id, actor_id=user.id)


@dataclass
class TokenPair:
    access_token: str
    refresh_token: str
    user: User
    expires_in: int


def _new_session(db: Session, user: User, family_id: uuid.UUID, ua: str | None, ip: str | None) -> TokenPair:
    s = get_settings()
    refresh = new_opaque_token()
    sess = AuthSession(
        user_id=user.id,
        family_id=family_id,
        refresh_token_hash=sha256_hex(refresh),
        expires_at=utcnow() + timedelta(days=s.refresh_token_days),
        user_agent=(ua or "")[:300],
        ip_address=ip,
    )
    db.add(sess)
    db.flush()
    access = create_access_token(user.id, user.role_names, sess.id)
    return TokenPair(access, refresh, user, s.access_token_minutes * 60)


def login(
    db: Session, identifier: str, password: str, mfa_code: str | None, ua: str | None, ip: str | None
) -> TokenPair:
    s = get_settings()
    user = find_user(db, identifier)
    if user is None:
        verify_password(DUMMY_HASH, password)  # equalise timing
        raise Unauthorized("Incorrect credentials", code="invalid_credentials")
    now = utcnow()
    if user.locked_until and user.locked_until > now:
        raise Unauthorized("Too many failed attempts. Try again later.", code="account_locked")
    if not verify_password(user.password_hash, password):
        user.failed_login_count += 1
        if user.failed_login_count >= s.login_max_failures:
            user.locked_until = now + timedelta(minutes=s.login_lockout_minutes)
            user.failed_login_count = 0
        record(db, "identity.login_failed", "user", user.id, actor_id=user.id, outcome="denied", ip=ip)
        raise Unauthorized("Incorrect credentials", code="invalid_credentials")
    if user.status not in (UserStatus.ACTIVE, UserStatus.DELETION_REQUESTED):
        raise Unauthorized("Account is not active", code="account_inactive")
    if user.mfa_enabled:
        if not mfa_code:
            raise Unauthorized("Multifactor code required", code="mfa_required")
        if not verify_totp(user, mfa_code):
            user.failed_login_count += 1
            raise Unauthorized("Invalid multifactor code", code="invalid_mfa_code")
    user.failed_login_count = 0
    user.locked_until = None
    pair = _new_session(db, user, uuid.uuid4(), ua, ip)
    record(db, "identity.login", "user", user.id, actor_id=user.id, ip=ip)
    return pair


def refresh(db: Session, refresh_token: str, ua: str | None, ip: str | None) -> TokenPair:
    sess = db.execute(
        select(AuthSession).where(AuthSession.refresh_token_hash == sha256_hex(refresh_token)).with_for_update()
    ).scalar_one_or_none()
    now = utcnow()
    if sess is None:
        raise Unauthorized("Invalid session", code="invalid_refresh")
    if sess.rotated_at is not None or sess.revoked_at is not None:
        # Reuse of an old token: assume theft and end the whole family.
        db.execute(
            update(AuthSession)
            .where(AuthSession.family_id == sess.family_id, AuthSession.revoked_at.is_(None))
            .values(revoked_at=now)
        )
        record(
            db,
            "identity.refresh_reuse_detected",
            "session",
            sess.family_id,
            actor_id=sess.user_id,
            outcome="denied",
            ip=ip,
        )
        db.commit()
        raise Unauthorized("Session has ended", code="refresh_reused")
    if sess.expires_at < now:
        raise Unauthorized("Session expired", code="refresh_expired")
    user = db.get(User, sess.user_id)
    if user is None or user.status not in (UserStatus.ACTIVE, UserStatus.DELETION_REQUESTED):
        raise Unauthorized("Account is not active", code="account_inactive")
    sess.rotated_at = now
    sess.revoked_at = now
    return _new_session(db, user, sess.family_id, ua, ip)


def logout(db: Session, session_id: uuid.UUID) -> None:
    sess = db.get(AuthSession, session_id)
    if sess and sess.revoked_at is None:
        sess.revoked_at = utcnow()


def revoke_all_sessions(db: Session, user_id: uuid.UUID) -> None:
    db.execute(
        update(AuthSession)
        .where(AuthSession.user_id == user_id, AuthSession.revoked_at.is_(None))
        .values(revoked_at=utcnow())
    )


def forgot_password(db: Session, identifier: str) -> None:
    """Always succeeds from the caller's view, to avoid account enumeration."""
    user = find_user(db, identifier)
    if user is None or user.status == UserStatus.DELETED:
        return
    code = _issue_code(db, user, CodePurpose.RESET_PASSWORD)
    kind, _ = normalize_identifier(identifier)
    if kind == "email" and user.email:
        queue_code(db, user, "email", user.email, code, "password reset")
    elif user.phone:
        queue_code(db, user, "sms", user.phone, code, "password reset")
    record(db, "identity.password_reset_requested", "user", user.id, actor_id=user.id)


def reset_password(db: Session, identifier: str, code: str, new_password: str) -> None:
    user = find_user(db, identifier)
    if user is None or not _consume_code(db, user, CodePurpose.RESET_PASSWORD, code):
        db.commit()  # persist attempt counters
        raise AppError("The code is invalid or has expired", code="invalid_code")
    validate_password_strength(new_password)
    user.password_hash = hash_password(new_password)
    user.failed_login_count = 0
    user.locked_until = None
    revoke_all_sessions(db, user.id)
    record(db, "identity.password_reset", "user", user.id, actor_id=user.id)


def change_password(db: Session, user: User, current: str, new: str) -> None:
    if not verify_password(user.password_hash, current):
        raise Unauthorized("Current password is incorrect", code="invalid_credentials")
    validate_password_strength(new)
    user.password_hash = hash_password(new)
    revoke_all_sessions(db, user.id)
    record(db, "identity.password_changed", "user", user.id, actor_id=user.id)


# --- MFA (TOTP) -------------------------------------------------------------------------------


def _totp(user: User) -> pyotp.TOTP | None:
    if not user.mfa_secret_enc:
        return None
    return pyotp.TOTP(decrypt_bytes(user.mfa_secret_enc, str(user.id).encode()).decode())


def verify_totp(user: User, code: str) -> bool:
    totp = _totp(user)
    return bool(totp and totp.verify(code.strip(), valid_window=1))


def mfa_setup(db: Session, user: User) -> tuple[str, str]:
    if user.mfa_enabled:
        raise Conflict("Multifactor authentication is already enabled", code="mfa_already_enabled")
    secret = pyotp.random_base32()
    user.mfa_secret_enc = encrypt_bytes(secret.encode(), str(user.id).encode())
    label = user.email or user.phone or str(user.id)
    return secret, pyotp.TOTP(secret).provisioning_uri(name=label, issuer_name="HEALER")


def mfa_enable(db: Session, user: User, code: str) -> None:
    if not verify_totp(user, code):
        raise AppError("Invalid code", code="invalid_mfa_code")
    user.mfa_enabled = True
    record(db, "identity.mfa_enabled", "user", user.id, actor_id=user.id)


def mfa_disable(db: Session, user: User, password: str, code: str) -> None:
    if not verify_password(user.password_hash, password) or not verify_totp(user, code):
        raise Unauthorized("Password or code is incorrect", code="invalid_credentials")
    user.mfa_enabled = False
    user.mfa_secret_enc = None
    record(db, "identity.mfa_disabled", "user", user.id, actor_id=user.id)


def request_deletion(db: Session, user: User) -> None:
    """Deletion is a request: some records (audit, signed clinical notes, payments) have retention duties and are
    handled by operations per the retention policy in docs/privacy/PRIVACY_AND_CONSENT.md."""
    user.status = UserStatus.DELETION_REQUESTED
    user.deletion_requested_at = utcnow()
    record(db, "identity.deletion_requested", "user", user.id, actor_id=user.id)


def grant_role(db: Session, user: User, role: Role, granted_by: uuid.UUID) -> None:
    if not user.has_role(role):
        user.roles.append(UserRole(role=role, granted_by=granted_by))
        record(db, "identity.role_granted", "user", user.id, actor_id=granted_by, details={"role": role})
