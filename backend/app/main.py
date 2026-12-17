"""HEALER API application factory."""

from __future__ import annotations

from fastapi import APIRouter, Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.db import get_db
from app.core.errors import install_error_handlers
from app.core.logging import RequestContextMiddleware, configure_logging


def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging(settings.log_level)
    app = FastAPI(
        title="HEALER API",
        version="0.1.0",
        description="HEALER — Care should be closer. Healthcare access platform API (NodusWithin).",
        docs_url=f"{settings.api_prefix}/docs",
        openapi_url=f"{settings.api_prefix}/openapi.json",
        redoc_url=None,
    )
    install_error_handlers(app)
    app.add_middleware(RequestContextMiddleware)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PATCH", "DELETE"],
        allow_headers=["authorization", "content-type", "x-client", "idempotency-key", "x-request-id"],
    )

    from app.ai.router import router as ai_router
    from app.modules.appointments.router import router as appointments_router
    from app.modules.discovery.router import router as discovery_router
    from app.modules.facilities.router import router as facilities_router
    from app.modules.identity.router import me_router
    from app.modules.identity.router import router as auth_router
    from app.modules.messaging.router import router as messaging_router
    from app.modules.notifications.router import reminders_router
    from app.modules.notifications.router import router as notifications_router
    from app.modules.ops.router import router as ops_router
    from app.modules.patients.router import consent_router, family_router
    from app.modules.patients.router import router as patients_router
    from app.modules.payments.router import ops_router as payments_ops_router
    from app.modules.payments.router import router as payments_router
    from app.modules.professionals.router import ref_router
    from app.modules.professionals.router import router as professionals_router
    from app.modules.records.router import router as records_router
    from app.modules.referrals.router import router as referrals_router
    from app.modules.verification.router import router as verification_router

    api = APIRouter(prefix=settings.api_prefix)
    for r in (
        auth_router,
        me_router,
        patients_router,
        family_router,
        consent_router,
        verification_router,
        professionals_router,
        ref_router,
        facilities_router,
        discovery_router,
        appointments_router,
        notifications_router,
        records_router,
        payments_router,
        messaging_router,
        referrals_router,
        ops_router,
        payments_ops_router,
        reminders_router,
        ai_router,
    ):
        api.include_router(r)

    @api.get("/health", tags=["system"])
    def health():
        return {"status": "ok"}

    @api.get("/health/ready", tags=["system"])
    def ready(db: Session = Depends(get_db)):
        db.execute(text("SELECT 1"))
        postgis = db.execute(text("SELECT postgis_lib_version()")).scalar()
        return {"status": "ready", "database": "ok", "postgis": postgis, "environment": settings.environment}

    app.include_router(api)
    return app


app = create_app()
