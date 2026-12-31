import json
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from backend.app import mqtt
from backend.app.flow import current_flow, measurable
from backend.app.main import Settings, create_app
from backend.app.publication import Publications
from backend.app.store import Store
from tests.test_mqtt import _MQTT, _Client

START = datetime(2026, 1, 15, 12, tzinfo=UTC)


class Readings:
    def __init__(self, store):
        self.store = store
        self.count = 0
        store.execute("INSERT INTO devices(id,name,board,created_at) VALUES('d','C','b','')")
        store.execute(
            "INSERT INTO meters(id,name,device_id,quantity,unit,interval_seconds,enabled) "
            "VALUES('m','Water','d','water','m³',300,1)"
        )

    def photo(self, seconds, value, accepted=True):
        self.count += 1
        ident = str(self.count)
        at = (START + timedelta(seconds=seconds)).isoformat().replace("+00:00", "Z")
        self.store.execute(
            "INSERT INTO captures VALUES(?,'m',1,1,'',?,'snapshot','','')", (ident, at)
        )
        if accepted:
            self.store.execute(
                "INSERT INTO baseline_events VALUES(?,'m',?,'Automatic camera reading',?)",
                (ident, value, at),
            )
            self.store.execute("INSERT INTO reading_reviews VALUES(?,?,1,?)", (ident, ident, value))
            self.store.execute("UPDATE meters SET baseline_value=?,baseline_at=?", (value, at))
        else:
            self.store.execute(
                "INSERT INTO estimates VALUES(?,1,?,'invalid','',?)", (ident, value, at)
            )
        return ident

    def typed(self, seconds, value):
        at = (START + timedelta(seconds=seconds)).isoformat().replace("+00:00", "Z")
        self.store.execute(
            "INSERT INTO baseline_events VALUES(?,'m',?,'Corrected',?)", (f"t{seconds}", value, at)
        )

    def flow(self, seconds):
        return current_flow(self.store, "m", START + timedelta(seconds=seconds))


@pytest.fixture
def readings(tmp_path):
    store = Store(tmp_path / "meter.sqlite3")
    yield Readings(store)
    store.close()


def test_flow_uses_the_time_between_the_photos(readings):
    assert readings.flow(0) is None
    readings.photo(0, "853.2000")
    assert readings.flow(1) is None
    readings.photo(300, "853.2420")
    # The second photo arrived four minutes late.
    flow = readings.flow(540)
    assert (flow.value, flow.unit, flow.seconds) == ("8.40", "L/min", 300)
    assert flow.at == "2026-01-15T12:05:00Z"
    readings.photo(600, "853.2420")
    assert readings.flow(601).value == "0.00"


def test_short_interval_and_a_manual_photo_in_between(readings):
    readings.store.execute("UPDATE meters SET interval_seconds=30")
    readings.photo(0, "853.2000")
    readings.photo(30, "853.2050")
    assert readings.flow(31).value == "10.00"
    # Five seconds are too short for a useful value.
    readings.photo(35, "853.2059")
    flow = readings.flow(36)
    assert (flow.value, flow.seconds) == ("10.11", 35)


def test_missing_photos(readings):
    readings.photo(0, "853.2000")
    readings.photo(900, "853.2150")
    flow = readings.flow(901)
    assert (flow.value, flow.seconds) == ("1.00", 900)
    # Without new photos the value must not stay forever.
    assert readings.flow(900 + 1080) is not None
    assert readings.flow(900 + 1081) is None
    # An average over hours says nothing about the flow now.
    readings.photo(8100, "853.7000")
    assert readings.flow(8101) is None
    readings.photo(8400, "853.7010")
    assert readings.flow(8401).value == "0.20"


def test_shorter_interval_keeps_the_flow(readings):
    readings.photo(0, "853.2000")
    readings.photo(300, "853.2250")
    readings.store.execute("UPDATE meters SET interval_seconds=30")
    assert readings.flow(301).value == "5.00"
    readings.photo(445, "853.2371")
    assert (readings.flow(446).value, readings.flow(446).seconds) == ("5.01", 145)
    # The next photo is still expected soon.
    assert readings.flow(445 + 136) is None


