"""Application configuration, validated at startup.

All secrets come from the environment. Production refuses to start with development defaults.
"""

from __future__ import annotations

import base64
from functools import lru_cache
from typing import Literal

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_DEV_JWT_SECRET = "dev-only-insecure-jwt-secret-change-me-0123456789"  # noqa: S105
# 32 zero bytes, base64 — development only.
_DEV_FILE_KEY = base64.b64encode(b"\x00" * 32).decode()


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="HEALER_", env_file=".env", extra="ignore")

    environment: Literal["development", "test", "staging", "production"] = "development"
    app_name: str = "HEALER"
    api_prefix: str = "/api/v1"
    log_level: str = "INFO"

    database_url: str = "postgresql+psycopg://healer:healer_dev_only@localhost:5432/healer_dev"
    redis_url: str | None = None  # when unset, an in-process rate limiter is used (single instance only)

    jwt_secret: str = _DEV_JWT_SECRET
    jwt_issuer: str = "healer-api"
    access_token_minutes: int = 15
    refresh_token_days: int = 30
    cookie_secure: bool = False

    # 32-byte key, base64-encoded, used for AES-256-GCM encryption of stored files and MFA secrets.
    file_encryption_key: str = _DEV_FILE_KEY
    file_storage_dir: str = "./var/files"
    max_upload_bytes: int = 10 * 1024 * 1024

    cors_origins: list[str] = Field(default_factory=lambda: ["http://localhost:3000"])

    login_max_failures: int = 5
    login_lockout_minutes: int = 15

    # Notification delivery. "console" writes to the application log and is refused in production.
    email_backend: Literal["console", "smtp", "disabled"] = "console"
    smtp_host: str | None = None
    smtp_port: int = 587
    smtp_username: str | None = None
    smtp_password: str | None = None
    smtp_from: str = "HEALER <no-reply@example.invalid>"
    sms_backend: Literal["console", "disabled"] = "console"

    # Healer AI. Providers are tried in order; "rules" is the deterministic offline provider.
    ai_providers: list[str] = Field(default_factory=lambda: ["rules"])
    anthropic_api_key: str | None = None
    anthropic_model: str = "claude-opus-5-5"
    anthropic_effort: str = "medium"
    anthropic_max_tokens: int = 8000
    anthropic_base_url: str = "https://api.anthropic.com"
    openai_api_key: str | None = None
    openai_model: str | None = None
    openai_base_url: str = "https://api.openai.com/v1"
    # Prices are NOT hard-coded: operators supply them ("model=input_per_mtok:output_per_mtok", USD).
    ai_model_prices: dict[str, str] = Field(default_factory=dict)
    ai_max_tool_iterations: int = 5
    ai_action_ttl_minutes: int = 10
    ai_messages_per_hour: int = 60

    # Payments
    payment_providers: list[str] = Field(default_factory=lambda: ["sandbox"])
    sandbox_webhook_secret: str = "dev-only-sandbox-webhook-secret"  # noqa: S105

    # Emergency guidance shown on red-flag escalation. Must be validated locally before launch
    # (see docs/regulatory/UGANDA_REGULATORY_RESEARCH.md).
    emergency_contacts: list[str] = Field(
        default_factory=lambda: [
            "Go to the nearest hospital emergency department now, or ask someone to take you.",
            "Uganda national emergency lines: 112 (mobile) or 999 — operated by Uganda Police.",
            "Ministry of Health ambulance line 912 (availability varies by region — confirm locally).",
        ]
    )

    @property
    def file_key_bytes(self) -> bytes:
        key = base64.b64decode(self.file_encryption_key)
        if len(key) != 32:
            raise ValueError("HEALER_FILE_ENCRYPTION_KEY must decode to exactly 32 bytes")
        return key

    @model_validator(mode="after")
    def _validate_security(self) -> Settings:
        _ = self.file_key_bytes
        if len(self.jwt_secret) < 32:
            raise ValueError("HEALER_JWT_SECRET must be at least 32 characters")
        if self.environment in ("staging", "production"):
            problems = []
            if self.jwt_secret == _DEV_JWT_SECRET:
                problems.append("HEALER_JWT_SECRET uses the development default")
            if self.file_encryption_key == _DEV_FILE_KEY:
                problems.append("HEALER_FILE_ENCRYPTION_KEY uses the development default")
            if self.sandbox_webhook_secret.startswith("dev-only"):
                problems.append("HEALER_SANDBOX_WEBHOOK_SECRET uses the development default")
            if not self.cookie_secure:
                problems.append("HEALER_COOKIE_SECURE must be true")
            if self.email_backend == "console" or self.sms_backend == "console":
                problems.append("console notification backends are not allowed outside development")
            if "healer_dev_only" in self.database_url:
                problems.append("HEALER_DATABASE_URL uses the development password")
            if any("*" in origin for origin in self.cors_origins):
                problems.append("HEALER_CORS_ORIGINS must list exact origins, not wildcards")
            if self.environment == "production" and "sandbox" in self.payment_providers:
                problems.append("the sandbox payment provider is not allowed in production")
            if problems:
                raise ValueError("Insecure configuration: " + "; ".join(problems))
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
