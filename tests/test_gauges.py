"""Set up gauges and follow their values from the photo to Home Assistant."""

import json
import random
import sqlite3
import time
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from unittest.mock import AsyncMock
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from backend.app import gauge_api, gauges, light_search, measurements, mqtt, native_camera, readings
from backend.app.analyses import Priority
from backend.app.analysis_store import AnalysisError
from backend.app.api import create_app
from backend.app.builds import FIRMWARE_VERSION
from backend.app.config import Settings
from backend.app.gauges import WAITING, GaugeFrame, GaugeStore
from backend.app.imaging import encode_jpeg
from backend.app.publication import Publications
from backend.app.store import SCHEMA_VERSION, Store
from backend.recognition.analysis import Estimate
from backend.recognition.gauge import labels
from backend.recognition.gauge.scale import Mark, Scale
from backend.simulator.gauges import GAUGES, PRESSURE, photograph
from backend.simulator.photo import NORMAL, Shot, moved
from tests.test_gauge_recognition import DrawnLabels, true_scale
from tests.test_layout import camera_photo, meter_face
from tests.test_mqtt import _MQTT, _Client

START = datetime(2026, 1, 15, 12, tzinfo=UTC)
SCALE = Scale(200, 200, (Mark(100, 200, 0), Mark(300, 200, 10)))


def stamp(minutes):
    return (START + timedelta(minutes=minutes)).isoformat().replace("+00:00", "Z")


def add_gauge(store, unit="bar"):
    store.execute("INSERT INTO devices(id,name,board,created_at) VALUES('d','C','b','')")
    store.execute(
        "INSERT INTO meters(id,name,device_id,quantity,unit,interval_seconds,enabled,"
        "profile_revision) VALUES('m','Air','d','gauge',?,300,1,1)",
        (unit,),
    )


class Follow:
    """Feed values as if they were read from scheduled photos."""

    def __init__(self, folder):
        self.store = Store(folder / "meter.sqlite3")
        add_gauge(self.store)
        self.gauges = GaugeStore(self.store, folder)
        self.count = 0

    def photo(self, minutes, value, *, scheduled=True, revision=1):
        self.count += 1
        ident = f"p{self.count}"
        self.store.execute(
            "INSERT INTO captures VALUES(?,'m',1,1,'',?,'snapshot','','')", (ident, stamp(minutes))
        )
        frame = GaugeFrame(
            "m", ident, revision, None, None, SCALE, 0, START + timedelta(minutes=minutes), None
        )
        status = "needs_review" if value else "unreadable"
        self.gauges.save(frame, Estimate(ident, 1, status, "", value), accept_snapshot=scheduled)
        row = self.store.one("SELECT status,reason FROM estimates WHERE capture_id=?", (ident,))
        return row["status"], row["reason"]

    @property
    def value(self):
        return self.store.one("SELECT baseline_value FROM meters")["baseline_value"]


@pytest.fixture
def follow(tmp_path):
    follow = Follow(tmp_path)
    yield follow
    follow.store.close()


def test_values_may_fall_and_never_count_as_consumption(follow):
    for minutes, value in ((0, "6.0"), (5, "6.0"), (10, "4.5"), (15, "5.5"), (20, None)):
        follow.photo(minutes, value)
    assert follow.value == "5.5"
    rows = follow.store.rows("SELECT id,value FROM baseline_events ORDER BY rowid")
    assert [row["value"] for row in rows] == ["6.0", "4.5", "5.5"]
    readings.edit(follow.store, "m", rows[1]["id"], "4.4")
    readings.remove(follow.store, "m", rows[2]["id"])
    assert follow.store.rows("SELECT * FROM usage_quarters") == []


def test_a_big_change_waits_for_the_next_scheduled_photo(follow):
    follow.photo(0, "2.0")
    assert follow.photo(5, "8.0") == ("invalid", WAITING)
    assert follow.value == "2.0"
    # A single wrong value is forgotten.
    assert follow.photo(10, "2.1")[0] == "confirmed"
    assert follow.photo(15, "8.0") == ("invalid", WAITING)
    assert follow.photo(16, "8.0", scheduled=False)[0] == "needs_review"
    assert follow.photo(20, "8.1")[0] == "confirmed"
    assert follow.value == "8.1"


def test_a_pressure_that_keeps_changing_is_not_stuck(follow):
    follow.photo(0, "1.0")
    results = [follow.photo(5 * i, v)[0] for i, v in enumerate(("6.0", "9.0", "4.0", "3.0"), 1)]
    assert results == ["invalid", "confirmed", "invalid", "confirmed"]
    assert follow.value == "3.0"
    # The opposite direction does not confirm anything.
    follow.photo(30, "9.0")
    follow.photo(35, "3.0")
    assert follow.photo(40, "9.0") == ("invalid", WAITING)


