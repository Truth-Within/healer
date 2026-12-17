"""Startup configuration refuses insecure settings outside development."""

import base64

import pytest
from pydantic import ValidationError

from app.core.config import Settings

SAFE = {
    "environment": "production",
    "jwt_secret": "x" * 48,
    "file_encryption_key": base64.b64encode(b"k" * 32).decode(),
    "sandbox_webhook_secret": "synthetic-webhook-secret",
    "cookie_secure": True,
    "email_backend": "smtp",
    "sms_backend": "disabled",
    "database_url": "postgresql+psycopg://healer:synthetic@db:5432/healer",
    "cors_origins": ["https://app.example.com"],
    "payment_providers": [],
}


def make(**overrides):
    return Settings(_env_file=None, **{**SAFE, **overrides})


def test_safe_production_settings_load():
    assert make().environment == "production"


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"cookie_secure": False}, "HEALER_COOKIE_SECURE"),
        ({"email_backend": "console"}, "console notification"),
        ({"database_url": "postgresql+psycopg://healer:healer_dev_only@db/x"}, "development password"),
        ({"cors_origins": ["*"]}, "wildcards"),
        ({"payment_providers": ["sandbox"]}, "sandbox payment provider"),
    ],
)
def test_insecure_production_settings_are_refused(overrides, message):
    with pytest.raises(ValidationError, match=message):
        make(**overrides)


def test_short_jwt_secret_refused_everywhere():
    with pytest.raises(ValidationError, match="at least 32"):
        make(environment="development", jwt_secret="short")


def test_staging_may_use_sandbox_payments():
    assert make(environment="staging", payment_providers=["sandbox"]).payment_providers == ["sandbox"]
