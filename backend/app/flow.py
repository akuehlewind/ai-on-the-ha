"""Flow of a water or gas meter, averaged over the time between camera readings."""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from datetime import datetime
from decimal import Decimal
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel

if TYPE_CHECKING:
    from .store import Store

# Manual photos can follow a scheduled one within seconds, too close to measure a flow.
SHORTEST_SPAN = 25
# One step of the last digit must not look like more flow than this (0.12 m³/h or 2 L/min).
COARSEST_STEP = Decimal("0.12")
LONGEST_NEEDED_SPAN = 900
# The interval may have been longer when an older reading was taken.
USUAL_INTERVAL = 300

# The first and the last time a value was seen.
Observation = tuple[datetime, datetime, Decimal]


class Flow(BaseModel):
    value: str
    unit: str
    seconds: int
    at: str


def supported(quantity: str) -> bool:
    return quantity in ("water", "gas")


def measurable(store: Store, meter: dict[str, Any]) -> bool:
    """Whether the readings of a meter are fine enough to show a flow at all."""
    if not supported(meter["quantity"]):
        return False
    # A person may enter a reading without its decimal places.
    latest = store.rows(
        "SELECT value FROM baseline_events WHERE meter_id=? "
        "ORDER BY created_at DESC,rowid DESC LIMIT 10",
        (meter["id"],),
    )
    return any(needed_span(Decimal(row["value"]), meter["unit"]) for row in latest)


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

    needed = needed_span(newest, meter["unit"])
    latest_at = observations[0][1]
    if needed is None or (at - latest_at).total_seconds() > expires_after(interval):
        return None
    longest = expires_after(max(interval, USUAL_INTERVAL, needed))
    measured = average(observations, needed, interval, longest)
    if not measured:
        return None
    increase, seconds = measured
    return Flow(
        value=format(rate(increase, seconds, meter["quantity"], meter["unit"]), "f"),
        unit=flow_unit(meter["quantity"]),
        seconds=seconds,
        at=latest_at.isoformat().replace("+00:00", "Z"),
    )


def cubic_meters(unit: str) -> Decimal:
    return Decimal("0.001") if unit == "L" else Decimal(1)


def needed_span(value: Decimal, unit: str) -> int | None:
    """Meters with few decimal places need more time until a step says something about the flow."""
    needed = int(step_size(value) * cubic_meters(unit) * 3600 / COARSEST_STEP)
    return needed if needed <= LONGEST_NEEDED_SPAN else None


def rate(increase: Decimal, seconds: int, quantity: str, unit: str) -> Decimal:
    per_hour = increase * cubic_meters(unit) * 3600 / seconds
    if quantity == "water":
        return (per_hour * 1000 / 60).quantize(Decimal("0.01"))
    return per_hour.quantize(Decimal("0.001"))


def average(
    observations: Iterable[Observation], needed: int, interval: int, longest: int
) -> tuple[Decimal, int] | None:
    """Return the increase until the newest observation, which comes first, and its duration."""
    # Allow for photos taken a few seconds early.
    shortest = max(SHORTEST_SPAN, needed - 5)
    latest_at = latest = None
    for first, last, value in observations:
        if latest_at is None or latest is None:
            latest_at, latest = last, value
        seconds = int((latest_at - last).total_seconds())
        if seconds < shortest:
            # Repeated photos show the same value at any time in between.
            seconds = min(max(shortest, interval), int((latest_at - first).total_seconds()))
        if seconds < shortest:
            continue
        return None if seconds > longest or latest < value else (latest - value, seconds)
    return None


def course(
    rows: list[dict[str, Any]], quantity: str, unit: str, interval: int
) -> Iterator[tuple[int, int, Decimal]]:
    """Return the start, end and flow of every stretch between two photos, the oldest first.

    Stretches in which the flow is unknown are left out.
    """
    seen = [
        (datetime.fromisoformat(row["at"]), datetime.fromisoformat(row["last_at"])) for row in rows
    ]

    def before(index: int, at: datetime) -> Iterator[Observation]:
        """Corrections and resets end what can be compared."""
        until = at
        while index >= 0 and rows[index]["measured"]:
            yield seen[index][0], until, Decimal(rows[index]["value"])
            if rows[index]["reset"]:
                return
            index -= 1
            until = seen[index][1]

    for index, row in enumerate(rows):
        if not row["measured"]:
            continue
        value = Decimal(row["value"])
        needed = needed_span(value, unit)
        if needed is None:
            continue
        longest = expires_after(max(interval, USUAL_INTERVAL, needed))
        first, last = seen[index]
        since = int(first.timestamp())
        if index and rows[index - 1]["measured"] and not row["reset"]:
            previous, increase = seen[index - 1][1], value - Decimal(rows[index - 1]["value"])
            pause = since - int(previous.timestamp())
            if pause > longest:
                # Photos are missing. The course is unknown unless nothing was used.
                if 0 <= increase <= step_size(value):
                    yield since - pause, since, rate(increase, pause, quantity, unit)
            elif pause > 0 and (
                measured := average(before(index, first), needed, interval, longest)
            ):
                yield since - pause, since, rate(*measured, quantity, unit)
        # The latest increase stays part of the average for a while on coarse meters.
        end = int(last.timestamp())
        while since < end:
            until = min(since + interval, end)
            measured = average(
                before(index, datetime.fromtimestamp(until, first.tzinfo)),
                needed,
                interval,
                longest,
            )
            if measured and not measured[0]:
                until = end
            if measured:
                yield since, until, rate(*measured, quantity, unit)
            since = until