def test_old_values_do_not_hold_back_new_ones(follow):
    follow.photo(0, "1.0")
    assert follow.photo(-5, "1.1") == ("invalid", "The photo predates the current reading.")
    assert follow.photo(60, "9.0")[0] == "confirmed"


def test_a_change_waiting_from_an_older_setup_confirms_nothing(follow):
    follow.photo(0, "1.0")
    follow.photo(5, "9.0")
    follow.store.execute("UPDATE meters SET profile_revision=2")
    assert follow.photo(10, "9.0", revision=2) == ("invalid", WAITING)


@pytest.fixture
def messages(monkeypatch):
    _Client.instances.clear()
    monkeypatch.setattr(mqtt, "_client_module", lambda: _MQTT)
    monkeypatch.setattr(mqtt, "configured", lambda settings=None: True)
    monkeypatch.setattr(mqtt, "_settings", lambda: {"host": "broker.local", "port": 1883})

    def sent():
        calls = [call for client in _Client.instances for call in client.calls]
        _Client.instances.clear()
        return [json.loads(payload) for _, payload, _, _ in calls]

    return sent


def test_home_assistant_gets_a_measurement(messages):
    meter = {
        "id": "m",
        "name": "Air",
        "quantity": "gauge",
        "unit": "bar",
        "interval_seconds": 300,
        "baseline_value": "4.5",
        "baseline_at": datetime.now(UTC).isoformat(),
    }
    mqtt.publish(meter)
    config, state = messages()
    assert config["unique_id"] == "ai_on_the_ha_m"
    assert config["state_class"] == "measurement"
    assert (config["device_class"], config["unit_of_measurement"]) == ("pressure", "bar")
    assert config["expire_after"] == 1080
    assert "< 1080" in config["value_template"] and "baseline_at" in config["value_template"]
    assert state["value"] == "4.5"
    for unit, expected in (("°C", "temperature"), ("A", "current"), ("V", "voltage")):
        mqtt.publish({**meter, "unit": unit})
        assert messages()[0]["device_class"] == expected
    # Home Assistant refuses a device class together with a unit that it does not know.
    for unit in ("MPa", "kg/cm²", "%", ""):
        mqtt.publish({**meter, "unit": unit})
        assert "device_class" not in messages()[0]
    assert mqtt.publish({**meter, "baseline_value": None}) is False
    assert mqtt.publish(meter, {"host": "", "port": 1883}) is False


def test_outdated_values_are_withdrawn_once_and_never_sent_again(follow, messages):
    follow.photo(0, "4.5")
    publications = Publications(follow.store)
    fresh = datetime.now(UTC).isoformat()
    follow.store.execute("UPDATE baseline_events SET created_at=?", (fresh,))
    follow.store.execute("UPDATE meters SET baseline_at=?", (fresh,))
    publications.retry()
    publications.withdraw_outdated()
    assert [m["value"] for m in messages() if "value" in m] == ["4.5"]
    old = (datetime.now(UTC) - timedelta(hours=1)).isoformat()
    follow.store.execute("UPDATE baseline_events SET created_at=?", (old,))
    follow.store.execute("UPDATE meters SET baseline_at=?", (old,))
    publications.withdraw_outdated()
    publications.withdraw_outdated()
    assert [m["value"] for m in messages() if "value" in m] == [None]
    # A new broker, a restart or a late retry must not make the old value look current.
    publications.refresh()
    publications.retry()
    Publications(follow.store).withdraw_outdated()
    assert [m["value"] for m in messages() if "value" in m] == [None, None]


def test_a_longer_interval_brings_a_withdrawn_value_back(follow, messages):
    follow.photo(0, "4.5")
    old = (datetime.now(UTC) - timedelta(hours=1)).isoformat()
    follow.store.execute("UPDATE meters SET baseline_at=?", (old,))
    publications = Publications(follow.store)
    publications.withdraw_outdated()
    follow.store.execute("UPDATE meters SET interval_seconds=21600")
    publications.withdraw_outdated()
    publications.withdraw_outdated()
    assert [m["value"] for m in messages() if "value" in m] == [None, "4.5"]


def test_a_missing_broker_is_left_alone_for_a_while(follow, monkeypatch):
    attempts = []

    def fail(meter):
        attempts.append(meter)
        raise OSError("No route")

    monkeypatch.setattr(mqtt, "configured", lambda: True)
    monkeypatch.setattr(mqtt, "publish", fail)
    follow.photo(0, "4.5")
    publications = Publications(follow.store)
    with pytest.raises(OSError):
        publications.withdraw_outdated()
    publications.withdraw_outdated()
    assert len(attempts) == 1


