from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, EmailStr, Field

from app.core.schemas import ORMModel

LANGS = Literal["en", "lg", "sw", "nyn", "luo", "xog", "ach"]


class RegisterRequest(BaseModel):
    account_type: Literal["patient", "professional"]
    full_name: str = Field(min_length=2, max_length=200)
    email: EmailStr | None = None
    phone: str | None = Field(default=None, max_length=20)
    password: str = Field(min_length=10, max_length=200)
    preferred_language: LANGS = "en"
    date_of_birth: date | None = None
    professional_category: str | None = Field(default=None, max_length=40)
    accept_terms: bool = Field(description="User accepted the terms of use and privacy notice")


class LoginRequest(BaseModel):
    identifier: str = Field(min_length=3, max_length=200, description="Email or phone number")
    password: str = Field(max_length=200)
    mfa_code: str | None = Field(default=None, max_length=10)


class RefreshRequest(BaseModel):
    refresh_token: str | None = Field(default=None, description="Mobile clients; web uses the HttpOnly cookie")


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"  # noqa: S105
    expires_in: int
    refresh_token: str | None = None  # returned only to mobile clients (X-Client: mobile)


class VerifyRequest(BaseModel):
    channel: Literal["email", "phone"]
    code: str = Field(min_length=4, max_length=10)


class SendVerificationRequest(BaseModel):
    channel: Literal["email", "phone"]


class ForgotPasswordRequest(BaseModel):
    identifier: str = Field(min_length=3, max_length=200)


class ResetPasswordRequest(BaseModel):
    identifier: str = Field(min_length=3, max_length=200)
    code: str = Field(min_length=4, max_length=10)
    new_password: str = Field(min_length=10, max_length=200)


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(max_length=200)
    new_password: str = Field(min_length=10, max_length=200)


class MFASetupResponse(BaseModel):
    secret: str
    otpauth_uri: str


class MFACodeRequest(BaseModel):
    code: str = Field(min_length=6, max_length=8)


class MFADisableRequest(BaseModel):
    password: str = Field(max_length=200)
    code: str = Field(min_length=6, max_length=8)


class AccessibilityPrefs(BaseModel):
    large_text: bool = False
    high_contrast: bool = False
    simplified_language: bool = False
    reduce_motion: bool = False
    low_data_mode: bool = False


class NotificationPrefs(BaseModel):
    email: bool = True
    sms: bool = False
    appointment_reminders: bool = True


class FacilityMembership(BaseModel):
    facility_id: uuid.UUID
    facility_name: str
    member_role: str


class MeResponse(ORMModel):
    id: uuid.UUID
    full_name: str
    email: str | None
    phone: str | None
    email_verified: bool
    phone_verified: bool
    preferred_language: str
    status: str
    roles: list[str]
    mfa_enabled: bool
    accessibility_prefs: dict
    notification_prefs: dict
    patient_profile_id: uuid.UUID | None
    professional_id: uuid.UUID | None
    facilities: list[FacilityMembership]
    created_at: datetime


class UpdateMeRequest(BaseModel):
    full_name: str | None = Field(default=None, min_length=2, max_length=200)
    preferred_language: LANGS | None = None
    accessibility_prefs: AccessibilityPrefs | None = None
    notification_prefs: NotificationPrefs | None = None
