"""Current flow, averaged over the latest camera readings of a water or gas meter."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import TYPE_CHECKING

from pydantic import BaseModel

if TYPE_CHECKING:
    from .store import Store

# Manual photos can follow a scheduled one within seconds, too close to measure a flow.
SHORTEST_SPAN = 25
# One step of the last digit must not look like more flow than this (0.12 m³/h or 2 L/min).
COARSEST_STEP = Decimal("0.12")
LONGEST_NEEDED_SPAN = 900


class Flow(BaseModel):
    value: str
    unit: str
    seconds: int
    at: str


def supported(quantity: str) -> bool:
    return quantity in ("water", "gas")


def flow_unit(quantity: str) -> str:
    return "L/min" if quantity == "water" else "m³/h"


def expires_after(interval_seconds: int) -> int:
    """Two photos in a row may be missing before the flow counts as unknown."""
    return interval_seconds * 7 // 2 + 30


def step_size(value: Decimal) -> Decimal:
    exponent = value.as_tuple().exponent
    assert isinstance(exponent, int)
    return Decimal(1).scaleb(min(0, exponent))


def current_flow(store: Store, meter_id: str, at: datetime) -> Flow | None:
    """Return nothing unless recent camera readings really show the current flow."""
    with store.lock:
        meter = store.one("SELECT * FROM meters WHERE id=?", (meter_id,))
        if not meter or not meter["enabled"] or not supported(meter["quantity"]):
            return None
        events = store.rows(
            "SELECT b.value,CASE WHEN x.event_id IS NULL "
            "THEN COALESCE(c.created_at,b.created_at) ELSE b.created_at END AS at,"
            "c.id IS NOT NULL AND COALESCE(h.edited,0)=0 AS measured,"
            "x.last_at,s.event_id IS NOT NULL AS reset FROM baseline_events b "
            "LEFT JOIN reading_reviews r ON r.event_id=b.id "
            "LEFT JOIN captures c ON c.id=r.capture_id "
            "LEFT JOIN baseline_history_metadata h ON h.event_id=b.id "
            "LEFT JOIN reading_resets s ON s.event_id=b.id "
            "LEFT JOIN reading_confirmations x ON x.event_id=b.id "
            "WHERE b.meter_id=? ORDER BY b.created_at DESC,b.rowid DESC LIMIT 50",
            (meter_id,),
        )
        if not events:
            return None
        # A pointer resting on the edge between two digits can fall back by one step. Such a
        # photo is no new reading, but it shows that nothing flows.
        unchanged = store.rows(
            "SELECT c.created_at AS at,e.candidate FROM captures c "
            "JOIN estimates e ON e.capture_id=c.id "
            "WHERE c.meter_id=? AND c.created_at>=? AND c.source='snapshot' "
            "AND e.status='invalid' AND e.candidate IS NOT NULL "
            "ORDER BY c.created_at DESC LIMIT 50",
            (meter_id, events[-1]["at"]),
        )
    interval = meter["interval_seconds"]
    scale = Decimal("0.001") if meter["unit"] == "L" else Decimal(1)
    newest = Decimal(events[0]["value"])
    step = step_size(newest)
    # The meter showed each value from its first until its last photo.
    observations = []
    since = datetime.fromisoformat(events[0]["at"])
    for row in events:
        if not row["measured"]:
            break
        since = datetime.fromisoformat(row["at"])
        last = datetime.fromisoformat(row["last_at"]) if row["last_at"] else since
        observations.append((since, last, Decimal(row["value"])))
        if row["reset"]:
            break
    observations += [
        (photo_at, photo_at, newest)
        for row in unchanged
        if (photo_at := datetime.fromisoformat(row["at"])) > since
        and 0 <= newest - Decimal(row["candidate"]) <= step
    ]
    observations.sort(key=lambda observation: observation[1], reverse=True)
    if not observations:
        return None

    # Meters with few decimal places need more time until a step says something about the flow.
    needed = int(step * scale * 3600 / COARSEST_STEP)
    if needed > LONGEST_NEEDED_SPAN:
        return None
    # Allow for photos taken a few seconds early.
    shortest = max(SHORTEST_SPAN, needed - 5)
    _, latest_at, latest = observations[0]
    if (at - latest_at).total_seconds() > expires_after(interval):
        return None
    for first, last, previous in observations:
        seconds = int((latest_at - last).total_seconds())
        if seconds < shortest:
            # Repeated photos show the same value at any time in between.
            seconds = min(max(shortest, interval), int((latest_at - first).total_seconds()))
        if seconds < shortest:
            continue
        if seconds > expires_after(max(interval, needed)) or latest < previous:
            return None
        per_hour = (latest - previous) * scale * 3600 / seconds
        water = meter["quantity"] == "water"
        value = (
            (per_hour * 1000 / 60).quantize(Decimal("0.01"))
            if water
            else per_hour.quantize(Decimal("0.001"))
        )
        return Flow(
            value=format(value, "f"),
            unit=flow_unit(meter["quantity"]),
            seconds=seconds,
            at=latest_at.isoformat().replace("+00:00", "Z"),
        )
    return None
