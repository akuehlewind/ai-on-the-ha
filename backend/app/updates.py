"""Shared update defaults and per-camera preferences. Keep saved credentials private."""

import json
import os
import tempfile
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from packaging.version import InvalidVersion, Version
from pydantic import BaseModel, ConfigDict, Field, field_validator

from .builds import BuildStatus, Network, NetworkName


def supports_dimming(version: str | None) -> bool:
    try:
        return bool(version and Version(version) >= Version("0.1.0-alpha.2"))
    except InvalidVersion:
        return False


class Plan(BaseModel):
    model_config = ConfigDict(extra="forbid")
    time: str | None = Field(default=None, pattern=r"^(?:[01]\d|2[0-3]):[0-5]\d$")
    zone: str = "UTC"

    @field_validator("zone")
    @classmethod
    def validate_zone(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except (ValueError, ZoneInfoNotFoundError) as exc:
            raise ValueError("Invalid time zone") from exc
        return value

    def due(self, instant: datetime, attempted: str | None) -> str | None:
        if not self.time:
            return None
        local = instant.astimezone(ZoneInfo(self.zone))
        hour, minute = map(int, self.time.split(":"))
        elapsed = (local.hour - hour) * 60 + local.minute - minute
        today = local.date().isoformat()
        if 0 <= elapsed < 60 and today != attempted:
            return today
        return None


class Preferences(Plan):
    enabled: bool | None = None
    network: Network | None = None
    forget: bool = False


class UpdateInfo(Plan):
    enabled: bool
    saved: bool
    available: bool
    target: str
    result: str | None
    attempted: str | None
    # The running update, or the reason why the last one failed.
    progress: BuildStatus | None = None


class GlobalPreferences(Plan):
    network: Network | NetworkName | None = None
    forget: bool = False


class GlobalUpdateInfo(Plan):
    time: str
    saved: bool
    ssid: str | None
    legacy_saved: int


SHARED_NETWORK = "shared-updates"


class Credentials:
    def __init__(self, directory: Path):
        self.directory = directory

    def path(self, device: str) -> Path:
        return self.directory / (device + ".wifi")

    def read(self, device: str) -> Network:
        return Network.model_validate_json(self.path(device).read_bytes())

    def write(self, device: str, network: Network) -> None:
        with tempfile.NamedTemporaryFile(dir=self.directory, delete=False, mode="w") as f:
            json.dump(dict(ssid=network.ssid, password=network.password.get_secret_value()), f)
        os.replace(f.name, self.path(device))
