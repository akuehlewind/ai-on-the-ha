"""Try the app with a virtual camera, from the first photo to Home Assistant."""

import io
import json
import sqlite3
import time
from decimal import Decimal

import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from backend.app import mqtt
from backend.app.api import create_app
from backend.app.config import Settings
from backend.app.publication import Publications
from backend.app.store import SCHEMA_VERSION, Store
from backend.simulator.gauges import GAUGES, Gauge
from backend.simulator.instruments import INSTRUMENTS
from tests.test_gauge_recognition import true_scale
from tests.test_gauges import marks

ADDRESS = "http://192.168.10.9/a.jpg"
COUNTERS = [ident for ident, found in INSTRUMENTS.items() if found.counts]


def start(folder, worker=False):
    app = create_app(Settings(data_dir=folder, api_token="secret", worker_enabled=worker))
    return TestClient(app, headers={"Authorization": "Bearer secret"})


@pytest.fixture
def client(tmp_path):
    with start(tmp_path) as client:
        yield client


def source(ident):
    return {"board": "virtual-camera", "snapshot_url": None, "instrument": ident}


def create(client, ident="water-dials", **changes):
    instrument = INSTRUMENTS[ident]
    body = {"quantity": instrument.quantity, "unit": instrument.unit, "device": source(ident)}
    response = client.post("/api/v1/setup", json=body | changes)
    assert response.status_code == 201, response.text
    return response.json()


def real(client, quantity="water"):
    device = {"board": "external-camera", "snapshot_url": ADDRESS}
    return client.post("/api/v1/setup", json={"quantity": quantity, "device": device}).json()


def camera(meter):
    return f"/api/v1/devices/{meter['device_id']}/virtual-camera"


def settings(client, meter, **changes):
    now = client.get(camera(meter)).json()
    body = {key: now[key] for key in ("per_hour", "moving", "publish", "picture")}
    return client.put(camera(meter), json=body | changes)


def accept(client, meter, value):
    body = {"value": value}
    assert client.post(f"/api/v1/meters/{meter['id']}/baseline-events", json=body).is_success


def current(client, meter):
    rows = client.get("/api/v1/meters").json()["items"]
    return next(row for row in rows if row["id"] == meter["id"])


def pixels(response):
    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == "image/jpeg"
    return np.asarray(Image.open(io.BytesIO(response.content)), dtype=float)


def test_the_instruments_to_choose_from(client):
    found = client.get("/api/v1/virtual-instruments").json()
    assert [entry["id"] for entry in found] == list(INSTRUMENTS)
    water = found[0]
    assert (water["quantity"], water["unit"], water["high"], water["step"]) == (
        "water",
        "m³",
        "100000",
        "0.0001",
    )
    vacuum = next(entry for entry in found if entry["id"] == "vacuum")
    assert (vacuum["low"], vacuum["high"], vacuum["counts"]) == ("-1", "0", False)
    assert pixels(client.get("/api/v1/virtual-instruments/vacuum/image")).shape == (240, 320, 3)
    assert client.get("/api/v1/virtual-instruments/clock/image").status_code == 404
    client.headers.pop("Authorization")
    assert client.get("/api/v1/virtual-instruments").status_code == 401


@pytest.mark.parametrize(
    "device",
    [
        {"board": "virtual-camera", "snapshot_url": None},
        source("clock"),
        source("water-dials") | {"snapshot_url": ADDRESS},
        {"board": "external-camera", "snapshot_url": ADDRESS, "instrument": "hours"},
        {"board": "external-camera", "snapshot_url": None, "instrument": "clock"},
    ],
)
def test_only_a_virtual_camera_has_an_instrument(client, device):
    body = {"quantity": "water", "device": device}
    assert client.post("/api/v1/setup", json=body).status_code == 422
    assert client.post("/api/v1/devices", json=device | {"name": "A"}).status_code == 422


def test_the_meter_measures_what_the_instrument_shows(client):
    body = {"quantity": "gas", "device": source("water-dials")}
    assert client.post("/api/v1/setup", json=body).status_code == 422
    body = {"quantity": "water", "unit": "L", "device": source("water-dials")}
    assert client.post("/api/v1/setup", json=body).status_code == 422
    device = client.post("/api/v1/devices", json=source("vacuum") | {"name": "Pump"}).json()
    assert device["instrument"] == "vacuum"
    meter = {"name": "A", "device_id": device["id"], "interval_seconds": 300}
    wrong = meter | {"quantity": "water", "unit": "m³"}
    assert client.post("/api/v1/meters", json=wrong).status_code == 422
    created = client.post("/api/v1/meters", json=meter | {"quantity": "gauge", "unit": "bar"})
    assert (created.status_code, created.json()["test"]) == (201, "silent")
    [shown] = client.get("/api/v1/devices").json()["items"]
    assert (shown["instrument"], shown["board"]) == ("vacuum", "virtual-camera")


