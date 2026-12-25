"""Render a constrained ESPHome YAML configuration for an ESP32-CAM.

This module intentionally accepts only a small typed surface. It never accepts
arbitrary YAML fragments, component names, or secret values.
"""

from __future__ import annotations

import argparse
import json
import re
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class BoardProfile:
    name: str
    board: str
    xclk_pin: int
    data_pins: tuple[int, int, int, int, int, int, int, int]
    pixel_clock_pin: int
    vsync_pin: int
    href_pin: int
    i2c_sda_pin: int
    i2c_scl_pin: int
    power_down_pin: int | None
    reset_pin: int | None
    led_pin: int | None
    led_active_high: bool
    chip: str = "ESP32"
    psram_mode: str = "quad"
    flash_mb: int = 4
    image_header: int = 0x1000


ESPHOME_MIN_VERSION = "2026.11.3"
SETTLED_CAPTURE_VERSION = "0.1.0-alpha.3"
AUTONOMOUS_CAPTURE_VERSION = "0.1.0-alpha.6"
FIRMWARE_VERSION = AUTONOMOUS_CAPTURE_VERSION
CAPTURE_HEADER = Path(__file__).with_name("capture_cache.h")
LIT_CAPTURE_ACTION = "capture_with_light"

# AI Thinker-style ESP32-CAM mapping. Hardware identity is not verified.
BOARD_PROFILES = {
    "esp32cam-ai-thinker": BoardProfile(
        name="esp32cam-ai-thinker",
        board="esp32cam",
        xclk_pin=0,
        data_pins=(5, 18, 19, 21, 36, 39, 34, 35),
        pixel_clock_pin=22,
        vsync_pin=25,
        href_pin=23,
        i2c_sda_pin=26,
        i2c_scl_pin=27,
        power_down_pin=32,
        reset_pin=None,
        led_pin=4,
        led_active_high=True,
    ),
    "xiao-esp32s3-sense": BoardProfile(
        name="xiao-esp32s3-sense",
        board="seeed_xiao_esp32s3",
        xclk_pin=10,
        data_pins=(15, 17, 18, 16, 14, 12, 11, 48),
        pixel_clock_pin=13,
        vsync_pin=38,
        href_pin=47,
        i2c_sda_pin=40,
        i2c_scl_pin=39,
        power_down_pin=None,
        reset_pin=None,
        led_pin=None,
        led_active_high=False,
        chip="ESP32-S3",
        psram_mode="octal",
        flash_mb=8,
        image_header=0,
    ),
}

_SAFE_NAME = re.compile(r"[a-z][a-z0-9_-]{0,31}\Z")


@dataclass(frozen=True)
class FirmwareSettings:
    name: str = "meter-cam"
    board_profile: str = "esp32cam-ai-thinker"
    bench_http: bool = False

    def __post_init__(self) -> None:
        if not isinstance(self.name, str) or not _SAFE_NAME.fullmatch(self.name):
            raise ValueError(
                "name must start with a lowercase letter and use a-z, 0-9, _ or - (max 32)"
            )
        if not isinstance(self.board_profile, str) or self.board_profile not in BOARD_PROFILES:
            raise ValueError("unsupported board profile")
        if type(self.bench_http) is not bool:
            raise ValueError("bench_http must be a boolean")


def _scalar(value: str) -> str:
    """JSON quoted strings are valid YAML scalars and prevent injection."""
    return json.dumps(value, ensure_ascii=True)


