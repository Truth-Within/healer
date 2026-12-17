"""External delivery adapters used by the worker."""

from __future__ import annotations

import logging
import smtplib
from email.message import EmailMessage

from app.core.config import get_settings
from app.core.errors import NotConfigured
from app.modules.notifications.models import OutboundMessage

log = logging.getLogger("healer.delivery")


def deliver(msg: OutboundMessage) -> str:
    """Deliver one message; returns provider name. Raises on failure."""
    s = get_settings()
    backend = s.email_backend if msg.channel == "email" else s.sms_backend
    if backend == "disabled":
        raise NotConfigured(f"{msg.channel} delivery is disabled")
    if backend == "console":
        # DEVELOPMENT ONLY (refused by config validation in staging/production).
        log.warning("[DEV %s to %s] %s", msg.channel.upper(), msg.recipient, msg.body)
        return "console"
    if msg.channel == "email" and backend == "smtp":
        if not s.smtp_host:
            raise NotConfigured("HEALER_SMTP_HOST is not set")
        em = EmailMessage()
        em["From"] = s.smtp_from
        em["To"] = msg.recipient
        em["Subject"] = msg.subject or "HEALER"
        em.set_content(msg.body)
        with smtplib.SMTP(s.smtp_host, s.smtp_port, timeout=15) as smtp:
            smtp.starttls()
            if s.smtp_username:
                smtp.login(s.smtp_username, s.smtp_password or "")
            smtp.send_message(em)
        return "smtp"
    raise NotConfigured(f"No delivery backend for {msg.channel}")