def test_corrections_give_no_flow(readings):
    readings.photo(0, "853.2000")
    readings.typed(100, "610.0000")
    assert readings.flow(101) is None
    readings.photo(300, "610.0010")
    assert readings.flow(301) is None
    edited = readings.photo(600, "610.0020")
    assert readings.flow(601).value == "0.20"
    readings.store.execute("INSERT INTO baseline_history_metadata VALUES(?,300,1)", (edited,))
    assert readings.flow(601) is None
    reset = readings.photo(900, "5.0000")
    readings.store.execute("INSERT INTO reading_resets VALUES(?)", (reset,))
    assert readings.flow(901) is None


def test_reading_corrected_below_an_older_one_gives_no_flow(readings):
    readings.photo(0, "853.2000")
    readings.photo(300, "853.1000")
    assert readings.flow(301) is None


def test_pointer_falling_back_by_one_step_means_no_flow(readings):
    readings.photo(0, "853.2000")
    readings.photo(300, "853.2001")
    assert readings.flow(301).value == "0.02"
    readings.photo(600, "853.2000", accepted=False)
    assert readings.flow(601).value == "0.00"
    # The unchanged photo also keeps the flow current.
    readings.photo(1800, "853.2000", accepted=False)
    readings.photo(2100, "853.2000", accepted=False)
    assert readings.flow(2101).value == "0.00"
    readings.photo(2400, "853.1000", accepted=False)
    assert readings.flow(2401).seconds == 300
    # The pointer returned to the last reading after several photos below it.
    readings.photo(2700, "853.2000", accepted=False)
    readings.photo(3000, "853.2001")
    flow = readings.flow(3001)
    assert (flow.value, flow.seconds) == ("0.00", 300)


def test_meters_with_few_decimal_places(readings):
    readings.store.execute("UPDATE meters SET quantity='gas',interval_seconds=30")
    for index in range(12):
        readings.photo(index * 30, f"100.0{index // 6}")
    flow = readings.flow(331)
    assert (flow.value, flow.unit, flow.seconds) == ("0.120", "m³/h", 300)
    readings.photo(360, "102")
    assert readings.flow(361) is None


@pytest.mark.parametrize(
    "change", ["enabled=0", "quantity='energy',unit='kWh'", "quantity='generic'"]
)
def test_paused_and_other_meters_have_no_flow(readings, change):
    readings.photo(0, "853.2000")
    readings.photo(300, "853.2420")
    readings.store.execute("UPDATE meters SET " + change)
    assert readings.flow(301) is None


def test_liter_meter(readings):
    readings.store.execute("UPDATE meters SET unit='L'")
    readings.photo(0, "1000")
    readings.photo(300, "1050")
    assert readings.flow(301).value == "10.00"


class Broker:
    def __init__(self):
        self.sent = []
        self.answer = None
        self.online = True

    def configured(self):
        return True

    def publish_flow(self, meter, flow):
        self.sent.append(flow.value if flow else None)
        if not self.online:
            raise OSError("offline")
        return self.answer


def test_each_flow_is_sent_once(readings, monkeypatch):
    from backend.app import publication

    clock = [START + timedelta(seconds=301)]

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return clock[0]

    monkeypatch.setattr(publication, "datetime", Clock)
    monkeypatch.setattr(publication.time, "time", lambda: clock[0].timestamp())
    broker = Broker()
    publications = Publications(readings.store, broker)
    publications.send_flows()
    assert broker.sent == []
    readings.photo(0, "853.2000")
    readings.photo(300, "853.2420")
    broker.online = False
    with pytest.raises(OSError):
        publications.send_flows()
    publications.send_flows()
    assert broker.sent == ["8.40"]
    broker.online = True
    clock[0] += timedelta(seconds=61)
    broker.answer = False
    publications.send_flows()
    broker.answer = None
    publications.send_flows()
    publications.send_flows()
    assert broker.sent == ["8.40"] * 3
    # The old value is withdrawn once photos stay away.
    clock[0] += timedelta(hours=1)
    publications.send_flows()
    publications.send_flows()
    assert broker.sent[3:] == [None]
    publications.refresh()
    publications.send_flows()
    assert broker.sent[3:] == [None, None]
    readings.store.execute("UPDATE meters SET quantity='energy',unit='kWh'")
    publications.send_flows()
    assert broker.sent[3:] == [None, None]


