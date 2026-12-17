"""Password hashing, tokens, one-time codes and symmetric encryption."""

from __future__ import annotations

import hashlib
import hmac
import os
import secrets
import uuid
from datetime import timedelta

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app.core.config import get_settings
from app.core.db import utcnow

_hasher = PasswordHasher()  # Argon2id with library-recommended parameters

COMMON_PASSWORDS = {
    "password123",
    "1234567890",
    "qwertyuiop",
    "password1234",
    "iloveyou123",
    "healer12345",
    "uganda12345",
    "kampala1234",
    "letmein1234",
    "admin123456",
    "welcome1234",
}


def validate_password_strength(password: str) -> None:
    from app.core.errors import AppError

    if len(password) < 10:
        raise AppError("Password must be at least 10 characters", code="weak_password")
    if password.lower() in COMMON_PASSWORDS or len(set(password)) < 4:
        raise AppError("Password is too common or predictable", code="weak_password")


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    try:
        return _hasher.verify(password_hash, password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


# A real Argon2 hash used to equalise timing when the account does not exist.
DUMMY_HASH = _hasher.hash(secrets.token_urlsafe(16))


def sha256_hex(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def new_opaque_token() -> str:
    return secrets.token_urlsafe(32)


def new_numeric_code(digits: int = 6) -> str:
    return "".join(secrets.choice("0123456789") for _ in range(digits))


def constant_time_equals(a: str, b: str) -> bool:
    return hmac.compare_digest(a.encode(), b.encode())


def create_access_token(user_id: uuid.UUID, roles: list[str], session_id: uuid.UUID) -> str:
    s = get_settings()
    now = utcnow()
    payload = {
        "sub": str(user_id),
        "roles": roles,
        "sid": str(session_id),
        "iss": s.jwt_issuer,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=s.access_token_minutes)).timestamp()),
        "typ": "access",
    }
    return jwt.encode(payload, s.jwt_secret, algorithm="HS256")


def decode_access_token(token: str) -> dict:
    s = get_settings()
    payload = jwt.decode(
        token,
        s.jwt_secret,
        algorithms=["HS256"],
        issuer=s.jwt_issuer,
        options={"require": ["exp", "sub", "sid", "iss"]},
    )
    if payload.get("typ") != "access":
        raise jwt.InvalidTokenError("wrong token type")
    return payload


def encrypt_bytes(plaintext: bytes, associated: bytes = b"") -> bytes:
    """AES-256-GCM; output = 12-byte nonce || ciphertext+tag."""
    nonce = os.urandom(12)
    return nonce + AESGCM(get_settings().file_key_bytes).encrypt(nonce, plaintext, associated or None)


def decrypt_bytes(blob: bytes, associated: bytes = b"") -> bytes:
    return AESGCM(get_settings().file_key_bytes).decrypt(blob[:12], blob[12:], associated or None)


def hmac_sha256_hex(secret: str, body: bytes) -> str:
    return hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
