"""Shared column helpers."""

from __future__ import annotations

from collections.abc import Iterable

from sqlalchemy import CheckConstraint


def check_in(column: str, values: Iterable[str], name: str | None = None) -> CheckConstraint:
    vals = ", ".join(f"'{v}'" for v in values)
    return CheckConstraint(f"{column} IN ({vals})", name=name or f"{column}_valid")
