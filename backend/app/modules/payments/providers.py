"""Payment provider adapters.

Only the sandbox provider is implemented. It never moves money and every payment it creates is marked
environment="sandbox". Mobile-money and card providers require merchant agreements and credentials that this
project does not have; their adapters raise NotConfigured rather than pretending to work.
"""

from __future__ import annotations

import secrets
from dataclasses import dataclass
from typing import Protocol

from app.core.config import get_settings
from app.core.errors import NotConfigured
from app.core.security import constant_time_equals, hmac_sha256_hex


@dataclass
class ChargeResult:
    provider_reference: str
    status: str  # "pending" — final status always arrives by a signed webhook


class PaymentProvider(Protocol):
    name: str
    environment: str

    def create_charge(
        self, amount: int, currency: str, payer_phone: str | None, idempotency_key: str
    ) -> ChargeResult: ...

    def verify_webhook(self, body: bytes, signature: str | None) -> bool: ...

    def refund(self, provider_reference: str, amount: int) -> str: ...


class SandboxProvider:
    name = "sandbox"
    environment = "sandbox"

    def create_charge(self, amount: int, currency: str, payer_phone: str | None, idempotency_key: str) -> ChargeResult:
        return ChargeResult(provider_reference=f"sbx_{secrets.token_hex(10)}", status="pending")

    def verify_webhook(self, body: bytes, signature: str | None) -> bool:
        if not signature:
            return False
        expected = hmac_sha256_hex(get_settings().sandbox_webhook_secret, body)
        return constant_time_equals(expected, signature)

    def refund(self, provider_reference: str, amount: int) -> str:
        return f"sbx_rf_{secrets.token_hex(8)}"


class UnconfiguredProvider:
    """Placeholder for real providers (MTN MoMo, Airtel Money, cards) until contracts and credentials exist."""

    environment = "live"

    def __init__(self, name: str) -> None:
        self.name = name

    def _fail(self) -> None:
        raise NotConfigured(f"Payments with {self.name} are not available yet")

    def create_charge(self, amount: int, currency: str, payer_phone: str | None, idempotency_key: str) -> ChargeResult:
        self._fail()
        raise AssertionError  # pragma: no cover

    def verify_webhook(self, body: bytes, signature: str | None) -> bool:
        return False

    def refund(self, provider_reference: str, amount: int) -> str:
        self._fail()
        raise AssertionError  # pragma: no cover


METHOD_PROVIDERS = {"sandbox": "sandbox", "mtn_momo": "mtn_momo", "airtel_money": "airtel_money", "card": "card"}


def get_provider(name: str) -> PaymentProvider:
    if name == "sandbox" and "sandbox" in get_settings().payment_providers:
        return SandboxProvider()
    return UnconfiguredProvider(name)
