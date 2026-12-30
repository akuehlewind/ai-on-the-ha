"""Record the camera firmware of this app version for the compatibility checks.

Run this after changing the firmware and raising FIRMWARE_VERSION. Records of versions that
were part of an app release never change, because cameras keep running them.
"""

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from firmware.generator import (  # noqa: E402
    BOARD_PROFILES,
    CAPTURE_HEADER,
    ESPHOME_MIN_VERSION,
    FIRMWARE_VERSION,
    FirmwareSettings,
    render_esphome_yaml,
)

RELEASED_FIRMWARE = ROOT / "tests" / "released_firmware"
CAMERA_NAME = "meter-000000000000"
_VERSION_LINE = re.compile(r'^    version: ".*"$', re.MULTILINE)


def current_sources(version: str = FIRMWARE_VERSION) -> dict[str, bytes]:
    """Return the files that define the firmware this app version installs."""
    sources = {
        CAPTURE_HEADER.name: CAPTURE_HEADER.read_bytes(),
        "esphome-version.txt": (ESPHOME_MIN_VERSION + "\n").encode(),
    }
    for board in BOARD_PROFILES:
        rendered = render_esphome_yaml(FirmwareSettings(CAMERA_NAME, board))
        rendered, replaced = _VERSION_LINE.subn(f'    version: "{version}"', rendered)
        if replaced != 1:
            raise ValueError("The firmware must state its version exactly once")
        sources[f"{board}.yaml"] = rendered.encode()
    return sources


def write_sources(folder: Path, version: str = FIRMWARE_VERSION) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    for name, content in current_sources(version).items():
        (folder / name).write_bytes(content)


if __name__ == "__main__":
    write_sources(RELEASED_FIRMWARE / FIRMWARE_VERSION)
    print(f"Recorded camera firmware {FIRMWARE_VERSION}")