def test_a_year_consists_of_calendar_days(follow):
    follow.photo(146 * 24 * 60, "6.0")
    zone = ZoneInfo("Australia/Sydney")
    year = measurements.course(follow.store, "m", "year", date(2026, 6, 1), zone)
    [point] = year.points
    assert datetime.fromtimestamp(point.start, zone) == datetime(2026, 6, 10, tzinfo=zone)


def test_offline_broker_does_not_count_as_withdrawn(follow, messages, monkeypatch):
    follow.photo(0, "4.5")
    publications = Publications(follow.store)
    monkeypatch.setattr(mqtt, "publish", lambda meter: False)
    publications.withdraw_outdated()
    assert publications.withdrawn == {}
    monkeypatch.setattr(mqtt, "configured", lambda: False)
    publications.withdraw_outdated()
    assert messages() == []


def test_the_course_shows_extremes_and_gaps(follow):
    for minutes, value in ((0, "6.0"), (5, "6.0"), (10, "4.5"), (16, "5.5"), (120, "7.0")):
        follow.photo(minutes, value)

    def course(period, zone="UTC"):
        return measurements.course(follow.store, "m", period, date(2026, 1, 15), ZoneInfo(zone))

    day = course("day", "Europe/Berlin")
    assert day.start == int(datetime(2026, 1, 14, 23, tzinfo=UTC).timestamp())
    noon = int(START.timestamp())
    assert [(p.start - noon, p.low, p.high, p.last) for p in day.points] == [
        (0, 4.5, 6, 4.5),
        (900, 5.5, 5.5, 5.5),
        (7200, 7, 7, 7),
    ]
    assert (day.low, day.high) == ("4.5", "7.0")
    assert [len(course(period).points) for period in ("week", "month", "year")] == [2, 1, 1]
    follow.store.execute("DELETE FROM reading_reviews")
    follow.store.execute("DELETE FROM baseline_events")
    empty = course("day")
    assert (empty.points, empty.low, empty.high) == ([], None, None)


def test_the_course_stays_when_single_values_are_forgotten(follow):
    choose = random.Random(1)
    minutes, value = 0, 5.0
    rows = []
    for index in range(4000):
        minutes += choose.choice([4, 5, 5, 5, 6, 7, 20, 90])
        value = min(9, max(1, value + choose.choice([-0.3, -0.1, 0, 0, 0.1, 0.3])))
        rows.append((f"e{index}", stamp(minutes), f"{value:.1f}", stamp(minutes + 3)))
    with follow.store.db as db:
        db.executemany(
            "INSERT INTO baseline_events(id,meter_id,created_at,value,reason) "
            "VALUES(?,'m',?,?,'Automatic camera reading')",
            [row[:3] for row in rows],
        )
        db.executemany(
            "INSERT INTO reading_confirmations VALUES(?,?,2)", [(row[0], row[3]) for row in rows]
        )

    def courses():
        return [
            measurements.course(follow.store, "m", period, day, ZoneInfo(zone))
            for zone in ("UTC", "Asia/Kathmandu")
            for period in ("day", "week", "month", "year")
            for day in (date(2026, 1, 16), date(2026, 1, 30), date(2026, 2, 6), date(2026, 2, 20))
        ]

    before = courses()
    for days in range(32, 60, 3):
        readings.forget_old(follow.store, int(START.timestamp()) + days * 86400)
        assert courses() == before
    left = follow.store.one("SELECT count(*) AS n FROM baseline_events")["n"]
    assert 0 < left < 4000
    assert follow.store.rows("SELECT * FROM usage_quarters") == []


def test_a_year_of_changing_values_is_shown_quickly(follow):
    rows = [(f"e{i}", stamp(i * 5), f"{4 + (i % 7) / 10:.1f}") for i in range(-3000, 100_000)]
    with follow.store.db as db:
        db.executemany(
            "INSERT INTO baseline_events(id,meter_id,created_at,value,reason) "
            "VALUES(?,'m',?,?,'Automatic camera reading')",
            rows,
        )
    started = time.monotonic()
    year = measurements.course(follow.store, "m", "year", date(2026, 6, 1), ZoneInfo("UTC"))
    assert len(year.points) > 340
    assert time.monotonic() - started < 10


@pytest.fixture
def client(tmp_path):
    app = create_app(Settings(data_dir=tmp_path, api_token="secret", worker_enabled=False))
    with TestClient(app, headers={"Authorization": "Bearer secret"}) as client:
        yield client


