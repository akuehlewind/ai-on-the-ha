"""Stored readings must give the same results as keeping every single one."""

import random
import sqlite3
import time
from bisect import bisect_right
from contextlib import closing
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from itertools import groupby
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient

from backend.app import readings, retention
from backend.app.flow import current_flow
from backend.app.main import Settings, create_app
from backend.app.publication import Publications
from backend.app.store import SCHEMA_VERSION, Store
from backend.app.usage import calendar_boundaries, summarize

START = datetime(2025, 3, 28, 20, 2, 11, tzinfo=UTC)
ZONES = ("UTC", "Europe/Berlin", "Asia/Kathmandu", "America/St_Johns")


def text(at):
    return at.strftime("%Y-%m-%dT%H:%M:%SZ")


def add_meter(store, interval=300):
    store.execute("INSERT INTO devices(id,name,board,created_at) VALUES('d','C','b','')")
    store.execute(
        "INSERT INTO meters(id,name,device_id,quantity,unit,interval_seconds,enabled) "
        "VALUES('m','Water','d','water','m³',?,1)",
        (interval,),
    )


@pytest.fixture
def store(tmp_path):
    store = Store(tmp_path / "meter.sqlite3")
    yield store
    store.close()


def expected_usage(rows, boundaries):
    """The rule for single readings, independent of how they are stored."""
    amounts = [None] * (len(boundaries) - 1)
    previous = None
    for row in sorted(rows, key=lambda row: row["at"]):
        if previous and not row.get("reset") and Decimal(row["value"]) >= Decimal(previous):
            index = bisect_right(boundaries, row["at"].timestamp()) - 1
            if 0 <= index < len(amounts):
                change = Decimal(row["value"]) - Decimal(previous)
                amounts[index] = (amounts[index] or Decimal(0)) + change
        previous = row["value"]
    known = [amount for amount in amounts if amount is not None]
    return (sum(known) if known else None), amounts


def assert_same_usage(store, rows, *, exact=True):
    for zone in ZONES:
        for period in ("day", "week", "month", "year"):
            for day in {row["at"].date() for row in rows}:
                boundaries = calendar_boundaries(day, period, ZoneInfo(zone))
                quarters = store.rows("SELECT start,amount FROM usage_quarters WHERE meter_id='m'")
                usage = summarize(quarters, boundaries)
                amount, amounts = expected_usage(rows, boundaries)
                actual = [b.amount and Decimal(b.amount) for b in usage.buckets]
                if not exact:
                    amounts = [a or 0 for a in amounts]
                    actual = [a or 0 for a in actual]
                    amount = amount or 0
                assert actual == amounts, (zone, period, day)
                total = usage.amount and Decimal(usage.amount)
                assert (total if exact else total or 0) == amount


def sample(seed, count=700, interval=300):
    """A water meter with repeated values, missing photos and corrections."""
    choose = random.Random(seed)
    at, value = START, Decimal("853.2189")
    rows = []
    for index in range(count):
        pause = choose.choice([3, 12, 13, 30, 200]) if choose.random() < 0.04 else 1
        at += timedelta(seconds=interval * pause + choose.randint(-4, 9))
        if choose.random() < 0.12:
            value += Decimal(choose.randint(1, 400)) / 10000
        row = {"id": f"e{index}", "at": at, "value": str(value), "reason": readings.AUTOMATIC}
        special = choose.random()
        if special < 0.01:
            value += choose.choice([-1, 5])
            row |= {"value": str(value), "reason": "Correction", "reset": choose.random() < 0.5}
        elif special < 0.015:
            row["edited"] = True
        rows.append(row)
    return rows


