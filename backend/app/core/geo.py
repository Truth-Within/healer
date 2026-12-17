"""Geography helpers. All distance logic lives in PostGIS; these only convert representations."""

from __future__ import annotations

from geoalchemy2.elements import WKBElement, WKTElement
from geoalchemy2.shape import to_shape


def make_point(lat: float, lng: float) -> WKTElement:
    return WKTElement(f"POINT({lng} {lat})", srid=4326)


def point_coords(value) -> tuple[float, float] | None:
    """Return (lat, lng) for a stored geography value, or None."""
    if value is None:
        return None
    if isinstance(value, (WKBElement, WKTElement)):
        pt = to_shape(value)
        return pt.y, pt.x
    raise TypeError(f"unsupported geography value: {type(value).__name__}")
