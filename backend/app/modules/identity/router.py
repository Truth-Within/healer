from __future__ import annotations

from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.db import get_db
from app.core.deps import Principal, client_ip, get_principal
from app.core.errors import AppError, Unauthorized
from app.core.ratelimit import enforce
from app.core.schemas import Ok
from app.modules.facilities.models import Facility, FacilityMember
from app.modules.identity import schemas as s
from app.modules.identity import service
from app.modules.identity.models import Role
from app.modules.patients.access import own_patient_profile, professional_for_user
from app.modules.patients.models import PatientProfile
from app.modules.professionals.models import ProfessionalProfile
from app.modules.professionals.service import PROFESSIONAL_CATEGORIES

router = APIRouter(prefix="/auth", tags=["auth"])
me_router = APIRouter(prefix="/me", tags=["account"])

REFRESH_COOKIE = "healer_refresh"


def _is_mobile(request: Request) -> bool:
    return request.headers.get("x-client", "").lower() == "mobile"


def _token_response(request: Request, response: Response, pair: service.TokenPair) -> s.TokenResponse:
    settings = get_settings()
    if _is_mobile(request):
        return s.TokenResponse(
            access_token=pair.access_token, expires_in=pair.expires_in, refresh_token=pair.refresh_token
        )
    response.set_cookie(
        REFRESH_COOKIE,
        pair.refresh_token,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="strict",
        path=f"{settings.api_prefix}/auth",
        max_age=settings.refresh_token_days * 86400,
    )
    return s.TokenResponse(access_token=pair.access_token, expires_in=pair.expires_in)


@router.post("/register", response_model=s.TokenResponse, status_code=201)
def register(body: s.RegisterRequest, request: Request, response: Response, db: Session = Depends(get_db)):
    ip = client_ip(request)
    enforce(f"register:{ip}", 10, 3600)
    if not body.accept_terms:
        raise AppError("You must accept the terms of use and privacy notice", code="terms_required")
    if body.account_type == "professional" and body.professional_category not in PROFESSIONAL_CATEGORIES:
        raise AppError(
            "Choose a valid professional category",
            code="invalid_category",
            details={"allowed": sorted(PROFESSIONAL_CATEGORIES)},
        )
    role = Role.PATIENT if body.account_type == "patient" else Role.PROFESSIONAL
    user = service.create_user(
        db,
        full_name=body.full_name,
        password=body.password,
        email=body.email,
        phone=body.phone,
        roles=[role],
        preferred_language=body.preferred_language,
    )
    if role == Role.PATIENT:
        db.add(
            PatientProfile(
                user_id=user.id,
                created_by_user_id=user.id,
                full_name=user.full_name,
                date_of_birth=body.date_of_birth,
                phone=user.phone,
                preferred_language=body.preferred_language,
            )
        )
    else:
        db.add(
            ProfessionalProfile(
                user_id=user.id,
                legal_name=user.full_name,
                display_name=user.full_name,
                category=body.professional_category,
                languages=[body.preferred_language],
            )
        )
    for channel in ("email", "phone"):
        service.send_verification(db, user, channel)
    from app.modules.audit.service import record

    record(db, "identity.registered", "user", user.id, actor_id=user.id, ip=ip, details={"type": body.account_type})
    pair = service.login(db, body.email or body.phone or "", body.password, None, request.headers.get("user-agent"), ip)
    return _token_response(request, response, pair)


@router.post("/login", response_model=s.TokenResponse)
def login(body: s.LoginRequest, request: Request, response: Response, db: Session = Depends(get_db)):
    ip = client_ip(request)
    enforce(f"login-ip:{ip}", 30, 300)
    enforce(f"login-id:{body.identifier.lower()}", 10, 300)
    try:
        pair = service.login(db, body.identifier, body.password, body.mfa_code, request.headers.get("user-agent"), ip)
    except Unauthorized:
        db.commit()  # keep failure counters and audit rows
        raise
    return _token_response(request, response, pair)


@router.post("/refresh", response_model=s.TokenResponse)
def refresh(request: Request, response: Response, body: s.RefreshRequest | None = None, db: Session = Depends(get_db)):
    token = (body.refresh_token if body else None) or request.cookies.get(REFRESH_COOKIE)
    if not token:
        raise Unauthorized("No session", code="invalid_refresh")
    enforce(f"refresh:{client_ip(request)}", 60, 300)
    pair = service.refresh(db, token, request.headers.get("user-agent"), client_ip(request))
    return _token_response(request, response, pair)


@router.post("/logout", response_model=Ok)
def logout(response: Response, p: Principal = Depends(get_principal), db: Session = Depends(get_db)):
    service.logout(db, p.session_id)
    response.delete_cookie(REFRESH_COOKIE, path=f"{get_settings().api_prefix}/auth")
    return Ok()


