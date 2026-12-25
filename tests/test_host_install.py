import asyncio
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.app.builds import Builds
from backend.app.config import Settings
from backend.app.main import create_app

PORT = "/dev/ttyUSB0"


def test_host_requires_ingress_port_and_explicit_confirmation(tmp_path, monkeypatch):
    monkeypatch.setenv("METER_SERIAL_DEVICE", PORT)
    settings = Settings(data_dir=tmp_path, ingress=True, worker_enabled=False)
    app = create_app(settings)
    with TestClient(app, client=("172.30.32.2", 37899), headers={"X-Meter-UI": "1"}) as client:
        payload = {
            "name": "Grid",
            "quantity": "energy",
            "device": {"name": "Hall", "snapshot_url": None, "board": "esp32cam-ai-thinker"},
        }
        device = client.post("/api/v1/setup", json=payload).json()["device_id"]
        url = f"/api/v1/devices/{device}/firmware/expired/host-install"
        body = {"confirm_port": PORT, "confirm_erase": True}
        assert client.post(url, json={**body, "confirm_erase": False}).status_code == 422
        assert client.post(url, json={**body, "confirm_port": "/dev/ttyUSB1"}).status_code == 409
        app.state.builds.port = None
        assert client.post(url, json=body).status_code == 403


@pytest.mark.parametrize("fail", [False, True])
def test_host_consumes_only_matching_ready_image(tmp_path, monkeypatch, fail):
    monkeypatch.setenv("METER_SERIAL_DEVICE", PORT)
    builds = Builds(tmp_path)
    builds.states["cam"] = builds.status("cam").model_copy(
        update={"state": "ready", "build_id": "current"}
    )
    builds.images["cam"] = b"private"
    monkeypatch.setattr(Path, "is_char_device", lambda path: str(path) == PORT)
    calls = []

    async def simulate(root, *args, timeout, command):
        calls.append((root, args, timeout, command, (root / "camera.bin").read_bytes()))
        if fail:
            raise RuntimeError("private")

    monkeypatch.setattr(builds, "execute", simulate)

    async def install():
        with pytest.raises(ValueError):
            builds.host_install("cam", "stale", PORT)
        assert builds.host_install("cam", "current", PORT).state == "uploading"
        assert not builds.images
        with pytest.raises(ValueError):
            builds.host_install("cam", "current", PORT)
        await builds.task

    asyncio.run(install())
    ((root, args, timeout, command, image),) = calls
    assert command == builds.flasher and timeout == 300
    assert args == (
        "-m",
        "esptool",
        "--chip",
        "esp32",
        "--port",
        PORT,
        "--baud",
        "115200",
        "write-flash",
        "--erase-all",
        "0x0",
        "camera.bin",
    )
    assert image == b"private" and not root.exists()
    assert builds.status("cam").state == ("failed" if fail else "succeeded")
    assert "private" not in builds.status("cam").message
