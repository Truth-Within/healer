"""Request dependencies: database session, authenticated principal, role guards."""

from __future__ import annotations

import uuid
from dataclasses import dataclass

import jwt
from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.db import get_db, session_factory
from app.core.errors import Forbidden, Unauthorized
from app.core.security import decode_access_token
from app.modules.audit.service import record_denied
from app.modules.identity.models import AuthSession, User, UserStatus

_bearer = HTTPBearer(auto_error=False)


@dataclass
class Principal:
    user: User
    session_id: uuid.UUID
    ip: str | None

    @property
    def id(self) -> uuid.UUID:
        return self.user.id

    @property
    def roles(self) -> set[str]:
        return {r.role for r in self.user.roles}

    def has(self, *roles: str) -> bool:
        return bool(self.roles.intersection(roles))


def client_ip(request: Request) -> str | None:
    return request.client.host if request.client else None


def get_principal(
    request: Request,
    creds: HTTPAuthorizationCredentials | None = Depends(_bearer),
    db: Session = Depends(get_db),
) -> Principal:
    if creds is None or creds.scheme.lower() != "bearer":
        raise Unauthorized("Authentication required")
    try:
        payload = decode_access_token(creds.credentials)
        user_id = uuid.UUID(payload["sub"])
        session_id = uuid.UUID(payload["sid"])
    except (jwt.PyJWTError, ValueError, KeyError) as exc:
        raise Unauthorized("Invalid or expired token", code="invalid_token") from exc
    session = db.execute(
        select(AuthSession).where(AuthSession.id == session_id, AuthSession.user_id == user_id)
    ).scalar_one_or_none()
    if session is None or session.revoked_at is not None:
        raise Unauthorized("Session has ended", code="session_revoked")
    user = db.get(User, user_id)
    if user is None or user.status not in (UserStatus.ACTIVE, UserStatus.DELETION_REQUESTED):
        raise Unauthorized("Account is not active", code="account_inactive")
    return Principal(user=user, session_id=session_id, ip=client_ip(request))


def require_roles(*roles: str):
    def _guard(request: Request, principal: Principal = Depends(get_principal)) -> Principal:
        if not principal.has(*roles):
            record_denied(
                session_factory(),
                action="role_required",
                resource_type="endpoint",
                resource_id=request.url.path,
                actor_id=principal.id,
                details={"required": list(roles)},
                ip=principal.ip,
            )
            raise Forbidden("You do not have permission to perform this action")
        return principal

    return _guard
