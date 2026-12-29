"""Optional Home Assistant MQTT Discovery for confirmed meter baselines."""

from __future__ import annotations

import json
import os
import uuid
from pathlib import Path
from threading import Event
from typing import Any, Literal

import httpx

_TIMEOUT = 5.0
_DISCOVERY_PREFIX = "homeassistant"
_CLIENT_ID = "ai_on_the_ha"


def _supervisor_broker() -> dict[str, Any]:
    token = os.environ.get("SUPERVISOR_TOKEN")
    if not token:
        return {}
    try:
        response = httpx.get(
            "http://supervisor/services/mqtt",
            headers={"Authorization": f"Bearer {token}"},
            timeout=1.5,
            follow_redirects=False,
            trust_env=False,
        )
        response.raise_for_status()
        envelope = response.json()
        data = envelope.get("data", envelope)
        if not isinstance(data, dict) or not isinstance(data.get("host"), str):
            return {}
        tls = data.get("ssl", False)
        protocol = data.get("protocol", "3.1.1")
        if type(tls) is not bool or protocol not in ("3.1", "3.1.1"):
            return {}
        return {
            "host": data["host"],
            "port": data.get("port", 1883),
            "username": data.get("username"),
            "password": data.get("password"),
            "tls": tls,
            "protocol": protocol,
        }
    except (httpx.HTTPError, AttributeError, ValueError):
        return {}


def _settings(*, addon: bool | None = None) -> dict[str, Any]:
    values: dict[str, Any] = {
        "host": os.environ.get("METER_MQTT_HOST"),
        "port": os.environ.get("METER_MQTT_PORT"),
        "username": os.environ.get("METER_MQTT_USER"),
        "password": os.environ.get("METER_MQTT_PASSWORD"),
        "tls": os.environ.get("METER_MQTT_TLS"),
    }
    if addon is None:
        addon = os.environ.get("METER_HA_ADDON") == "1"
    if addon:
        try:
            options = json.loads(Path("/data/options.json").read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            options = {}
        if not isinstance(options, dict):
            options = {}
        for key, option in (
            ("host", "mqtt_host"),
            ("port", "mqtt_port"),
            ("username", "mqtt_user"),
            ("password", "mqtt_password"),
            ("tls", "mqtt_tls"),
        ):
            if values[key] in (None, ""):
                values[key] = options.get(option)
        if not values["host"]:
            values = _supervisor_broker()
    try:
        values["port"] = int(values.get("port") or 1883)
    except (TypeError, ValueError):
        values["port"] = None
    values["tls"] = str(values.get("tls")).lower() in {"1", "true"}
    return values


def configured(settings: dict[str, Any] | None = None) -> bool:
    """Return whether an MQTT host is configured."""
    return _configured(_settings() if settings is None else settings)


def _configured(settings: dict[str, Any]) -> bool:
    return bool(
        settings.get("enabled", True)
        and settings.get("host")
        and settings["port"]
        and 0 < settings["port"] < 65536
    )


def _client_module():
    try:
        import paho.mqtt.client as mqtt
    except ImportError as exc:
        raise RuntimeError("MQTT publishing requires paho-mqtt") from exc
    return mqtt


def _client(settings: dict[str, Any]):
    mqtt = _client_module()
    client_options = {"client_id": f"{_CLIENT_ID}_{uuid.uuid4().hex}"}
    if settings.get("protocol") == "3.1":
        client_options["protocol"] = mqtt.MQTTv31
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, **client_options)
    if settings.get("tls"):
        client.tls_set()
    client.connect_timeout = _TIMEOUT
    username, password = settings.get("username"), settings.get("password")
    if username:
        client.username_pw_set(username, password or None)
    return client


def test_connection(settings: dict[str, Any]) -> bool:
    """Wait for a broker acknowledgement without publishing any MQTT messages."""
    received = Event()
    accepted = False
    client = _client(settings)

    def connected(_client, _userdata, _flags, reason, _properties):
        nonlocal accepted
        accepted = not reason.is_failure
        received.set()

    client.on_connect = connected
    try:
        client.connect(settings["host"], settings["port"], keepalive=int(_TIMEOUT))
        client.loop_start()
        return received.wait(_TIMEOUT) and accepted
    finally:
        try:
            client.disconnect()
        finally:
            client.loop_stop()


def publish(meter: dict[str, Any], settings: dict[str, Any] | None = None) -> Literal[False] | None:
    """Publish the meter's latest accepted value and Home Assistant discovery configuration.

    Return false when no delivery was attempted.
    """
    settings = _settings() if settings is None else settings
    if not _configured(settings) or not meter.get("baseline_value"):
        return False

    meter_id = str(meter.get("id") or meter.get("meter_id") or "").strip()
    if not meter_id:
        return False
    slug = "".join(c.lower() if c.isalnum() or c in "-_" else "_" for c in meter_id)
    unique_id = f"ai_on_the_ha_{slug}"
    state_topic = f"ai_on_the_ha/{slug}/baseline"
    name = str(meter.get("name") or "Meter").strip()
    unit = str(meter.get("unit") or "")
    quantity = str(meter.get("quantity") or "consumption")
    device_class = {"energy": "energy", "gas": "gas", "water": "water"}.get(quantity)
    config: dict[str, Any] = {
        "name": name,
        "unique_id": unique_id,
        "state_topic": state_topic,
        "value_template": "{{ value_json.value }}",
        "json_attributes_topic": state_topic,
        "state_class": "total_increasing",
        "device": {
            "identifiers": [f"ai_on_the_ha_{slug}"],
            "name": name,
            "manufacturer": "AI on the HA",
            "model": "Optischer Zählerleser",
        },
    }
    if unit:
        config["unit_of_measurement"] = unit
    if device_class:
        config["device_class"] = device_class
    discovery_topic = f"{_DISCOVERY_PREFIX}/sensor/{unique_id}/config"

    client = _client(settings)
    try:
        client.connect(settings["host"], settings["port"], keepalive=int(_TIMEOUT))
        client.loop_start()
        info = client.publish(discovery_topic, json.dumps(config), qos=1, retain=True)
        info.wait_for_publish(timeout=_TIMEOUT)
        if not info.is_published():
            raise TimeoutError("MQTT discovery publish did not complete before timeout")
        payload = {
            "value": str(meter["baseline_value"]),
            "baseline_at": meter.get("baseline_at"),
        }
        info = client.publish(state_topic, json.dumps(payload), qos=1, retain=True)
        info.wait_for_publish(timeout=_TIMEOUT)
        if not info.is_published():
            raise TimeoutError("MQTT baseline publish did not complete before timeout")
    finally:
        try:
            client.disconnect()
        finally:
            client.loop_stop()
    return None