def test_a_virtual_camera_needs_no_connection(client):
    meter = create(client)
    device = meter["device_id"]
    path = "/api/v1/devices/" + device
    assert client.get("/api/v1/devices/reachability").json() == {device: "online"}
    host = {"host": "192.168.10.9"}
    for response in (
        client.put(path + "/connection", json=host),
        client.put(path + "/allowed-address", json=host),
        client.get(path + "/discover"),
        client.post(f"{path}/meters/{meter['id']}/test-photo", json=host),
        client.post(path + "/firmware", json={"ssid": "home", "password": "password"}),
    ):
        assert response.status_code == 409, response.text
    assert client.get(path + "/firmware").json()["available"] is False
    enabled = client.patch(f"/api/v1/meters/{meter['id']}", json={"enabled": True})
    assert enabled.json()["enabled"] is True


def test_a_meter_stays_real_or_virtual(client):
    virtual, other, gas = create(client), create(client), create(client, "gas-wheels")
    meter = real(client)
    spare = client.post(
        "/api/v1/devices",
        json={"name": "Spare", "board": "external-camera", "snapshot_url": ADDRESS},
    ).json()
    for ident in (other, gas):
        client.delete("/api/v1/meters/" + ident["id"])

    def move(moved, **target):
        body = {"expected_device_id": moved["device_id"]} | target
        return client.post(f"/api/v1/meters/{moved['id']}/camera", json=body)

    new = source("water-dials") | {"name": "New"}
    assert move(meter, device_id=other["device_id"]).status_code == 409
    assert move(meter, device=new).status_code == 409
    assert move(virtual, device_id=spare["id"]).status_code == 409
    assert move(virtual, device_id=gas["device_id"]).status_code == 422
    assert current(client, virtual)["device_id"] == virtual["device_id"]
    assert move(virtual, device_id=other["device_id"]).json()["device_id"] == other["device_id"]
    moved = current(client, virtual)
    assert move(moved, device=new | {"instrument": "water-wheels"}).json()["test"] == "silent"
    assert move(meter, device_id=spare["id"]).status_code == 200


def test_the_counter_goes_on_by_itself(client, monkeypatch):
    meter = create(client)
    accept(client, meter, "1234.5678")
    settings(client, meter, value="99999.5", per_hour="1", moving=False).raise_for_status()
    clock = time.time()
    monkeypatch.setattr(time, "time", lambda: clock + 1800)
    assert client.get(camera(meter)).json()["value"] in ("0.0000", "99999.9999")
    monkeypatch.setattr(time, "time", lambda: clock + 5400)
    # A new consumption starts from where the counter is now.
    changed = settings(client, meter, per_hour="0").json()
    assert Decimal("0.999") < Decimal(changed["value"]) < Decimal("1.001")
    monkeypatch.setattr(time, "time", lambda: clock + 9000)
    assert client.get(camera(meter)).json()["value"] == changed["value"]
    # A clock that is set back does not turn the counter back.
    settings(client, meter, per_hour="1")
    monkeypatch.setattr(time, "time", lambda: clock)
    assert client.get(camera(meter)).json()["value"] == changed["value"]


@pytest.mark.parametrize("ident", COUNTERS)
def test_a_natural_counter_never_falls_and_goes_on_after_a_restart(tmp_path, monkeypatch, ident):
    clock = 1_800_000_000
    monkeypatch.setattr(time, "time", lambda: clock)
    with start(tmp_path) as client:
        meter = create(client, ident)
        assert client.get(camera(meter)).json()["moving"] is True
        seen = []
        for step in range(300):
            monkeypatch.setattr(time, "time", lambda step=step: clock + 300 * step)
            seen.append(Decimal(client.get(camera(meter)).json()["value"]))
    assert seen == sorted(seen) and seen[0] == INSTRUMENTS[ident].value
    with start(tmp_path) as client:
        assert Decimal(client.get(camera(meter)).json()["value"]) == seen[-1]
        # Other settings do not turn it back or make it jump.
        assert Decimal(settings(client, meter, moving=False).json()["value"]) == seen[-1]
        assert Decimal(settings(client, meter, moving=True).json()["value"]) == seen[-1]