def render_esphome_yaml(settings: FirmwareSettings = FirmwareSettings()) -> str:
    profile = BOARD_PROFILES[settings.board_profile]
    lines = [
        "esphome:",
        "  includes:",
        "    - capture_cache.h",
        "  on_boot:",
        "    priority: -100",
        "    then:",
        "      - lambda: meter_capture::capture_cache.setup(id(meter_camera));",
        f"  name: {_scalar(settings.name)}",
        f"  min_version: {_scalar(ESPHOME_MIN_VERSION)}",
        "  friendly_name: " + _scalar(settings.name),
        "  project:",
        "    name: local.meter-camera",
        f"    version: {_scalar(FIRMWARE_VERSION)}",
    ]
    if profile.led_pin is not None:
        lines += ["  on_shutdown:", "    then:", "      - light.turn_off: camera_flash"]
    lines += [
        "esp32:",
        f"  board: {profile.board}",
        f"  flash_size: {profile.flash_mb}MB",
        "  framework:",
        "    type: arduino",
        "    sdkconfig_options:",
        '      CONFIG_LWIP_TCP_MSS: "1024"',
        "psram:",
        f"  mode: {profile.psram_mode}",
        "  speed: 40MHz",
        "logger:",
        "api:",
        "  reboot_timeout: 0s",
        "  encryption:",
        "    key: !secret api_encryption_key",
    ]
    flash_limit = 100 if profile.led_pin is not None else 0
    lines += f"""  actions:
    - action: configure_capture
      supports_response: status
      variables:
        period: int
        flash_percent: int
        settle_ms: int
        exposure: int
        compensation: int
        gain: int
      then:
        - lambda: |-
            id(meter_settings) = {{
                period <= 0 ? 0 : std::clamp<int>(period, 30, 31536000),
                std::clamp<int>(flash_percent, 0, {flash_limit}),
                std::clamp<int>(settle_ms, 0, 2000),
                std::clamp<int>(exposure, -1, 1200),
                std::clamp<int>(compensation, -2, 2),
                std::clamp<int>(gain, -1, 30)}};
        - api.respond:
            success: !lambda return period <= 0 || meter_capture::capture_cache.available();
            error_message: "Photo cache unavailable"
    - action: latest_capture
      supports_response: only
      then:
        - api.respond:
            data: !lambda |-
              auto &cache = meter_capture::capture_cache;
              root["id"] = cache.id();
              root["size"] = cache.size();
              root["age_ms"] = cache.age();
    - action: read_capture_chunk
      supports_response: only
      variables:
        frame_id: string
        offset: int
      then:
        - api.respond:
            data: !lambda |-
              root["data"] = meter_capture::capture_cache.read(frame_id, offset);
""".splitlines()
    if profile.led_pin is not None:
        lines += f"""    - action: {LIT_CAPTURE_ACTION}
      variables:
        flash_percent: int
      then:
        - lambda: |-
            id(next_flash_percent) = std::clamp<int>(flash_percent, 1, 100);
            id(meter_camera).request_image(camera::API_REQUESTER);
""".splitlines()
    lines += """globals:
  - id: meter_settings
    type: std::array<int, 6>
    restore_value: true
    initial_value: '{0, 0, 750, -1, 0, -1}'
  - id: next_flash_percent
    type: int
    initial_value: '0'
interval:
  - interval: 250ms
    then:
      - lambda: meter_capture::capture_cache.tick(id(meter_camera), id(meter_settings)[0]);
""".splitlines()
    lines += [
        "ota:",
        "  - platform: esphome",
        "    encryption:",
        "      key: !secret api_encryption_key",
        "wifi:",
        "  reboot_timeout: 0s",
        "  power_save_mode: none",
        "  ssid: !secret wifi_ssid",
        "  password: !secret wifi_password",
        "  ap:",
        "    ssid: " + _scalar(settings.name + "-fallback"),
        "    password: !secret fallback_password",
        "captive_portal:",
        "esp32_camera:",
        "  id: meter_camera",
        "  name: " + _scalar(settings.name + " camera"),
        "  external_clock:",
        f"    pin: GPIO{profile.xclk_pin}",
        "    frequency: 20MHz",
        "  i2c_id: camera_i2c",
        "  data_pins: [" + ", ".join(f"GPIO{pin}" for pin in profile.data_pins) + "]",
        f"  vsync_pin: GPIO{profile.vsync_pin}",
        f"  href_pin: GPIO{profile.href_pin}",
        f"  pixel_clock_pin: GPIO{profile.pixel_clock_pin}",
        "  resolution: 1600x1200",
        "  jpeg_quality: 18",
        "  max_framerate: 1 fps",
        "  idle_framerate: 0 fps",
        "  capture_delay: 750ms",
        "  frame_buffer_count: 1",
        "  frame_buffer_location: PSRAM",
        "  vertical_flip: false",
        "  horizontal_mirror: false",
    ]
    if profile.power_down_pin is not None:
        lines.append(f"  power_down_pin: GPIO{profile.power_down_pin}")
    if profile.reset_pin is not None:
        lines.append(f"  reset_pin: GPIO{profile.reset_pin}")
    lines += [
        "  on_capture_start:",
        "    then:",
        "      - lambda: |-",
        "          meter_capture::capture_cache.exposure_started();",
        "          meter_capture::apply_sensor_settings(id(meter_camera), id(meter_settings));",
    ]
    if profile.led_pin is not None:
        lines += [
            "          const int scheduled = meter_capture::capture_cache.autonomous()",
            "              ? id(meter_settings)[1] : 0;",
            "          const int percent = id(next_flash_percent) > 0",
            "              ? id(next_flash_percent) : scheduled;",
            "          id(next_flash_percent) = 0;",
            "          if (percent > 0) {",
            "            auto call = id(camera_flash).turn_on();",
            "            call.set_brightness(percent / 100.0f);",
            "            call.perform();",
            "          }",
        ]
    lines += [
        "  on_capture_end:",
        "    then:",
        "      - lambda: meter_capture::capture_cache.exposure_finished();",
    ]
    if profile.led_pin is not None:
        lines.append("      - light.turn_off: camera_flash")
    lines += [
        "i2c:",
        "  - id: camera_i2c",
        f"    sda: GPIO{profile.i2c_sda_pin}",
        f"    scl: GPIO{profile.i2c_scl_pin}",
        "    scan: false",
    ]
    if profile.led_pin is not None:
        lines += [
            "output:",
            "  - platform: ledc",
            "    channel: 2",
            "    frequency: 5000 Hz",
            f"    pin: {{number: GPIO{profile.led_pin}, "
            f"inverted: {str(not profile.led_active_high).lower()}}}",
            "    id: camera_flash_output",
            "light:",
            "  - platform: monochromatic",
            "    gamma_correct: 1.0",
            "    default_transition_length: 0s",
            "    name: " + _scalar(settings.name + " camera flash"),
            "    output: camera_flash_output",
            "    id: camera_flash",
            "    restore_mode: ALWAYS_OFF",
            "    on_turn_on:",
            "      then:",
            "        - script.execute: flash_watchdog",
            "script:",
            "  - id: flash_watchdog",
            "    mode: restart",
            "    then:",
            "      - delay: 5s",
            "      - light.turn_off: camera_flash",
        ]
    if settings.bench_http:
        lines += [
            "esp32_camera_web_server:",
            "  - port: 8080",
            "    mode: snapshot",
        ]
    lines += [
        "",
        "# Required keys in the adjacent ESPHome secrets file:",
        "# wifi_ssid, wifi_password, api_encryption_key, fallback_password",
    ]
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Generate constrained ESPHome YAML; does not compile or flash firmware."
    )
    parser.add_argument("--name", default="meter-cam")
    parser.add_argument("--board", default="esp32cam-ai-thinker", choices=sorted(BOARD_PROFILES))
    parser.add_argument(
        "--bench-http",
        action="store_true",
        help="enable temporary unauthenticated bench snapshot HTTP endpoint",
    )
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        rendered = render_esphome_yaml(FirmwareSettings(args.name, args.board, args.bench_http))
    except ValueError as exc:
        parser.error(str(exc))
    args.output.write_text(rendered, encoding="utf-8")
    header = args.output.with_name(CAPTURE_HEADER.name)
    if header.resolve() != CAPTURE_HEADER.resolve():
        header.write_bytes(CAPTURE_HEADER.read_bytes())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
