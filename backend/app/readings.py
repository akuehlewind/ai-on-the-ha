"""Accepted readings, stored once for as long as the meter shows the same value.

A repeated camera reading only extends the time until which the stored one is confirmed. After
a longer pause it starts a new row, so that missing photos stay visible.
Consumption is kept per quarter of an hour, which fits the local days of every time zone.
Single readings are forgotten after a while. The charts then use the stored quarters.
"""

from __future__ import annotations

import sqlite3
import time
from datetime import UTC, datetime
from decimal import Decimal
from typing import TYPE_CHECKING, Any

from .flow import course, expires_after, supported

if TYPE_CHECKING:
    from .store import Store

AUTOMATIC = "Automatic camera reading"
INITIAL = "Initial reading confirmed during setup"
QUARTER = 900
# The charts show hours. A longer pause inside one row could hide an hour without readings.
LONGEST_PAUSE = 3600
# Long enough to notice and correct a wrong reading.
KEEP_DAYS = 30

SCHEMA = """
    CREATE TABLE IF NOT EXISTS reading_confirmations(
        event_id TEXT PRIMARY KEY REFERENCES baseline_events(id) ON DELETE CASCADE,
        last_at TEXT NOT NULL, count INTEGER NOT NULL
    ) WITHOUT ROWID;
    CREATE TABLE IF NOT EXISTS usage_quarters(
        meter_id TEXT NOT NULL REFERENCES meters(id) ON DELETE CASCADE,
        start INTEGER NOT NULL, amount TEXT NOT NULL, PRIMARY KEY(meter_id, start)
    ) WITHOUT ROWID;
    CREATE INDEX IF NOT EXISTS baseline_events_latest ON baseline_events(meter_id);
    -- The last forgotten reading. Quarters before "since" are final.
    CREATE TABLE IF NOT EXISTS forgotten_readings(
        meter_id TEXT PRIMARY KEY REFERENCES meters(id) ON DELETE CASCADE,
        since INTEGER NOT NULL, at TEXT NOT NULL, last_at TEXT NOT NULL,
        count INTEGER NOT NULL, value TEXT NOT NULL
    ) WITHOUT ROWID;
    CREATE TABLE IF NOT EXISTS gauge_quarters(
        meter_id TEXT NOT NULL REFERENCES meters(id) ON DELETE CASCADE,
        start INTEGER NOT NULL, low TEXT NOT NULL, high TEXT NOT NULL, last TEXT NOT NULL,
        PRIMARY KEY(meter_id, start)
    ) WITHOUT ROWID;
    INSERT OR IGNORE INTO schema_migrations
        VALUES(21, strftime('%Y-%m-%dT%H:%M:%SZ', 'now'));
    -- The highest flow of forgotten readings and when it was measured.
    CREATE TABLE IF NOT EXISTS flow_quarters(
        meter_id TEXT NOT NULL REFERENCES meters(id) ON DELETE CASCADE,
        start INTEGER NOT NULL, value TEXT NOT NULL, at INTEGER NOT NULL,
        PRIMARY KEY(meter_id, start)
    ) WITHOUT ROWID;
    INSERT OR IGNORE INTO schema_migrations
        VALUES(22, strftime('%Y-%m-%dT%H:%M:%SZ', 'now'));
"""

# A photo confirmed by hand counts when it was taken, not when it was confirmed. There are
# only a few of these, all others are found by index.
READINGS = """
    WITH late AS MATERIALIZED (
        SELECT b.id,b.rowid AS sequence,b.value,c.created_at AS at,c.created_at AS last_at,
            1 AS count,s.event_id IS NOT NULL AS reset
        FROM reading_reviews r CROSS JOIN baseline_events b ON b.id=r.event_id
        CROSS JOIN captures c ON c.id=r.capture_id
        LEFT JOIN reading_confirmations x ON x.event_id=b.id
        LEFT JOIN reading_resets s ON s.event_id=b.id
        WHERE b.meter_id=:meter AND x.event_id IS NULL AND c.created_at<>b.created_at
    ), ordinary AS (
        SELECT b.id,b.rowid AS sequence,b.value,b.created_at AS at,
            COALESCE(x.last_at,b.created_at) AS last_at,COALESCE(x.count,1) AS count,
            s.event_id IS NOT NULL AS reset
        FROM baseline_events b LEFT JOIN reading_confirmations x ON x.event_id=b.id
        LEFT JOIN reading_resets s ON s.event_id=b.id
        WHERE b.meter_id=:meter AND b.id NOT IN (SELECT id FROM late)
    )
"""