def store_singly(path, rows, interval=300):
    """Create a database as version 17 left it, with one row per photo."""
    store = Store(path)
    add_meter(store, interval)
    with store.db as db:
        for row in rows:
            ident, value, at = row["id"], row["value"], text(row["at"])
            db.execute(
                "INSERT INTO baseline_events VALUES(?,'m',?,?,?)", (ident, value, row["reason"], at)
            )
            if row["reason"] == readings.AUTOMATIC:
                db.execute(
                    "INSERT INTO captures VALUES(?,'m',1,1,'',?,'snapshot','','')", (ident, at)
                )
                db.execute("INSERT INTO reading_reviews VALUES(?,?,1,?)", (ident, ident, value))
                db.execute(
                    "INSERT INTO estimates VALUES(?,1,?,'confirmed','',?)", (ident, value, at)
                )
            db.execute(
                "INSERT INTO baseline_history_metadata VALUES(?,?,?)",
                (ident, interval, bool(row.get("edited"))),
            )
            db.execute("INSERT INTO publications VALUES(?,'sent',1,0,?)", (ident, at))
            if row.get("reset"):
                db.execute("INSERT INTO reading_resets VALUES(?)", (ident,))
        db.execute("UPDATE meters SET baseline_value=?,baseline_at=?", (value, at))
        db.execute("DROP TABLE reading_confirmations")
        db.execute("DROP TABLE usage_quarters")
        db.execute("DELETE FROM schema_migrations WHERE version>=18")
    store.close()


@pytest.mark.parametrize("seed", range(4))
def test_update_keeps_every_consumption_and_reading(tmp_path, seed):
    rows = sample(seed)
    store_singly(tmp_path / "meter.sqlite3", rows)
    with TestClient(
        create_app(Settings(data_dir=tmp_path, worker_enabled=False, api_token="test")),
        headers={"Authorization": "Bearer test"},
    ) as client:
        groups = client.get("/api/v1/meters/m/baseline-history?limit=100").json()
        meter = client.get("/api/v1/meters").json()["items"][0]
    expected = [
        list(group)
        for _, group in groupby(reversed(rows), key=lambda row: Decimal(row["value"]).normalize())
    ]
    assert groups["total"] == len(expected)
    assert [
        (g["count"], g["latest"]["created_at"], g["earliest"]["created_at"], g["earliest"]["value"])
        for g in groups["items"]
    ] == [(len(g), text(g[0]["at"]), text(g[-1]["at"]), g[-1]["value"]) for g in expected[:100]]
    assert (meter["baseline_value"], meter["baseline_at"]) == (
        rows[-1]["value"],
        text(rows[-1]["at"]),
    )
    assert meter["publication"] == meter["last_delivery"]["state"] == "sent"

    store = Store(tmp_path / "meter.sqlite3")
    assert_same_usage(store, rows)
    stored = store.rows(
        "SELECT value,created_at,COALESCE(last_at,created_at) AS last_at,"
        "COALESCE(count,1) AS count "
        "FROM baseline_events LEFT JOIN reading_confirmations ON event_id=id ORDER BY created_at"
    )
    assert len(stored) < len(rows) / 2
    remaining = iter(rows)
    for entry in stored:
        covered = [next(remaining) for _ in range(entry["count"])]
        assert {row["value"] for row in covered} == {entry["value"]}
        assert (text(covered[0]["at"]), text(covered[-1]["at"])) == (
            entry["created_at"],
            entry["last_at"],
        )
        for before, after in zip(covered, covered[1:], strict=False):
            assert (after["at"] - before["at"]).total_seconds() <= 1080
    assert next(remaining, None) is None
    assert not store.rows("PRAGMA foreign_key_check")
    # A safety copy with all single readings stays next to the database.
    assert len(list((tmp_path / "before-upgrade").glob("schema-17-*.sqlite3"))) == 1
    store.close()


def test_interrupted_update_leaves_the_database_unchanged(tmp_path, monkeypatch):
    path = tmp_path / "meter.sqlite3"
    rows = sample(1, 50)
    store_singly(path, rows)

    def fail(*args):
        raise OSError("disk full")

    with monkeypatch.context() as patch:
        condense = readings.condense
        patch.setattr(readings, "condense", lambda db: (condense(db), fail()))
        with pytest.raises(OSError):
            Store(path)
    store = Store(path)
    assert_same_usage(store, rows)
    assert store.one("SELECT max(version) AS n FROM schema_migrations")["n"] == SCHEMA_VERSION
    store.close()


def test_undelivered_repetition_is_sent_after_the_update(tmp_path):
    path = tmp_path / "meter.sqlite3"
    rows = [
        {
            "id": str(i),
            "at": START + timedelta(minutes=5 * i),
            "value": "1",
            "reason": readings.AUTOMATIC,
        }
        for i in range(3)
    ]
    store_singly(path, rows)
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("DELETE FROM publications WHERE event_id='2'")
    store = Store(path)
    assert store.rows("SELECT event_id,state FROM publications") == [
        {"event_id": "0", "state": "pending"}
    ]
    store.close()