def create(client, quantity="gauge", unit="bar"):
    created = client.post(
        "/api/v1/setup",
        json={
            "quantity": quantity,
            "unit": unit,
            "device": {"board": "external-camera", "snapshot_url": "http://192.168.10.9/a.jpg"},
        },
    )
    assert created.status_code == 201, created.text
    return "/api/v1/meters/" + created.json()["id"]


def add_photo(client, meter, image, minutes=0, scheduled=False):
    return client.app.state.save_photo(
        meter.rsplit("/", 1)[-1],
        encode_jpeg(image),
        image,
        "snapshot",
        captured_at=stamp(minutes),
        accept_snapshot=scheduled,
    )["id"]


def marks(scale):
    return {
        "x": scale.x,
        "y": scale.y,
        "marks": [{"x": m.x, "y": m.y, "value": m.value} for m in scale.marks],
    }


def body(capture, gauge=PRESSURE, value=4, revision=0, shot=NORMAL):
    return {
        "capture_id": capture,
        "scale": marks(true_scale(gauge, shot)),
        "value": value,
        "expected_revision": revision,
    }


def row(client, meter):
    rows = client.get("/api/v1/meters").json()["items"]
    return next(entry for entry in rows if meter.endswith(entry["id"]))


def test_a_gauge_is_set_up_and_followed(client):
    meter = create(client)
    assert row(client, meter)["name"] == "Gauge" and row(client, meter)["scale"] is None
    capture = add_photo(client, meter, photograph(PRESSURE, 4))
    assert client.get(meter + "/gauge").status_code == 404
    draft = {key: value for key, value in body(capture).items() if key != "expected_revision"}
    preview = client.post(meter + "/gauge-preview", json=draft).json()
    assert preview["value"] == "4.0" and abs(preview["needle"] - 333) < 1
    saved = client.put(meter + "/gauge", json=body(capture))
    assert saved.status_code == 200, saved.text
    assert client.get(meter + "/gauge").json() == saved.json()
    assert saved.json()["revision"] == 1
    shown = row(client, meter)
    assert (shown["baseline_value"], shown["scale"]) == ("4.0", {"low": 0, "high": 10})
    [region] = client.get(meter + "/profile").json()["regions"]
    assert region["kind"] == "gauge"

    add_photo(client, meter, photograph(PRESSURE, 2.6, moved(NORMAL, 1)), 5, scheduled=True)
    assert row(client, meter)["baseline_value"] == "2.6"
    add_photo(client, meter, Image.new("RGB", (800, 600), "gray"), 10, scheduled=True)
    shown = row(client, meter)
    assert (shown["baseline_value"], shown["latest_analysis"]) == ("2.6", "unreadable")
    add_photo(client, meter, photograph(PRESSURE, 9, moved(NORMAL, 2)), 15, scheduled=True)
    assert row(client, meter)["latest_analysis_reason"] == WAITING
    add_photo(client, meter, photograph(PRESSURE, 9, moved(NORMAL, 3)), 20, scheduled=True)
    assert row(client, meter)["baseline_value"] == "9.0"
    latest = row(client, meter)["last_capture_id"]
    checked = client.post(meter + "/preview", json={"capture_id": latest}).json()
    assert checked["candidate_value"] == "9.0"

    course = client.get(meter + "/measurements", params={"on": "2026-01-15"}).json()
    assert (course["low"], course["high"]) == ("2.6", "9.0")
    assert client.get(meter + "/measurements", params={"zone": "Moon"}).status_code == 422
    # A photo of another size cannot be compared.
    add_photo(client, meter, photograph(PRESSURE, 9, Shot(width=640, height=480)), 25)
    assert row(client, meter)["latest_analysis"] == "incompatible"
    assert client.delete(meter).status_code == 204
    assert client.app.state.store.rows("SELECT * FROM gauge_scales") == []


def test_a_turned_gauge_is_shown_upright(client, monkeypatch):
    shot = Shot(turn=90)
    monkeypatch.setattr(gauge_api.LabelReader, "available", staticmethod(lambda folder: True))
    monkeypatch.setattr(gauge_api, "LabelReader", Fake(PRESSURE, shot))
    meter = create(client)
    capture = add_photo(client, meter, photograph(PRESSURE, 4, shot))
    found = client.post(meter + "/gauge-suggestion", json={"capture_id": capture}).json()
    assert (found["rotation"], found["width"], found["height"]) == (-90, 600, 800)
    assert (found["unit"], found["readings"][0]["value"]) == ("bar", "4.0")
    setup = {
        "capture_id": capture,
        "rotation": found["rotation"],
        "scale": found["scales"][0],
        "value": 4,
        "expected_revision": 0,
    }
    assert client.put(meter + "/gauge", json=setup).status_code == 200
    add_photo(client, meter, photograph(PRESSURE, 5.5, moved(shot, 4)), 5, scheduled=True)
    assert row(client, meter)["baseline_value"] == "5.5"


