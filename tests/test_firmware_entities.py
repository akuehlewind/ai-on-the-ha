import json
import time
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from backend.app import api, mqtt
from backend.app.config import Settings
from backend.app.firmware_entities import CameraFirmware, FirmwareEntities, messages
from backend.app.main import create_app

BROKER = {"host": "broker.local", "port": 1883}
CONFIG = "homeassistant/update/ai_on_the_ha_camera_{}/config"
STATE = "ai_on_the_ha/firmware/{}/state"
INSTALL = "ai_on_the_ha/firmware/{}/install"
STATUS = "ai_on_the_ha/firmware/status"


class Client:
    """Record what the app sends to the broker."""

    accepts = True

    def __init__(self):
        self.retained = {}
        self.sent = []
        self.subscribed = []
        self.stopped = False

    def will_set(self, *args, **kwargs):
        self.will = (args, kwargs)

    def reconnect_delay_set(self, *_args):
        pass

    def connect_async(self, host, port, keepalive):
        self.address = (host, port)

    def loop_start(self):
        self.on_connect(self, None, None, SimpleNamespace(is_failure=not self.accepts), None)

    def subscribe(self, topic, qos):
        self.subscribed.append(topic)

    def publish(self, topic, payload, qos, retain):
        assert qos == 1 and retain
        self.sent.append(topic)
        self.retained[topic] = payload
        return SimpleNamespace(wait_for_publish=lambda _timeout: None, is_published=lambda: True)

    def request(self, ident, payload=b"install", retain=False):
        message = SimpleNamespace(topic=INSTALL.format(ident), payload=payload, retain=retain)
        self.on_message(self, None, message)

    def disconnect(self):
        pass

    def loop_stop(self):
        self.stopped = True


@pytest.fixture
def clients(monkeypatch):
    created = []

    def client(_settings):
        created.append(Client())
        return created[-1]

    monkeypatch.setattr(mqtt, "_client", client)
    return created


def camera(ident="a", installed="1.0", latest="1.1", installable=True, **values):
    return CameraFirmware(ident, "Hall", installed, latest, installable, **values)


def test_messages_describe_an_update_home_assistant_can_install():
    described = messages(camera(updating=True, percent=40))
    config = json.loads(described[CONFIG.format("a")])
    assert config["device_class"] == "firmware"
    assert config["command_topic"] == INSTALL.format("a")
    assert config["availability_topic"] == STATUS
    assert config["title"] == "AI on the HA" and config["device"]["name"] == "Hall"
    assert json.loads(described[STATE.format("a")]) == {
        "installed_version": "1.0",
        "latest_version": "1.1",
        "in_progress": True,
        "update_percentage": 40,
    }
    # Without saved Wi-Fi details the app cannot start the update by itself.
    assert "command_topic" not in json.loads(
        messages(camera(installable=False))[CONFIG.format("a")]
    )


def test_publishes_changes_only_and_repeats_all_after_a_reconnect(tmp_path, clients):
    entities = FirmwareEntities(tmp_path / "entities.json", lambda _ident: None)
    entities.update([camera()])
    entities.connect(BROKER)
    entities.connect(dict(BROKER))
    (client,) = clients
    assert client.will == ((STATUS, "offline"), {"qos": 1, "retain": True})
    assert client.subscribed == [INSTALL.format("+")] and client.retained[STATUS] == "online"
    entities.update([camera()])
    client.sent.clear()
    entities.update([camera()])
    assert client.sent == []
    entities.update([camera(updating=True)])
    assert client.sent == [STATE.format("a")]
    entities.on_disconnect()
    entities.update([camera()])
    assert client.sent == [STATE.format("a")]
    client.loop_start()
    entities.update([camera()])
    assert client.sent[-2:] == [CONFIG.format("a"), STATE.format("a")]
    entities.close()
    assert client.stopped and client.retained[STATUS] == "offline"


def test_removes_deleted_cameras_even_after_a_restart(tmp_path, clients):
    path = tmp_path / "entities.json"
    first = FirmwareEntities(path, lambda _ident: None)
    first.connect(BROKER)
    first.update([camera("a"), camera("b")])
    second = FirmwareEntities(path, lambda _ident: None)
    second.connect(BROKER)
    second.update([camera("b")])
    assert clients[1].retained[CONFIG.format("a")] == ""
    assert clients[1].retained[STATE.format("a")] == ""
    assert second.published() == {"b"}