class Camera:
    def __init__(self, store):
        self.store = store
        self.rows = []

    def photo(self, at, value, revision=1):
        ident = f"c{len(self.rows)}"
        stamp = text(at)
        with self.store.db as db:
            db.execute(
                "INSERT INTO captures VALUES(?,'m',1,1,'',?,'snapshot','','')", (ident, stamp)
            )
            readings.record_photo(
                self.store, "m", ident, revision, value, stamp, readings.AUTOMATIC
            )
            db.execute(
                "INSERT INTO estimates VALUES(?,?,?,'confirmed','',?)",
                (ident, revision, value, stamp),
            )
        self.rows.append({"at": at, "value": value, "event": self.newest()["id"]})

    def typed(self, at, value, reset=False):
        with self.store.db:
            event = readings.add(self.store, "m", value, "Typed", text(at), reset=reset)
            readings.count_usage(self.store, "m", event)
        self.rows.append({"at": at, "value": value, "event": event, "reset": reset})

    def newest(self):
        return readings.latest(self.store, "m")


@pytest.mark.parametrize("seed", range(3))
def test_new_readings_edits_and_deletions_count_like_single_ones(store, seed):
    add_meter(store)
    camera = Camera(store)
    for row in sample(seed + 10, 300):
        if row["reason"] == readings.AUTOMATIC:
            camera.photo(row["at"], row["value"])
        else:
            camera.typed(row["at"], row["value"], row["reset"])
    assert_same_usage(store, camera.rows)
    choose = random.Random(seed)
    for _ in range(12):
        event = choose.choice(camera.rows)["event"]
        same = [row for row in camera.rows if row["event"] == event]
        with store.db:
            if choose.random() < 0.5:
                readings.remove(store, "m", event)
                camera.rows = [row for row in camera.rows if row["event"] != event]
            else:
                value = str(Decimal(same[0]["value"]) + Decimal("0.0010"))
                readings.edit(store, "m", event, value)
                for row in same:
                    row["value"] = value
    assert_same_usage(store, camera.rows, exact=False)


def test_repeated_reading_extends_the_stored_one(store):
    add_meter(store)
    camera = Camera(store)
    for minute in (0, 5, 10):
        camera.photo(START + timedelta(minutes=minute), "1.50")
    first = camera.newest()
    assert store.one("SELECT count(*) AS n FROM baseline_events")["n"] == 1
    assert store.one("SELECT last_at,count FROM reading_confirmations") == {
        "last_at": text(START + timedelta(minutes=10)),
        "count": 3,
    }
    # The limit for the next reading starts at the last confirmation.
    assert store.one("SELECT baseline_at FROM meters")["baseline_at"] == first["last_at"]
    # The photo of the last confirmation belongs to the reading.
    assert store.rows("SELECT capture_id FROM reading_reviews") == [{"capture_id": "c2"}]

    camera.photo(START + timedelta(minutes=60), "1.50")  # Photos were missing.
    camera.photo(START + timedelta(minutes=65), "1.5")  # Fewer decimal places.
    camera.photo(START + timedelta(minutes=70), "1.5", revision=2)  # New reading areas.
    camera.typed(START + timedelta(minutes=71), "1.5")
    camera.photo(START + timedelta(minutes=75), "1.5", revision=2)
    assert store.one("SELECT count(*) AS n FROM baseline_events")["n"] == 6


def test_photo_confirmed_later_counts_when_it_was_taken(store):
    add_meter(store)
    camera = Camera(store)
    camera.photo(START, "1")
    late = START + timedelta(hours=3)
    with store.db as db:
        db.execute(
            "INSERT INTO captures VALUES('late','m',1,1,'',?,'snapshot','','')", (text(late),)
        )
        event = readings.add(store, "m", "3", "Typed", text(late + timedelta(hours=2)))
        db.execute("INSERT INTO reading_reviews VALUES('late',?,1,'3')", (event,))
        readings.count_usage(store, "m", event)
    camera.rows.append({"at": late, "value": "3", "event": event})
    camera.photo(START + timedelta(hours=6), "4")
    assert_same_usage(store, camera.rows)
    with store.db:
        readings.remove(store, "m", event)
    del camera.rows[1]
    assert_same_usage(store, camera.rows)


