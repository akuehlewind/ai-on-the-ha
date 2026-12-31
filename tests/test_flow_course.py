"""The flow over a day must agree with the current flow and outlive single readings."""

import random
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from backend.app import readings
from backend.app.flow import current_flow
from backend.app.flow_course import flow_course
from backend.app.main import Settings, create_app
from backend.app.store import Store
from tests.test_readings import Camera, add_meter, sample

NOON = datetime(2026, 1, 15, 12, tzinfo=UTC)
MIDNIGHT = int((NOON - timedelta(hours=12)).timestamp())


@pytest.fixture
def store(tmp_path):
    store = Store(tmp_path / "meter.sqlite3")
    yield store
    store.close()


def meter(store, interval=300, **values):
    add_meter(store, interval)
    for key, value in values.items():
        store.execute(f"UPDATE meters SET {key}=?", (value,))
    return Camera(store)


def stretches(store, first=-3600, end=7200):
    """Times in seconds after noon."""
    noon = int(NOON.timestamp())
    return [
        (start - noon, until - noon, str(value))
        for start, until, value in readings.flow_between(store, "m", noon + first, noon + end)
    ]


def photos(camera, *values):
    for at, value in values:
        camera.photo(NOON + timedelta(seconds=at), value)


def day(store, quantity="water"):
    return flow_course(store, "m", quantity, MIDNIGHT, MIDNIGHT + 86400)


def test_every_stretch_between_two_photos_has_its_flow(store):
    camera = meter(store)
    photos(camera, (0, "853.2000"), (300, "853.2420"), (600, "853.2420"), (900, "853.2430"))
    assert stretches(store) == [(0, 300, "8.40"), (300, 600, "0.00"), (600, 900, "0.20")]
    course = day(store)
    assert [(p.start - MIDNIGHT - 43200, p.end - p.start, p.value) for p in course.points] == [
        (0, 300, "8.40"),
        (300, 300, "0.00"),
        (600, 300, "0.20"),
    ]
    assert (course.unit, course.highest) == ("L/min", "8.40")
    assert course.highest_at == int(NOON.timestamp()) + 300


def test_a_short_peak_is_not_averaged_away(store):
    camera = meter(store, 30)
    photos(camera, *((30 * index, "1.0000" if index < 4 else "1.0060") for index in range(9)))
    assert [point.value for point in day(store).points] == ["12.00"]


@pytest.mark.parametrize("quantity,digits", [("water", 4), ("water", 3), ("gas", 2), ("gas", 3)])
@pytest.mark.parametrize("interval", [30, 300])
def test_the_course_ends_with_the_current_flow(store, quantity, digits, interval):
    camera = meter(store, interval, quantity=quantity)
    choose = random.Random(digits * interval)
    value, at, compared = Decimal("100"), NOON, 0
    for _ in range(60):
        at += timedelta(seconds=interval + choose.randint(-3, 3))
        value += Decimal(choose.choice([0, 0, 1, 3])).scaleb(-digits)
        camera.photo(at, f"{value:.{digits}f}")
        now = current_flow(store, "m", at)
        found = stretches(store, end=40000)
        if now:
            assert Decimal(found[-1][2]) == Decimal(now.value)
            compared += 1
    assert compared > 40


def test_the_flow_adds_up_to_the_consumption(store):
    camera = meter(store)
    value, at = Decimal("5.0000"), NOON
    for used in (0, 40, 700, 13, 0, 0, 250, 1, 0):
        value += Decimal(used) / 10000
        photos(camera, (int((at - NOON).total_seconds()), str(value)))
        at += timedelta(seconds=300)
    liters = sum((end - start) / 60 * float(flow) for start, end, flow in stretches(store))
    assert liters == pytest.approx(100.4, abs=0.2)


def test_missing_photos_leave_a_gap_unless_nothing_was_used(store):
    camera = meter(store)
    photos(camera, (0, "1.0000"), (3600, "1.0800"), (3900, "1.0800"))
    assert stretches(store) == [(3600, 3900, "0.00")]
    # The meter cannot have run in between if it still shows the same value.
    photos(camera, (3900 + 3000, "1.0801"))
    assert stretches(store)[-1] == (3900, 6900, "0.00")


def test_a_shorter_interval_does_not_hide_earlier_photos(store):
    camera = meter(store)
    photos(camera, (0, "1.0000"), (300, "1.0100"))
    store.execute("UPDATE meters SET interval_seconds=30")
    assert stretches(store) == [(0, 300, "2.00")]


