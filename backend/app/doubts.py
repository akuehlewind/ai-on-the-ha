"""Hold back readings that do not follow the last one, and recover from a wrong one.

Home Assistant keeps every value it has received. So an unusual step is only accepted after more
photos have shown it. If the last reading itself was wrong, the later photos agree with each
other instead of with it. Then the wrong readings are corrected and reading goes on by itself.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from typing import TYPE_CHECKING, Any, Literal

from backend.recognition.alignment import Area
from backend.recognition.validation import exceeds_rate

from . import readings

if TYPE_CHECKING:
    from .store import Store

BELOW = "The reading is below the last valid value."
TOO_FAST = "The reading exceeds the maximum consumption per hour."
CHECKING = "The reading is unusual. The app checks it with the next photos."

# A misread digit can stay the same for a while, so photos of a few seconds prove little.
STEP_SPAN = timedelta(minutes=5)
# Readings that were already published need more evidence.
RECOVERY_SPAN = timedelta(minutes=30)
RECOVERY_COUNT = 5
# After a pause, photos that agree for this time win, however much was used.
LONG_DOUBT = timedelta(hours=24)
# After this time they win even if the step is impossible, so the last reading was wrong.
LONGEST_DOUBT = timedelta(hours=72)
LONGEST_COUNT = 12

SCHEMA = """
    -- Photos in a row that agree with each other, but not with the last valid reading.
    CREATE TABLE IF NOT EXISTS reading_doubts(
        meter_id TEXT PRIMARY KEY REFERENCES meters(id) ON DELETE CASCADE,
        against TEXT NOT NULL, first TEXT NOT NULL, since TEXT NOT NULL,
        last TEXT NOT NULL, last_at TEXT NOT NULL, count INTEGER NOT NULL, strays INTEGER NOT NULL
    ) WITHOUT ROWID;
    -- The last value that Home Assistant got before the readings became lower again.
    CREATE TABLE IF NOT EXISTS descents(
        meter_id TEXT PRIMARY KEY REFERENCES meters(id) ON DELETE CASCADE, value TEXT NOT NULL
    ) WITHOUT ROWID;
