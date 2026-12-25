import unittest

from firmware.generator import FirmwareSettings, render_esphome_yaml


class FirmwareGeneratorTests(unittest.TestCase):
    def test_default_is_authenticated_and_has_no_http_server(self):
        rendered = render_esphome_yaml()
        self.assertIn("key: !secret api_encryption_key", rendered)
        self.assertEqual(rendered.count("key: !secret api_encryption_key"), 2)
        self.assertNotIn("!secret ota_password", rendered)
        self.assertIn("wifi_ssid", rendered)
        self.assertNotIn("esp32_camera_web_server:", rendered)
        self.assertIn("restore_mode: ALWAYS_OFF", rendered)
        self.assertIn("delay: 5s", rendered)
        self.assertIn("on_shutdown:", rendered)

    def test_bench_http_is_explicit(self):
        rendered = render_esphome_yaml(FirmwareSettings(bench_http=True))
        self.assertIn("esp32_camera_web_server:", rendered)
        self.assertIn("mode: snapshot", rendered)
        self.assertNotIn("bench_http_username", rendered)

    def test_fixed_camera_and_led_pins(self):
        rendered = render_esphome_yaml()
        for expected in (
            "pin: GPIO0",
            "GPIO26",
            "GPIO27",
            "GPIO5",
            "GPIO18",
            "GPIO19",
            "GPIO21",
            "GPIO36",
            "GPIO39",
            "GPIO34",
            "GPIO35",
            "GPIO25",
            "GPIO23",
            "GPIO22",
            "GPIO32",
            "GPIO4",
        ):
            self.assertIn(expected, rendered)

    def test_rejects_bad_names_and_unknown_boards(self):
        for name in ("Upper", "x: [oops]", "a\napi:", "", "a" * 33):
            with self.subTest(name=name), self.assertRaises(ValueError):
                FirmwareSettings(name=name)
        with self.assertRaises(ValueError):
            FirmwareSettings(board_profile="arbitrary-board")

    def test_quoted_name_cannot_inject_yaml(self):
        value = 'meter"\napi:\n  reboot_timeout: 0'
        with self.assertRaises(ValueError):
            FirmwareSettings(name=value)
        rendered = render_esphome_yaml(FirmwareSettings(name="meter-1"))
        self.assertEqual(rendered.count("\napi:\n"), 1)
        self.assertIn("  reboot_timeout: 0s", rendered)


if __name__ == "__main__":
    unittest.main()


def test_cli_writes_only_valid_firmware(tmp_path):
    import pytest

    from firmware.generator import main

    path = tmp_path / "device.yaml"
    with pytest.raises(SystemExit):
        main(["--output", str(path), "--name", "Invalid name"])
    assert not path.exists()
    assert main(["--output", str(path), "--name", "camera"]) == 0
    assert path.read_text() == render_esphome_yaml(FirmwareSettings(name="camera"))