def test_a_changed_counter_starts_a_new_series(client):
    meter = create(client)
    history = f"/api/v1/meters/{meter['id']}/baseline-events"
    settings(client, meter, value="50").raise_for_status()
    assert client.get(history).json()["total"] == 0
    accept(client, meter, "50")
    settings(client, meter, per_hour="1").raise_for_status()
    assert client.get(history).json()["total"] == 1
    settings(client, meter, value="7.25").raise_for_status()
    assert current(client, meter)["baseline_value"] == "7.2500"
    settings(client, meter, value="99000").raise_for_status()
    usage = client.get(f"/api/v1/meters/{meter['id']}/usage").json()
    assert not Decimal(usage["amount"] or 0)


def test_a_needle_swings_around_its_value(client, monkeypatch):
    meter = create(client, "pressure-10")
    accept(client, meter, "4.2")
    assert client.get(camera(meter)).json()["moving"] is True
    settings(client, meter, value="4.2").raise_for_status()
    clock = time.time()
    seen = []
    for step in range(600):
        moment = clock + 300 * step
        monkeypatch.setattr(time, "time", lambda moment=moment: moment)
        seen.append(float(client.get(camera(meter)).json()["value"]))
    assert seen[0] == pytest.approx(4.2, abs=0.01)
    assert 3 <= min(seen) < 3.8 and 4.6 < max(seen) <= 5.4
    # The app would check a larger jump with a second photo.
    assert np.abs(np.diff(seen)).max() < 1
    stopped = settings(client, meter, moving=False).json()["value"]
    monkeypatch.setattr(time, "time", lambda: moment + 900)
    assert client.get(camera(meter)).json()["value"] == stopped
    moment += 900
    settings(client, meter, value="10").raise_for_status()
    monkeypatch.setattr(time, "time", lambda: moment + 450)
    assert client.get(camera(meter)).json()["value"] == "10.000"
    # The new position is a measurement, not a new series.
    assert current(client, meter)["baseline_value"] == "4.2"


@pytest.mark.parametrize(
    "change",
    [
        {"value": "100000"},
        {"value": "-1"},
        {"value": "many"},
        {"per_hour": "2.1"},
        {"per_hour": "-1"},
        {"picture": {"light": 0}},
        {"picture": {"rain": 5}},
        {"instrument": "hours"},
    ],
)
def test_impossible_settings_are_refused(client, change):
    meter = create(client)
    before = client.get(camera(meter)).json()
    assert settings(client, meter, **change).status_code == 422
    after = client.get(camera(meter)).json()
    assert {**after, "value": before["value"]} == before


def test_a_real_camera_has_no_virtual_settings(client):
    meter = real(client)
    assert client.get(camera(meter)).status_code == 404
    assert client.post(camera(meter) + "/photo", json={"picture": {}}).status_code == 404


def test_a_preview_shows_the_faults_without_saving_them(client):
    meter = create(client)
    path = camera(meter)
    before = client.get(path).json()

    def preview(value="1234.5678", **picture):
        body = {"value": value, "picture": picture}
        return pixels(client.post(path + "/photo", json=body))

    clear = preview()
    assert clear.shape == (600, 800, 3)
    assert abs(clear - preview()).mean() < 3
    assert abs(clear[:, ::-1] - preview(mirrored=True)).mean() < 3
    assert abs(clear[::-1, ::-1] - preview(turn=180)).mean() < 6
    assert preview(light=20).mean() < 0.4 * clear.mean()
    assert np.diff(preview(blur=80), axis=1).std() < 0.6 * np.diff(clear, axis=1).std()
    for changed in (
        {"size": 60},
        {"noise": 100},
        {"reflection": 80},
        {"tilt": 25},
        {"covered": True},
        {"rolling": True},
        {"value": "7"},
    ):
        assert abs(clear - preview(**changed)).max() > 50, changed
    after = client.get(path).json()
    assert {**after, "value": before["value"]} == before
    body = {"value": "100000", "picture": {}}
    assert client.post(path + "/photo", json=body).status_code == 422
    assert client.post(path + "/photo", json={"picture": {}}).status_code == 200
    assert client.get(f"/api/v1/meters/{meter['id']}/captures").json()["items"] == []