def test_corrections_and_resets_have_no_flow(store):
    camera = meter(store)
    photos(camera, (0, "1.0000"), (300, "1.0100"))
    camera.typed(NOON + timedelta(seconds=400), "9.0000", False)
    photos(camera, (600, "9.0100"), (900, "9.0200"), (1200, "9.0100"))
    camera.typed(NOON + timedelta(seconds=1300), "2.0000", True)
    assert stretches(store) == [(0, 300, "2.00"), (600, 900, "2.00")]


def test_meters_that_cannot_show_a_flow(store):
    camera = meter(store)
    photos(camera, (0, "1"), (300, "2"))
    assert stretches(store) == []
    store.execute("UPDATE meters SET quantity='energy'")
    photos(camera, (600, "2.0000"), (900, "2.1000"))
    assert day(store).points == []
    assert readings.flow_between(store, "unknown", 0, 1) == []


@pytest.mark.parametrize("seed", range(2))
@pytest.mark.parametrize("quantity,interval", [("water", 3000), ("gas", 900)])
def test_the_highest_flow_stays_when_readings_are_forgotten(tmp_path, seed, quantity, interval):
    """Compare with a database that never forgets."""
    stores = []
    for name in ("all", "recent"):
        store = Store(tmp_path / f"{name}.sqlite3")
        camera = meter(store, interval, quantity=quantity)
        stores.append((store, camera))
    rows = sample(seed, 2600 if interval == 900 else 1200, interval)
    for index, row in enumerate(rows):
        for _, camera in stores:
            if row["reason"] == readings.AUTOMATIC:
                camera.photo(row["at"], row["value"])
            else:
                camera.typed(row["at"], row["value"], row["reset"])
        if index % 40 == 39:
            readings.forget_old(stores[1][0], int(row["at"].timestamp()))
    everything, recent = (store for store, _ in stores)
    first = int(rows[0]["at"].timestamp())
    until = readings.flow_kept_until(recent, "m")
    assert until > first + 86400
    expected = readings.highest(
        readings.flow_between(everything, "m", first, until), readings.QUARTER
    )
    kept = {
        row["start"]: Decimal(row["value"])
        for row in readings.forgotten_flow(recent, "m", first // 900 * 900, until)
    }
    assert kept == {start: value for start, (value, _) in expected.items()}
    # The rest still comes from single readings.
    last = int(rows[-1]["at"].timestamp())
    assert readings.flow_between(recent, "m", until, last) == readings.flow_between(
        everything, "m", until, last
    )
    for store, _ in stores:
        store.close()


def test_the_day_on_which_readings_were_forgotten_is_complete(store):
    camera = meter(store)
    for index in range(200):
        photos(camera, (index * 300, f"1.{index * 10:04}"))
    before = day(store)
    # Forgets everything until about 18:00.
    readings.KEEP_DAYS, days = 200 * 300 / 86400 - 0.25, readings.KEEP_DAYS
    try:
        readings.forget_old(store, int(NOON.timestamp()) + 200 * 300)
    finally:
        readings.KEEP_DAYS = days
    after = day(store)
    assert {p.end - p.start for p in after.points} == {900, 300}
    assert after.points[0].start == before.points[0].start
    assert all(a.end == b.start for a, b in zip(after.points, after.points[1:], strict=False))
    assert (after.highest, after.points[-1]) == (before.highest, before.points[-1])


def test_request_for_a_day(tmp_path):
    store = Store(tmp_path / "meter.sqlite3")
    photos(meter(store), (0, "853.2000"), (300, "853.2420"))
    store.close()
    settings = Settings(data_dir=tmp_path, api_token="secret")
    with TestClient(create_app(settings), headers={"Authorization": "Bearer secret"}) as client:
        path = "/api/v1/meters/m/flow"
        course = client.get(path, params={"on": "2026-01-15", "zone": "Europe/Berlin"}).json()
        assert course["start"] == MIDNIGHT - 3600
        assert course["highest"] == "8.40"
        empty = client.get(path, params={"on": str(date(2026, 1, 14))}).json()
        assert empty["points"] == [] and empty["highest"] is None
        assert client.get(path, params={"zone": "Moon"}).status_code == 422
        assert client.get("/api/v1/meters/x/flow").status_code == 404