def test_old_photos_are_forgotten_but_not_their_readings(store, tmp_path):
    add_meter(store, 30)
    camera = Camera(store)
    for index in range(350):
        camera.photo(START + timedelta(seconds=30 * index), str(1 + index // 5))
    with store.db as db:
        db.execute("INSERT INTO profiles VALUES('m',1,'c3','[]','')")
        db.execute("INSERT INTO digit_examples VALUES('m',1,'c8','r',1,x'00')")
        db.execute(
            "INSERT INTO baseline_history_metadata VALUES(?,30,1)", (camera.rows[20]["event"],)
        )
    for index in range(150):
        job = store.create_job("m", None)
        store.execute(
            "UPDATE jobs SET created_at=?,state=? WHERE id=?",
            (text(START + timedelta(seconds=index)), "succeeded" if index else "queued", job["id"]),
        )
    before = store.rows("SELECT * FROM baseline_events")
    assert_same_usage(store, camera.rows)
    retention.prune(store, tmp_path, 1)
    assert store.rows("SELECT * FROM baseline_events") == before and len(before) == 70
    assert_same_usage(store, camera.rows)
    # The last 100, a reference photo, an example and the photo of an edited reading.
    assert store.one("SELECT count(*) AS n FROM captures")["n"] == 103
    assert store.one("SELECT count(*) AS n FROM estimates")["n"] == 103
    assert store.one("SELECT count(*) AS n FROM reading_reviews")["n"] == 21
    assert store.one("SELECT count(*) AS n FROM jobs")["n"] == 101
    assert not store.rows("PRAGMA foreign_key_check")


def test_deliveries_do_not_pile_up_and_repetitions_are_sent(store):
    add_meter(store)
    camera = Camera(store)
    sent = []

    class Broker:
        fail = False

        def configured(self):
            return True

        def publish(self, row):
            if self.fail:
                raise OSError("offline")
            sent.append((row["baseline_value"], row["baseline_at"]))
            if len(sent) == 2:
                camera.photo(START + timedelta(minutes=10), "1")

    broker = Broker()
    publications = Publications(store, broker)
    camera.photo(START, "1")
    publications.retry()
    camera.photo(START + timedelta(minutes=5), "1")
    # A photo that arrives during a delivery is delivered as well.
    publications.retry()
    publications.retry()
    assert sent == [("1", text(START + timedelta(minutes=m))) for m in (0, 5, 10)]
    broker.fail = True
    camera.photo(START + timedelta(minutes=15), "2")
    publications.retry()
    assert publications.last_delivery("m")["state"] == "pending"
    camera.photo(START + timedelta(minutes=20), "3")
    assert publications.last_delivery("m")["state"] == "sent"
    broker.fail = False
    publications.retry()
    assert sent[-1][0] == "3"
    assert store.one("SELECT count(*) AS n FROM publications")["n"] == 1


def test_flow_uses_the_time_of_the_last_confirmation(store):
    add_meter(store)
    camera = Camera(store)
    for minute in (0, 5, 10):
        camera.photo(START + timedelta(minutes=minute), "853.2000")

    def flow(minute):
        return current_flow(store, "m", START + timedelta(minutes=minute, seconds=1))

    assert (flow(10).value, flow(10).seconds) == ("0.00", 300)
    camera.photo(START + timedelta(minutes=15), "853.2010")
    assert (flow(15).value, flow(15).seconds) == ("0.20", 300)
    # Two photos by hand in quick succession are too close to measure anything.
    camera.photo(START + timedelta(minutes=15, seconds=10), "853.2010")
    assert (flow(16).value, flow(16).seconds) == ("0.19", 310)
    assert flow(60) is None


def test_deleting_a_repeated_reading_removes_all_of_it(tmp_path):
    app = create_app(Settings(data_dir=tmp_path, worker_enabled=False, api_token="test"))
    with TestClient(app, headers={"Authorization": "Bearer test"}) as client:
        store = Store(tmp_path / "meter.sqlite3")
        add_meter(store)
        camera = Camera(store)
        camera.photo(START, "1")
        for minute in (5, 10, 15):
            camera.photo(START + timedelta(minutes=minute), "2")
        path = "/api/v1/meters/m"
        history = client.get(path + "/baseline-history").json()["items"]
        assert [g["count"] for g in history] == [3, 1]
        event = history[0]["earliest"]["id"]
        client.patch(path + "/baseline-events/" + event, json={"value": "3"}).raise_for_status()
        meter = client.get("/api/v1/meters").json()["items"][0]
        assert meter["baseline_at"] == text(START + timedelta(minutes=15))
        day = date(2025, 3, 28).isoformat()
        assert client.get(path + f"/usage?on={day}").json()["amount"] == "2"
        # The next photo does not extend a reading that was changed by hand.
        camera.photo(START + timedelta(minutes=20), "3")
        assert store.one("SELECT count(*) AS n FROM baseline_events")["n"] == 3
        client.delete(path + "/baseline-events/" + camera.newest()["id"]).raise_for_status()
        client.delete(path + "/baseline-events/" + event).raise_for_status()
        meter = client.get("/api/v1/meters").json()["items"][0]
        assert (meter["baseline_value"], meter["baseline_at"]) == ("1", text(START))
        assert client.get(path + f"/usage?on={day}").json()["amount"] is None
        assert store.one("SELECT count(*) AS n FROM estimates")["n"] == 1
        store.close()


def usage_quarters(store):
    return store.rows("SELECT * FROM usage_quarters ORDER BY start")


@pytest.mark.parametrize("seed", range(2))
def test_forgetting_old_readings_keeps_consumption_and_later_corrections(tmp_path, seed):
    """Compare with a database that never forgets."""
    cameras = []
    for name in ("all", "recent"):
        store = Store(tmp_path / f"{name}.sqlite3")
        add_meter(store, 3000)
        cameras.append(Camera(store))
    everything, recent = cameras
    choose = random.Random(seed)
    rows = sample(seed + 20, 1300, 3000)
    for index, row in enumerate(rows):
        for camera in cameras:
            if row["reason"] == readings.AUTOMATIC:
                camera.photo(row["at"], row["value"])
            else:
                camera.typed(row["at"], row["value"], row["reset"])
        if index % 100 == 99:
            readings.forget_old(recent.store, int(row["at"].timestamp()))
            assert usage_quarters(recent.store) == usage_quarters(everything.store)
    kept = recent.store.rows("SELECT created_at FROM baseline_events ORDER BY created_at")
    end = rows[-1]["at"]
    expected = everything.store.rows(
        "SELECT b.created_at FROM baseline_events b "
        "LEFT JOIN reading_confirmations x ON x.event_id=b.id "
        "WHERE COALESCE(x.last_at,b.created_at)>=? ORDER BY b.created_at",
        (text(end - timedelta(days=30)),),
    )
    # Up to a quarter of an hour more, so that every quarter stays complete.
    assert expected == kept[-len(expected) :] and len(kept) - len(expected) < 3
    assert readings.latest(recent.store, "m")["value"] == rows[-1]["value"]

    # The oldest reading is followed and preceded by others that decide what it counts.
    for turn in range(12):
        kept = recent.store.rows("SELECT created_at FROM baseline_events ORDER BY created_at")
        at = (kept[0] if turn % 2 else choose.choice(kept))["created_at"]
        delete = choose.random() < 0.5
        for camera in cameras:
            event = camera.store.one("SELECT * FROM baseline_events WHERE created_at=?", (at,))
            with camera.store.db:
                if delete:
                    readings.remove(camera.store, "m", event["id"])
                else:
                    value = str(Decimal(event["value"]) + Decimal("0.0010"))
                    readings.edit(camera.store, "m", event["id"], value)
        assert usage_quarters(recent.store) == usage_quarters(everything.store)
    for camera in cameras:
        camera.store.close()


def test_the_newest_readings_stay_when_a_meter_pauses_or_never_changes(store):
    add_meter(store)
    camera = Camera(store)
    for minute in range(0, 60 * 24 * 40, 60):
        camera.photo(START + timedelta(minutes=minute), "1.5" if minute else "1.0")
    much_later = int((START + timedelta(days=900)).timestamp())
    readings.forget_old(store, much_later)
    newest = camera.newest()
    assert newest["value"] == "1.5"
    count = store.one("SELECT count(*) AS n FROM baseline_events")["n"]
    readings.forget_old(store, much_later)
    assert store.one("SELECT count(*) AS n FROM baseline_events")["n"] == count > 0


def confirm_late(store, taken, confirmed, value):
    """Confirm the estimate of an older photo by hand."""
    with store.db as db:
        db.execute(
            "INSERT INTO captures VALUES('late','m',1,1,'',?,'snapshot','','')", (text(taken),)
        )
        event = readings.add(store, "m", value, "Typed", text(confirmed))
        db.execute("INSERT INTO reading_reviews VALUES('late',?,1,?)", (event, value))
        readings.count_usage(store, "m", event)


@pytest.mark.parametrize("days", [[], [0, 10, 40, 60]])
def test_an_old_photo_confirmed_only_now_stays_the_newest_reading(store, days):
    add_meter(store)
    camera = Camera(store)
    for day in days:
        camera.photo(START + timedelta(days=day), str(1 + day))
    end = START + timedelta(days=61)
    confirm_late(store, START + timedelta(days=20), end, "15")
    newest = camera.newest()
    readings.forget_old(store, int(end.timestamp()))
    assert camera.newest() == newest


def test_a_photo_from_a_long_pause_still_counts_after_forgetting(store):
    add_meter(store)
    camera = Camera(store)
    camera.photo(START, "1.0")
    camera.photo(START + timedelta(days=40), "4.0")
    end = START + timedelta(days=41)
    readings.forget_old(store, int(end.timestamp()))
    assert store.one("SELECT count(*) AS n FROM baseline_events")["n"] == 1
    confirm_late(store, START + timedelta(days=30), end, "3.0")
    assert [Decimal(row["amount"]) for row in usage_quarters(store)] == [2, 1]


@pytest.mark.parametrize("pause", [0, 45])
def test_forgetting_changes_nothing_about_the_current_reading(store, pause):
    """The limit check, the flow and MQTT only use what stays."""
    add_meter(store)
    camera = Camera(store)
    for days in range(80, 40, -1):
        camera.photo(START - timedelta(days=days), "1.0")
    for index in range(4):
        camera.photo(START + timedelta(minutes=5 * index), f"1.000{index}")

    class Broker:
        sent = []

        def configured(self):
            return True

        def publish(self, meter):
            self.sent.append(meter)
            return True

    publications = Publications(store, Broker())
    publications.retry()
    at = START + timedelta(minutes=16)

    def current():
        newest = readings.latest(store, "m")
        return (
            newest,
            store.rows("SELECT * FROM meters"),
            current_flow(store, "m", at),
            publications.latest("m"),
            store.rows("SELECT * FROM publications WHERE event_id=?", (newest["id"],)),
        )

    before = current()
    assert before[2].value and before[4]
    readings.forget_old(store, int((at + timedelta(days=pause)).timestamp()))
    assert store.one("SELECT count(*) AS n FROM baseline_events")["n"] == 4
    assert current() == before
    publications.refresh()
    publications.retry()
    assert len(Broker.sent) == 2 and Broker.sent[0] == Broker.sent[1]


def test_a_running_app_forgets_old_readings(tmp_path):
    store = Store(tmp_path / "meter.sqlite3")
    add_meter(store)
    camera = Camera(store)
    today = datetime.now(UTC)
    for days, value in ((50, "1.0"), (40, "2.0"), (20, "3.5"), (1, "4.0")):
        camera.photo(today - timedelta(days=days), value)
    quarters = usage_quarters(store)
    store.execute("UPDATE meters SET enabled=0")
    store.close()
    settings = Settings(data_dir=tmp_path, api_token="secret")
    with TestClient(create_app(settings), headers={"Authorization": "Bearer secret"}) as client:
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            history = client.get("/api/v1/meters/m/baseline-history").json()["items"]
            if len(history) == 2:
                break
            time.sleep(0.05)
        assert [group["latest"]["value"] for group in history] == ["4.0", "3.5"]
        # The first remaining reading still counts from the forgotten one.
        event = history[1]["latest"]["id"]
        path = f"/api/v1/meters/m/baseline-events/{event}"
        assert client.patch(path, json={"value": "3.0"}).status_code == 200
    with closing(sqlite3.connect(tmp_path / "meter.sqlite3")) as db:
        amounts = [
            Decimal(a) for (a,) in db.execute("SELECT amount FROM usage_quarters ORDER BY start")
        ]
    assert len(quarters) == len(amounts) == 3
    assert amounts == [1, 1, 1]