def trial(client, meter, trial_id="", **changes):
    path = f"/api/v1/devices/{meter['device_id']}/trial-photo?trial_id={trial_id}"
    return pixels(client.post(path, json={"flash": 100} | changes))


def test_the_light_of_the_meter_settings_works_as_with_a_real_camera(client):
    meter = create(client)
    row = client.get("/api/v1/devices").json()["items"][0]
    assert row["dimmable"] and row["autonomous_capture"]
    path = f"/api/v1/devices/{meter['device_id']}/photo-settings"
    assert client.get(path).json()["flash"] == 100
    normal = trial(client, meter).mean()
    manual = {"exposure_mode": "manual"}
    darker = (
        {"flash": 40},
        {"flash": 0},
        {"brightness": 60},
        {"exposure_compensation": -2},
        manual | {"exposure_value": 100},
        {"sensor_gain": 0},
    )
    brighter = (
        {"brightness": 140},
        {"exposure_compensation": 1},
        manual | {"exposure_value": 450},
        {"sensor_gain": 8},
    )
    for change in darker:
        assert trial(client, meter, **change).mean() < normal - 10, change
    for change in brighter:
        assert trial(client, meter, **change).mean() > normal + 10, change
    assert trial(client, meter, contrast=40).std() < trial(client, meter, contrast=160).std() - 20
    plain, sharp = (trial(client, meter, sharpness=value) for value in (0, 300))
    assert abs(np.diff(sharp, axis=0)).mean() > abs(np.diff(plain, axis=0)).mean()


def test_less_light_from_the_lamp_removes_its_reflection(client):
    meter = create(client)
    settings(client, meter, picture={"reflection": 100}).raise_for_status()
    white = [(trial(client, meter, flash=flash) > 250).mean() for flash in (100, 30)]
    assert white[0] > white[1] + 0.005


def test_saved_light_applies_to_the_next_photos(client):
    meter = create(client)
    path = f"/api/v1/devices/{meter['device_id']}"
    chosen = {"flash": 30, "brightness": 80}
    client.put(path + "/photo-settings", json=chosen).raise_for_status()
    shown = pixels(client.post(path + "/virtual-camera/photo", json={"picture": {}})).mean()
    assert shown == pytest.approx(trial(client, meter, **chosen).mean(), abs=2)
    assert shown < trial(client, meter).mean() - 20


def test_the_first_photo_of_a_dark_place_gets_more_light(tmp_path):
    with start(tmp_path, worker=True) as client:
        meter = create(client)
        settings(client, meter, picture={"light": 5}).raise_for_status()
        photo(client, meter)
        path = f"/api/v1/devices/{meter['device_id']}/photo-settings"
        assert client.get(path).json()["exposure_compensation"] == 2


def wait_for(condition):
    end = time.monotonic() + 20
    while time.monotonic() < end:
        if found := condition():
            return found
        time.sleep(0.05)
    raise AssertionError("Nothing happened")


def photo(client, meter):
    job = client.post(f"/api/v1/meters/{meter['id']}/capture").json()

    def finished():
        state = client.get("/api/v1/jobs/" + job["id"]).json()
        return state if state["state"] in ("succeeded", "failed") else None

    done = wait_for(finished)
    assert done["state"] == "succeeded", done
    return done["capture_id"]


def set_up_counter(client, meter, capture):
    path = "/api/v1/meters/" + meter["id"]
    draft = {"capture_id": capture}
    found = client.post(path + "/area-suggestions?auto_orient=true", json=draft).json()
    assert found["readable"], found
    seen = client.post(path + "/preview-draft", json=draft | {"regions": found["regions"]})
    value = seen.json()["candidate_value"]
    saved = client.post(
        path + "/profiles",
        json={
            "expected_revision": 0,
            "reference_capture_id": capture,
            "regions": found["regions"],
            "auto_register": True,
            "confirmed_initial_reading": value,
        },
    )
    assert saved.status_code == 201, saved.text
    return value


def test_every_counter_works_from_the_photo_to_the_reading(tmp_path):
    with start(tmp_path, worker=True) as client:
        for ident in COUNTERS:
            meter = create(client, ident)
            settings(client, meter, per_hour="0").raise_for_status()
            value = set_up_counter(client, meter, photo(client, meter))
            assert Decimal(value) == INSTRUMENTS[ident].value, ident
            assert current(client, meter)["test"] == "silent"


