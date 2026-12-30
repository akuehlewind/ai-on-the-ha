"""The course of a value that rises and falls, for a chart."""

from bisect import bisect_right
from datetime import date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from pydantic import BaseModel

from . import readings
from .store import Store
from .usage import UsagePeriod, calendar_boundaries

HOUR = 3600
STEPS = {"day": HOUR // 4, "week": HOUR, "month": 6 * HOUR, "year": 24 * HOUR}


class Point(BaseModel):
    """All values between two times. The last one is what the line connects."""

    start: int
    low: float
    high: float
    last: float


class Measurements(BaseModel):
    start: int
    end: int
    step: int
    points: list[Point]
    low: str | None = None
    high: str | None = None


def course(
    store: Store, meter_id: str, period: UsagePeriod, anchor: date, zone: ZoneInfo
) -> Measurements:
    """Times without a valid reading have no point, so that missing photos stay visible."""
    boundaries = calendar_boundaries(anchor, period, zone)
    start, end = boundaries[0], boundaries[-1]
    step = STEPS[period]
    rows = readings.between(store, meter_id, readings.stamp(start), readings.stamp(end))
    starts = list(range(start, end, step))
    if period == "year":
        # Whole days, also after a change of the clock.
        day, days = datetime.combine(anchor.replace(month=1, day=1), time.min, zone), []
        while (at := int(day.timestamp())) < end:
            days.append(at)
            day += timedelta(days=1)
        starts = days
    points: dict[int, Point] = {}
    for row in rows:
        value = float(row["value"])
        first = max(start, readings.seconds(row["at"]))
        last = min(end - 1, readings.seconds(row["last_at"]))
        for index in range(bisect_right(starts, first) - 1, bisect_right(starts, last)):
            point = points.get(index)
            if point:
                point.low, point.high = min(point.low, value), max(point.high, value)
                point.last = value
            else:
                points[index] = Point(start=starts[index], low=value, high=value, last=value)
    ordered: list[dict[str, Any]] = sorted(rows, key=lambda row: float(row["value"]))
    return Measurements(
        start=start,
        end=end,
        step=step,
        points=[points[index] for index in sorted(points)],
        low=ordered[0]["value"] if ordered else None,
        high=ordered[-1]["value"] if ordered else None,
    )