def seconds(at: str) -> int:
    return int(datetime.fromisoformat(at).timestamp())


def quarter(at: str) -> int:
    return seconds(at) // QUARTER * QUARTER


def stamp(at: int) -> str:
    return datetime.fromtimestamp(at, UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def pause_allowed(previous: str, following: str, interval_seconds: int) -> bool:
    longest = min(LONGEST_PAUSE, expires_after(interval_seconds))
    return 0 < seconds(following) - seconds(previous) <= longest


def latest(store: Store, meter_id: str) -> dict[str, Any] | None:
    return store.one(
        "SELECT b.id,b.value,b.reason,COALESCE(x.last_at,b.created_at) AS last_at,"
        "s.event_id IS NOT NULL AS reset,r.revision,COALESCE(h.edited,0) AS edited "
        "FROM baseline_events b LEFT JOIN reading_confirmations x ON x.event_id=b.id "
        "LEFT JOIN reading_resets s ON s.event_id=b.id "
        "LEFT JOIN reading_reviews r ON r.event_id=b.id "
        "LEFT JOIN baseline_history_metadata h ON h.event_id=b.id "
        "WHERE b.meter_id=? ORDER BY b.rowid DESC LIMIT 1",
        (meter_id,),
    )


def add(
    store: Store, meter_id: str, value: str, reason: str, at: str, *, reset: bool = False
) -> str:
    """Called inside the caller's locked transaction, which then calls count_usage."""
    event = store.uid()
    # Only the newest reading is delivered. Keep the last delivery until it is replaced.
    store.db.execute(
        "DELETE FROM publications WHERE state IN ('pending','superseded') "
        "AND event_id IN (SELECT p.event_id FROM publications p "
        "CROSS JOIN baseline_events b ON b.id=p.event_id WHERE b.meter_id=?)",
        (meter_id,),
    )
    store.db.execute(
        "INSERT INTO baseline_events VALUES(?,?,?,?,?)", (event, meter_id, value, reason, at)
    )
    if reset:
        store.db.execute("INSERT INTO reading_resets VALUES(?)", (event,))
        if reason != AUTOMATIC:
            store.db.execute("DELETE FROM descents WHERE meter_id=?", (meter_id,))
    store.db.execute(
        "UPDATE meters SET baseline_value=?,baseline_at=? WHERE id=?", (value, at, meter_id)
    )
    return event


def counts_usage(store: Store, meter_id: str) -> bool:
    """A gauge rises and falls, so its changes are no consumption."""
    return not store.one("SELECT 1 FROM meters WHERE id=? AND quantity='gauge'", (meter_id,))


def record_photo(
    store: Store, meter_id: str, capture_id: str, revision: int, value: str, at: str, reason: str
) -> None:
    """Called inside the caller's locked transaction."""
    previous = latest(store, meter_id)
    meter = store.one("SELECT interval_seconds FROM meters WHERE id=?", (meter_id,))
    if (
        previous
        and meter
        and previous["reason"] == reason == AUTOMATIC
        and previous["value"] == value
        and previous["revision"] == revision
        and not previous["edited"]
        and not previous["reset"]
        and pause_allowed(previous["last_at"], at, meter["interval_seconds"])
    ):
        event = previous["id"]
        store.db.execute(
            "INSERT INTO reading_confirmations VALUES(?,?,2) ON CONFLICT(event_id) "
            "DO UPDATE SET last_at=excluded.last_at,count=count+1",
            (event, at),
        )
        store.db.execute(
            "UPDATE reading_reviews SET capture_id=? WHERE event_id=?", (capture_id, event)
        )
        store.db.execute("UPDATE meters SET baseline_at=? WHERE id=?", (at, meter_id))
        store.db.execute(
            "UPDATE publications SET state='pending',attempts=0,retry_at=0,updated_at=? "
            "WHERE event_id=?",
            (stamp(int(time.time())), event),
        )
        if counts_usage(store, meter_id):
            store.db.execute(
                "INSERT OR IGNORE INTO usage_quarters VALUES(?,?,?)",
                (meter_id, quarter(at), unchanged(value)),
            )
        return
    event = add(store, meter_id, value, reason, at)
    store.db.execute(
        "INSERT INTO reading_reviews VALUES(?,?,?,?)", (capture_id, event, revision, value)
    )
    count_usage(store, meter_id, event)


def unchanged(value: str) -> str:
    return format(Decimal(value) - Decimal(value), "f")


def edit(store: Store, meter_id: str, event: str, value: str) -> None:
    """Called inside the caller's locked transaction."""
    store.db.execute("UPDATE baseline_events SET value=? WHERE id=?", (value, event))
    count_usage(store, meter_id, event)


def remove(store: Store, meter_id: str, event: str) -> None:
    """Called inside the caller's locked transaction."""
    row = _readings(store, meter_id, "id=:event", event=event)[0]
    # Photos that only confirmed this reading lose their result together with it.
    store.db.execute(
        "DELETE FROM estimates WHERE status='confirmed' AND capture_id IN "
        "(SELECT id FROM captures WHERE meter_id=? AND created_at BETWEEN ? AND ?)",
        (meter_id, row["at"], row["last_at"]),
    )
    store.db.execute(
        "DELETE FROM estimates WHERE capture_id IN "
        "(SELECT capture_id FROM reading_reviews WHERE event_id=?)",
        (event,),
    )
    following = _next_reading(store, meter_id, row)
    store.db.execute("DELETE FROM reading_reviews WHERE event_id=?", (event,))
    store.db.execute("DELETE FROM baseline_events WHERE id=?", (event,))
    starts = {
        entry["start"]
        for entry in store.rows(
            "SELECT start FROM usage_quarters WHERE meter_id=? AND start BETWEEN ? AND ?",
            (meter_id, quarter(row["at"]), quarter(row["last_at"])),
        )
    }
    if following:
        starts.add(quarter(following["at"]))
    for start in sorted(starts):
        _count_quarter(store, meter_id, start)


def sync(store: Store, meter_id: str) -> None:
    """Let the meter show its newest reading. Called inside the caller's locked transaction."""
    current = latest(store, meter_id)
    store.db.execute(
        "UPDATE meters SET baseline_value=?,baseline_at=? WHERE id=?",
        (current and current["value"], current and current["last_at"], meter_id),
    )


def revise(store: Store, meter_id: str, event: str, value: str) -> None:
    """Correct a reading and deliver it again. Called inside the caller's locked transaction."""
    store.db.execute(
        "INSERT INTO baseline_history_metadata(event_id,interval_seconds,edited) "
        "SELECT ?,interval_seconds,1 FROM meters WHERE id=? "
        "ON CONFLICT(event_id) DO UPDATE SET edited=1",
        (event, meter_id),
    )
    edit(store, meter_id, event, value)
    store.db.execute("DELETE FROM publications WHERE event_id=?", (event,))
    sync(store, meter_id)


def withdraw(store: Store, meter_id: str, event: str) -> None:
    """Remove a reading together with its delivery, inside the caller's locked transaction."""
    store.db.execute("DELETE FROM publications WHERE event_id=?", (event,))
    remove(store, meter_id, event)
    sync(store, meter_id)


def count_usage(store: Store, meter_id: str, event: str) -> None:
    """Count the changes from and to this reading again."""
    row = _readings(store, meter_id, "id=:event", event=event)[0]
    following = _next_reading(store, meter_id, row)
    for start in {quarter(entry["at"]) for entry in (row, following) if entry}:
        _count_quarter(store, meter_id, start)


def _readings(store: Store, meter_id: str, where: str, **args: Any) -> list[dict[str, Any]]:
    return store.rows(
        f"{READINGS} SELECT * FROM (SELECT * FROM ordinary WHERE {where}) "
        f"UNION ALL SELECT * FROM (SELECT * FROM late WHERE {where})",
        {"meter": meter_id, **args},
    )


def between(store: Store, meter_id: str, first: str, end: str) -> list[dict[str, Any]]:
    """Return the readings that were valid in a period, the oldest first."""
    rows = _readings(store, meter_id, "at<:end AND last_at>=:first", first=first, end=end)
    return sorted(rows, key=_position)


def _position(row: dict[str, Any]) -> tuple[str, int]:
    return row["at"], row["sequence"]


def _next_reading(store: Store, meter_id: str, row: dict[str, Any]) -> dict[str, Any] | None:
    found = _readings(
        store,
        meter_id,
        "(at,sequence)>(:at,:sequence) ORDER BY at,sequence LIMIT 1",
        at=row["at"],
        sequence=row["sequence"],
    )
    return min(found, key=_position, default=None)


def _count_quarter(store: Store, meter_id: str, start: int) -> None:
    if not counts_usage(store, meter_id):
        return
    forgotten = store.one(
        "SELECT *,0 AS sequence FROM forgotten_readings WHERE meter_id=?", (meter_id,)
    )
    if forgotten and start < forgotten["since"]:
        return
    first, end = stamp(start), stamp(start + QUARTER)
    before = _readings(
        store,
        meter_id,
        "at<:first ORDER BY at DESC,sequence DESC LIMIT 1",
        first=first,
    )
    if forgotten:
        before.append(forgotten)
    previous = max(before, key=_position, default=None)
    inside = _readings(store, meter_id, "at>=:first AND at<:end", first=first, end=end)
    counted = store.one(
        "SELECT 1 FROM usage_quarters WHERE meter_id=? AND start=?", (meter_id, start)
    )
    amount = None
    for row in ([previous] if previous else []) + sorted(inside, key=_position):
        if row is not previous:
            change = increase(previous, row)
            if change is not None:
                amount = (amount or Decimal(0)) + change
        if amount is None and row["count"] > 1:
            if first <= row["last_at"] < end or counted and row["last_at"] >= end:
                amount = Decimal(unchanged(row["value"]))
        previous = row
    if amount is None:
        store.db.execute(
            "DELETE FROM usage_quarters WHERE meter_id=? AND start=?", (meter_id, start)
        )
    else:
        store.db.execute(
            "INSERT OR REPLACE INTO usage_quarters VALUES(?,?,?)",
            (meter_id, start, format(amount, "f")),
        )


def increase(previous: dict[str, Any] | None, row: dict[str, Any]) -> Decimal | None:
    """A change counts completely at the later reading. Resets and decreases do not count."""
    if previous is None or row["reset"]:
        return None
    change = Decimal(row["value"]) - Decimal(previous["value"])
    return change if change >= 0 else None


def forget_old(store: Store, now: int) -> None:
    """Forget single readings, but keep what the charts and later corrections need.

    Counted back from the newest reading, so that a paused meter keeps its last ones.
    """
    with store.lock, store.db:
        store.db.execute("BEGIN IMMEDIATE")
        for meter in store.rows("SELECT id,quantity FROM meters"):
            _forget_old(store, meter["id"], meter["quantity"], now)


def _forget_old(store: Store, meter_id: str, quantity: str, now: int) -> None:
    newest = latest(store, meter_id)
    if not newest:
        return
    kept = _readings(
        store,
        meter_id,
        # An old photo that was only confirmed now can be the newest reading.
        "(last_at>=:cutoff OR id=:newest) ORDER BY at,sequence LIMIT 1",
        newest=newest["id"],
        cutoff=stamp(min(now, seconds(newest["last_at"])) - KEEP_DAYS * 86400),
    )
    # Whole quarters stay, so that they can still be counted again after a correction.
    first = quarter(min(kept, key=_position)["at"])
    old = sorted(_readings(store, meter_id, "at<:first", first=stamp(first)), key=_position)
    if not old:
        return
    if quantity == "gauge":
        _keep_course(store, meter_id, old)
    elif supported(quantity):
        # The next reading ends the flow after the last forgotten one.
        _keep_flow(store, meter_id, seconds(old[0]["at"]), first + QUARTER)
    last = old[-1]
    store.db.execute(
        "INSERT INTO forgotten_readings VALUES(:meter,:since,:at,:last_at,:count,:value) "
        "ON CONFLICT(meter_id) DO UPDATE SET since=excluded.since,at=excluded.at,"
        "last_at=excluded.last_at,count=excluded.count,value=excluded.value "
        "WHERE excluded.at>=at",
        {
            "meter": meter_id,
            # A photo from the pause that follows can still be confirmed and counted.
            "since": quarter(last["at"]) + QUARTER,
            **{key: last[key] for key in ("at", "last_at", "count", "value")},
        },
    )
    events = [(row["id"],) for row in old]
    store.db.executemany("DELETE FROM publications WHERE event_id=?", events)
    store.db.executemany("DELETE FROM reading_reviews WHERE event_id=?", events)
    store.db.executemany("DELETE FROM baseline_events WHERE id=?", events)


def _keep_course(store: Store, meter_id: str, rows: list[dict[str, Any]]) -> None:
    quarters: dict[int, tuple[str, str, str]] = {}
    for row in rows:
        value = row["value"]
        for start in range(quarter(row["at"]), quarter(row["last_at"]) + 1, QUARTER):
            low, high, _ = quarters.get(start, (value, value, value))
            quarters[start] = min(low, value, key=Decimal), max(high, value, key=Decimal), value
    for start, (low, high, last) in quarters.items():
        stored = store.one(
            "SELECT low,high FROM gauge_quarters WHERE meter_id=? AND start=?", (meter_id, start)
        )
        if stored:
            low, high = min(stored["low"], low, key=Decimal), max(stored["high"], high, key=Decimal)
        store.db.execute(
            "INSERT OR REPLACE INTO gauge_quarters VALUES(?,?,?,?,?)",
            (meter_id, start, low, high, last),
        )


def forgotten_course(store: Store, meter_id: str, first: int, end: int) -> list[dict[str, Any]]:
    """Return the lowest, highest and last value per quarter of forgotten gauge readings."""
    return store.rows(
        "SELECT start,low,high,last FROM gauge_quarters "
        "WHERE meter_id=? AND start>=? AND start<? ORDER BY start",
        (meter_id, first, end),
    )


Stretch = tuple[int, int, Decimal]


def flow_between(store: Store, meter_id: str, first: int, end: int) -> list[Stretch]:
    """Return when which flow was measured, as far as single readings are still stored."""
    meter = store.one("SELECT quantity,unit,interval_seconds FROM meters WHERE id=?", (meter_id,))
    if not meter or not supported(meter["quantity"]):
        return []
    # Meters with few decimal places are averaged over up to a quarter of an hour.
    context = stamp(first - QUARTER)
    rows = between(store, meter_id, context, stamp(end))
    before = _readings(
        store, meter_id, "last_at<:first ORDER BY at DESC,sequence DESC LIMIT 1", first=context
    )
    after = _readings(store, meter_id, "at>=:end ORDER BY at,sequence LIMIT 1", end=stamp(end))
    rows = [
        *sorted(before, key=_position)[-1:],
        *rows,
        *sorted(after, key=_position)[:1],
    ]
    if not rows:
        return []
    # The photo of an automatic reading may be gone already.
    entered = {
        row["id"]
        for row in store.rows(
            "SELECT b.id FROM baseline_events b LEFT JOIN reading_reviews r ON r.event_id=b.id "
            "LEFT JOIN baseline_history_metadata h ON h.event_id=b.id "
            "WHERE b.meter_id=? AND (h.edited=1 OR r.event_id IS NULL AND b.reason<>?)",
            (meter_id, AUTOMATIC),
        )
    }
    for row in rows:
        row["measured"] = row["id"] not in entered
    return [
        (max(start, first), min(until, end), value)
        for start, until, value in course(
            rows, meter["quantity"], meter["unit"], meter["interval_seconds"]
        )
        if start < end and until > first
    ]


def highest(stretches: list[Stretch], step: int) -> dict[int, tuple[Decimal, int]]:
    """Return the highest flow of every step and the end of its measurement."""
    steps: dict[int, tuple[Decimal, int]] = {}
    for first, end, value in stretches:
        for start in range(first // step * step, end, step):
            if start not in steps or value > steps[start][0]:
                steps[start] = value, end
    return steps


def _keep_flow(store: Store, meter_id: str, first: int, end: int) -> None:
    for start, (value, at) in highest(flow_between(store, meter_id, first, end), QUARTER).items():
        # The previous time already covered the quarter in which the oldest reading was taken.
        stored = store.one(
            "SELECT value FROM flow_quarters WHERE meter_id=? AND start=?", (meter_id, start)
        )
        if not stored or value > Decimal(stored["value"]):
            store.db.execute(
                "INSERT OR REPLACE INTO flow_quarters VALUES(?,?,?,?)",
                (meter_id, start, format(value, "f"), at),
            )


def forgotten_flow(store: Store, meter_id: str, first: int, end: int) -> list[dict[str, Any]]:
    return store.rows(
        "SELECT start,value,at FROM flow_quarters "
        "WHERE meter_id=? AND start>=? AND start<? ORDER BY start",
        (meter_id, first, end),
    )


def flow_kept_until(store: Store, meter_id: str) -> int:
    """Return until when the flow is only known per quarter."""
    row = store.one("SELECT max(start) AS start FROM flow_quarters WHERE meter_id=?", (meter_id,))
    return row["start"] + QUARTER if row and row["start"] is not None else 0


def condense(db: sqlite3.Connection) -> None:
    """Convert readings that were stored one by one. Called inside the migration."""
    for (meter_id,) in db.execute("SELECT id FROM meters").fetchall():
        _condense_meter(db, meter_id)
    db.execute("DELETE FROM baseline_history_metadata WHERE edited=0")


def _condense_meter(db: sqlite3.Connection, meter_id: str) -> None:
    delivery = db.execute(
        "SELECT p.event_id FROM publications p CROSS JOIN baseline_events b ON b.id=p.event_id "
        "WHERE b.meter_id=? AND p.state IN ('pending','sent','failed') "
        "ORDER BY b.rowid DESC LIMIT 1",
        (meter_id,),
    ).fetchone()
    quarters: dict[int, Decimal] = {}
    runs: list[tuple[str, str, int, str]] = []
    repeated: list[tuple[str]] = []
    delivered = None
    previous: dict[str, Any] | None = None
    first, count = "", 0

    def finish() -> None:
        if previous and count > 1:
            runs.append((first, previous["at"], count, previous["id"]))

    for entry in db.execute(
        """
        SELECT b.id,b.value,b.reason,b.created_at,COALESCE(c.created_at,b.created_at) AS at,
            s.event_id IS NOT NULL AS reset,r.revision,COALESCE(h.edited,0) AS edited,
            COALESCE(h.interval_seconds,m.interval_seconds) AS interval_seconds,b.rowid AS sequence,
            lag(b.rowid) OVER (ORDER BY b.rowid) AS sequence_before
        FROM baseline_events b JOIN meters m ON m.id=b.meter_id
        LEFT JOIN reading_reviews r ON r.event_id=b.id LEFT JOIN captures c ON c.id=r.capture_id
        LEFT JOIN reading_resets s ON s.event_id=b.id
        LEFT JOIN baseline_history_metadata h ON h.event_id=b.id
        WHERE b.meter_id=? ORDER BY at,sequence
        """,
        (meter_id,),
    ):
        row = dict(entry)
        change = increase(previous, row)
        if change is not None:
            start = quarter(row["at"])
            quarters[start] = quarters.get(start, Decimal(0)) + change
        if (
            previous
            and previous["reason"] == row["reason"] == AUTOMATIC
            and previous["value"] == row["value"]
            and row["revision"] is not None
            and previous["revision"] == row["revision"]
            and previous["sequence"] == row["sequence_before"]
            and previous["at"] == previous["created_at"]
            and row["at"] == row["created_at"]
            and not any(entry[key] for entry in (previous, row) for key in ("edited", "reset"))
            and pause_allowed(previous["at"], row["at"], row["interval_seconds"])
        ):
            count += 1
            repeated.append((row["id"],))
        else:
            finish()
            first, count = row["id"], 1
        if delivery and row["id"] == delivery["event_id"]:
            delivered = first
        previous = row
    finish()

    db.executemany(
        "INSERT INTO usage_quarters VALUES(?,?,?)",
        ((meter_id, start, format(amount, "f")) for start, amount in quarters.items()),
    )
    db.executemany("INSERT INTO reading_confirmations VALUES(?,?,?)", (run[:3] for run in runs))
    # The photo of the last confirmation belongs to the remaining row.
    photos = [
        (
            *db.execute(
                "SELECT capture_id,revision,candidate FROM reading_reviews WHERE event_id=?",
                (last,),
            ).fetchone(),
            event,
        )
        for event, _, _, last in runs
    ]
    db.executemany("DELETE FROM reading_reviews WHERE event_id=?", repeated)
    db.executemany(
        "UPDATE reading_reviews SET capture_id=?,revision=?,candidate=? WHERE event_id=?", photos
    )
    # The newest reading is delivered again if its last delivery was an earlier repetition.
    if delivered and delivery["event_id"] != delivered:
        db.execute("DELETE FROM publications WHERE event_id=?", (delivered,))
        db.execute(
            "UPDATE publications SET event_id=? WHERE event_id=?",
            (delivered, delivery["event_id"]),
        )
    newest = db.execute(
        "SELECT id FROM baseline_events WHERE meter_id=? ORDER BY rowid DESC LIMIT 1", (meter_id,)
    ).fetchone()
    if delivered and newest["id"] != delivery["event_id"]:
        db.execute(
            "UPDATE publications SET state='pending',attempts=0,retry_at=0 WHERE event_id=? "
            "AND EXISTS(SELECT 1 FROM reading_confirmations WHERE event_id=? AND last_at="
            "(SELECT created_at FROM baseline_events WHERE id=?))",
            (delivered, delivered, newest["id"]),
        )
    db.execute(
        "DELETE FROM publications WHERE event_id IS NOT ? AND event_id IN "
        "(SELECT id FROM baseline_events WHERE meter_id=?)",
        (delivered, meter_id),
    )
    db.executemany("DELETE FROM baseline_events WHERE id=?", repeated)