def test_scheduled_photos_follow_the_counter_and_the_needle(tmp_path):
    with start(tmp_path, worker=True) as client:
        water, gauge = create(client), create(client, "pressure-10")
        settings(client, water, per_hour="0").raise_for_status()
        settings(client, gauge, value="4.2", moving=False).raise_for_status()
        set_up_counter(client, water, photo(client, water))
        body = {
            "capture_id": photo(client, gauge),
            "scale": marks(true_scale(GAUGES["pressure 0-10 bar"])),
            "value": 4.2,
            "expected_revision": 0,
        }
        saved = client.put(f"/api/v1/meters/{gauge['id']}/gauge", json=body)
        assert saved.status_code == 200, saved.text
        # The counter ran on for a while since the last photo.
        store = client.app.state.store
        store.execute("UPDATE virtual_cameras SET value='1234.6123' WHERE value LIKE '1234%'")
        store.execute("UPDATE virtual_cameras SET value='5.5' WHERE value='4.2'")
        store.execute("UPDATE meters SET baseline_at='2026-01-15T12:00:00Z'")
        store.execute("UPDATE baseline_events SET created_at='2026-01-15T12:00:00Z'")
        store.execute("UPDATE jobs SET created_at='2026-01-15T12:00:00Z'")
        for meter in (water, gauge):
            client.patch(f"/api/v1/meters/{meter['id']}", json={"enabled": True})
        wait_for(lambda: current(client, water)["baseline_value"] == "1234.6123")
        wait_for(lambda: current(client, gauge)["baseline_value"] == "5.5")


class Broker:
    """Collect what the broker keeps for each topic."""

    def __init__(self, monkeypatch):
        self.kept = {}
        self.count = 0
        self.offline = False
        self.breaks_after = None
        monkeypatch.setattr(mqtt, "configured", lambda *args: True)
        monkeypatch.setattr(mqtt, "_configured", lambda *args: True)
        monkeypatch.setattr(mqtt, "_publish_all", self.publish)

    def publish(self, settings, messages):
        if self.offline:
            raise OSError("offline")
        for sent, (topic, payload, _) in enumerate(messages):
            if sent == self.breaks_after:
                raise OSError("connection lost")
            self.count += 1
            if payload:
                self.kept[topic] = json.loads(payload)
            else:
                self.kept.pop(topic, None)


def deliver(client):
    """Everything that the app sends in the background."""
    publications = client.app.state.publications
    client.app.state.store.execute("UPDATE publications SET retry_at=0")
    for step in (
        publications.retry,
        publications.withdraw_outdated,
        publications.send_flows,
        publications.remove_test_sensors,
    ):
        step()
    return publications


@pytest.fixture
def broker(monkeypatch):
    return Broker(monkeypatch)


def test_home_assistant_gets_nothing_by_default(client, broker):
    meters = [create(client, "water-dials"), create(client, "pressure-10")]
    for meter in meters:
        accept(client, meter, "5")
        assert client.post(f"/api/v1/meters/{meter['id']}/publish").status_code == 409
    # Not even after the broker settings changed.
    deliver(client).refresh()
    deliver(client)
    assert broker.count == 0
    assert client.app.state.store.rows("SELECT * FROM publications") == []
    # Silent meters do not hold back a real one.
    meter = real(client)
    accept(client, meter, "5")
    deliver(client)
    assert broker.count == 4
    assert all(meter["id"] in topic for topic in broker.kept)
    configs = [message for message in broker.kept.values() if "unique_id" in message]
    assert {config["state_class"] for config in configs} == {"total_increasing", "measurement"}


@pytest.mark.parametrize("ident", ["water-dials", "pressure-10"])
def test_published_readings_stay_out_of_the_statistics(client, broker, ident):
    meter = create(client, ident)
    accept(client, meter, "5")
    settings(client, meter, publish=True).raise_for_status()
    assert current(client, meter)["test"] == "published"
    deliver(client)
    configs = [message for message in broker.kept.values() if "unique_id" in message]
    assert len(configs) == (2 if ident == "water-dials" else 1)
    for config in configs:
        assert "state_class" not in config
        assert config["device"]["model"] == "Virtual camera"
    assert broker.kept[f"ai_on_the_ha/{meter['id']}/baseline"]["value"] == "5"


