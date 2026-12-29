import json

import pytest

from backend.app import mqtt


class _PublishInfo:
    def wait_for_publish(self, timeout=None):
        assert timeout == mqtt._TIMEOUT

    def is_published(self):
        return True


class _Client:
    instances = []

    def __init__(self, *args, **kwargs):
        self.args = args
        self.kwargs = kwargs
        self.calls = []
        self.instances.append(self)

    def username_pw_set(self, username, password):
        self.auth = (username, password)

    def connect(self, host, port, keepalive):
        self.connection = (host, port, keepalive)

    def loop_start(self):
        self.started = True

    def publish(self, topic, payload, qos, retain):
        self.calls.append((topic, payload, qos, retain))
        return _PublishInfo()

    def disconnect(self):
        self.disconnected = True

    def loop_stop(self):
        self.stopped = True


class _MQTT:
    class CallbackAPIVersion:
        VERSION2 = object()

    Client = _Client


def test_not_configured_or_unconfirmed_does_nothing(monkeypatch):
    monkeypatch.delenv("METER_MQTT_HOST", raising=False)
    monkeypatch.delenv("METER_HA_ADDON", raising=False)
    monkeypatch.setattr(mqtt, "_client_module", lambda: _MQTT)
    assert not mqtt.configured()
    mqtt.publish({"id": "water", "baseline_value": None})
    assert _Client.instances == []


def test_publish_discovery_and_confirmed_baseline(monkeypatch):
    _Client.instances.clear()
    monkeypatch.setenv("METER_MQTT_HOST", "broker.local")
    monkeypatch.setenv("METER_MQTT_PORT", "1884")
    monkeypatch.setenv("METER_MQTT_USER", "meter")
    monkeypatch.setenv("METER_MQTT_PASSWORD", "secret")
    monkeypatch.setattr(mqtt, "_client_module", lambda: _MQTT)

    mqtt.publish(
        {
            "id": "meter-1",
            "name": "Kitchen water",
            "quantity": "water",
            "unit": "m³",
            "baseline_value": "12.340",
            "baseline_at": "2026-12-12T10:00:00Z",
        }
    )

    client = _Client.instances[-1]
    assert client.connection == ("broker.local", 1884, int(mqtt._TIMEOUT))
    assert client.auth == ("meter", "secret")
    assert len(client.calls) == 2
    discovery_topic, raw_config, qos, retain = client.calls[0]
    assert discovery_topic == "homeassistant/sensor/ai_on_the_ha_meter-1/config"
    config = json.loads(raw_config)
    assert config["unique_id"] == "ai_on_the_ha_meter-1"
    assert config["device_class"] == "water"
    assert config["state_class"] == "total_increasing"
    assert config["unit_of_measurement"] == "m³"
    assert config["state_topic"] == "ai_on_the_ha/meter-1/baseline"
    assert (qos, retain) == (1, True)
    state_topic, raw_state, qos, retain = client.calls[1]
    assert state_topic == config["state_topic"]
    assert json.loads(raw_state) == {
        "value": "12.340",
        "baseline_at": "2026-12-12T10:00:00Z",
    }
    assert (qos, retain) == (1, True)
    assert client.disconnected and client.stopped
    assert client.connect_timeout == mqtt._TIMEOUT


def test_missing_dependency_is_reported(monkeypatch):
    monkeypatch.setenv("METER_MQTT_HOST", "broker.local")
    monkeypatch.setattr(
        mqtt,
        "_client_module",
        lambda: (_ for _ in ()).throw(RuntimeError("MQTT publishing requires paho-mqtt")),
    )
    try:
        mqtt.publish({"id": "water", "baseline_value": "1.2"})
    except RuntimeError as exc:
        assert "paho-mqtt" in str(exc)
    else:
        raise AssertionError("missing dependency should be visible to caller")