def test_changed_or_removed_broker_closes_the_connection(tmp_path, clients):
    entities = FirmwareEntities(tmp_path / "entities.json", lambda _ident: None)
    entities.connect(BROKER)
    entities.connect({**BROKER, "host": "other.local"})
    assert clients[0].stopped and clients[1].address == ("other.local", 1883)
    entities.connect({"host": "", "port": 1883})
    assert clients[1].stopped and len(clients) == 2


def test_refused_connection_publishes_nothing(tmp_path, clients, monkeypatch):
    monkeypatch.setattr(Client, "accepts", False)
    entities = FirmwareEntities(tmp_path / "entities.json", lambda _ident: None)
    entities.connect(BROKER)
    entities.update([camera()])
    assert clients[0].sent == []


def test_only_a_fresh_request_starts_an_update(tmp_path, clients):
    requested = []
    entities = FirmwareEntities(tmp_path / "entities.json", requested.append)
    entities.connect(BROKER)
    clients[0].request("a", retain=True)
    clients[0].request("a", payload=b"other")
    assert requested == []
    clients[0].request("a")
    assert requested == ["a"]


def test_home_assistant_updates_cameras_one_after_the_other(tmp_path, clients, monkeypatch):
    monkeypatch.setenv("METER_MQTT_HOST", "broker.local")
    monkeypatch.setattr(api.camera_networks, "detect", lambda: ["192.168.10.0/24"])
    app = create_app(Settings(data_dir=tmp_path, ingress=True))
    builds = app.state.builds
    monkeypatch.setattr(builds, "cli", "esphome")
    started = []

    async def run(device, _network, _current, _target):
        started.append(device["id"])
        while len(finish) < len(started):
            await api.asyncio.sleep(0.01)

    finish = []
    monkeypatch.setattr(builds, "run", run)
    real_sleep = api.asyncio.sleep

    async def sleep(seconds):
        await real_sleep(0.01 if seconds == 2 else seconds)

    monkeypatch.setattr(api.asyncio, "sleep", sleep)

    def wait(condition):
        deadline = time.monotonic() + 5
        while not condition():
            assert time.monotonic() < deadline
            time.sleep(0.01)

    with TestClient(app, client=("172.30.32.2", 1), headers={"X-Meter-UI": "1"}) as client:
        ids = []
        for number, version in enumerate(["0.0.1", "0.0.1", api.FIRMWARE_VERSION], 4):
            body = {
                "name": f"Camera {number}",
                "quantity": "water",
                "device": {"name": "Hall", "snapshot_url": None, "board": "esp32cam-ai-thinker"},
            }
            ids.append(client.post("/api/v1/setup", json=body).json()["device_id"])
            app.state.store.execute(
                "INSERT INTO native_cameras VALUES(?,?,?,?,'2026-01-01T00:00:00Z')",
                (ids[-1], f"192.168.10.{number}", f"mac-{number}", version),
            )

        def state(ident):
            return json.loads(clients[0].retained.get(STATE.format(ident)) or "{}")

        def config(ident):
            return json.loads(clients[0].retained[CONFIG.format(ident)])

        wait(lambda: clients and all(state(ident) for ident in ids))
        assert state(ids[0])["latest_version"] == api.FIRMWARE_VERSION
        assert state(ids[2])["installed_version"] == state(ids[2])["latest_version"]
        assert "command_topic" not in config(ids[0])
        client.put(
            "/api/v1/update-settings", json={"network": {"ssid": "home", "password": "password"}}
        )
        wait(lambda: "command_topic" in config(ids[0]))

        for ident in ids:
            clients[0].request(ident)
        wait(lambda: started == ids[:1] and state(ids[1])["in_progress"])
        assert state(ids[0])["in_progress"]
        finish.append(1)
        wait(lambda: started == ids[:2] and not state(ids[0])["in_progress"])
        finish.append(1)
        # The current camera needs no update, so its request is dropped.
        wait(lambda: not state(ids[1])["in_progress"] and not state(ids[2])["in_progress"])
        assert started == ids[:2]