class Fake:
    """Stands in for the label networks."""

    def __init__(self, gauge, shot):
        self.gauge, self.shot = gauge, shot

    def available(self, folder):
        return True

    def __call__(self, folder):
        return DrawnLabels(self.gauge, self.shot)


def test_without_the_label_networks_only_the_circle_is_suggested(client):
    meter = create(client)
    capture = add_photo(client, meter, photograph(PRESSURE, 4))
    found = client.post(meter + "/gauge-suggestion", json={"capture_id": capture}).json()
    assert found["circle"] and "rotation" in found


def ends(reach, high):
    marks = [{"x": 9 - reach, "y": 9, "value": 0}, {"x": 9 + reach, "y": 9, "value": high}]
    return {"scale": {"x": 9, "y": 9, "marks": marks}}


@pytest.mark.parametrize(
    ("change", "status", "text"),
    [
        ({"value": 8}, 422, "needle"),
        ({"value": 12}, 422, "not on the scale"),
        ({"expected_revision": 3}, 409, "changed"),
        (ends(0, 0), 422, "rise or fall"),
        (ends(3e6, 9), 422, "could not be found"),
        (ends(90, 5e-324), 422, "rise or fall"),
        ({"trial_id": "gone"}, 409, "trial"),
    ],
)
def test_a_wrong_setup_is_not_saved(client, change, status, text):
    meter = create(client)
    capture = add_photo(client, meter, photograph(PRESSURE, 4))
    answer = client.put(meter + "/gauge", json=body(capture) | change)
    assert answer.status_code == status and text in answer.text
    assert row(client, meter)["profile_revision"] == 0


def test_negative_values_exist_only_on_gauges(client):
    gauge = GAUGES["vacuum"]
    meter = create(client)
    capture = add_photo(client, meter, photograph(gauge, -0.6))
    assert client.put(meter + "/gauge", json=body(capture, gauge, -0.6)).status_code == 200
    assert row(client, meter)["baseline_value"] == "-0.60"
    events = meter + "/baseline-events"
    assert client.post(events, json={"value": "-0.4"}).json()["value"] == "-0.4"
    assert client.post(events, json={"value": "-0.0"}).json()["value"] == "0.0"
    assert client.post(events, json={"value": "-1.5"}).status_code == 422
    newest = client.get(events).json()["items"][0]["id"]
    assert client.patch(f"{events}/{newest}", json={"value": "-0.2"}).status_code == 200
    assert client.patch(f"{events}/{newest}", json={"value": "3"}).status_code == 422
    water = create(client, "water", "m³")
    assert client.post(water + "/baseline-events", json={"value": "-1"}).status_code == 422


def test_the_unit_on_the_dial_counts_until_there_are_readings(client):
    meter = create(client)
    capture = add_photo(client, meter, photograph(PRESSURE, 4))
    assert client.put(meter + "/gauge", json=body(capture) | {"unit": "psi"}).status_code == 200
    assert row(client, meter)["unit"] == "psi"
    again = body(capture, revision=1)
    assert client.put(meter + "/gauge", json=again | {"unit": "psi"}).status_code == 200
    again["expected_revision"] = 2
    assert client.put(meter + "/gauge", json=again | {"unit": "bar"}).status_code == 409
    assert row(client, meter)["unit"] == "psi"


def test_a_corrected_scale_corrects_the_value_of_its_photo(client):
    meter = create(client)
    capture = add_photo(client, meter, photograph(PRESSURE, 4))
    client.put(meter + "/gauge", json=body(capture)).raise_for_status()
    better = body(capture, value=6.4, revision=1)
    for mark in better["scale"]["marks"]:
        mark["value"] *= 1.6
    client.put(meter + "/gauge", json=better).raise_for_status()
    assert row(client, meter)["baseline_value"] == "6.4"
    [event] = client.get(meter + "/baseline-events").json()["items"]
    assert event["value"] == "6.4"
    # A reading from another photo of the same second stays.
    client.app.state.store.execute("DELETE FROM reading_reviews")
    client.put(meter + "/gauge", json=body(capture, revision=2)).raise_for_status()
    assert row(client, meter)["baseline_value"] == "6.4"


def test_damaged_networks_leave_the_setup_by_hand(tmp_path):
    models = tmp_path / "models"
    models.mkdir()
    for name in (labels.DETECTION, labels.RECOGNITION):
        (models / name).write_bytes(b"broken")
    app = create_app(
        Settings(data_dir=tmp_path, api_token="secret", worker_enabled=False, model_dir=models)
    )
    with TestClient(app, headers={"Authorization": "Bearer secret"}) as client:
        meter = create(client)
        capture = add_photo(client, meter, photograph(PRESSURE, 4))
        found = client.post(meter + "/gauge-suggestion", json={"capture_id": capture})
        assert found.status_code == 200, found.text
        assert found.json()["circle"] and not found.json()["scales"]