def test_uncompleted_publish_raises_timeout(monkeypatch):
    class PendingInfo(_PublishInfo):
        def is_published(self):
            return False

    class PendingClient(_Client):
        def publish(self, topic, payload, qos, retain):
            self.calls.append((topic, payload, qos, retain))
            return PendingInfo()

    class PendingMQTT(_MQTT):
        Client = PendingClient

    monkeypatch.setenv("METER_MQTT_HOST", "broker.local")
    monkeypatch.setattr(mqtt, "_client_module", lambda: PendingMQTT)
    try:
        mqtt.publish({"id": "water", "baseline_value": "1.2"})
    except TimeoutError as exc:
        assert "discovery" in str(exc)
    else:
        raise AssertionError("uncompleted publish should raise TimeoutError")


def test_each_publish_uses_a_distinct_client_id(monkeypatch):
    _Client.instances.clear()
    monkeypatch.setenv("METER_MQTT_HOST", "broker.local")
    monkeypatch.setattr(mqtt, "_client_module", lambda: _MQTT)
    meter = {"id": "water", "baseline_value": "1.2"}
    mqtt.publish(meter)
    mqtt.publish(meter)
    assert _Client.instances[0].kwargs["client_id"] != _Client.instances[1].kwargs["client_id"]


def test_addon_options_and_invalid_port(monkeypatch):
    from pathlib import Path

    monkeypatch.setenv("METER_HA_ADDON", "1")
    for key in ("HOST", "PORT", "USER", "PASSWORD"):
        monkeypatch.delenv("METER_MQTT_" + key, raising=False)
    monkeypatch.setattr(Path, "read_text", lambda *a, **kw: "{}")
    assert not mqtt.configured()
    monkeypatch.setattr(
        Path, "read_text", lambda *a, **kw: '{"mqtt_host":"broker","mqtt_port":1884}'
    )
    assert mqtt.configured()
    monkeypatch.setenv("METER_MQTT_PORT", "bad")
    assert not mqtt.configured()
    monkeypatch.setattr(Path, "read_text", lambda *a, **kw: "invalid")
    assert not mqtt.configured()


def test_state_ack_timeout_disconnects(monkeypatch):
    import pytest

    monkeypatch.setenv("METER_MQTT_HOST", "broker.local")
    monkeypatch.setattr(mqtt, "_client_module", lambda: _MQTT)
    results = iter([True, False])
    monkeypatch.setattr(_PublishInfo, "is_published", lambda self: next(results))
    with pytest.raises(TimeoutError, match="baseline"):
        mqtt.publish({"id": "gas", "baseline_value": "1.0"})
    assert _Client.instances[-1].stopped and _Client.instances[-1].disconnected


def test_connection_waits_for_broker_and_does_not_publish(monkeypatch):
    from types import SimpleNamespace

    class Probe(_Client):
        def loop_start(self):
            self.on_connect(self, None, None, SimpleNamespace(is_failure=self.refused), None)

    values = {"host": "broker.local", "port": 1883, "username": "meter", "password": "private"}
    monkeypatch.setattr(mqtt, "_client", lambda settings: probe)
    for refused in (False, True):
        probe = Probe()
        probe.refused = refused
        assert mqtt.test_connection(values) is not refused
        assert probe.calls == []
        assert probe.disconnected and probe.stopped


@pytest.mark.parametrize("unit", ["Stück", ""])
def test_publish_generic_meter_discovery(monkeypatch, unit):
    _Client.instances.clear()
    monkeypatch.setenv("METER_MQTT_HOST", "broker.local")
    monkeypatch.setattr(mqtt, "_client_module", lambda: _MQTT)
    mqtt.publish(
        {
            "id": "generic-1",
            "name": "Custom counter",
            "quantity": "generic",
            "unit": unit,
            "baseline_value": "123.45",
        }
    )
    client = _Client.instances[-1]
    config = json.loads(client.calls[0][1])
    assert config["device"]["model"] == "Optischer Zählerleser"
    if unit:
        assert config["unit_of_measurement"] == unit
    else:
        assert "unit_of_measurement" not in config
    assert "device_class" not in config
    assert config["state_class"] == "total_increasing"
    assert json.loads(client.calls[1][1])["value"] == "123.45"
