"""Environment backed application settings."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class Settings:
    data_dir: Path = field(default_factory=lambda: Path(os.environ.get("METER_DATA_DIR", ".data")))
    api_token: str = field(default_factory=lambda: os.environ.get("METER_API_TOKEN", ""))
    camera_networks: list[str] = field(
        default_factory=lambda: [
            x.strip() for x in os.environ.get("METER_CAMERA_NETWORKS", "").split(",") if x.strip()
        ]
    )
    # The networks that read the numbers on a gauge. Without them, a gauge is set up by hand.
    model_dir: Path = field(
        default_factory=lambda: Path(
            os.environ.get("METER_MODEL_DIR", "/usr/share/ai-on-the-ha/models")
        )
    )
    keep_per_meter: int = field(default_factory=lambda: int(os.getenv("METER_KEEP_PER_METER", "3")))
    worker_enabled: bool = True
    local_camera: bool = False
    bench_ota: bool = field(default_factory=lambda: os.getenv("METER_BENCH_OTA") == "1")
    ingress: bool = field(default_factory=lambda: os.getenv("METER_HA_ADDON") == "1")