"""

Verdict = Literal["accept", "restart"] | str


@dataclass(frozen=True)
class Face:
    """What the reading areas tell about the meter."""

    step: Decimal  # The smallest difference that can be read.
    unit: Decimal | None  # One step of the last wheel, if dials follow it.
    places: tuple[int, ...]

    def turning(self, value: Decimal) -> bool:
        """The last wheel can show the wrong digit while the first dial passes zero."""
        return self.unit is not None and value % self.unit * 10 // self.unit in (0, 9)


def face(areas: Sequence[Area]) -> Face:
    places = tuple(a.decimal_place for a in areas if a.kind != "anchor")
    wheels = [a.decimal_place for a in areas if a.kind == "digit"]
    dials = any(a.kind == "dial" for a in areas)
    unit = Decimal(1).scaleb(min(wheels)) if wheels and dials else None
    return Face(Decimal(1).scaleb(min(places, default=0)), unit, places)


def _microseconds(first: str, second: str) -> int:
    passed = datetime.fromisoformat(second) - datetime.fromisoformat(first)
    return max(0, passed // timedelta(microseconds=1))


def judge(
    store: Store, meter: dict[str, Any], value: Decimal, at: str, limit: Decimal, shown: Face
) -> Verdict:
    """Return "accept", "restart" to start a new series, or the reason to wait.

    Called inside the caller's locked transaction.
    """
    ident = meter["id"]
    previous = Decimal(meter["baseline_value"]) if meter["baseline_value"] else None
    if previous is not None and value >= previous:
        waited = _microseconds(meter["baseline_at"], at)
        if exceeds_rate(previous, value, waited, limit):
            # Remember since when it is seen: waiting does not make the step more likely.
            _follow(store, meter, previous, value, at, limit, shown)
            return TOO_FAST
        doubt = _doubt(store, meter, previous, value, waited, limit, shown)
        if doubt == "none":
            forget(store, ident)
            return "accept"
    run = _follow(store, meter, previous, value, at, limit, shown)
    if run is None:
        return CHECKING if previous is None or value > previous else BELOW
    span = timedelta(microseconds=_microseconds(run["since"], at))
    settled = not shown.turning(value)
    often = run["count"] >= LONGEST_COUNT and settled
    proven = often and span >= LONGEST_DOUBT
    if previous is None:
        accepted = run["count"] >= _needed(meter)
    elif value > previous:
        # Without a pause before it, such a step is impossible, however often it is seen.
        possible = not exceeds_rate(
            previous,
            Decimal(run["first"]),
            _microseconds(meter["baseline_at"], run["since"]),
            limit,
        )
        if doubt == "small":
            accepted = run["count"] >= 2
        else:
            seen = run["count"] >= _needed(meter) and span >= STEP_SPAN
            soon = settled and seen and doubt == "large"
            accepted = proven or (possible and (soon or (often and span >= LONG_DOUBT)))
    else:
        if previous - value <= 10 * shown.step:
            # A dial can fall back a little. Soon the meter is above the last value again.
            return BELOW
        if _started_again(previous, value, _microseconds(meter["baseline_at"], at), limit, shown):
            if run["count"] >= _needed(meter):
                forget(store, ident)
                return "restart"
            return CHECKING
        enough = span >= RECOVERY_SPAN and run["count"] >= RECOVERY_COUNT
        corrected = enough and _correct(store, meter, Decimal(run["first"]), span, shown)
        if not corrected and not proven:
            return CHECKING
        forget(store, ident)
        # A meter that starts near zero is a new one, and Home Assistant should see it that way.
        if corrected or value >= _capacity(shown) / 100:
            store.db.execute(
                "INSERT OR IGNORE INTO descents VALUES(?,?)", (ident, meter["baseline_value"])
            )
        return "accept" if corrected else "restart"
    if not accepted:
        return CHECKING
    forget(store, ident)
    return "accept"


def forget(store: Store, meter_id: str) -> None:
    store.db.execute("DELETE FROM reading_doubts WHERE meter_id=?", (meter_id,))


def trusted(store: Store, meter: dict[str, Any], shown: Face) -> bool:
    """Tell whether the last reading may help to recognize the next one.

    After a photo that disagrees with it, it could be wrong. If it helped then, it would confirm
    itself and the photos that disagree would never be enough to correct it.
    """
    run = store.one("SELECT against,last FROM reading_doubts WHERE meter_id=?", (meter["id"],))
    if not run or not run["against"] or run["against"] != meter["baseline_value"]:
        return True
    # A dial that falls back a little is no disagreement.
    return abs(Decimal(run["last"]) - Decimal(run["against"])) <= 10 * shown.step


def _capacity(shown: Face) -> Decimal:
    return Decimal(10) ** (max(shown.places, default=0) + 1)


def _started_again(
    previous: Decimal, value: Decimal, waited: int, limit: Decimal, shown: Face
) -> bool:
    """After the highest number, a meter goes on with zero."""
    capacity = _capacity(shown)
    return value < capacity / 100 and not exceeds_rate(previous, value + capacity, waited, limit)


def _needed(meter: dict[str, Any]) -> int:
    return 3 if meter["interval_seconds"] <= 900 else 2


def _doubt(
    store: Store,
    meter: dict[str, Any],
    previous: Decimal,
    value: Decimal,
    waited: int,
    limit: Decimal,
    shown: Face,
) -> Literal["none", "small", "large", "huge"]:
    """Tell how much better a misread digit explains a step than consumption."""
    # The highest consumption is meant for short times, not for a whole pause without readings.
    usual = max(2 * meter["interval_seconds"], 600) * 1_000_000
    large = exceeds_rate(previous, value, min(waited, usual), limit)
    if shown.unit is None or value - previous < shown.unit / 20:
        return "large" if large else "none"
    average, known = _average(store, meter)
    # A long interval can contain this much consumption every time.
    if not large and not exceeds_rate(previous, value, waited, 4 * average):
        return "none"
    if not large and value - previous < shown.unit / 2:
        return "small"
    # After a long pause, the limit alone would allow almost any number.
    beyond = known and value - previous >= shown.unit
    return "huge" if beyond and exceeds_rate(previous, value, waited, 20 * average) else "large"


def _average(store: Store, meter: dict[str, Any]) -> tuple[Decimal, bool]:
    """The consumption per hour in the last week, and whether it covers at least a day."""
    end = readings.seconds(meter["baseline_at"])
    rows = store.rows(
        "SELECT start,amount FROM usage_quarters WHERE meter_id=? AND start>? ORDER BY start",
        (meter["id"], end - 7 * 86400),
    )
    if not rows or end <= rows[0]["start"]:
        return Decimal(0), False
    # The first quarter also contains what was used before it.
    used = sum((Decimal(row["amount"]) for row in rows[1:]), Decimal(0))
    passed = end - rows[0]["start"]
    return used * 3600 / passed, passed >= 86400 and used > 0


def _follow(
    store: Store,
    meter: dict[str, Any],
    previous: Decimal | None,
    value: Decimal,
    at: str,
    limit: Decimal,
    shown: Face,
) -> dict[str, Any] | None:
    """Add the value to the photos that agree. Return nothing if it does not fit to them."""
    against = meter["baseline_value"] or ""
    run = store.one("SELECT * FROM reading_doubts WHERE meter_id=?", (meter["id"],))
    fits = False
    if run and run["against"] == against:
        last = Decimal(run["last"])
        higher = previous is not None and value > previous
        fits = (
            _microseconds(run["last_at"], at) > 0
            and value >= last - shown.step
            and (previous is not None and last > previous) == higher
            and not exceeds_rate(last, value, _microseconds(run["last_at"], at), limit)
        )
        if not fits and run["strays"] < max(1, run["count"] // 10):
            store.db.execute(
                "UPDATE reading_doubts SET strays=strays+1 WHERE meter_id=?", (meter["id"],)
            )
            return None
    if run and fits:
        run["last"] = format(max(Decimal(run["last"]), value), "f")
        run["count"] += 1
    else:
        text = format(value, "f")
        run = {"against": against, "first": text, "since": at, "last": text, "count": 1}
        run["strays"] = 0
    run["last_at"] = at
    store.db.execute(
        "INSERT OR REPLACE INTO reading_doubts VALUES(?,?,?,?,?,?,?,?)",
        (
            meter["id"],
            *(run[key] for key in ("against", "first", "since", "last", "last_at")),
            run["count"],
            run["strays"],
        ),
    )
    return run


def _correct(
    store: Store, meter: dict[str, Any], first: Decimal, span: timedelta, shown: Face
) -> bool:
    """Correct the last readings if a single wrong step explains all of them."""
    ident = meter["id"]
    wrong: list[dict[str, Any]] = []
    before = None
    for row in store.rows(
        "SELECT b.id,b.value,b.reason,b.created_at,s.event_id IS NOT NULL AS reset,"
        "COALESCE(h.edited,0) AS edited FROM baseline_events b "
        "LEFT JOIN reading_resets s ON s.event_id=b.id "
        "LEFT JOIN baseline_history_metadata h ON h.event_id=b.id "
        "WHERE b.meter_id=? ORDER BY b.rowid DESC",
        (ident,),
    ):
        if Decimal(row["value"]) <= first:
            before = Decimal(row["value"])
            break
        # What a person entered is not corrected.
        entered = row["reason"] not in (readings.AUTOMATIC, readings.INITIAL)
        if row["reset"] or row["edited"] or entered:
            return False
        wrong.insert(0, row)
    if not wrong:
        return False
    lowest, highest = Decimal(wrong[0]["value"]), Decimal(wrong[-1]["value"])
    if before is None:
        # Nothing shows which series is right, so the new one must be seen for as long as the old.
        lasted = timedelta(microseconds=_microseconds(wrong[0]["created_at"], meter["baseline_at"]))
        if span < lasted:
            return False
        before = Decimal(0)
    elif lowest - before < highest - first:
        return False
    # One misread digit shifts all readings by the same amount.
    shifts = [
        shift
        for place in shown.places
        for digit in range(1, 10)
        if lowest - (shift := Decimal(digit).scaleb(place)) >= before
        and highest - shift <= first + shown.step
    ]
    if not shifts and before == 0:
        # Not a misread digit, perhaps another meter. Its readings are worth keeping.
        return False
    for row in wrong:
        if shifts:
            value = Decimal(row["value"]) - min(shifts)
            readings.revise(store, ident, row["id"], format(value, "f"))
        else:
            readings.withdraw(store, ident, row["id"])
    return True