def test_digits_and_gauges_keep_apart(client):
    meter, water = create(client), create(client, "water", "m³")
    photo = photograph(PRESSURE, 4)
    capture, other = add_photo(client, meter, photo), add_photo(client, water, photo)
    region = {"id": "a", "label": "a", "x": 1, "y": 1, "width": 50, "height": 50}
    region |= {"kind": "digit", "decimal_place": 0}
    draft = {"capture_id": capture, "regions": [region]}
    profile = {"expected_revision": 0, "reference_capture_id": capture, "regions": [region]}
    for path, data in {
        "/area-suggestions": {"capture_id": capture},
        "/preview-draft": draft,
        "/outline": draft,
        "/profiles": profile,
    }.items():
        assert client.post(meter + path, json=data).status_code == 409, path
    assert client.put(meter + "/photo-settings", json=draft | {"trial_id": "x"}).status_code == 409
    assert client.get(meter + "/usage").status_code == 409
    client.put(meter + "/gauge", json=body(capture)).raise_for_status()
    aligned = f"/api/v1/captures/{capture}/aligned-image"
    known = {"meter_id": meter.rsplit("/", 1)[-1], "revision": 1}
    assert client.get(aligned, params=known).status_code == 409
    for path in ("/gauge", "/measurements"):
        assert client.get(water + path).status_code == 404
    assert client.put(water + "/gauge", json=body(other)).status_code == 404
    answer = client.post(water + "/gauge-suggestion", json={"capture_id": other})
    assert answer.status_code == 404


def test_other_meters_never_reach_the_gauge_reader(client, monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError("A meter was treated as a gauge.")

    monkeypatch.setattr(gauges.reader, "read", refuse)
    monkeypatch.setattr(gauge_api, "propose", refuse)
    monkeypatch.setattr(mqtt, "publish_gauge", refuse)
    water = create(client, "water", "m³")
    photo = camera_photo(meter_face())
    capture = add_photo(client, water, photo)
    found = client.post(water + "/area-suggestions", json={"capture_id": capture}).json()
    profile = {
        "expected_revision": 0,
        "reference_capture_id": capture,
        "regions": found["regions"],
    }
    assert client.post(water + "/profiles", json=profile).status_code == 201
    for minutes in (5, 10, 15):
        add_photo(client, water, photo, minutes, scheduled=True)
    assert row(client, water)["baseline_value"] == "482.1384"


def test_a_damaged_setup_gives_no_value(client):
    meter = create(client)
    capture = add_photo(client, meter, photograph(PRESSURE, 4))
    client.put(meter + "/gauge", json=body(capture)).raise_for_status()
    ident = meter.rsplit("/", 1)[-1]
    store, artifacts = client.app.state.store, client.app.state.settings.data_dir / "artifacts"
    reader = GaugeStore(store, artifacts)
    later = add_photo(client, meter, photograph(PRESSURE, 6, moved(NORMAL, 1)), 5)
    with pytest.raises(AnalysisError, match="not found"):
        reader.evaluate(ident, "unknown", Priority.PREVIEW)
    with pytest.raises(AnalysisError, match="not found"):
        reader.save_setup(ident, "unknown", 1, 0, SCALE, 0)
    with pytest.raises(AnalysisError, match="changed"):
        reader.save_setup(ident, later, 0, 0, SCALE, 0)
    # Without its reference, a photo must not be compared with itself.
    store.execute("UPDATE captures SET artifact='' WHERE id=?", (capture,))
    with pytest.raises(AnalysisError, match="missing"):
        reader.evaluate(ident, later, Priority.PREVIEW)
    store.execute("DELETE FROM gauge_scales")
    with pytest.raises(AnalysisError, match="Set up the scale"):
        reader.evaluate(ident, later, Priority.PREVIEW)
    store.execute("INSERT INTO meter_camera_changes VALUES(?,1000,1000)", (ident,))
    with pytest.raises(AnalysisError, match="replacement"):
        reader.evaluate(ident, later, Priority.PREVIEW)


@pytest.mark.parametrize("version", [18, 19])
def test_an_update_keeps_every_existing_row(tmp_path, version):
    path = tmp_path / "meter.sqlite3"
    store = Store(path)
    add_gauge(store)
    store.execute("UPDATE meters SET quantity='water',unit='m³'")
    with store.db:
        readings.count_usage(store, "m", readings.add(store, "m", "12.5", "Typed", stamp(0)))
        readings.count_usage(store, "m", readings.add(store, "m", "13.5", "Typed", stamp(5)))
        store.db.execute("DROP TABLE gauge_scales")
        store.db.execute("DELETE FROM schema_migrations WHERE version>?", (version,))
        if version < 19:
            store.db.execute("DROP TABLE allowed_cameras")
    store.close()

    def content():
        with sqlite3.connect(path) as db:
            names = db.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT IN "
                "('schema_migrations','gauge_scales','allowed_cameras') ORDER BY name"
            ).fetchall()
            return {name: db.execute(f"SELECT * FROM {name}").fetchall() for (name,) in names}

    before = content()
    for _ in range(2):
        store = Store(path)
        assert store.one("SELECT max(version) v FROM schema_migrations")["v"] == SCHEMA_VERSION
        store.close()
    assert content() == before
    assert len(list((tmp_path / "before-upgrade").glob(f"schema-{version}-*"))) == 1