@router.post("/verification/send", response_model=Ok)
def send_verification(
    body: s.SendVerificationRequest, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
):
    enforce(f"verify-send:{p.id}", 5, 3600)
    service.send_verification(db, p.user, body.channel)
    return Ok()


@router.post("/verification/confirm", response_model=Ok)
def confirm_verification(body: s.VerifyRequest, p: Principal = Depends(get_principal), db: Session = Depends(get_db)):
    enforce(f"verify-confirm:{p.id}", 10, 900)
    try:
        service.confirm_verification(db, p.user, body.channel, body.code)
    except AppError:
        db.commit()
        raise
    return Ok()


@router.post("/password/forgot", response_model=Ok, status_code=202)
def forgot_password(body: s.ForgotPasswordRequest, request: Request, db: Session = Depends(get_db)):
    enforce(f"forgot-ip:{client_ip(request)}", 10, 3600)
    enforce(f"forgot-id:{body.identifier.lower()}", 3, 3600)
    service.forgot_password(db, body.identifier)
    return Ok()


@router.post("/password/reset", response_model=Ok)
def reset_password(body: s.ResetPasswordRequest, request: Request, db: Session = Depends(get_db)):
    enforce(f"reset-ip:{client_ip(request)}", 20, 3600)
    service.reset_password(db, body.identifier, body.code, body.new_password)
    return Ok()


@router.post("/password/change", response_model=Ok)
def change_password(
    body: s.ChangePasswordRequest, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
):
    service.change_password(db, p.user, body.current_password, body.new_password)
    return Ok()


@router.post("/mfa/setup", response_model=s.MFASetupResponse)
def mfa_setup(p: Principal = Depends(get_principal), db: Session = Depends(get_db)):
    secret, uri = service.mfa_setup(db, p.user)
    return s.MFASetupResponse(secret=secret, otpauth_uri=uri)


@router.post("/mfa/enable", response_model=Ok)
def mfa_enable(body: s.MFACodeRequest, p: Principal = Depends(get_principal), db: Session = Depends(get_db)):
    enforce(f"mfa:{p.id}", 10, 900)
    service.mfa_enable(db, p.user, body.code)
    return Ok()


@router.post("/mfa/disable", response_model=Ok)
def mfa_disable(body: s.MFADisableRequest, p: Principal = Depends(get_principal), db: Session = Depends(get_db)):
    enforce(f"mfa:{p.id}", 10, 900)
    service.mfa_disable(db, p.user, body.password, body.code)
    return Ok()


def build_me(db: Session, p: Principal) -> s.MeResponse:
    u = p.user
    patient = own_patient_profile(db, u.id)
    prof = professional_for_user(db, u.id)
    memberships = db.execute(
        select(FacilityMember, Facility.name)
        .join(Facility, Facility.id == FacilityMember.facility_id)
        .where(FacilityMember.user_id == u.id)
    ).all()
    return s.MeResponse(
        id=u.id,
        full_name=u.full_name,
        email=u.email,
        phone=u.phone,
        email_verified=u.email_verified_at is not None,
        phone_verified=u.phone_verified_at is not None,
        preferred_language=u.preferred_language,
        status=u.status,
        roles=u.role_names,
        mfa_enabled=u.mfa_enabled,
        accessibility_prefs=u.accessibility_prefs or {},
        notification_prefs=u.notification_prefs or {},
        patient_profile_id=patient.id if patient else None,
        professional_id=prof.id if prof else None,
        facilities=[
            s.FacilityMembership(facility_id=m.facility_id, facility_name=name, member_role=m.member_role)
            for m, name in memberships
        ],
        created_at=u.created_at,
    )


@me_router.get("", response_model=s.MeResponse)
def get_me(p: Principal = Depends(get_principal), db: Session = Depends(get_db)):
    return build_me(db, p)


@me_router.patch("", response_model=s.MeResponse)
def update_me(body: s.UpdateMeRequest, p: Principal = Depends(get_principal), db: Session = Depends(get_db)):
    u = p.user
    if body.full_name is not None:
        u.full_name = body.full_name
    if body.preferred_language is not None:
        u.preferred_language = body.preferred_language
    if body.accessibility_prefs is not None:
        u.accessibility_prefs = body.accessibility_prefs.model_dump()
    if body.notification_prefs is not None:
        u.notification_prefs = body.notification_prefs.model_dump()
    db.flush()
    return build_me(db, p)


@me_router.post("/deletion-request", response_model=Ok, status_code=202)
def request_deletion(p: Principal = Depends(get_principal), db: Session = Depends(get_db)):
    service.request_deletion(db, p.user)
    return Ok()
