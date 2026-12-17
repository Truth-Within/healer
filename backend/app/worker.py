"""Background worker: `python -m app.worker` (loop) or `python -m app.worker --once`.

Each job runs in its own transaction. Rows are claimed with FOR UPDATE SKIP LOCKED so several workers can run.
"""

from __future__ import annotations

import argparse
import logging
import time
from collections.abc import Callable

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.ai.models import AIToolExecution
from app.core.config import get_settings
from app.core.db import session_factory, utcnow
from app.core.errors import NotConfigured
from app.core.logging import configure_logging
from app.modules.appointments.service import expire_stale_requests, send_reminders
from app.modules.notifications.delivery import deliver
from app.modules.notifications.models import OutboundMessage, Reminder
from app.modules.notifications.service import notify
from app.modules.verification.service import expire_lapsed

log = logging.getLogger("healer.worker")
MAX_ATTEMPTS = 5


def deliver_outbox(db: Session, batch: int = 50) -> int:
    rows = db.execute(select(OutboundMessage).where(OutboundMessage.status == "pending")
                      .order_by(OutboundMessage.created_at).limit(batch).with_for_update(skip_locked=True)).scalars()
    n = 0
    for msg in rows:
        msg.attempts += 1
        try:
            msg.provider = deliver(msg)
            msg.status, msg.sent_at, msg.last_error = "sent", utcnow(), None
        except NotConfigured as exc:
            msg.status, msg.last_error = "skipped", exc.message[:300]
        except Exception as exc:  # noqa: BLE001 - provider errors vary; recorded and retried
            msg.last_error = f"{type(exc).__name__}"[:300]
            if msg.attempts >= MAX_ATTEMPTS:
                msg.status = "failed"
        if msg.status in ("sent", "skipped", "failed"):
            # Scrub the body once handled: one-time codes and notices should not persist in the outbox.
            msg.body = "[delivered]" if msg.status == "sent" else "[not delivered]"
        n += 1
    return n


def due_reminders(db: Session) -> int:
    rows = db.execute(select(Reminder).where(Reminder.sent_at.is_(None), Reminder.cancelled_at.is_(None),
                                             Reminder.remind_at <= utcnow())
                      .limit(200).with_for_update(skip_locked=True)).scalars()
    n = 0
    for r in rows:
        notify(db, r.user_id, "reminder.due", "Reminder", r.title, {"reminder_id": str(r.id)})
        r.sent_at = utcnow()
        n += 1
    return n


def expire_ai_actions(db: Session) -> int:
    res = db.execute(update(AIToolExecution).where(AIToolExecution.status == "pending_confirmation",
                                                   AIToolExecution.expires_at <= utcnow())
                     .values(status="expired", decided_at=utcnow()))
    return res.rowcount or 0


JOBS: list[tuple[str, Callable[[Session], int]]] = [
    ("outbox", deliver_outbox),
    ("reminders", due_reminders),
    ("appointment_reminders", send_reminders),
    ("expire_requests", expire_stale_requests),
    ("expire_ai_actions", expire_ai_actions),
    ("expire_verifications", expire_lapsed),
]


def run_once() -> dict[str, int]:
    results: dict[str, int] = {}
    for name, job in JOBS:
        db = session_factory()()
        try:
            results[name] = job(db)
            db.commit()
        except Exception:  # noqa: BLE001 - one failing job must not stop the others
            db.rollback()
            log.exception("worker job failed", extra={"job": name})
            results[name] = -1
        finally:
            db.close()
    return results


def main() -> None:
    parser = argparse.ArgumentParser(description="HEALER background worker")
    parser.add_argument("--once", action="store_true")
    parser.add_argument("--interval", type=float, default=30.0)
    args = parser.parse_args()
    configure_logging(get_settings().log_level)
    while True:
        results = run_once()
        if any(results.values()):
            log.info("worker cycle", extra={"results": results})
        if args.once:
            break
        time.sleep(args.interval)


if __name__ == "__main__":
    main()