@pytest.mark.parametrize("shared", [False, True])
def test_an_unreadable_gauge_changes_nothing_for_a_meter_on_the_same_camera(
    tmp_path, monkeypatch, shared
):
    """The meter gets the same extra photos, light and readings with and without a gauge."""
    readable = camera_photo(meter_face())
    blank = Image.new("RGB", readable.size, (120, 120, 120))
    flashes, pending = [], []

    def snapshot(*args, flash=0, parameters=None, expected_mac=None):
        if parameters is not None:
            flashes.append(flash)
        return native_camera.CameraFrame(
            encode_jpeg(readable if flash < 80 else blank), FIRMWARE_VERSION, "abc"
        )

    async def latest(host, key, name, mac, parameters, known_id):
        return pending.pop() if pending and parameters["period"] else None

    monkeypatch.setattr(native_camera, "probe", AsyncMock(return_value="abc"))
    monkeypatch.setattr(native_camera, "snapshot", snapshot)
    monkeypatch.setattr(native_camera, "latest_capture", latest)
    monkeypatch.setattr(light_search, "MIN_GAP", 0)
    app = create_app(Settings(data_dir=tmp_path, api_token="secret", local_camera=True))
    with TestClient(app, headers={"Authorization": "Bearer secret"}) as client:
        device = {"name": "Hall", "board": "esp32cam-ai-thinker", "snapshot_url": None}
        created = client.post("/api/v1/setup", json={"quantity": "water", "device": device}).json()
        meter, camera = "/api/v1/meters/" + created["id"], "/api/v1/devices/" + created["device_id"]
        app.state.builds.identity(created["device_id"], create=True)
        client.put(camera + "/connection", json={"host": "192.168.10.4"}).raise_for_status()

        def now_photo(path, image):
            return app.state.save_photo(
                path.rsplit("/", 1)[-1], encode_jpeg(image), image, "snapshot"
            )["id"]

        capture = now_photo(meter, readable)
        found = client.post(meter + "/area-suggestions", json={"capture_id": capture}).json()
        client.post(
            meter + "/profiles",
            json={
                "expected_revision": 0,
                "reference_capture_id": capture,
                "regions": found["regions"],
            },
        ).raise_for_status()
        client.post(meter + "/baseline-events", json={"value": "482.1384"}).raise_for_status()
        if shared:
            other = client.post(
                "/api/v1/meters",
                json={
                    "name": "Air",
                    "device_id": created["device_id"],
                    "quantity": "gauge",
                    "unit": "bar",
                    "interval_seconds": 300,
                },
            ).json()
            gauge = "/api/v1/meters/" + other["id"]
            shot = Shot(width=1200, height=900)
            capture = now_photo(gauge, photograph(PRESSURE, 4, shot))
            client.put(gauge + "/gauge", json=body(capture, shot=shot)).raise_for_status()
            client.patch(gauge, json={"enabled": True}).raise_for_status()
            trial = client.post(camera + "/trial-photo?trial_id=t", json={"flash": 90})
            trial.raise_for_status()
            kept = client.get(camera + "/photo-settings").json()
            refused = client.put(
                gauge + "/gauge", json=body(capture, revision=1) | {"trial_id": "t"}
            )
            assert refused.status_code in (409, 422)
            assert client.get(camera + "/photo-settings").json() == kept
        client.patch(meter, json={"enabled": True, "interval_seconds": 300}).raise_for_status()

        for number in range(3):
            time.sleep(1.1)  # Photos are ordered by full seconds.
            flashes.clear()
            before = client.get(meter + "/captures").json()["items"][0]["id"]
            frame = native_camera.CachedFrame(
                f"deadbeef-{number:08d}", datetime.now(UTC), encode_jpeg(blank)
            )
            pending.append(frame)
            client.patch(meter, json={"interval_seconds": 300}).raise_for_status()
            deadline = time.monotonic() + 10
            while time.monotonic() < deadline:
                newest = client.get(meter + "/captures").json()["items"][0]
                busy = any(not task.done() for task in app.state.light_tasks.values())
                if newest["id"] != before and newest["analysis"] == "confirmed" and not busy:
                    break
                time.sleep(0.05)
            assert flashes == [40]
        assert client.get(camera + "/photo-settings").json()["flash"] == 40
        history = client.get(meter + "/baseline-history").json()["items"]
        assert [(g["latest"]["value"], g["count"]) for g in history] == [("482.1384", 4)]