@pytest.mark.parametrize("step", ["switch", "meter", "camera"])
def test_test_sensors_disappear_even_after_a_broker_failure(client, broker, monkeypatch, step):
    meter = create(client)
    accept(client, meter, "5")
    settings(client, meter, publish=True).raise_for_status()
    deliver(client)
    assert len(broker.kept) == 4
    if step == "switch":
        settings(client, meter, publish=False).raise_for_status()
    elif step == "meter":
        client.delete("/api/v1/meters/" + meter["id"]).raise_for_status()
    else:
        client.delete("/api/v1/devices/" + meter["device_id"]).raise_for_status()
    broker.offline = True
    with pytest.raises(OSError):
        deliver(client)
    assert len(broker.kept) == 4
    broker.offline = False
    # The broker is left alone for a minute after a failure.
    deliver(client)
    assert len(broker.kept) == 4
    later = time.time() + 61
    monkeypatch.setattr(time, "time", lambda: later)
    deliver(client)
    assert broker.kept == {}
    count = broker.count
    deliver(client)
    assert broker.count == count
    assert client.app.state.store.rows("SELECT * FROM test_sensors") == []
    if step == "switch":
        settings(client, meter, publish=True).raise_for_status()
        deliver(client)
        assert len(broker.kept) == 4


def test_publishing_again_after_a_half_finished_removal_brings_all_sensors_back(client, broker):
    meter = create(client)
    accept(client, meter, "5")
    settings(client, meter, publish=True).raise_for_status()
    deliver(client)
    before = set(broker.kept)
    settings(client, meter, publish=False).raise_for_status()
    broker.breaks_after = 2
    with pytest.raises(OSError):
        deliver(client)
    assert len(broker.kept) == 2
    broker.breaks_after = None
    settings(client, meter, publish=True).raise_for_status()
    deliver(client)
    assert set(broker.kept) == before


def test_real_meters_need_no_extra_look_at_the_broker_settings(tmp_path, monkeypatch):
    monkeypatch.setattr(mqtt, "configured", lambda: pytest.fail("not needed"))
    Publications(Store(tmp_path / "meter.sqlite3")).remove_test_sensors()


def test_a_message_under_way_cannot_bring_a_sensor_back(client, broker):
    meter = create(client)
    accept(client, meter, "5")
    settings(client, meter, publish=True).raise_for_status()
    store = client.app.state.store
    publications = client.app.state.publications
    late = store.one("SELECT * FROM meters WHERE id=?", (meter["id"],))
    settings(client, meter, publish=False).raise_for_status()
    assert publications.announce(late) is False
    client.delete("/api/v1/meters/" + meter["id"]).raise_for_status()
    assert publications.announce(late) is False
    assert broker.count == 0


def test_an_unconfigured_broker_keeps_the_sensor_for_later(tmp_path, monkeypatch):
    store = Store(tmp_path / "meter.sqlite3")
    store.execute("INSERT INTO test_sensors VALUES('gone')")
    monkeypatch.setattr(mqtt, "configured", lambda: False)
    monkeypatch.setattr(mqtt, "remove", lambda ident: False)
    Publications(store).remove_test_sensors()
    monkeypatch.setattr(mqtt, "configured", lambda: True)
    Publications(store).remove_test_sensors()
    assert store.rows("SELECT * FROM test_sensors") == [{"meter_id": "gone"}]
    store.close()


def test_support_information_counts_virtual_meters_apart(client):
    create(client)
    real(client)
    report = client.get("/api/v1/diagnostics").json()
    assert (report["meters"]["total"], report["virtual_meters"]) == (2, 1)


def test_an_update_adds_the_virtual_cameras(tmp_path):
    path = tmp_path / "meter.sqlite3"
    with start(tmp_path) as client:
        accept(client, real(client), "5")
        before = client.get("/api/v1/meters").json()
    with sqlite3.connect(path) as db:
        db.execute("DROP TABLE virtual_cameras")
        db.execute("DROP TABLE test_sensors")
        db.execute("DELETE FROM schema_migrations WHERE version=22")
    with start(tmp_path) as client:
        assert client.get("/api/v1/meters").json() == before
        assert create(client)["test"] == "silent"
        found = client.app.state.store.one("SELECT max(version) v FROM schema_migrations")
        assert found["v"] == SCHEMA_VERSION == 22
    assert len(list((tmp_path / "before-upgrade").glob("schema-21-*"))) == 1


def test_gauges_to_choose_from_have_round_scales():
    faces = [found.face for found in INSTRUMENTS.values() if isinstance(found.face, Gauge)]
    assert len(faces) == 8 and all(face.curve == 1 for face in faces)
