"""Private, installation-wide MQTT connection settings."""

import ipaddress
import json
import os
import re
import tempfile
from pathlib import Path
from threading import Lock
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, SecretStr, ValidationError, field_validator

from . import mqtt
from .flow import Flow

SETTINGS_FILENAME = "mqtt-settings.json"


class BrokerInput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    enabled: bool = True
    host: str = Field(max_length=253)
    port: int = Field(ge=1, le=65535)
    username: str = Field(max_length=1024)
    tls: bool
    password: SecretStr | None = Field(default=None, max_length=1024)

    @field_validator("host")
    @classmethod
    def validate_host(cls, value: str) -> str:
        value = value.strip()
        if not value:
            return value
        if any(c.isspace() or c in "/?#@[]" for c in value):
            raise ValueError("Enter a hostname or IP address without a scheme, port or path.")
        try:
            ipaddress.ip_address(value)
        except ValueError:
            labels = value.removesuffix(".").split(".")
            if any(not re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9_-]{0,62}", x) for x in labels):
                raise ValueError("Enter a hostname or IP address without a scheme, port or path.")
        return value


class BrokerStatus(BaseModel):
    enabled: bool
    host: str
    port: int
    username: str
    tls: bool
    password_set: bool
    configured: bool
    editable: bool
    source: Literal["standalone", "environment", "addon"]


class BrokerTest(BaseModel):
    ok: bool
    message: str


class BrokerSettings:
    def __init__(self, data_dir: Path, addon: bool):
        self.path = data_dir / SETTINGS_FILENAME
        self.addon = addon
        self.lock = Lock()

    def saved(self) -> dict[str, Any] | None:
        if self.addon:
            return None
        try:
            config = BrokerInput.model_validate_json(self.path.read_bytes())
        except FileNotFoundError:
            return None
        except ValidationError:
            raise RuntimeError("The saved MQTT settings are invalid.") from None
        return self.connection(config, {})

    def effective(self) -> dict[str, Any]:
        saved = self.saved()
        return saved if saved is not None else mqtt._settings(addon=self.addon)

    def configured(self) -> bool:
        saved = self.saved()
        if saved is None and self.addon == (os.getenv("METER_HA_ADDON") == "1"):
            return mqtt.configured()
        return mqtt.configured(saved if saved is not None else self.effective())

    def publish(self, meter: dict[str, Any]) -> Literal[False] | None:
        saved = self.saved()
        if saved is None and self.addon == (os.getenv("METER_HA_ADDON") == "1"):
            return mqtt.publish(meter)
        return mqtt.publish(meter, saved if saved is not None else self.effective())

    def publish_flow(self, meter: dict[str, Any], flow: Flow | None) -> Literal[False] | None:
        saved = self.saved()
        if saved is None and self.addon == (os.getenv("METER_HA_ADDON") == "1"):
            return mqtt.publish_flow(meter, flow)
        return mqtt.publish_flow(meter, flow, saved if saved is not None else self.effective())

    def remove(self, meter_id: str) -> Literal[False] | None:
        saved = self.saved()
        if saved is None and self.addon == (os.getenv("METER_HA_ADDON") == "1"):
            return mqtt.remove(meter_id)
        return mqtt.remove(meter_id, saved if saved is not None else self.effective())

    def status(self) -> BrokerStatus:
        saved = self.saved()
        source: Literal["standalone", "environment", "addon"]
        values = saved if saved is not None else mqtt._settings(addon=self.addon)
        if self.addon:
            source = "addon"
        elif saved is not None or not values.get("host"):
            source = "standalone"
        else:
            source = "environment"
        return BrokerStatus(
            enabled=values.get("enabled", bool(values.get("host"))),
            host=values.get("host") or "",
            port=values.get("port") or 1883,
            username=values.get("username") or "",
            tls=values.get("tls", False),
            password_set=bool(values.get("password")),
            configured=mqtt.configured(values),
            editable=not self.addon,
            source=source,
        )

    @staticmethod
    def connection(body: BrokerInput, previous: dict[str, Any]) -> dict[str, Any]:
        values = body.model_dump(exclude={"password"})
        if "password" not in body.model_fields_set:
            values["password"] = (
                previous.get("password") if body.host == previous.get("host") else None
            )
        else:
            values["password"] = body.password.get_secret_value() if body.password else None
        return values

    def save(self, body: BrokerInput) -> bool:
        with self.lock:
            effective = self.effective()
            values = self.connection(body, effective)
            previous = {
                "enabled": effective.get("enabled", True),
                "host": effective.get("host") or "",
                "port": effective.get("port"),
                "username": effective.get("username") or "",
                "tls": effective.get("tls", False),
                "password": effective.get("password") or None,
            }
            values["password"] = values["password"] or None
            with tempfile.NamedTemporaryFile(
                dir=self.path.parent, mode="w", encoding="utf-8", delete=False
            ) as stream:
                temporary = Path(stream.name)
                try:
                    json.dump(values, stream)
                    stream.flush()
                    os.fsync(stream.fileno())
                    os.replace(temporary, self.path)
                finally:
                    temporary.unlink(missing_ok=True)
            return values != previous

    def test(self, body: BrokerInput | None) -> BrokerTest:
        values = self.effective()
        if body is not None:
            values = self.connection(body, values)
        if not mqtt.configured({**values, "enabled": True}):
            return BrokerTest(ok=False, message="Enter an MQTT broker host and port.")
        try:
            ok = mqtt.test_connection(values)
        except (OSError, RuntimeError, ValueError):
            ok = False
        return BrokerTest(
            ok=ok,
            message="Connected to the MQTT broker."
            if ok
            else "Could not connect to the MQTT broker.",
        )
