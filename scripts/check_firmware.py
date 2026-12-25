"""Compile both supported camera targets with disposable commissioning credentials."""

import base64
import json
import secrets
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path.cwd()))
from firmware.generator import (  # noqa: E402
    BOARD_PROFILES,
    CAPTURE_HEADER,
    FirmwareSettings,
    render_esphome_yaml,
)


def main() -> None:
    for board, profile in BOARD_PROFILES.items():
        print(f"Building {board}", flush=True)
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            (root / "camera.yaml").write_text(
                render_esphome_yaml(FirmwareSettings("test-cam", board))
            )
            (root / CAPTURE_HEADER.name).write_bytes(CAPTURE_HEADER.read_bytes())
            (root / "secrets.yaml").write_text(
                json.dumps(
                    {
                        "wifi_ssid": "build-test",
                        "wifi_password": secrets.token_urlsafe(16),
                        "fallback_password": secrets.token_urlsafe(16),
                        "api_encryption_key": base64.b64encode(secrets.token_bytes(32)).decode(),
                    }
                )
            )
            subprocess.run(
                ["esphome", "compile", "camera.yaml"], cwd=root, check=True, timeout=1800
            )
            for filename, offset, limit in (
                ("firmware.factory.bin", profile.image_header, profile.flash_mb * 1024**2),
                ("firmware.ota.bin", 0, profile.flash_mb * 512 * 1024 - 0x40000),
            ):
                (binary,) = root.rglob(filename)
                data = binary.read_bytes()
                if not 65536 < len(data) <= limit or data[offset] != 0xE9:
                    raise ValueError(f"Invalid {filename} for {board}")


if __name__ == "__main__":
    main()