def test_flow_is_a_separate_sensor_of_the_same_device(readings, monkeypatch):
    _Client.instances.clear()
    monkeypatch.setattr(mqtt, "_client_module", lambda: _MQTT)
    settings = {"host": "broker.local", "port": 1883}
    readings.photo(0, "853.2000")
    readings.photo(300, "853.2420")
    meter = {
        "id": "m",
        "name": "Water",
        "quantity": "water",
        "unit": "m³",
        "interval_seconds": 300,
        "baseline_value": "853.2420",
    }
    mqtt.publish(meter, settings)
    mqtt.publish_flow(meter, readings.flow(301), settings)
    mqtt.publish_flow(meter, None, settings)
    total, flow, unknown = (client.calls for client in _Client.instances)
    assert flow[0][0] == "homeassistant/sensor/ai_on_the_ha_m_flow/config"
    config = json.loads(flow[0][1])
    assert config["device"] == json.loads(total[0][1])["device"]
    assert config["unique_id"] == "ai_on_the_ha_m_flow"
    assert config["device_class"] == "volume_flow_rate"
    assert config["state_class"] == "measurement"
    assert config["unit_of_measurement"] == "L/min"
    assert config["expire_after"] == 1080
    assert flow[1][0] == config["state_topic"] != total[1][0]
    assert json.loads(flow[1][1]) == {"value": "8.40"}
    assert json.loads(unknown[1][1]) == {"value": None}
    assert mqtt.publish_flow(meter, None, {"host": "", "port": 1883}) is False


@pytest.mark.parametrize(
    "change,values,expected",
    [
        ("quantity='water'", ["853.2420"], True),
        # A reading entered without decimal places changes nothing.
        ("quantity='water'", ["853.2420", "854"], True),
        ("quantity='water'", ["853", "854"], False),
        ("quantity='water'", [], False),
        ("quantity='energy',unit='kWh'", ["853.2420"], False),
    ],
)
def test_meter_tells_whether_it_can_show_a_flow(readings, change, values, expected):
    readings.store.execute("UPDATE meters SET " + change)
    for index, value in enumerate(values):
        readings.photo(index * 300, value)
    meter = readings.store.one("SELECT * FROM meters")
    assert measurable(readings.store, meter) is expected


def test_meter_shows_its_flow(tmp_path):
    app = create_app(Settings(data_dir=tmp_path, worker_enabled=False, api_token="test"))
    with TestClient(app, headers={"Authorization": "Bearer test"}) as client:
        meter = client.post(
            "/api/v1/setup",
            json={
                "name": "Test",
                "quantity": "water",
                "device": {"name": "Test", "snapshot_url": None, "board": "esp32cam-ai-thinker"},
            },
        ).json()["id"]

        def shown():
            return client.get("/api/v1/meters").json()["items"][0]

        assert (shown()["flow"], shown()["measures_flow"]) == (None, False)
        store = Store(tmp_path / "meter.sqlite3")
        store.execute("UPDATE meters SET enabled=1,interval_seconds=300")
        for seconds, value in ((320, "1.000"), (20, "1.010")):
            at = (datetime.now(UTC) - timedelta(seconds=seconds)).isoformat()
            store.execute(
                "INSERT INTO captures VALUES(?,?,1,1,'',?,'snapshot','','')", (value, meter, at)
            )
            store.execute(
                "INSERT INTO baseline_events VALUES(?,?,?,'',?)", (value, meter, value, at)
            )
            store.execute("INSERT INTO reading_reviews VALUES(?,?,1,?)", (value, value, value))
        store.close()
        flow = shown()["flow"]
        assert shown()["measures_flow"] is True
        assert (flow["value"], flow["unit"], flow["seconds"]) == ("2.00", "L/min", 300)