def test_a_better_light_is_saved_with_the_gauge(tmp_path, monkeypatch):
    dark = photograph(PRESSURE, 4, replace(NORMAL, light=0.2))

    def snapshot(*args, flash=0, parameters=None, expected_mac=None):
        image = photograph(PRESSURE, 4) if flash == 60 else dark
        return native_camera.CameraFrame(encode_jpeg(image), FIRMWARE_VERSION, "abc")

    monkeypatch.setattr(native_camera, "probe", AsyncMock(return_value="abc"))
    monkeypatch.setattr(native_camera, "snapshot", snapshot)
    app = create_app(
        Settings(data_dir=tmp_path, api_token="secret", local_camera=True, worker_enabled=False)
    )
    with TestClient(app, headers={"Authorization": "Bearer secret"}) as client:
        device = {"name": "Hall", "board": "esp32cam-ai-thinker", "snapshot_url": None}
        created = client.post(
            "/api/v1/setup", json={"quantity": "gauge", "unit": "bar", "device": device}
        ).json()
        meter, camera = "/api/v1/meters/" + created["id"], "/api/v1/devices/" + created["device_id"]
        app.state.builds.identity(created["device_id"], create=True)
        client.put(camera + "/connection", json={"host": "192.168.10.4"}).raise_for_status()
        capture = add_photo(client, meter, dark)
        client.post(camera + "/trial-photo?trial_id=t", json={"flash": 60}).raise_for_status()
        store = app.state.store
        with store.db:
            readings.add(store, created["id"], "4.0", "Typed", stamp(-5))
        wrong_unit = body(capture) | {"trial_id": "t", "unit": "psi"}
        assert client.put(meter + "/gauge", json=wrong_unit).status_code == 409
        assert client.get(camera + "/photo-settings").json()["flash"] == 100
        saved = client.put(meter + "/gauge", json=body(capture) | {"trial_id": "t"})
        assert saved.status_code == 200, saved.text
        assert saved.json()["capture_id"] != capture
        assert client.get(camera + "/photo-settings").json()["flash"] == 60


@pytest.mark.parametrize("shared", [False, True])
def test_first_photos_of_a_gauge_keep_the_light_of_another_meter(tmp_path, monkeypatch, shared):
    glare = Image.new("RGB", (800, 600), "white")

    def snapshot(*args, flash=0, parameters=None, expected_mac=None):
        return native_camera.CameraFrame(encode_jpeg(glare), FIRMWARE_VERSION, "abc")

    monkeypatch.setattr(native_camera, "probe", AsyncMock(return_value="abc"))
    monkeypatch.setattr(native_camera, "latest_capture", AsyncMock(return_value=None))
    monkeypatch.setattr(native_camera, "snapshot", snapshot)
    app = create_app(Settings(data_dir=tmp_path, api_token="secret", local_camera=True))
    with TestClient(app, headers={"Authorization": "Bearer secret"}) as client:
        device = {"name": "Hall", "board": "esp32cam-ai-thinker", "snapshot_url": None}
        created = client.post(
            "/api/v1/setup", json={"quantity": "gauge", "unit": "bar", "device": device}
        ).json()
        camera = "/api/v1/devices/" + created["device_id"]
        app.state.builds.identity(created["device_id"], create=True)
        client.put(camera + "/connection", json={"host": "192.168.10.4"}).raise_for_status()
        if shared:
            water = {
                "name": "Water",
                "device_id": created["device_id"],
                "quantity": "water",
                "unit": "m³",
                "interval_seconds": 300,
            }
            client.post("/api/v1/meters", json=water).raise_for_status()
        job = client.post(f"/api/v1/meters/{created['id']}/capture").json()
        deadline = time.monotonic() + 20
        while job["state"] not in ("succeeded", "failed") and time.monotonic() < deadline:
            time.sleep(0.05)
            job = client.get("/api/v1/jobs/" + job["id"]).json()
        assert job["state"] == "succeeded"
        flash = client.get(camera + "/photo-settings").json()["flash"]
        assert (flash == 100) is shared
