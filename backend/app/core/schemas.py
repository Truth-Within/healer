from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field


class ORMModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class Page[T](BaseModel):
    items: list[T]
    total: int
    limit: int
    offset: int


class Ok(BaseModel):
    ok: bool = True


class GeoPoint(BaseModel):
    lat: float = Field(ge=-90, le=90)
    lng: float = Field(ge=-180, le=180)

    def wkt(self):
        from app.core.geo import make_point

        return make_point(self.lat, self.lng)

    @classmethod
    def from_geography(cls, value) -> GeoPoint | None:
        from app.core.geo import point_coords

        c = point_coords(value)
        return cls(lat=c[0], lng=c[1]) if c else None
