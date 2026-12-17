from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.errors import AppError
from app.core.schemas import Page
from app.modules.discovery import service
from app.modules.facilities.models import FacilityCategory
from app.modules.facilities.router import FacilityOut
from app.modules.facilities.router import serialize as serialize_facility
from app.modules.professionals.router import serialize as serialize_professional
from app.modules.professionals.schemas import ProfessionalPublic

router = APIRouter(prefix="/discovery", tags=["discovery"])


def _near(lat: float | None, lng: float | None) -> tuple[float, float] | None:
    if (lat is None) != (lng is None):
        raise AppError("Provide both lat and lng", code="invalid_location")
    if lat is None or lng is None:
        return None
    if not (-90 <= lat <= 90 and -180 <= lng <= 180):
        raise AppError("Coordinates out of range", code="invalid_location")
    return lat, lng


@router.get(
    "/professionals",
    response_model=Page[ProfessionalPublic],
    summary="Search verified professionals currently accepting bookings",
)
def professionals(
    category: str | None = None,
    specialty: str | None = None,
    language: str | None = None,
    consultation_type: str | None = None,
    max_fee: int | None = Query(None, ge=0),
    lat: float | None = None,
    lng: float | None = None,
    radius_km: float | None = Query(None, gt=0, le=200),
    available_from: datetime | None = None,
    available_to: datetime | None = None,
    q: str | None = Query(None, max_length=60),
    limit: int = Query(20, ge=1, le=50),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
):
    hits, total = service.search_professionals(
        db,
        category=category,
        specialty=specialty,
        language=language,
        consultation_type=consultation_type,
        max_fee=max_fee,
        near=_near(lat, lng),
        radius_km=radius_km,
        available_from=available_from,
        available_to=available_to,
        text=q,
        limit=limit,
        offset=offset,
    )
    items = [
        serialize_professional(
            db,
            h.profile,
            distance_km=h.distance_km,
            next_available=h.next_available.isoformat() if h.next_available else None,
        )
        for h in hits
    ]
    return Page(items=items, total=total, limit=limit, offset=offset)


@router.get("/facilities", response_model=Page[FacilityOut], summary="Search verified facilities")
def facilities(
    category: FacilityCategory | None = None,
    service_name: str | None = Query(None, alias="service", max_length=60),
    lat: float | None = None,
    lng: float | None = None,
    radius_km: float | None = Query(None, gt=0, le=200),
    q: str | None = Query(None, max_length=60),
    limit: int = Query(20, ge=1, le=50),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
):
    hits, total = service.search_facilities(
        db,
        category=category,
        service=service_name,
        near=_near(lat, lng),
        radius_km=radius_km,
        text=q,
        limit=limit,
        offset=offset,
    )
    return Page(
        items=[serialize_facility(db, h.facility, distance_km=h.distance_km) for h in hits],
        total=total,
        limit=limit,
        offset=offset,
    )
