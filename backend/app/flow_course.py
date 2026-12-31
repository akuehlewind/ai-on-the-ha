"""The flow of a water or gas meter over a day, for a chart."""

from decimal import Decimal

from pydantic import BaseModel

from . import readings
from .flow import flow_unit
from .store import Store

STEP = 300


class FlowPoint(BaseModel):
    """The highest flow between two times."""

    start: int
    end: int
    value: str


class FlowCourse(BaseModel):
    start: int
    end: int
    unit: str
    points: list[FlowPoint]
    highest: str | None = None
    highest_at: int | None = None


def flow_course(store: Store, meter_id: str, quantity: str, start: int, end: int) -> FlowCourse:
    """Times with an unknown flow have no point, so that missing photos stay visible."""
    with store.lock:
        kept_until = readings.flow_kept_until(store, meter_id)
        found = [
            (row["start"], readings.QUARTER, Decimal(row["value"]), row["at"])
            for row in readings.forgotten_flow(store, meter_id, start, end)
        ]
        recent = max(start, kept_until)
        stretches = readings.flow_between(store, meter_id, recent, end) if recent < end else []
    found += [
        (at, STEP, value, measured)
        for at, (value, measured) in sorted(readings.highest(stretches, STEP).items())
    ]
    top = max(found, key=lambda point: point[2], default=None)
    return FlowCourse(
        start=start,
        end=end,
        unit=flow_unit(quantity),
        points=[
            FlowPoint(start=at, end=at + step, value=format(value, "f"))
            for at, step, value, _ in found
        ],
        highest=format(top[2], "f") if top else None,
        highest_at=top[3] if top else None,
    )
