"""Deterministic extraction of laboratory values and comparison with the report's OWN reference ranges.

It never interprets clinically: it reports whether a number is below, within or above the range printed on the
report, and nothing more.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

_LINE = re.compile(
    r"^\s*(?P<name>[A-Za-z][A-Za-z0-9 ()/%.,'-]{1,50}?)\s*[:\-]?\s+"
    r"(?P<value>-?\d+(?:\.\d+)?)\s*(?P<unit>[A-Za-z/%µ^0-9.]*)\s*"
    r"[\(\[]?\s*(?:ref(?:erence)?(?: range)?[:\s]*)?(?P<low>\d+(?:\.\d+)?)\s*(?:-|–|to)\s*(?P<high>\d+(?:\.\d+)?)"
    r"\s*[\)\]]?",
    re.I,
)


@dataclass
class LabValue:
    name: str
    value: float
    unit: str
    low: float
    high: float

    @property
    def position(self) -> str:
        if self.value < self.low:
            return "below_reference_range"
        if self.value > self.high:
            return "above_reference_range"
        return "within_reference_range"


def parse(text: str, limit: int = 60) -> list[LabValue]:
    out: list[LabValue] = []
    for line in text.splitlines():
        m = _LINE.match(line)
        if not m:
            continue
        low, high = float(m["low"]), float(m["high"])
        if low >= high:
            continue
        out.append(LabValue(m["name"].strip(" :-"), float(m["value"]), m["unit"] or "", low, high))
        if len(out) >= limit:
            break
    return out
