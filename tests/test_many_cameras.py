"""Many cameras in one installation: each of them keeps its own pace."""

import asyncio
import io
import threading
import time
from collections import Counter
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from backend.app import api, native_camera
from backend.app.analyses import places
from backend.app.main import Settings, create_app
from firmware.generator import AUTONOMOUS_CAPTURE_VERSION

CAMERAS = 20


def jpeg(color: str) -> bytes:
    photo = io.BytesIO()
    Image.new("RGB", (80, 64), color).save(photo, "JPEG")
    return photo.getvalue()


SCHEDULED, REQUESTED = jpeg("gray"), jpeg("white")


@pytest.fixture
def cameras(tmp_path, monkeypatch):
    """Twenty simulated cameras. Each has a new photo whenever it is asked for one."""
    hosts = [f"192.168.10.{number}" for number in range(1, CAMERAS + 1)]
    asked: Counter[str] = Counter()
    hanging: set[str] = set()
    asked_since_hanging = threading.Event()

    async def probe(host, *args):
        return f"mac-{host}"

    async def latest(host, key, name, mac, parameters, known_id):
        if not parameters["period"]:
            return None
        if host in hanging:
            asked_since_hanging.set()
            await asyncio.sleep(60)
        asked[host] += 1
        ident = f"{hosts.index(host):08x}-{asked[host]:08x}"
        return native_camera.CachedFrame(ident, datetime.now(UTC), SCHEDULED)

    def snapshot(host, *args, **kwargs):
        return native_camera.CameraFrame(REQUESTED, AUTONOMOUS_CAPTURE_VERSION, f"mac-{host}")

    monkeypatch.setattr(api, "CAMERA_COLLECTION_INTERVAL", 0.2)
    monkeypatch.setattr(native_camera, "probe", probe)
    monkeypatch.setattr(native_camera, "latest_capture", latest)
    monkeypatch.setattr(native_camera, "snapshot", snapshot)
    settings = Settings(data_dir=tmp_path, api_token="secret", camera_networks=["192.168.10.0/24"])
    app = create_app(settings)
    with TestClient(app, headers={"Authorization": "Bearer secret"}) as client:
        meters = {}
        for host in hosts:
            device = {"name": host, "board": "esp32cam-ai-thinker", "snapshot_url": None}
            meter = client.post(
                "/api/v1/setup", json={"name": host, "quantity": "water", "device": device}
            ).json()
            app.state.builds.identity(meter["device_id"], create=True)
            path = f"/api/v1/devices/{meter['device_id']}/connection"
            client.put(path, json={"host": host}).raise_for_status()
            meters[host] = f"/api/v1/meters/{meter['id']}"
            client.patch(
                meters[host], json={"enabled": True, "interval_seconds": 30}
            ).raise_for_status()
        yield client, meters, asked, hanging, asked_since_hanging


def wait_until(condition, seconds=15):
    deadline = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < deadline, "Timed out"
        time.sleep(0.05)


def test_a_hanging_camera_does_not_hold_up_the_others(cameras):
    client, meters, asked, hanging, asked_since_hanging = cameras
    wait_until(lambda: len(asked) == CAMERAS)
    broken, *others = meters
    hanging.add(broken)
    assert asked_since_hanging.wait(5)
    before = asked.copy()
    wait_until(lambda: all(asked[host] >= before[host] + 3 for host in others))
    assert asked[broken] == before[broken]


def test_photos_waiting_for_their_analysis_do_not_block_a_requested_one(cameras, monkeypatch):
    client, meters, *_ = cameras
    release, waiting = threading.Event(), []
    most = places() + 1
    decode = api.decode_jpeg

    def slow_decode(data):
        if data == SCHEDULED:
            waiting.append(True)
            release.wait(20)
        return decode(data)

    monkeypatch.setattr(api, "decode_jpeg", slow_decode)
    try:
        wait_until(lambda: len(waiting) >= most)
        time.sleep(1)  # By now every camera has a photo that waits.
        assert len(waiting) == most  # Only a few photos take up memory at the same time.
        job = client.post(next(iter(meters.values())) + "/capture").json()

        def finished():
            return client.get("/api/v1/jobs/" + job["id"]).json()["state"] == "succeeded"

        wait_until(finished, 5)
    finally:
        release.set()
