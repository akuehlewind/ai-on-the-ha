"""Cameras with released firmware must keep working with this app version.

The first tests always run. The others need the programs that
scripts/check_camera_compatibility.py builds, and run as part of that script.
"""

import io
import os
import shutil
import socket
import subprocess
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from backend.app import api, builds, native_camera
from backend.app.main import Settings, create_app
from backend.app.store import Store, now
from firmware.generator import BOARD_PROFILES, FIRMWARE_VERSION
from scripts.check_camera_compatibility import NEXT_VERSION
from scripts.released_firmware import CAMERA_NAME, RELEASED_FIRMWARE, current_sources

# Cameras in use run this version or a later one. Never remove an entry.
SUPPORTED_SINCE = "0.1.0-alpha.7"
VERSIONS = sorted(path.name for path in RELEASED_FIRMWARE.iterdir() if path.is_dir())
CAMERAS = [
    (version, config.stem)
    for version in VERSIONS
    for config in sorted((RELEASED_FIRMWARE / version).glob("*.yaml"))
]
DEVICE_ID = "00000000-0000-4000-8000-000000000001"
HOST = "127.0.0.1"


def test_firmware_of_this_app_version_is_recorded():
    recorded = RELEASED_FIRMWARE / FIRMWARE_VERSION
    help_text = "Raise FIRMWARE_VERSION, then run python scripts/released_firmware.py"
    assert recorded.is_dir(), help_text
    assert {path.name: path.read_bytes() for path in recorded.iterdir()} == current_sources(), (
        help_text
    )


def test_oldest_supported_firmware_is_still_checked():
    assert SUPPORTED_SINCE in VERSIONS
    assert {board for version, board in CAMERAS if version == SUPPORTED_SINCE} == {
        "esp32cam-ai-thinker",
        "xiao-esp32s3-sense",
    }


def test_boards_of_released_firmware_remain_available():
    assert {board for _, board in CAMERAS} <= BOARD_PROFILES.keys()


def photo_details(jpeg):
    comment = Image.open(io.BytesIO(jpeg)).info["comment"].decode()
    return {name: int(value) for name, value in (item.split("=") for item in comment.split())}


def wait_until(condition, seconds=20):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if result := condition():
            return result
        time.sleep(0.1)
    raise AssertionError("Timed out")


class Camera:
    def __init__(self, version, board, folder):
        self.programs = Path(os.environ["SIMULATED_CAMERAS"])
        self.version, self.board = version, board
        self.program = folder / "camera"
        shutil.copy(self.programs / version / board / "camera", self.program)
        photo = folder / "photo.jpg"
        # Large enough for several packets and several parts of the cached photo.
        Image.effect_noise((320, 240), 60).convert("RGB").save(photo, "JPEG", quality=90)
        env = {**os.environ, "SIMULATED_PHOTO": str(photo), "ESPHOME_PREFDIR": str(folder)}
        self.log = (folder / "camera.log").open("wb")
        self.process = subprocess.Popen(
            [str(self.program)], env=env, stdout=self.log, stderr=subprocess.STDOUT
        )
        wait_until(self.listening)

    def listening(self):
        assert self.process.poll() is None, "The simulated camera stopped"
        with socket.socket() as connection:
            return connection.connect_ex((HOST, native_camera.PORT)) == 0

    def close(self):
        self.process.kill()
        self.process.wait()
        self.log.close()


@pytest.fixture(params=CAMERAS, ids="/".join)
def camera(request, tmp_path):
    if "SIMULATED_CAMERAS" not in os.environ:
        pytest.skip("Run python scripts/check_camera_compatibility.py")
    simulated = Camera(*request.param, tmp_path)
    yield simulated
    simulated.close()


@pytest.fixture
def client(camera, tmp_path, monkeypatch):
    """Start the app as it would be after an app update, with the camera already set up."""
    monkeypatch.setattr(api, "CAMERA_COLLECTION_INTERVAL", 1)
    monkeypatch.setattr(api, "CAMERA_REACHABILITY_INTERVAL", 1)
    # The app rejects this computer as a camera address.
    monkeypatch.setattr(api.DeviceCreate, "private_literal", staticmethod(lambda value: value))
    data = tmp_path / "data"
    assert builds.hostname(DEVICE_ID) == CAMERA_NAME
    app = create_app(Settings(data_dir=data, api_token="secret", local_camera=True))
    store = Store(data / "meter.sqlite3")
    store.execute(
        "INSERT INTO devices VALUES(?,?,NULL,?,?)", (DEVICE_ID, "Camera", camera.board, now())
    )
    store.db.close()
    key = (camera.programs / "key").read_text()
    (data / "device-keys" / f"{DEVICE_ID}.json").write_text(
        f'{{"api_encryption_key":"{key}","fallback_password":"unused-password"}}'
    )
    app.state.builds.cli = os.environ["ESPHOME"]
    with TestClient(app, headers={"Authorization": "Bearer secret"}) as connected:
        yield connected


@pytest.fixture
def photos(monkeypatch):
    """Record the original photos the app receives."""
    received = {"direct": [], "scheduled": []}
    snapshot, latest = native_camera.snapshot, native_camera.latest_capture

    def record_snapshot(*args, **kwargs):
        frame = snapshot(*args, **kwargs)
        received["direct"].append(photo_details(frame.jpeg))
        return frame

    async def record_latest(*args):
        frame = await latest(*args)
        if frame:
            received["scheduled"].append(photo_details(frame.jpeg))
        return frame

    monkeypatch.setattr(native_camera, "snapshot", record_snapshot)
    monkeypatch.setattr(native_camera, "latest_capture", record_latest)
    return received


def device(client):
    (found,) = client.get("/api/v1/devices").json()["items"]
    return found


def configure(client, board):
    """Pair the camera, choose light and exposure, and start automatic photos."""
    lamp = 60 if BOARD_PROFILES[board].led_pin is not None else 0
    path = f"/api/v1/devices/{DEVICE_ID}"
    client.put(f"{path}/connection", json={"host": HOST}).raise_for_status()
    settings = {
        "flash": lamp,
        "exposure_mode": "manual",
        "exposure_value": 450,
        "exposure_compensation": 1,
        "sensor_gain": 7,
        "light_settle_ms": 300,
    }
    client.put(f"{path}/photo-settings", json=settings).raise_for_status()
    meter = client.post(
        "/api/v1/meters",
        json={
            "name": "Water",
            "device_id": DEVICE_ID,
            "quantity": "water",
            "unit": "m³",
            "interval_seconds": 300,
        },
    )
    meter.raise_for_status()
    client.patch(f"/api/v1/meters/{meter.json()['id']}", json={"enabled": True}).raise_for_status()
    expected = {"light": lamp, "delay": 300, "exposure": 450, "compensation": 1, "gain": 7}
    return f"/api/v1/meters/{meter.json()['id']}", expected


def test_released_firmware_keeps_working(camera, client, photos):
    meter, expected = configure(client, camera.board)
    assert device(client)["firmware_version"] == camera.version
    assert device(client)["autonomous_capture"]
    assert device(client)["dimmable"] == (expected["light"] > 0)

    # The camera takes this photo on its own schedule and the app collects it.
    wait_until(lambda: photos["scheduled"])
    assert photos["scheduled"][-1] == expected

    job = client.post(f"{meter}/capture").json()
    finished = wait_until(
        lambda: (
            (state := client.get(f"/api/v1/jobs/{job['id']}").json())["state"]
            in ("succeeded", "failed")
            and state
        )
    )
    assert finished["state"] == "succeeded", finished
    assert photos["direct"][-1] == expected
    assert len(client.get(f"{meter}/captures").json()["items"]) == 2

    wait_until(lambda: client.get("/api/v1/devices/reachability").json().get(DEVICE_ID) == "online")


def test_released_firmware_can_be_updated_wirelessly(camera, client, photos, monkeypatch):
    monkeypatch.setattr(builds, "FIRMWARE_VERSION", NEXT_VERSION)
    monkeypatch.setattr(api, "FIRMWARE_VERSION", NEXT_VERSION)
    _, expected = configure(client, camera.board)
    assert device(client)["update_available"]
    wait_until(lambda: photos["scheduled"])
    execute = builds.Builds.execute
    update = camera.programs / NEXT_VERSION / camera.board / "camera"

    async def compile_firmware(self, root):
        # Compiling for the real chip is covered by check_firmware.py.
        image = b"\xe9" + bytes(100_000)
        (root / "firmware.ota.bin").write_bytes(image)
        return image

    async def upload(self, root, *args, **options):
        assert args[0] == "upload"
        (root / "firmware.ota.bin").write_bytes(update.read_bytes())
        await execute(self, root, *args, **options)

    monkeypatch.setattr(builds.Builds, "compile", compile_firmware)
    monkeypatch.setattr(builds.Builds, "execute", upload)
    path = f"/api/v1/devices/{DEVICE_ID}/firmware"
    network = {"ssid": "simulated", "password": "unused-password"}
    # The next photo is due in five minutes, unless the camera starts again with new firmware.
    photos["scheduled"].clear()
    client.post(f"{path}/update", json=network).raise_for_status()
    result = wait_until(
        lambda: (state := client.get(path).json())["state"] in ("succeeded", "failed") and state,
        90,
    )
    assert result["state"] == "succeeded", result
    assert device(client)["firmware_version"] == NEXT_VERSION
    assert not device(client)["update_available"]
    wait_until(lambda: photos["scheduled"])
    assert photos["scheduled"][-1] == expected
