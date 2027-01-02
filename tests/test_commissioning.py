import asyncio
import io
import json
import sqlite3
import time
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from backend.app import mqtt, native_camera
from backend.app.builds import FIRMWARE_VERSION, Builds
from backend.app.main import Settings, create_app


def setup(client):
    meter = client.post(
        "/api/v1/setup",
        json={
            "name": "Water",
            "quantity": "water",
            "device": {"name": "Hall", "board": "esp32cam-ai-thinker", "snapshot_url": None},
        },
    ).json()
    return "/api/v1/devices/" + meter["device_id"], "/api/v1/meters/" + meter["id"]


@pytest.mark.parametrize("board,flash", [("esp32cam-ai-thinker", 100), ("xiao-esp32s3-sense", 0)])
def test_new_camera_uses_available_light(tmp_path, board, flash):
    app = create_app(Settings(data_dir=tmp_path, api_token="secret", worker_enabled=False))
    with TestClient(app, headers={"Authorization": "Bearer secret"}) as client:
        camera = client.post(
            "/api/v1/devices", json={"name": "Camera", "board": board, "snapshot_url": None}
        )
        camera.raise_for_status()
        path = f"/api/v1/devices/{camera.json()['id']}/photo-settings"
        assert client.get(path).json()["flash"] == flash


def wait_for(client, path, states, attempts=200):
    for _ in range(attempts):
        result = client.get(path).json()
        if result["state"] in states:
            return result
        time.sleep(0.01)
    raise AssertionError("Operation timed out")


def test_cancel_usb_build_waits_for_cleanup_and_allows_retry(tmp_path, monkeypatch):
    from threading import Event

    app = create_app(Settings(data_dir=tmp_path, api_token="secret"))
    app.state.builds.cli = "test-compiler"
    started, cleaned = Event(), Event()

    async def compile(self, root):
        if cleaned.is_set():
            return bytes(4096) + b"\xe9" + bytes(65536)
        started.set()
        try:
            await asyncio.sleep(60)
        finally:
            await asyncio.sleep(0.01)
            cleaned.set()

    monkeypatch.setattr(Builds, "compile", compile)
    headers = {"Authorization": "Bearer secret"}
    with TestClient(app, headers=headers) as client:
        camera, meter = setup(client)
        other_camera, _ = setup(client)
        url = camera + "/firmware"
        network = {"ssid": "Camera Wi-Fi", "password": "test-password"}
        build = client.post(url, json=network).json()
        assert build["cancellable"]
        assert started.wait(2)
        assert client.post(url + "/stale/cancel").status_code == 409
        assert (
            client.post(other_camera + f"/firmware/{build['build_id']}/cancel").status_code == 409
        )
        cancel = url + f"/{build['build_id']}/cancel"
        assert client.post(cancel, headers={"Authorization": ""}).status_code == 401
        result = client.post(cancel)
        assert result.status_code == 200 and result.json()["state"] == "cancelled"
        assert cleaned.is_set()
        assert client.post(cancel).json() == result.json()
        assert client.get(url + f"/{build['build_id']}/factory").status_code == 404
        assert meter.rsplit("/", 1)[-1] in {
            row["id"] for row in client.get("/api/v1/meters").json()["items"]
        }
        retry = client.post(url, json=network).json()
        assert retry["build_id"] != build["build_id"]
        assert wait_for(client, url, {"ready"})["cancellable"] is False
        assert client.post(url + f"/{retry['build_id']}/cancel").status_code == 409


def test_build_is_scoped_private_serial_and_expires(tmp_path, monkeypatch):
    app = create_app(Settings(data_dir=tmp_path, api_token="secret"))
    app.state.builds.cli = "test-compiler"
    network = {"ssid": "Sample Wi-Fi", "password": " private! "}

    async def compile(self, root):
        assert (
            json.loads((root / "secrets.yaml").read_text())["wifi_password"] == network["password"]
        )
        assert network["password"] not in (root / "camera.yaml").read_text()
        await asyncio.sleep(0.1)
        return bytes(4096) + b"\xe9" + bytes(65536)

    monkeypatch.setattr(Builds, "compile", compile)
    with TestClient(app) as client:
        assert client.get("/api/v1/devices/demo/firmware").status_code == 401
        client.headers.update({"Authorization": "Bearer secret"})
        device, meter = setup(client)
        other, _ = setup(client)
        path = device + "/firmware"
        assert client.post(path, json={**network, "password": "short"}).status_code == 422
        result = client.post(path, json=network)
        assert result.status_code == 202 and network["password"] not in result.text
        assert client.post(other + "/firmware", json=network).status_code == 409
        status = wait_for(client, path, {"ready", "failed"})
        assert status["state"] == "ready"
        suffix = "/firmware/" + status["build_id"] + "/factory"
        assert client.get(other + suffix).status_code == 404
        download = client.get(device + suffix)
        assert "no-store" in download.headers["cache-control"]
        assert download.content[4096] == 233
        assert all(not d["firmware_version"] for d in client.get("/api/v1/devices").json()["items"])
        app.state.builds.expire(device.split("/")[-1], status["build_id"])
        assert client.get(device + suffix).status_code == 404
        assert (
            network["password"] not in next((tmp_path / "device-keys").glob("*.json")).read_text()
        )


def test_reflashed_camera_requires_explicit_transfer(tmp_path, monkeypatch):
    image = io.BytesIO()
    Image.new("RGB", (80, 64), "white").save(image, "JPEG")
    frame = native_camera.CameraFrame(image.getvalue(), "0.1.0", "test-camera-mac")
    monkeypatch.setattr(native_camera, "snapshot", lambda *_args, **_kwargs: frame)
    app = create_app(
        Settings(data_dir=tmp_path, api_token="secret", camera_networks=["192.168.10.0/24"])
    )
    with TestClient(app, headers={"Authorization": "Bearer secret"}) as client:
        old_device, old_meter = setup(client)
        new_device, new_meter = setup(client)
        old_id = old_device.rsplit("/", 1)[-1]
        new_id = new_device.rsplit("/", 1)[-1]
        for ident in (old_id, new_id):
            app.state.builds.identity(ident, create=True)
        address = {"host": "192.168.10.4"}
        old_photo = client.post(
            "".join((old_device, old_meter.removeprefix("/api/v1"), "/test-photo")), json=address
        )
        assert old_photo.status_code == 201
        assert client.patch(old_meter, json={"enabled": True}).status_code == 200
        route = new_device + new_meter.removeprefix("/api/v1") + "/test-photo"

        blocked = client.post(route, json=address)
        assert blocked.status_code == 409
        assert blocked.json()["error"]["code"] == "camera_already_assigned"
        assert blocked.json()["error"]["device_id"] == old_id
        stale = client.post(route, json={**address, "replace_device_id": "unrelated"})
        assert stale.status_code == 409

        transferred = client.post(route, json={**address, "replace_device_id": old_id})
        assert transferred.status_code == 201
        devices = {item["id"]: item for item in client.get("/api/v1/devices").json()["items"]}
        assert devices[old_id]["native_host"] is None
        assert devices[new_id]["native_host"] == address["host"]
        meters = {item["device_id"]: item for item in client.get("/api/v1/meters").json()["items"]}
        assert meters[old_id]["enabled"] is False
        assert meters[old_id]["capture_count"] == 1


def test_disconnected_test_photo_reports_failure_and_can_be_retried(tmp_path, monkeypatch):
    settings = Settings(data_dir=tmp_path, api_token="secret", camera_networks=["192.168.10.0/24"])
    image = io.BytesIO()
    Image.new("RGB", (80, 64), "gray").save(image, "JPEG")
    calls = []

    def snapshot(*args, **kwargs):
        calls.append(args[0])
        if len(calls) <= 2:
            raise native_camera.PhotoDisconnected("Camera disconnected")
        return native_camera.CameraFrame(image.getvalue(), "0.1.0-alpha.4", "abc")

    async def discover(_name):
        return []

    async def probe(_host, _key, _name):
        return "abc"

    monkeypatch.setattr(native_camera, "snapshot", snapshot)
    monkeypatch.setattr(native_camera, "discover", discover)
    monkeypatch.setattr(native_camera, "probe", probe)
    app = create_app(settings)
    with TestClient(app, headers={"Authorization": "Bearer secret"}) as client:
        device, meter = setup(client)
        device_id = device.rsplit("/", 1)[-1]
        app.state.builds.identity(device_id, create=True)
        path = device + meter.removeprefix("/api/v1") + "/test-photo"
        address = {"host": "192.168.10.4"}
        failure = client.post(path, json=address)
        assert failure.status_code == 504
        assert failure.json()["error"]["message"] == (
            "The camera connection closed before a complete photo arrived. Check Wi-Fi and retry."
        )
        assert client.get(meter + "/captures").json()["items"] == []
        assert client.get("/api/v1/devices").json()["items"][0]["native_host"] is None
        assert client.post(path, json=address).status_code == 201
        assert calls == [address["host"]] * 3
        assert len(client.get(meter + "/captures").json()["items"]) == 1


def test_pair_capture_restart_and_publish(tmp_path, monkeypatch):
    settings = Settings(data_dir=tmp_path, api_token="secret", camera_networks=["192.168.10.0/24"])
    headers = {"Authorization": "Bearer secret"}
    image = io.BytesIO()
    Image.new("RGB", (80, 64), "white").save(image, "JPEG")
    current = native_camera.CameraFrame(image.getvalue(), "0.1.0-alpha.4", "abc")

    def capture(host, key, expected_name, *, flash):
        assert flash == 100
        assert key == identity["api_encryption_key"]
        assert expected_name.startswith("meter-")
        return current

    monkeypatch.setattr(native_camera, "probe", AsyncMock(return_value="abc"))
    monkeypatch.setattr(native_camera, "snapshot", capture)
    app = create_app(settings)
    with TestClient(app, headers=headers) as client:
        device, meter = setup(client)
        path = device + "/connection"
        assert client.put(path, json={"host": "10.1.1.1"}).status_code == 422
        assert client.put(path, json={"host": "example.org"}).status_code == 422
        addr = {"host": "192.168.10.4"}
        assert client.put(path, json=addr).status_code == 409
        identity = app.state.builds.identity(device.split("/")[-1], create=True)
        assert client.put(path, json=addr).status_code == 204
        current = native_camera.CameraFrame(image.getvalue(), "9.9.9", "different")
        wrong_camera = client.put(path, json={"host": "192.168.10.5"})
        assert wrong_camera.status_code == 409
        assert (
            wrong_camera.json()["error"]["message"]
            == "This address belongs to a different camera setup."
        )
    with TestClient(create_app(settings), headers=headers) as client:
        d = client.get("/api/v1/devices").json()["items"][0]
        assert d["native_host"] == addr["host"] and d["firmware_version"] == "0.1.0-alpha.4"
        current = native_camera.CameraFrame(image.getvalue(), "0.1.0-alpha.5", "abc")
        jid = client.post(meter + "/capture").json()["id"]
        job = wait_for(client, "/api/v1/jobs/" + jid, {"succeeded", "failed"})
        assert job["state"] == "succeeded"
        assert (
            client.get("/api/v1/captures/" + job["capture_id"] + "/image").content
            == image.getvalue()
        )
        assert client.patch(meter, json={"enabled": True}).json()["enabled"]
        assert (
            client.get("/api/v1/devices").json()["items"][0]["firmware_version"] == "0.1.0-alpha.5"
        )
        monkeypatch.setattr(mqtt, "configured", lambda: True)
        published = []
        monkeypatch.setattr(mqtt, "publish", published.append)
        assert client.post(meter + "/publish").status_code == 409
        assert not published
        client.post(
            meter + "/baseline-events", json={"value": "7.2", "reason": "Read by hand"}
        ).raise_for_status()
        assert client.post(meter + "/publish").status_code == 204
        assert published[0]["baseline_value"] == "7.2"


def test_wireless_update_must_verify_before_and_after_upload(tmp_path, monkeypatch):
    from backend.app.builds import FIRMWARE_VERSION, Network

    async def run():
        manager = Builds(tmp_path)
        device = {"id": "abc", "board": "esp32cam-ai-thinker"}
        manager.identity("abc", create=True)
        network = Network(ssid="lab", password="test-only-credential")
        calls = []

        async def execute(root, *args, timeout):
            calls.append(args[0])
            if args[0] == "compile":
                (root / "firmware.factory.bin").write_bytes(b"factory")
                (root / "firmware.ota.bin").write_bytes(b"\xe9" + bytes(65536))
            else:
                assert args[args.index("--file") + 1].endswith("firmware.ota.bin")
                assert args[args.index("--device") + 1] == "192.168.10.2"

        monkeypatch.setattr(manager, "execute", execute)
        manager.start(device, network, ("192.168.10.2", lambda: FIRMWARE_VERSION))
        await manager.task
        assert manager.status("abc").state == "failed"
        assert not calls
        reports = iter(["0.0.1", "0.0.1", FIRMWARE_VERSION])
        manager.start(device, network, ("192.168.10.2", lambda: next(reports)))
        await manager.task
        assert manager.status("abc").state == "succeeded"
        assert calls == ["compile", "upload"]
        assert not manager.images

    asyncio.run(run())


def test_installed_alpha_6_camera_keeps_its_features_and_is_offered_the_update(
    tmp_path, monkeypatch
):
    image = io.BytesIO()
    Image.new("RGB", (80, 64), "gray").save(image, "JPEG")
    frame = native_camera.CameraFrame(image.getvalue(), "0.1.0-alpha.6", "abc")
    monkeypatch.setattr(native_camera, "snapshot", lambda *args, **kwargs: frame)
    app = create_app(
        Settings(
            data_dir=tmp_path,
            api_token="secret",
            local_camera=True,
            worker_enabled=False,
        )
    )
    app.state.builds.cli = "mock"
    with TestClient(app, headers={"Authorization": "Bearer secret"}) as client:
        device, _ = setup(client)
        app.state.builds.identity(device.rsplit("/", 1)[-1], create=True)
        client.put(device + "/connection", json={"host": "192.168.10.4"}).raise_for_status()
        camera = client.get("/api/v1/devices").json()["items"][0]
        assert camera["firmware_version"] == "0.1.0-alpha.6"
        assert camera["update_available"]
        assert camera["autonomous_capture"]


def test_pairing_photo_checks_ownership_and_keeps_exact_frame(tmp_path, monkeypatch):
    app = create_app(
        Settings(data_dir=tmp_path, api_token="secret", camera_networks=["192.168.10.4/32"])
    )
    calls = []

    def snapshot(*args, **kwargs):
        calls.append(args)
        return native_camera.CameraFrame(image.getvalue(), "0.2.0", "abc")

    monkeypatch.setattr(native_camera, "snapshot", snapshot)
    with TestClient(app, headers={"Authorization": "Bearer secret"}) as client:
        device, meter = setup(client)
        _, other = setup(client)
        app.state.builds.identity(device.split("/")[-1], create=True)

        def take(target, host="192.168.10.4"):
            path = device + "/meters/" + target.split("/")[-1] + "/test-photo"
            return client.post(path, json={"host": host})

        assert take(other).status_code == 409
        assert take(meter, "192.168.10.5").status_code == 422
        assert not calls
        for color, expected in [
            ("black", "dark"),
            ("white", "bright"),
            ("gray", "low_contrast"),
            (None, "normal"),
        ]:
            image = io.BytesIO()
            photo = Image.new("RGB", (80, 64), color or "black")
            if not color:
                photo.paste("white", (0, 0, 40, 64))
            photo.save(image, "JPEG")
            response = take(meter)
            assert response.status_code == 201
            result = response.json()
            assert result["exposure"] == expected
            assert result["firmware_version"] == "0.2.0"
            cap = result["capture"]
            assert cap["source"] == "snapshot" and cap["freshness"] == "unverified"
            assert (
                client.get("/api/v1/captures/" + cap["id"] + "/image").content == image.getvalue()
            )
        assert len(calls) == 4
        assert not client.get(other + "/captures").json()["items"]
        assert not client.get(meter + "/baseline-events").json()["items"]


def test_compiler_subprocess_isolated_and_time_limited(tmp_path, monkeypatch):
    import sys

    import pytest

    monkeypatch.setenv("METER_API_TOKEN", "private")
    builds = Builds(tmp_path)

    async def run():
        await builds.execute(
            tmp_path,
            "-c",
            "import os; assert 'METER_API_TOKEN' not in os.environ",
            command=sys.executable,
            timeout=10,
        )
        with pytest.raises(RuntimeError):
            await builds.execute(
                tmp_path, "-c", "raise SystemExit(2)", command=sys.executable, timeout=10
            )
        with pytest.raises(TimeoutError):
            await builds.execute(
                tmp_path, "-c", "import time; time.sleep(20)", command=sys.executable, timeout=0.1
            )

    asyncio.run(run())


@pytest.mark.parametrize("outdated", [True, False])
def test_firmware_build_reports_only_known_compiler_version_failure(tmp_path, capsys, outdated):
    import sys

    from firmware.generator import ESPHOME_MIN_VERSION

    password = "private-wifi-password"
    diagnostic = (
        f"Your ESPHome version is too old. Please update to at least {ESPHOME_MIN_VERSION}."
    )
    if not outdated:
        diagnostic += " unrelated compiler output"
    compiler = tmp_path / "fake-esphome"
    compiler.write_text(
        f"#!{sys.executable}\n"
        "import sys\n"
        f"print({password!r}, file=sys.stderr)\n"
        f"print('  \\x1b[31m' + {diagnostic!r} + '\\x1b[0m', file=sys.stderr)\n"
        "raise SystemExit(1)\n"
    )
    compiler.chmod(0o700)

    app = create_app(Settings(data_dir=tmp_path, api_token="secret", worker_enabled=False))
    app.state.builds.cli = str(compiler)
    with TestClient(app, headers={"Authorization": "Bearer secret"}) as client:
        device, _ = setup(client)
        endpoint = device + "/firmware"
        started = client.post(endpoint, json={"ssid": "Camera Wi-Fi", "password": password})
        assert started.status_code == 202
        result = wait_for(client, endpoint, {"failed"})
        expected = (
            "Build failed. The installed ESPHome version is too old. "
            "Update ESPHome on the server and try again."
            if outdated
            else "Build failed. Check ESPHome, storage and internet access."
        )
        assert result["message"] == expected
        assert password not in json.dumps(result)
    output = capsys.readouterr()
    assert password not in output.out + output.err
    assert diagnostic not in output.out + output.err


def test_unqualified_ota_and_missing_compiler_are_blocked(tmp_path):
    app = create_app(Settings(data_dir=tmp_path, api_token="secret", worker_enabled=False))
    app.state.builds.cli = None
    with TestClient(app, headers={"Authorization": "Bearer secret"}) as client:
        device, meter = setup(client)
        wifi = {"ssid": "test", "password": "testing-only"}
        assert client.post(device + "/firmware/update", json=wifi).status_code == 409
        assert client.post(device + "/firmware", json=wifi).status_code == 503
        assert client.post(meter + "/capture").status_code == 409
        assert (
            client.post(meter + "/capture", headers={"Idempotency-Key": "x" * 129}).status_code
            == 422
        )


def test_local_camera_pairing_is_private_native_and_opt_in(tmp_path, monkeypatch):
    camera = "192.168.10.11"
    settings = Settings(
        data_dir=tmp_path, api_token="secret", local_camera=True, camera_networks=[]
    )
    headers = {"Authorization": "Bearer secret"}
    image = io.BytesIO()
    Image.new("RGB", (80, 64), "gray").save(image, "JPEG")
    hosts = []

    def snapshot(host, key, name, **kwargs):
        hosts.append(host)
        return native_camera.CameraFrame(image.getvalue(), "0.1.0-alpha.4", "abc")

    monkeypatch.setattr(native_camera, "snapshot", snapshot)
    app = create_app(settings)
    with TestClient(app, headers=headers) as client:
        assert client.get("/api/v1/system").json()["features"]["local_camera_pairing"]
        device, meter = setup(client)
        path = device + "/connection"
        assert client.put(path, json={"host": camera}).status_code == 409
        app.state.builds.identity(device.split("/")[-1], create=True)
        for host in ("127.0.0.1", "169.254.1.1", "8.8.8.8", "::1", "router.local"):
            assert client.put(path, json={"host": host}).status_code == 422
        assert not hosts
        assert client.put(path, json={"host": camera}).status_code == 204
        job = client.post(meter + "/capture").json()
        assert (
            wait_for(client, "/api/v1/jobs/" + job["id"], {"failed", "succeeded"})["state"]
            == "succeeded"
        )
        assert hosts == [camera, camera]
        other = client.post(
            "/api/v1/setup",
            json={
                "name": "Test",
                "quantity": "water",
                "device": {
                    "name": "Test",
                    "board": "esp32cam-ai-thinker",
                    "snapshot_url": "http://192.168.10.11:8080/",
                },
            },
        ).json()
        job = client.post("/api/v1/meters/" + other["id"] + "/capture").json()
        assert (
            wait_for(client, "/api/v1/jobs/" + job["id"], {"failed"})["error_code"]
            == "camera_network_denied"
        )
    settings.camera_networks = ["192.168.10.10/32"]
    with TestClient(create_app(settings), headers=headers) as client:
        assert not client.get("/api/v1/system").json()["features"]["local_camera_pairing"]
        assert client.put(path, json={"host": camera}).status_code == 422


def test_discovery_only_returns_allowed_addresses(tmp_path, monkeypatch):
    async def resolve(name):
        assert name.startswith("meter-")
        return ["127.0.0.1", "8.8.8.8", "192.168.10.1", "192.168.20.2"]

    monkeypatch.setattr(native_camera, "discover", resolve)
    app = create_app(
        Settings(data_dir=tmp_path, api_token="secret", camera_networks=["192.168.20.0/24"])
    )
    with TestClient(app, headers={"Authorization": "Bearer secret"}) as client:
        device, _ = setup(client)
        assert client.get(device + "/discover").json() == {"host": "192.168.20.2"}
        assert client.get("/api/v1/devices").json()["items"][0]["native_host"] is None


def test_compiler_estimates_never_expose_output_or_claim_success(tmp_path):
    from backend.app.build_progress import BuildProgress

    tracker = BuildProgress("camera", 100)
    for line in (
        b"INFO Generating C++",
        b"Compiling app",
        b"Compiling .pioenvs/private.o",
        b"Linking .pioenvs/private/firmware.elf",
        b"Building .pioenvs/private/firmware.bin",
    ):
        before = tracker.status()["percent"]
        tracker.observe(line)
        assert before < tracker.status()["percent"] < 100
    tracker.start -= 300
    assert tracker.status()["remaining"] == 0
    assert tracker.status()["units"] == 1
    assert "private" not in str(tracker.status())


def test_ninja_build_uses_reported_steps():
    from backend.app.build_progress import BuildProgress

    tracker = BuildProgress("test", 100)
    tracker.observe(b"[4/8] Building C object")
    tracker.observe(b"[1/3] Building bootloader")
    assert (tracker.units, tracker.total) == (4, 8)
    tracker.stage = 3
    tracker.compiling_at = time.monotonic() - 10
    assert tracker.status()["percent"] == 56
    assert tracker.status()["remaining"] == 15


def test_scheduled_upgrade_and_capture_settings(tmp_path, monkeypatch):
    from backend.app import api
    from backend.app.builds import FIRMWARE_VERSION
    from backend.app.imaging import encode_jpeg
    from backend.app.updates import Plan

    instant = datetime(2026, 12, 13, 2, 2, tzinfo=UTC)
    monkeypatch.setattr(api, "datetime_now", lambda: instant)
    plan = Plan(time="03:00", zone="Europe/Berlin")
    assert plan.due(instant, None) == "2026-12-13"
    assert not plan.due(instant, "2026-12-13")
    assert not plan.due(instant.replace(hour=3), None)
    assert not Plan().due(instant, None)
    settings = Settings(
        data_dir=tmp_path, api_token="secret", local_camera=True, worker_enabled=False
    )
    headers = {"Authorization": "Bearer secret"}
    image = encode_jpeg(Image.new("RGB", (80, 64), "gray"))
    installed = "0.1.0-alpha.1"
    flashes = []
    calls = []

    def snapshot(*args, flash=0):
        flashes.append(flash)
        return native_camera.CameraFrame(image, installed, "abc")

    async def execute(self, root, *args, timeout):
        nonlocal installed
        calls.append(args[0])
        if args[0] == "compile":
            assert json.loads((root / "secrets.yaml").read_text())["wifi_password"] == "secret-test"
            (root / "firmware.factory.bin").write_bytes(b"factory")
            (root / "firmware.ota.bin").write_bytes(b"\xe9" + bytes(65536))
        else:
            installed = FIRMWARE_VERSION

    monkeypatch.setattr(native_camera, "probe", AsyncMock(return_value="abc"))
    monkeypatch.setattr(native_camera, "snapshot", snapshot)
    report = native_camera.CameraNetwork("test", datetime.now(UTC))
    monkeypatch.setattr(native_camera, "network", AsyncMock(return_value=report))
    monkeypatch.setattr(Builds, "execute", execute)
    app = create_app(settings)
    app.state.builds.cli = "mock"
    with TestClient(app, headers=headers) as client:
        device, meter = setup(client)
        prefs = device + "/updates"
        photos = device + "/photo-settings"
        update = device + "/firmware/update"
        assert client.get(meter + "/usage?period=decade").status_code == 422
        assert client.get(meter + "/usage").json()["amount"] is None
        assert client.put(photos, json={"flash": 100}).status_code == 409
        app.state.builds.identity(device.split("/")[-1], create=True)
        address = {"host": "192.168.10.4"}
        client.put(device + "/connection", json=address).raise_for_status()
        for reading in ["1.25", "1.375"]:
            client.post(
                meter + "/baseline-events", json={"value": reading, "reason": "Manual reading"}
            ).raise_for_status()
        assert client.get(meter + "/usage").json()["amount"] == "0.125"
        assert client.get("/api/v1/devices").json()["items"][0]["update_available"]
        assert client.get(photos).json()["flash"] == 100
        assert client.put(photos, json={"flash": 50}).status_code == 409
        assert client.put(photos, json={"flash": 101}).status_code == 422
        client.put(
            photos, json={"flash": 100, "brightness": 130, "sharpness": 120, "contrast": 110}
        ).raise_for_status()
        client.put(device + "/connection", json=address).raise_for_status()
        assert flashes == [100, 100]
        assert client.post(update).status_code == 409
        assert client.put(prefs, json=plan.model_dump()).status_code == 409
        assert client.put(prefs, json={"zone": "bad/zone"}).status_code == 422
        response = client.put(
            prefs,
            json={**plan.model_dump(), "network": {"ssid": "test", "password": "secret-test"}},
        )
        assert response.json()["saved"] and "secret-test" not in response.text
        assert not calls
        assert next((tmp_path / "device-keys").glob("*.wifi")).stat().st_mode & 0o077 == 0
    settings.worker_enabled = True
    app = create_app(settings)
    app.state.builds.cli = "mock"
    with TestClient(app, headers=headers) as client:
        for _ in range(120):
            info = client.get(prefs).json()
            if info["result"] == "succeeded":
                break
            time.sleep(0.05)
        assert info["result"] == "succeeded" and info["attempted"] == "2026-12-13"
        assert calls == ["compile", "upload"]
        assert flashes[-3:] == [0, 0, 0]
        assert client.post(update).status_code == 409
        device_info = client.get("/api/v1/devices").json()["items"][0]
        assert not device_info["update_available"] and device_info["dimmable"]
        assert client.put(photos, json={"flash": 40}).status_code == 200
        assert not client.put(prefs, json={"forget": True}).json()["saved"]
        # The network also appears in Settings, which removes it completely.
        client.put("/api/v1/update-settings", json={"forget": True}).raise_for_status()
        assert not list((tmp_path / "device-keys").glob("*.wifi"))


def test_shared_update_settings_control_scheduler(tmp_path, monkeypatch):
    from backend.app import api
    from backend.app.builds import FIRMWARE_VERSION
    from backend.app.imaging import encode_jpeg

    instant = datetime(2026, 12, 13, 2, 2, tzinfo=UTC)
    monkeypatch.setattr(api, "datetime_now", lambda: instant)
    installed = "0.1.0-alpha.1"
    image = encode_jpeg(Image.new("RGB", (80, 64), "gray"))
    compiled_networks = []

    def snapshot(*args, flash=0):
        return native_camera.CameraFrame(image, installed, "abc")

    async def execute(self, root, *args, timeout):
        nonlocal installed
        if args[0] == "compile":
            compiled_networks.append(json.loads((root / "secrets.yaml").read_text()))
            (root / "firmware.factory.bin").write_bytes(b"factory")
            (root / "firmware.ota.bin").write_bytes(b"\xe9" + bytes(65536))
        else:
            installed = FIRMWARE_VERSION

    monkeypatch.setattr(native_camera, "probe", AsyncMock(return_value="abc"))
    monkeypatch.setattr(native_camera, "snapshot", snapshot)
    report = native_camera.CameraNetwork("new-name", None)
    monkeypatch.setattr(native_camera, "network", AsyncMock(return_value=report))
    monkeypatch.setattr(Builds, "execute", execute)
    settings = Settings(
        data_dir=tmp_path, api_token="secret", local_camera=True, worker_enabled=False
    )
    app = create_app(settings)
    app.state.builds.cli = "mock"
    headers = {"Authorization": "Bearer secret"}
    global_url = "/api/v1/update-settings"
    with TestClient(app, headers=headers) as client:
        device, _ = setup(client)
        prefs = device + "/updates"
        app.state.builds.identity(device.split("/")[-1], create=True)
        client.put(device + "/connection", json={"host": "192.168.10.4"}).raise_for_status()
        assert client.get(global_url, headers={"Authorization": ""}).status_code == 401
        assert client.get(global_url).json() == {
            "time": "03:00",
            "zone": "UTC",
            "saved": False,
            "ssid": None,
            "legacy_saved": 0,
        }
        assert client.put(prefs, json={"enabled": True}).status_code == 409
        client.put(
            prefs,
            json={"network": {"ssid": "previous", "password": "old-secret"}},
        ).raise_for_status()
        # The camera's own saved network is enough.
        assert client.put(prefs, json={"enabled": True}).json()["enabled"]
        assert not client.put(prefs, json={"enabled": False}).json()["enabled"]
        response = client.put(
            global_url,
            json={
                "time": "03:00",
                "zone": "Europe/Berlin",
                "network": {"ssid": "current", "password": "shared-secret"},
            },
        )
        response.raise_for_status()
        assert response.json()["saved"] and response.json()["ssid"] == "current"
        assert "shared-secret" not in response.text
        assert response.json()["legacy_saved"] == 1
        renamed = client.put(global_url, json={"network": {"ssid": "new-name"}})
        renamed.raise_for_status()
        assert renamed.json()["ssid"] == "new-name"
        assert "shared-secret" not in renamed.text
        assert {"device_id": "shared-updates", "ssid": "new-name"} in client.get(
            "/api/v1/wifi-networks"
        ).json()
        assert client.put(prefs, json={"enabled": True}).json()["enabled"]
        assert client.put(global_url, json={"time": "03:01"}).json()["zone"] == "Europe/Berlin"
        assert client.get(prefs).json()["time"] == "03:01"
        assert not compiled_networks
    settings.worker_enabled = True
    app = create_app(settings)
    app.state.builds.cli = "mock"
    with TestClient(app, headers=headers) as client:
        for _ in range(120):
            info = client.get(prefs).json()
            if info["result"] == "succeeded":
                break
            time.sleep(0.05)
        assert info["result"] == "succeeded" and info["attempted"] == "2026-12-13"
        assert len(compiled_networks) == 1
        assert compiled_networks[0]["wifi_ssid"] == "new-name"
        assert compiled_networks[0]["wifi_password"] == "shared-secret"
        response = client.put(global_url, json={"forget": True}).json()
        assert not response["saved"] and response["legacy_saved"] == 0
        assert not client.get(prefs).json()["enabled"]
        assert client.put(prefs, json={"enabled": True}).status_code == 409
        assert not client.put(prefs, json={"enabled": False}).json()["enabled"]
        assert not list((tmp_path / "device-keys").glob("*.wifi"))


def test_running_update_can_be_followed_and_keeps_photos_away(tmp_path, monkeypatch):
    from threading import Event

    from backend.app.imaging import encode_jpeg

    image = encode_jpeg(Image.new("RGB", (80, 64), "gray"))
    uploading, release = Event(), Event()

    async def execute(self, root, *args, timeout):
        if args[0] == "compile":
            (root / "firmware.factory.bin").write_bytes(b"factory")
            (root / "firmware.ota.bin").write_bytes(b"\xe9" + bytes(65536))
            return
        uploading.set()
        while not release.is_set():
            await asyncio.sleep(0.01)
        raise RuntimeError("Transfer failed")

    monkeypatch.setattr(native_camera, "probe", AsyncMock(return_value="abc"))
    monkeypatch.setattr(
        native_camera,
        "snapshot",
        lambda *args, flash=0: native_camera.CameraFrame(image, "0.1.0-alpha.1", "abc"),
    )
    monkeypatch.setattr(Builds, "execute", execute)
    settings = Settings(
        data_dir=tmp_path, api_token="secret", local_camera=True, worker_enabled=False
    )
    app = create_app(settings)
    app.state.builds.cli = "mock"
    headers = {"Authorization": "Bearer secret"}
    address = {"host": "192.168.10.4"}
    with TestClient(app, headers=headers) as client:
        device, meter = setup(client)
        prefs = device + "/updates"
        app.state.builds.identity(device.split("/")[-1], create=True)
        client.put(device + "/connection", json=address).raise_for_status()
        assert client.get(prefs).json()["progress"] is None
        client.post(
            device + "/firmware/update", json={"ssid": "test", "password": "secret-test"}
        ).raise_for_status()
        assert uploading.wait(5)
        info = client.get(prefs).json()
        assert info["result"] == "running" and info["progress"]["state"] == "uploading"
        assert client.put(device + "/connection", json=address).status_code == 409
        assert client.post(meter + "/capture").status_code == 409
        release.set()
        for _ in range(200):
            info = client.get(prefs).json()
            if info["result"] == "failed":
                break
            time.sleep(0.01)
        assert info["progress"]["message"].startswith("Update stopped during uploading.")
        client.put(device + "/connection", json=address).raise_for_status()
    # The reason is only kept in memory, the result is not.
    with TestClient(create_app(settings), headers=headers) as client:
        info = client.get(prefs).json()
        assert info["result"] == "failed" and info["progress"] is None


@pytest.mark.parametrize("conflicting", [False, True])
def test_update_settings_migrate_existing_preferences(tmp_path, conflicting):
    from backend.app.builds import Network
    from backend.app.updates import Credentials

    settings = Settings(data_dir=tmp_path, api_token="secret", worker_enabled=False)
    headers = {"Authorization": "Bearer secret"}
    app = create_app(settings)
    with TestClient(app, headers=headers) as client:
        first, _ = setup(client)
        second, _ = setup(client)
    first_id, second_id = first.split("/")[-1], second.split("/")[-1]
    credentials = Credentials(tmp_path / "device-keys")
    credentials.write(first_id, Network(ssid="Hall", password="old-secret"))
    credentials.write(
        second_id, Network(ssid="Garden" if conflicting else "Hall", password="old-secret")
    )
    db = sqlite3.connect(tmp_path / "meter.sqlite3")
    with db:
        db.execute("DROP TABLE update_settings")
        db.execute("DELETE FROM schema_migrations WHERE version=15")
        db.executemany(
            "INSERT INTO native_cameras VALUES(?,?,?,?,?)",
            [
                (first_id, "192.168.10.4", "first", "0.1.0", "2026-12-13T12:00:00Z"),
                (second_id, "192.168.10.5", "second", "0.1.0", "2026-12-13T12:00:00Z"),
            ],
        )
        db.executemany(
            "INSERT INTO update_plans(device_id,time,zone) VALUES(?,?,?)",
            [(first_id, "01:00", "Europe/Berlin"), (second_id, "01:00", "Europe/Berlin")],
        )
    db.close()
    with TestClient(create_app(settings), headers=headers) as client:
        response = client.get("/api/v1/update-settings").json()
        assert response == {
            "time": "01:00",
            "zone": "Europe/Berlin",
            # The cameras have to confirm their network first.
            "saved": False,
            "ssid": None,
            "legacy_saved": 2,
        }
        assert client.get(first + "/updates").json()["enabled"]
        assert client.get(second + "/updates").json()["enabled"]


def test_setup_assigns_names_and_reuses_opt_in_wifi(tmp_path, monkeypatch):
    app = create_app(Settings(data_dir=tmp_path, api_token="secret"))
    app.state.builds.cli = "test-compiler"
    network = {"ssid": "Camera Wi-Fi", "password": "test-private-wifi"}

    async def compile(self, root):
        data = json.loads((root / "secrets.yaml").read_text())
        assert data["wifi_password"] == network["password"]
        if "seeed_xiao_esp32s3" in (root / "camera.yaml").read_text():
            return b"\xe9" + bytes(65536)
        return bytes(4096) + b"\xe9" + bytes(65536)

    monkeypatch.setattr(Builds, "compile", compile)
    headers = {"Authorization": "Bearer secret"}
    with TestClient(app, headers=headers) as client:

        def create(board):
            response = client.post(
                "/api/v1/setup",
                json={
                    "language": "de",
                    "quantity": "water",
                    "device": {
                        "board": board,
                        "snapshot_url": "http://192.168.10.1/image.jpg"
                        if board == "external-camera"
                        else None,
                    },
                },
            )
            response.raise_for_status()
            return response.json()

        first = create("esp32cam-ai-thinker")
        second = create("xiao-esp32s3-sense")
        external = create("external-camera")
        assert [x["name"] for x in (first, second, external)] == [
            "Wasserzähler",
            "Wasserzähler 2",
            "Wasserzähler 3",
        ]
        first_id = first["device_id"]
        first_firmware = f"/api/v1/devices/{first_id}/firmware"
        second_firmware = f"/api/v1/devices/{second['device_id']}/firmware"
        external_firmware = f"/api/v1/devices/{external['device_id']}/firmware"
        assert client.get("/api/v1/wifi-networks", headers={"Authorization": ""}).status_code == 401
        assert client.get("/api/v1/wifi-networks").json() == []
        assert client.post(external_firmware, json=network).status_code == 409
        assert client.post(second_firmware, json={"device_id": first_id}).status_code == 409
        assert client.post(first_firmware + "?remember=true", json=network).status_code == 202
        assert wait_for(client, first_firmware, {"ready", "failed"})["state"] == "ready"
        options = client.get("/api/v1/wifi-networks")
        assert network["password"] not in options.text
        assert options.json() == [{"device_id": first_id, "ssid": "Camera Wi-Fi"}]
        assert client.post(second_firmware, json={"device_id": first_id}).status_code == 202
        status = wait_for(client, second_firmware, {"ready", "failed"})
        assert (status["state"], status["chip"], status["flash_mb"], status["image_header"]) == (
            "ready",
            "ESP32-S3",
            8,
            0,
        )
        assert len(client.get("/api/v1/wifi-networks").json()) == 1
        global_wifi = "/api/v1/update-settings"
        client.put(global_wifi, json={"network": network}).raise_for_status()
        assert client.get("/api/v1/wifi-networks").json() == [
            {"device_id": "shared-updates", "ssid": network["ssid"]}
        ]
        client.put(
            global_wifi, json={"network": {**network, "password": "other-test-key"}}
        ).raise_for_status()
        options = client.get("/api/v1/wifi-networks")
        assert options.json() == [
            {"device_id": "shared-updates", "ssid": network["ssid"]},
            {"device_id": first_id, "ssid": network["ssid"], "camera_name": first["name"]},
        ]
        assert network["password"] not in options.text and "other-test-key" not in options.text


@pytest.fixture
def wifi_cameras(tmp_path, monkeypatch):
    """Cameras that can be set up, connected and updated, with the Wi-Fi of each build."""
    from backend.app.imaging import encode_jpeg

    image = encode_jpeg(Image.new("RGB", (80, 64), "gray"))
    built = []

    async def execute(self, root, *args, timeout):
        if args[0] == "compile":
            built.append(json.loads((root / "secrets.yaml").read_text())["wifi_ssid"])
            (root / "firmware.factory.bin").write_bytes(bytes(4096) + b"\xe9" + bytes(65536))
            (root / "firmware.ota.bin").write_bytes(b"\xe9" + bytes(65536))
            return
        raise RuntimeError("Transfer failed")

    def snapshot(host, *args, **kwargs):
        return native_camera.CameraFrame(image, "0.1.0-alpha.1", host)

    monkeypatch.setattr(native_camera, "probe", AsyncMock(side_effect=lambda host, *args: host))
    monkeypatch.setattr(native_camera, "snapshot", snapshot)
    monkeypatch.setattr(Builds, "execute", execute)

    # What each camera reports about its Wi-Fi.
    reports = {}

    async def network(host, *args):
        return reports[host]

    monkeypatch.setattr(native_camera, "network", network)

    def start(worker_enabled=False):
        app = create_app(
            Settings(
                data_dir=tmp_path,
                api_token="secret",
                local_camera=True,
                worker_enabled=worker_enabled,
            )
        )
        app.state.builds.cli = "mock"
        return TestClient(app, headers={"Authorization": "Bearer secret"})

    def add(client, ssid, address, remember=True):
        device, _ = setup(client)
        query = "?remember=true" if remember else ""
        network = {"ssid": ssid, "password": "test-password"}
        client.post(device + "/firmware" + query, json=network).raise_for_status()
        assert wait_for(client, device + "/firmware", {"ready", "failed"})["state"] == "ready"
        if address:
            reports[address] = native_camera.CameraNetwork(ssid, datetime.now(UTC))
            client.put(device + "/connection", json={"host": address}).raise_for_status()
        return device

    def updated_with(client, device):
        built.clear()
        client.post(device + "/firmware/update").raise_for_status()
        status = wait_for(client, device + "/firmware", {"failed"})
        return built[0] if built else status["message"]

    start.reports = reports
    return start, add, updated_with


def shared_wifi(client):
    return client.get("/api/v1/update-settings").json()["ssid"]


def automatic(client, device):
    return client.get(device + "/updates").json()["enabled"]


def test_remembered_wifi_appears_in_settings_once_the_camera_is_connected(wifi_cameras):
    start, add, updated_with = wifi_cameras
    with start() as client:
        # A mistyped name must not become the network of all cameras.
        draft = add(client, "Typo", None)
        assert shared_wifi(client) is None and not automatic(client, draft)
        camera = add(client, "Home", "192.168.10.4")
        assert shared_wifi(client) == "Home" and automatic(client, camera)
        assert updated_with(client, camera) == "Home"

        # The network of Settings is already saved, so this camera needs no further choice.
        second = add(client, "Home", "192.168.10.5", remember=False)
        assert automatic(client, second)


def test_every_camera_keeps_its_own_network(wifi_cameras):
    start, add, updated_with = wifi_cameras
    with start() as client:
        unknown = add(client, "Garden", "192.168.10.4", remember=False)
        assert shared_wifi(client) is None
        add(client, "Home", "192.168.10.5")
        other = add(client, "Garage", "192.168.10.6")
        assert shared_wifi(client) == "Home"
        assert automatic(client, other) and updated_with(client, other) == "Garage"

        assert not client.get(unknown + "/updates").json()["saved"]
        assert not automatic(client, unknown)
        assert client.post(unknown + "/firmware/update").status_code == 409
        refused = client.put(unknown + "/updates", json={"enabled": True})
        assert refused.status_code == 409 and "password again" in refused.text

        # Settings apply to cameras whose network is not known, but only after a choice.
        network = {"ssid": "Home", "password": "test-password"}
        client.put("/api/v1/update-settings", json={"network": network}).raise_for_status()
        assert not automatic(client, unknown)
        assert client.put(unknown + "/updates", json={"enabled": True}).json()["enabled"]
        # The camera reports that it is still in its own network.
        assert "not sure which Wi-Fi" in updated_with(client, unknown)
        assert not automatic(client, unknown)
        assert updated_with(client, other) == "Garage"


def test_choice_against_automatic_updates_is_kept(wifi_cameras):
    start, add, _ = wifi_cameras
    with start() as client:
        camera = add(client, "Home", "192.168.10.4")
        assert not client.put(camera + "/updates", json={"enabled": False}).json()["enabled"]
    with start() as client:
        assert not automatic(client, camera)
        assert client.put(camera + "/updates", json={"enabled": True}).json()["enabled"]


@pytest.mark.parametrize("remember", [True, False])
def test_usb_installation_with_another_network_replaces_the_old_one(wifi_cameras, remember):
    start, add, updated_with = wifi_cameras
    with start() as client:
        camera = add(client, "Home", "192.168.10.4")
        client.post(
            camera + "/firmware",
            params={"remember": remember},
            json={"ssid": "Moved", "password": "test-password"},
        ).raise_for_status()
        wait_for(client, camera + "/firmware", {"ready"})
        start.reports["192.168.10.4"] = native_camera.CameraNetwork("Moved", datetime.now(UTC))
        # The app cannot know yet whether the firmware was installed.
        assert not automatic(client, camera)
        assert client.post(camera + "/firmware/update").status_code == 409
        client.put(camera + "/connection", json={"host": "192.168.10.4"}).raise_for_status()
        assert automatic(client, camera) is remember
        if remember:
            assert updated_with(client, camera) == "Moved"


@pytest.mark.parametrize("remember", [True, False])
def test_wireless_update_with_an_entered_network(wifi_cameras, monkeypatch, remember):
    start, add, _ = wifi_cameras
    version = "0.1.0-alpha.1"
    original = Builds.execute

    async def execute(self, root, *args, timeout):
        nonlocal version
        if args[0] == "compile":
            return await original(self, root, *args, timeout=timeout)
        version = FIRMWARE_VERSION

    image = native_camera.snapshot("address").jpeg
    monkeypatch.setattr(Builds, "execute", execute)
    monkeypatch.setattr(
        native_camera,
        "snapshot",
        lambda host, *args, **kwargs: native_camera.CameraFrame(image, version, host),
    )
    with start() as client:
        camera = add(client, "Home", "192.168.10.4", remember=False)
        assert not automatic(client, camera)
        client.post(
            camera + "/firmware/update",
            params={"remember": remember},
            json={"ssid": "Home", "password": "test-password"},
        ).raise_for_status()
        assert not automatic(client, camera)
        assert wait_for(client, camera + "/firmware", {"succeeded", "failed"}, 2000)["state"] == (
            "succeeded"
        )
        assert automatic(client, camera) is remember


def test_cameras_in_different_networks_update_by_themselves(wifi_cameras, monkeypatch):
    from backend.app import api

    start, add, _ = wifi_cameras
    with start() as client:
        cameras = [add(client, f"Wi-Fi {n}", f"192.168.10.{n + 10}") for n in range(3)]
        assert all(automatic(client, camera) for camera in cameras)
        unknown = add(client, "Other", "192.168.10.30", remember=False)
        off = add(client, "Off", "192.168.10.31")
        client.put(off + "/updates", json={"enabled": False}).raise_for_status()
    sent = {}

    async def run(self, device, network, current, target):
        sent[device["id"]] = network.ssid
        self.states[device["id"]] = current.model_copy(update={"state": "failed"})

    monkeypatch.setattr(Builds, "run", run)
    monkeypatch.setattr(api, "datetime_now", lambda: datetime(2026, 12, 13, 3, 2, tzinfo=UTC))
    with start(worker_enabled=True) as client:
        for _ in range(400):
            if len(sent) == 3:
                break
            time.sleep(0.05)
        time.sleep(1.5)
        assert sent == {
            camera.split("/")[-1]: f"Wi-Fi {number}" for number, camera in enumerate(cameras)
        }
        assert not automatic(client, unknown)


def earlier_version(tmp_path, manual=()):
    """Cameras kept their network, but nobody knew whether it was still the right one."""
    with sqlite3.connect(tmp_path / "meter.sqlite3") as db:
        db.execute("DROP TABLE camera_networks")
        db.execute("DROP TABLE automatic_updates_off")
        db.execute("UPDATE update_settings SET network_migrated=1")
        for device in manual:
            db.execute(
                "INSERT INTO update_plans(device_id,zone) VALUES(?,'UTC')",
                [device.split("/")[-1]],
            )


def wait_until(condition, seconds=8):
    end = time.monotonic() + seconds
    while not condition() and time.monotonic() < end:
        time.sleep(0.05)
    return condition()


def test_settings_of_an_earlier_version_are_taken_over(wifi_cameras, tmp_path):
    start, add, updated_with = wifi_cameras
    with start() as client:
        camera = add(client, "Home", "192.168.10.4")
        off = add(client, "Home", "192.168.10.5")
        add(client, "Typo", None)
    (tmp_path / "device-keys" / "shared-updates.wifi").unlink()
    earlier_version(tmp_path, manual=[off])
    with start() as client:
        assert wait_until(lambda: automatic(client, camera))
        assert shared_wifi(client) == "Home"
        assert updated_with(client, camera) == "Home"
        assert not automatic(client, off)
        client.put("/api/v1/update-settings", json={"forget": True}).raise_for_status()
        assert not automatic(client, camera)
    with start() as client:
        assert shared_wifi(client) is None


@pytest.mark.parametrize("ssid,days", [("Moved", 0), ("Home", 3), (None, 0)])
def test_camera_moved_with_an_earlier_version_is_not_updated_by_itself(
    wifi_cameras, tmp_path, ssid, days
):
    """Another name, a later USB installation or no report leaves the network uncertain."""
    start, add, updated_with = wifi_cameras
    with start() as client:
        camera = add(client, "Home", "192.168.10.4")
    (tmp_path / "device-keys" / "shared-updates.wifi").unlink()
    earlier_version(tmp_path)
    built = datetime.now(UTC) + timedelta(days=days)
    start.reports["192.168.10.4"] = native_camera.CameraNetwork(ssid, built)
    with start() as client:
        assert wait_until(
            lambda: "online" in client.get("/api/v1/devices/reachability").json().values()
        )
        assert not automatic(client, camera) and shared_wifi(client) is None
        assert "not sure which Wi-Fi" in updated_with(client, camera)
        # The next attempt asks for the details.
        assert not client.get(camera + "/updates").json()["saved"]


def test_connected_camera_confirms_the_network_of_another_one(wifi_cameras, tmp_path):
    start, add, updated_with = wifi_cameras
    with start() as client:
        add(client, "Home", "192.168.10.4")
        not_saved = add(client, "Home", "192.168.10.5", remember=False)
        elsewhere = add(client, "Garden", "192.168.10.6", remember=False)
    earlier_version(tmp_path)
    (tmp_path / "device-keys" / (not_saved.split("/")[-1] + ".wifi")).unlink()
    with start() as client:
        # Cameras are checked side by side. A later round uses what the first one confirmed.
        assert client.get("/api/v1/update-settings").json()["saved"]
        assert "not sure" in updated_with(client, elsewhere)
        assert updated_with(client, not_saved) == "Home"


def test_known_network_is_checked_again_before_an_update(wifi_cameras):
    start, add, updated_with = wifi_cameras
    with start() as client:
        camera = add(client, "Home", "192.168.10.4")
        # Some other tool gave the camera new firmware.
        start.reports["192.168.10.4"] = native_camera.CameraNetwork("Moved", None)
        assert "not sure which Wi-Fi" in updated_with(client, camera)
        assert not automatic(client, camera)


def test_supervisor_mqtt_is_optional_and_respects_explicit_broker(monkeypatch):
    import httpx

    for key in ("METER_MQTT_HOST", "METER_MQTT_PORT", "METER_MQTT_TLS"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("METER_HA_ADDON", "1")
    monkeypatch.setenv("SUPERVISOR_TOKEN", "test-token")
    calls = []

    def get(url, **kwargs):
        calls.append(url)
        assert kwargs["headers"] == {"Authorization": "Bearer test-token"}
        assert not kwargs["follow_redirects"] and not kwargs["trust_env"]
        return httpx.Response(
            200,
            json={"data": {"host": "mqtt-service", "port": 8883, "ssl": True, "protocol": "3.1"}},
            request=httpx.Request("GET", url),
        )

    monkeypatch.setattr(mqtt.httpx, "get", get)
    resolved = mqtt._settings()
    assert calls == ["http://supervisor/services/mqtt"]
    assert (resolved["host"], resolved["port"], resolved["tls"], resolved["protocol"]) == (
        "mqtt-service",
        8883,
        True,
        "3.1",
    )
    monkeypatch.setenv("METER_MQTT_HOST", "custom-broker")
    assert mqtt._settings()["host"] == "custom-broker"
    assert len(calls) == 1
    monkeypatch.delenv("METER_MQTT_HOST")
    monkeypatch.delenv("SUPERVISOR_TOKEN")
    assert not mqtt.configured()


def test_calendar_consumption_uses_local_days_and_months():
    from datetime import date, datetime
    from zoneinfo import ZoneInfo

    from backend.app.usage import calendar_boundaries, summarize

    zone = ZoneInfo("Europe/Berlin")
    spring = calendar_boundaries(date(2026, 3, 29), "day", zone)
    autumn = calendar_boundaries(date(2026, 10, 25), "day", zone)
    assert len(spring) == 24
    assert len(autumn) == 26
    year = calendar_boundaries(date(2024, 7, 4), "year", zone)
    assert len(year) == 13
    assert datetime.fromtimestamp(year[2], zone).date() == date(2024, 3, 1)
    data = summarize(
        [
            {"start": int(datetime(2024, *day, tzinfo=zone).timestamp()), "amount": amount}
            for day, amount in (((2, 29), "2"), ((3, 1), "1"), ((4, 2), "0"))
        ],
        year,
    )
    assert data.amount == "3"
    assert [bucket.amount for bucket in data.buckets[:4]] == [None, "2", "1", "0"]


def test_consumption_across_a_period_boundary_is_counted_once(tmp_path):
    from decimal import Decimal

    from backend.app import readings
    from backend.app.store import Store

    app = create_app(Settings(data_dir=tmp_path, api_token="secret", worker_enabled=False))
    with TestClient(app, headers={"Authorization": "Bearer secret"}) as client:
        _, meter = setup(client)
        store = Store(tmp_path / "meter.sqlite3")

        def record(at, value, reset=False):
            ident = meter.split("/")[-1]
            with store.db:
                event = readings.add(store, ident, value, "Manual reading", at, reset=reset)
                readings.count_usage(store, ident, event)

        def usage(period, on):
            query = {"period": period, "on": on, "zone": "Europe/Berlin"}
            response = client.get(meter + "/usage", params=query)
            response.raise_for_status()
            data = response.json()
            amounts = [Decimal(b["amount"]) for b in data["buckets"] if b["amount"] is not None]
            assert sum(amounts) == Decimal(data["amount"] or 0)
            return data

        # Stored in UTC, one hour behind the local time used for the periods.
        record("2024-12-30T12:00:00Z", "100.0000")
        record("2024-12-31T22:10:00Z", "100.4189")
        assert usage("day", "2025-01-01")["amount"] is None
        record("2025-01-01T00:36:00Z", "100.4273")
        record("2025-01-01T00:41:00Z", "100.4273")
        record("2025-01-01T04:05:00Z", "100.5000")

        day = usage("day", "2025-01-01")
        assert day["amount"] == "0.0811"
        assert {i: b["amount"] for i, b in enumerate(day["buckets"]) if b["amount"]} == {
            1: "0.0084",
            5: "0.0727",
        }
        # A long gap counts where it ends, in every view and only once.
        assert usage("day", "2024-12-30")["amount"] is None
        assert usage("day", "2024-12-31")["amount"] == "0.4189"
        assert usage("week", "2025-01-01")["amount"] == "0.5000"
        assert usage("month", "2024-12-01")["amount"] == "0.4189"
        assert usage("month", "2025-01-01")["amount"] == "0.0811"
        assert usage("year", "2024-01-01")["amount"] == "0.4189"
        assert usage("year", "2025-01-01")["amount"] == "0.0811"

        # A deliberate correction is no consumption, also right after midnight.
        record("2025-01-02T00:10:00Z", "250", reset=True)
        assert usage("day", "2025-01-02")["amount"] is None
        # A reading below the previous one is skipped across midnight as well.
        record("2025-01-03T00:10:00Z", "240")
        assert usage("day", "2025-01-03")["amount"] is None


def test_camera_reachability_checks_identity_and_configured_network(tmp_path, monkeypatch):
    from backend.app import api
    from backend.app.builds import hostname
    from backend.app.store import Store

    app = create_app(
        Settings(
            data_dir=tmp_path,
            api_token="secret",
            camera_networks=["192.168.10.0/24"],
            worker_enabled=False,
        )
    )
    store = Store(tmp_path / "meter.sqlite3")
    candidates = {}
    attempted = set()

    async def discover(name):
        return candidates.get(name, [])

    async def probe(host, key, name):
        attempted.add(host)
        assert host.startswith("192.168.10.")
        if host.endswith(".2"):
            raise native_camera.CameraUnavailable()
        if host.endswith(".3"):
            raise native_camera.CameraIdentityError()
        return name

    class Writer:
        def close(self):
            pass

    async def connect(host, port):
        assert port == 81 and host.startswith("192.168.10.")
        if host.endswith(".7"):
            raise OSError()
        return None, Writer()

    monkeypatch.setattr(native_camera, "probe", probe)
    monkeypatch.setattr(native_camera, "discover", discover)
    monkeypatch.setattr(asyncio, "open_connection", connect)
    monkeypatch.setattr(api, "CAMERA_REACHABILITY_INTERVAL", 0.05)
    path = "/api/v1/devices/reachability"
    try:
        with TestClient(app) as client:
            assert client.get(path).status_code == 401
            client.headers["Authorization"] = "Bearer secret"

            def create(suffix, mac=None, addresses=(), key=True):
                device, _ = setup(client)
                device_id = device.rsplit("/", 1)[-1]
                name = hostname(device_id)
                candidates[name] = addresses
                if key:
                    app.state.builds.identity(device_id, create=True)
                if suffix:
                    store.execute(
                        "INSERT INTO native_cameras VALUES(?,?,?,?,?)",
                        (device_id, suffix, mac or name, "1", "now"),
                    )
                return device_id

            def external(address):
                return client.post(
                    "/api/v1/devices",
                    json={
                        "name": "External",
                        "board": "external-camera",
                        "snapshot_url": f"http://{address}:81/jpeg",
                    },
                ).json()["id"]

            moved = create("192.168.10.2", addresses=["192.168.10.5"])
            expected = {
                moved: "online",
                create("192.168.10.1"): "online",
                create("192.168.10.2"): "offline",
                create("192.168.10.3"): "mismatch",
                create("192.168.10.4", mac="other-camera"): "mismatch",
                create("192.168.11.1"): "unknown",
                create(None, addresses=["bad-host", "192.168.11.2", "192.168.10.5"]): "online",
                create(None, key=False): "unknown",
                external("192.168.10.6"): "address_reachable",
                external("192.168.10.7"): "offline",
                external("192.168.11.8"): "unknown",
            }
            # Let the background monitor run without a request for reachability.
            deadline = time.monotonic() + 2
            while len(attempted) < 5 and time.monotonic() < deadline:
                time.sleep(0.01)
            while time.monotonic() < deadline:
                response = client.get(path)
                if response.json() == expected:
                    break
                time.sleep(0.01)
            assert response.headers["Cache-Control"] == "private, no-store"
            assert response.json() == expected
            assert client.get(f"/api/v1/devices/{moved}/discover").json() == {
                "host": "192.168.10.5"
            }
            assert (
                store.one("SELECT host FROM native_cameras WHERE device_id=?", (moved,))["host"]
                == "192.168.10.5"
            )
            assert attempted == {f"192.168.10.{index}" for index in range(1, 6)}
    finally:
        store.db.close()


def test_camera_reachability_retains_last_result_between_background_checks(tmp_path, monkeypatch):
    from threading import Event

    from backend.app import api

    app = create_app(
        Settings(
            data_dir=tmp_path,
            api_token="secret",
            camera_networks=["192.168.10.0/24"],
            worker_enabled=False,
        )
    )
    calls = []
    checking_again = Event()
    offline = Event()

    class Writer:
        def close(self):
            pass

    async def connect(host, port):
        calls.append(host)
        if len(calls) > 1:
            checking_again.set()
            while not offline.is_set():
                await asyncio.sleep(0.01)
            raise OSError()
        return None, Writer()

    monkeypatch.setattr(api, "CAMERA_REACHABILITY_INTERVAL", 0.1)
    monkeypatch.setattr(asyncio, "open_connection", connect)
    with TestClient(app) as client:
        client.headers["Authorization"] = "Bearer secret"
        device_id = client.post(
            "/api/v1/devices",
            json={
                "name": "External",
                "board": "external-camera",
                "snapshot_url": "http://192.168.10.1/jpeg",
            },
        ).json()["id"]
        path = "/api/v1/devices/reachability"
        assert checking_again.wait(2)
        for _ in range(5):
            assert client.get(path).json()[device_id] == "address_reachable"
        assert calls == ["192.168.10.1", "192.168.10.1"]
        offline.set()
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline:
            if client.get(path).json()[device_id] == "offline":
                break
            time.sleep(0.01)
        assert client.get(path).json()[device_id] == "offline"


def test_background_reachability_does_not_compete_with_photo_capture(tmp_path, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    from backend.app import api
    from backend.app.store import Store

    settings = Settings(
        data_dir=tmp_path,
        api_token="secret",
        worker_enabled=False,
        camera_networks=["192.168.10.0/24"],
    )
    app = create_app(settings)
    store = Store(tmp_path / "meter.sqlite3")
    image = io.BytesIO()
    Image.new("RGB", (80, 64), "gray").save(image, "JPEG")
    taking_photo = Event()
    release_photo = Event()
    slow_probe = Event()
    probes = []

    async def probe(host, key, name):
        probes.append(host)
        if len(probes) == 2:
            slow_probe.set()
            await asyncio.sleep(10)
        return "abc"

    def snapshot(*args, **kwargs):
        taking_photo.set()
        assert release_photo.wait(2)
        return native_camera.CameraFrame(image.getvalue(), "0.1.0-alpha.2", "abc")

    monkeypatch.setattr(api, "CAMERA_REACHABILITY_INTERVAL", 0.05)
    monkeypatch.setattr(native_camera, "probe", probe)
    monkeypatch.setattr(native_camera, "snapshot", snapshot)
    try:
        with TestClient(app, headers={"Authorization": "Bearer secret"}) as client:
            device, meter = setup(client)
            device_id = device.rsplit("/", 1)[-1]
            meter_id = meter.rsplit("/", 1)[-1]
            app.state.builds.identity(device_id, create=True)
            store.execute(
                "INSERT INTO native_cameras VALUES(?,?,?,?,?)",
                (device_id, "192.168.10.2", "abc", "0.1.0-alpha.2", "now"),
            )
            path = "/api/v1/devices/reachability"
            deadline = time.monotonic() + 2
            while time.monotonic() < deadline:
                if client.get(path).json()[device_id] == "online":
                    break
                time.sleep(0.01)
            assert client.get(path).json()[device_id] == "online"
            assert slow_probe.wait(1)
            with ThreadPoolExecutor(max_workers=1) as executor:
                photo = executor.submit(
                    client.post,
                    device + f"/meters/{meter_id}/test-photo",
                    json={"host": "192.168.10.2"},
                )
                try:
                    assert taking_photo.wait(1)
                    before = len(probes)
                    time.sleep(0.2)
                    assert len(probes) == before
                    assert client.get(path).json()[device_id] == "online"
                finally:
                    release_photo.set()
                assert photo.result(timeout=2).status_code == 201
            deadline = time.monotonic() + 2
            while len(probes) == before and time.monotonic() < deadline:
                time.sleep(0.01)
            assert len(probes) > before
    finally:
        store.close()


@pytest.mark.parametrize(
    "failure", [native_camera.CameraUnavailable, native_camera.PhotoDisconnected]
)
def test_manual_capture_retries_transient_connection_failure_before_photo(
    tmp_path, monkeypatch, failure
):
    settings = Settings(data_dir=tmp_path, api_token="secret", camera_networks=["192.168.10.0/24"])
    image = io.BytesIO()
    Image.new("RGB", (80, 64), "gray").save(image, "JPEG")
    calls = []

    def snapshot(*args, **kwargs):
        calls.append(args[0])
        if len(calls) == 2:
            raise failure()
        return native_camera.CameraFrame(image.getvalue(), "0.1.0-alpha.2", "abc")

    async def probe(host, key, name):
        return "abc"

    monkeypatch.setattr(native_camera, "snapshot", snapshot)
    monkeypatch.setattr(native_camera, "probe", probe)
    app = create_app(settings)
    with TestClient(app, headers={"Authorization": "Bearer secret"}) as client:
        device, meter = setup(client)
        app.state.builds.identity(device.rsplit("/", 1)[-1], create=True)
        client.put(device + "/connection", json={"host": "192.168.10.4"}).raise_for_status()
        job = client.post(meter + "/capture").json()
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            result = client.get("/api/v1/jobs/" + job["id"]).json()
            if result["state"] in {"failed", "succeeded"}:
                break
            time.sleep(0.02)
        assert result["state"] == "succeeded"
        assert len(calls) == 3


def test_autonomous_camera_receives_settings_and_imports_only_new_frames(tmp_path, monkeypatch):
    from datetime import UTC, datetime, timedelta

    from firmware.generator import AUTONOMOUS_CAPTURE_VERSION

    settings = Settings(data_dir=tmp_path, api_token="secret", camera_networks=["192.168.10.0/24"])
    image = io.BytesIO()
    Image.new("RGB", (80, 64), "gray").save(image, "JPEG")
    jpeg = image.getvalue()
    calls = []
    requests = []
    frame_id = "deadbeef-00000001"

    captured_at = datetime.now(UTC) + timedelta(seconds=2)

    def snapshot(*args, **kwargs):
        requests.append(args)
        return native_camera.CameraFrame(jpeg, AUTONOMOUS_CAPTURE_VERSION, "abc")

    async def latest(host, key, name, mac, parameters, known_id):
        calls.append((parameters, known_id))
        if not parameters["period"] or known_id == frame_id:
            return None
        return native_camera.CachedFrame(frame_id, captured_at, jpeg)

    def wait_until(condition):
        for _ in range(100):
            if condition():
                return
            time.sleep(0.02)
        raise AssertionError("Autonomous camera did not synchronize")

    monkeypatch.setattr(native_camera, "snapshot", snapshot)
    monkeypatch.setattr(native_camera, "latest_capture", latest)
    app = create_app(settings)
    with TestClient(app, headers={"Authorization": "Bearer secret"}) as client:
        device, meter = setup(client)
        app.state.builds.identity(device.split("/")[-1], create=True)
        client.put(device + "/connection", json={"host": "192.168.10.4"}).raise_for_status()
        client.put(
            device + "/photo-settings",
            json={"flash": 69, "exposure_mode": "manual", "exposure_value": 360},
        ).raise_for_status()
        client.patch(meter, json={"enabled": True, "interval_seconds": 300}).raise_for_status()
        wait_until(lambda: any(p["period"] == 300 and p["exposure"] == 360 for p, _ in calls))

        def photos():
            return client.get(meter + "/captures").json()["items"]

        wait_until(lambda: len(photos()) == 1)
        assert client.get("/api/v1/captures/" + photos()[0]["id"] + "/image").content == jpeg
        client.patch(meter, json={"interval_seconds": 60}).raise_for_status()
        wait_until(lambda: any(p["period"] == 60 and seen == frame_id for p, seen in calls))
        # A cached image older than the last imported photo must not enter history.
        frame_id = "deadbeef-00000002"
        captured_at -= timedelta(minutes=5)
        client.patch(meter, json={"interval_seconds": 120}).raise_for_status()
        wait_until(lambda: calls[-1][0]["period"] == 120)
        client.patch(meter, json={"interval_seconds": 180}).raise_for_status()
        wait_until(lambda: any(p["period"] == 180 and seen == frame_id for p, seen in calls))
        client.patch(meter, json={"enabled": False}).raise_for_status()
        wait_until(lambda: calls[-1][0]["period"] == 0)
        assert len(photos()) == 1
        assert len(requests) == 1  # Pairing only, then the server only polls the cache.


def test_status_check_does_not_displace_a_scheduled_photo(tmp_path, monkeypatch):
    import asyncio
    from datetime import UTC, datetime, timedelta

    from backend.app import api
    from firmware.generator import AUTONOMOUS_CAPTURE_VERSION

    image = io.BytesIO()
    Image.new("RGB", (80, 64), "gray").save(image, "JPEG")
    jpeg = image.getvalue()
    checking = []
    finish = []
    polls = []
    pending = []

    async def probe(*args):
        checking.append(True)
        while not finish:
            await asyncio.sleep(0.01)
        return "abc"

    async def latest(host, key, name, mac, parameters, known_id):
        polls.append(parameters)
        return pending.pop() if pending and parameters["period"] else None

    def snapshot(*args, **kwargs):
        return native_camera.CameraFrame(jpeg, AUTONOMOUS_CAPTURE_VERSION, "abc")

    def wait_until(condition):
        for _ in range(150):
            if condition():
                return
            time.sleep(0.02)
        raise AssertionError("Timed out")

    monkeypatch.setattr(api, "CAMERA_REACHABILITY_INTERVAL", 0.05)
    monkeypatch.setattr(native_camera, "probe", probe)
    monkeypatch.setattr(native_camera, "latest_capture", latest)
    monkeypatch.setattr(native_camera, "snapshot", snapshot)
    settings = Settings(data_dir=tmp_path, api_token="secret", camera_networks=["192.168.10.0/24"])
    app = create_app(settings)
    with TestClient(app, headers={"Authorization": "Bearer secret"}) as client:
        device, meter = setup(client)
        app.state.builds.identity(device.split("/")[-1], create=True)
        client.put(device + "/connection", json={"host": "192.168.10.4"}).raise_for_status()
        finish.append(True)
        client.patch(meter, json={"enabled": True, "interval_seconds": 300}).raise_for_status()
        wait_until(lambda: any(poll["period"] == 300 for poll in polls))

        def photos():
            return client.get(meter + "/captures").json()["items"]

        finish.clear()
        checking.clear()
        wait_until(lambda: checking)  # The status check now occupies the camera.
        before = len(polls)
        captured_at = datetime.now(UTC) + timedelta(seconds=2)
        pending.append(native_camera.CachedFrame("deadbeef-00000001", captured_at, jpeg))
        client.patch(meter, json={"interval_seconds": 600}).raise_for_status()
        time.sleep(0.2)
        assert len(polls) == before
        finish.append(True)
        wait_until(lambda: len(photos()) == 1)  # Not only after the next regular poll.


def test_unanswered_network_question_delays_neither_status_nor_photos(tmp_path, monkeypatch):
    from datetime import UTC, datetime, timedelta

    from backend.app import api
    from firmware.generator import AUTONOMOUS_CAPTURE_VERSION

    image = io.BytesIO()
    Image.new("RGB", (80, 64), "gray").save(image, "JPEG")
    jpeg = image.getvalue()
    asked = []
    given_up = []
    checks = []
    polls = []
    pending = []

    async def probe(*args):
        checks.append(True)
        return "abc"

    async def network(*args):
        asked.append(True)
        try:
            await asyncio.Event().wait()
        finally:
            given_up.append(True)

    async def latest(host, key, name, mac, parameters, known_id):
        polls.append(parameters)
        return pending.pop() if pending and parameters["period"] else None

    def snapshot(*args, **kwargs):
        return native_camera.CameraFrame(jpeg, AUTONOMOUS_CAPTURE_VERSION, "abc")

    def wait_until(condition):
        deadline = time.monotonic() + 3
        while not condition():
            assert time.monotonic() < deadline, "Timed out"
            time.sleep(0.01)

    def quiet():
        """The camera was checked several times without another question."""
        count, rounds = len(asked), len(checks)
        wait_until(lambda: len(checks) > rounds + 3)
        return len(asked) == len(given_up) == count

    monkeypatch.setattr(api, "CAMERA_REACHABILITY_INTERVAL", 0.05)
    monkeypatch.setattr(api, "CAMERA_COLLECTION_INTERVAL", 0.1)
    monkeypatch.setattr(api, "NETWORK_CHECK_TIMEOUT", 60)
    monkeypatch.setattr(native_camera, "probe", probe)
    monkeypatch.setattr(native_camera, "network", network)
    monkeypatch.setattr(native_camera, "latest_capture", latest)
    monkeypatch.setattr(native_camera, "snapshot", snapshot)
    settings = Settings(data_dir=tmp_path, api_token="secret", camera_networks=["192.168.10.0/24"])
    app = create_app(settings)
    with TestClient(app, headers={"Authorization": "Bearer secret"}) as client:
        device, meter = setup(client)
        device_id = device.split("/")[-1]
        app.state.builds.identity(device_id, create=True)
        client.put(device + "/connection", json={"host": "192.168.10.4"}).raise_for_status()
        wait_until(lambda: len(asked) > len(given_up))
        assert client.get("/api/v1/devices/reachability").json()[device_id] == "online"

        photo = device + f"/meters/{meter.split('/')[-1]}/test-photo"

        # A requested photo ends the question, which is then asked again.
        before = len(given_up)
        started = time.monotonic()
        client.post(photo, json={"host": "192.168.10.4"}).raise_for_status()
        assert time.monotonic() - started < 3
        assert len(given_up) > before

        # Without an answer, the question ends by itself and is not repeated right away.
        monkeypatch.setattr(api, "NETWORK_CHECK_TIMEOUT", 0.1)
        client.post(photo, json={"host": "192.168.10.4"}).raise_for_status()
        wait_until(quiet)

        # Scheduled photos still arrive.
        def photos():
            return len(client.get(meter + "/captures").json()["items"])

        known = photos()
        client.patch(meter, json={"enabled": True, "interval_seconds": 300}).raise_for_status()
        wait_until(lambda: any(poll["period"] == 300 for poll in polls))
        captured_at = datetime.now(UTC) + timedelta(seconds=2)
        pending.append(native_camera.CachedFrame("deadbeef-00000001", captured_at, jpeg))
        wait_until(lambda: photos() == known + 1)


@pytest.mark.parametrize(
    ("failure", "network", "expected", "warning"),
    [
        (TimeoutError(), None, "unknown", None),
        (RuntimeError("Broken"), None, "unknown", "Camera reachability check failed"),
        (None, "Broken", "online", "Camera network check failed"),
    ],
)
def test_failed_camera_checks_are_repeated(
    tmp_path, monkeypatch, caplog, failure, network, expected, warning
):
    from backend.app import api

    checks = []

    async def probe(*args):
        checks.append(True)
        if failure:
            raise failure
        return "abc"

    async def answer(*args):
        return network

    def snapshot(*args, **kwargs):
        return native_camera.CameraFrame(image.getvalue(), "0.1.0-alpha.2", "abc")

    image = io.BytesIO()
    Image.new("RGB", (80, 64), "gray").save(image, "JPEG")
    monkeypatch.setattr(api, "CAMERA_REACHABILITY_INTERVAL", 0.05)
    monkeypatch.setattr(native_camera, "probe", probe)
    monkeypatch.setattr(native_camera, "network", answer)
    monkeypatch.setattr(native_camera, "snapshot", snapshot)
    settings = Settings(data_dir=tmp_path, api_token="secret", camera_networks=["192.168.10.0/24"])
    app = create_app(settings)
    with TestClient(app, headers={"Authorization": "Bearer secret"}) as client:
        device, _ = setup(client)
        device_id = device.split("/")[-1]
        app.state.builds.identity(device_id, create=True)
        app.state.store.execute(
            "INSERT INTO native_cameras VALUES(?,?,?,?,?)",
            (device_id, "192.168.10.4", "abc", "0.1.0-alpha.2", "now"),
        )
        # The failure neither ends the checks nor keeps the camera occupied.
        deadline = time.monotonic() + 3
        while len(checks) < 4:
            assert time.monotonic() < deadline, "Timed out"
            time.sleep(0.01)
        assert client.get("/api/v1/devices/reachability").json()[device_id] == expected
    assert warning is None or warning in caplog.text


def test_scheduled_photo_is_collected_after_a_long_status_check(tmp_path, monkeypatch):
    import asyncio
    from datetime import UTC, datetime, timedelta

    from backend.app import api
    from firmware.generator import AUTONOMOUS_CAPTURE_VERSION

    image = io.BytesIO()
    Image.new("RGB", (80, 64), "gray").save(image, "JPEG")
    jpeg = image.getvalue()
    checking = []
    finish = [True]
    polls = []
    pending = []

    async def probe(*args):
        checking.append(True)
        while not finish:
            await asyncio.sleep(0.01)
        return "abc"

    async def latest(host, key, name, mac, parameters, known_id):
        polls.append(parameters)
        return pending.pop() if pending and parameters["period"] else None

    def snapshot(*args, **kwargs):
        return native_camera.CameraFrame(jpeg, AUTONOMOUS_CAPTURE_VERSION, "abc")

    def wait_until(condition):
        for _ in range(150):
            if condition():
                return
            time.sleep(0.02)
        raise AssertionError("Timed out")

    monkeypatch.setattr(api, "CAMERA_REACHABILITY_INTERVAL", 0.05)
    monkeypatch.setattr(api, "CAMERA_COLLECTION_INTERVAL", 0.1)
    monkeypatch.setattr(native_camera, "probe", probe)
    monkeypatch.setattr(native_camera, "latest_capture", latest)
    monkeypatch.setattr(native_camera, "snapshot", snapshot)
    settings = Settings(data_dir=tmp_path, api_token="secret", camera_networks=["192.168.10.0/24"])
    app = create_app(settings)
    with TestClient(app, headers={"Authorization": "Bearer secret"}) as client:
        device, meter = setup(client)
        app.state.builds.identity(device.split("/")[-1], create=True)
        client.put(device + "/connection", json={"host": "192.168.10.4"}).raise_for_status()
        client.patch(meter, json={"enabled": True, "interval_seconds": 300}).raise_for_status()
        wait_until(lambda: any(poll["period"] == 300 for poll in polls))

        finish.clear()
        checking.clear()
        wait_until(lambda: checking)  # The status check now occupies the camera.
        before = len(polls)
        captured_at = datetime.now(UTC) + timedelta(seconds=2)
        pending.append(native_camera.CachedFrame("deadbeef-00000001", captured_at, jpeg))
        time.sleep(1)  # Several rounds give up waiting in this time.
        assert len(polls) == before
        finish.append(True)
        wait_until(lambda: len(client.get(meter + "/captures").json()["items"]) == 1)


def test_manual_photo_does_not_displace_a_scheduled_reading(tmp_path, monkeypatch):
    from datetime import UTC, datetime, timedelta

    from firmware.generator import AUTONOMOUS_CAPTURE_VERSION

    image = io.BytesIO()
    Image.new("RGB", (80, 64), "gray").save(image, "JPEG")
    jpeg = image.getvalue()
    pending = []

    def snapshot(*args, **kwargs):
        return native_camera.CameraFrame(jpeg, AUTONOMOUS_CAPTURE_VERSION, "abc")

    async def latest(host, key, name, mac, parameters, known_id):
        return pending.pop() if pending and parameters["period"] else None

    monkeypatch.setattr(native_camera, "snapshot", snapshot)
    monkeypatch.setattr(native_camera, "latest_capture", latest)
    settings = Settings(data_dir=tmp_path, api_token="secret", camera_networks=["192.168.10.0/24"])
    app = create_app(settings)
    with TestClient(app, headers={"Authorization": "Bearer secret"}) as client:
        device, meter = setup(client)
        app.state.builds.identity(device.split("/")[-1], create=True)
        client.put(device + "/connection", json={"host": "192.168.10.4"}).raise_for_status()
        client.patch(meter, json={"enabled": True, "interval_seconds": 300}).raise_for_status()
        path = f"{device}/meters/{meter.rsplit('/', 1)[-1]}/test-photo"
        manual = client.post(path, json={"host": "192.168.10.4"}).json()["capture"]
        scheduled_at = datetime.now(UTC) - timedelta(seconds=10)
        frame = native_camera.CachedFrame("deadbeef-00000001", scheduled_at, jpeg)

        def import_frame():
            pending.append(frame)
            client.put(device + "/photo-settings", json={}).raise_for_status()
            for _ in range(100):
                if not pending:
                    break
                time.sleep(0.02)
            time.sleep(0.2)
            return len(client.get(meter + "/captures").json()["items"])

        # A confirmed reading from the newer photo makes the earlier one useless.
        with sqlite3.connect(tmp_path / "meter.sqlite3") as db:
            db.execute("UPDATE meters SET baseline_at=?", (manual["created_at"],))
        assert import_frame() == 1
        with sqlite3.connect(tmp_path / "meter.sqlite3") as db:
            db.execute("UPDATE meters SET baseline_at=NULL")
            db.execute("DELETE FROM autonomous_capture_state")
        assert import_frame() == 2
        current = client.get("/api/v1/meters").json()["items"][0]
        assert current["last_capture_id"] == manual["id"]  # The newest photo stays visible.


def test_missing_scheduled_photos_are_logged_and_shown(tmp_path, monkeypatch, caplog):
    from datetime import UTC, datetime, timedelta

    from backend.app import api
    from firmware.generator import AUTONOMOUS_CAPTURE_VERSION

    image = io.BytesIO()
    Image.new("RGB", (80, 64), "gray").save(image, "JPEG")
    jpeg = image.getvalue()
    offset = timedelta()
    answer = None
    polls = []
    monkeypatch.setattr(api, "datetime_now", lambda: datetime.now(UTC) + offset)

    def snapshot(*args, **kwargs):
        return native_camera.CameraFrame(jpeg, AUTONOMOUS_CAPTURE_VERSION, "abc")

    async def latest(host, key, name, mac, parameters, known_id):
        polls.append(parameters)
        return answer if parameters["period"] else None

    monkeypatch.setattr(native_camera, "snapshot", snapshot)
    monkeypatch.setattr(native_camera, "latest_capture", latest)
    settings = Settings(data_dir=tmp_path, api_token="secret", camera_networks=["192.168.10.0/24"])
    app = create_app(settings)
    with TestClient(app, headers={"Authorization": "Bearer secret"}) as client:
        device, meter = setup(client)
        app.state.builds.identity(device.split("/")[-1], create=True)
        client.put(device + "/connection", json={"host": "192.168.10.4"}).raise_for_status()
        client.patch(meter, json={"enabled": True, "interval_seconds": 300}).raise_for_status()

        def overdue():
            return client.get("/api/v1/meters").json()["items"][0]["photo_overdue"]

        def poll():
            # A camera change starts the next poll right away.
            before = len(polls)
            client.put(device + "/photo-settings", json={}).raise_for_status()
            for _ in range(100):
                if len(polls) > before:
                    break
                time.sleep(0.02)
            time.sleep(0.1)

        def logged(text):
            return [r.getMessage() for r in caplog.records if text in r.getMessage()]

        poll()
        offset = timedelta(seconds=380)  # The next photo may still be on its way.
        poll()
        assert not overdue()

        offset = timedelta(seconds=400)
        poll()
        assert overdue()
        poll()
        assert len(logged("No scheduled photo for")) == 1  # Not repeated on every poll.

        answer = native_camera.CachedFrame("deadbeef-00000001", datetime.now(UTC) + offset, jpeg)
        poll()
        assert not overdue()
        assert len(logged("arrive again")) == 1

        answer = None
        offset = timedelta(seconds=900)
        poll()
        assert overdue()
        client.patch(meter, json={"enabled": False}).raise_for_status()
        assert not overdue()
        poll()
        client.patch(meter, json={"enabled": True}).raise_for_status()
        poll()
        assert not overdue()  # The wait starts again when automatic reading is turned on.


def test_manual_photo_interrupts_slow_autonomous_download(tmp_path, monkeypatch):
    from threading import Event

    from firmware.generator import AUTONOMOUS_CAPTURE_VERSION

    downloading = Event()
    cancelled = Event()
    image = io.BytesIO()
    Image.new("RGB", (80, 64), "gray").save(image, "JPEG")
    frame = native_camera.CameraFrame(image.getvalue(), AUTONOMOUS_CAPTURE_VERSION, "abc")
    monkeypatch.setattr(native_camera, "snapshot", lambda *args, **kwargs: frame)
    monkeypatch.setattr(native_camera, "probe", AsyncMock(return_value="abc"))

    async def latest(host, key, name, mac, parameters, known_id):
        if parameters["period"]:
            downloading.set()
            try:
                await asyncio.sleep(90)
            finally:
                cancelled.set()

    monkeypatch.setattr(native_camera, "latest_capture", latest)
    settings = Settings(data_dir=tmp_path, api_token="secret", camera_networks=["192.168.10.0/24"])
    with TestClient(create_app(settings), headers={"Authorization": "Bearer secret"}) as client:
        device, meter = setup(client)
        client.app.state.builds.identity(device.rsplit("/", 1)[-1], create=True)
        client.put(device + "/connection", json={"host": "192.168.10.4"}).raise_for_status()
        client.patch(meter, json={"enabled": True, "interval_seconds": 300}).raise_for_status()
        assert downloading.wait(2)
        job = client.post(meter + "/capture").json()
        assert cancelled.wait(2)
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline:
            result = client.get("/api/v1/jobs/" + job["id"]).json()
            if result["state"] == "succeeded":
                break
            time.sleep(0.02)
        assert result["state"] == "succeeded"
        photo = client.get("/api/v1/captures/" + result["capture_id"] + "/image")
        assert photo.content == image.getvalue()


def test_waiting_photo_goes_before_the_next_autonomous_download(tmp_path, monkeypatch):
    from threading import Event, Lock

    from firmware.generator import AUTONOMOUS_CAPTURE_VERSION

    class SlowLock:
        """Take a while to notice that the camera is free, like a busy server."""

        def __init__(self):
            self.lock = Lock()
            self.release = self.lock.release

        def acquire(self, blocking=True):
            return self.lock.acquire(blocking=blocking)

        def __enter__(self):
            while not self.lock.acquire(blocking=False):
                time.sleep(0.5)

        def __exit__(self, *args):
            self.lock.release()

    downloading, cancelled = Event(), Event()
    image = io.BytesIO()
    Image.new("RGB", (80, 64), "gray").save(image, "JPEG")
    frame = native_camera.CameraFrame(image.getvalue(), AUTONOMOUS_CAPTURE_VERSION, "abc")
    order = []

    def snapshot(*args, **kwargs):
        order.append("photo")
        return frame

    async def latest(host, key, name, mac, parameters, known_id):
        if parameters["period"]:
            order.append("download")
            downloading.set()
            try:
                await asyncio.sleep(90)
            finally:
                cancelled.set()

    monkeypatch.setattr("backend.app.api.Lock", SlowLock)
    monkeypatch.setattr(native_camera, "snapshot", snapshot)
    monkeypatch.setattr(native_camera, "probe", AsyncMock(return_value="abc"))
    monkeypatch.setattr(native_camera, "latest_capture", latest)
    settings = Settings(data_dir=tmp_path, api_token="secret", camera_networks=["192.168.10.0/24"])
    with TestClient(create_app(settings), headers={"Authorization": "Bearer secret"}) as client:
        device, meter = setup(client)
        client.app.state.builds.identity(device.rsplit("/", 1)[-1], create=True)
        client.put(device + "/connection", json={"host": "192.168.10.4"}).raise_for_status()
        client.patch(meter, json={"enabled": True, "interval_seconds": 300}).raise_for_status()
        assert downloading.wait(2)
        order.clear()
        job = client.post(meter + "/capture").json()
        assert cancelled.wait(2)
        # Changed settings ask for the next download while the photo is still waiting.
        client.patch(meter, json={"interval_seconds": 600}).raise_for_status()
        result = wait_for(client, "/api/v1/jobs/" + job["id"], {"succeeded", "failed"})
        assert result["state"] == "succeeded"
        assert order[0] == "photo"
        # Automatic downloads continue once the photo is done.
        deadline = time.monotonic() + 3
        while "download" not in order and time.monotonic() < deadline:
            time.sleep(0.02)
        assert "download" in order


def test_first_photos_find_usable_light_and_keep_later_choices(tmp_path, monkeypatch):
    from backend.app.builds import FIRMWARE_VERSION
    from backend.app.imaging import encode_jpeg

    detail = Image.radial_gradient("L").resize((160, 128)).convert("RGB")
    glare = detail.copy()
    glare.paste("white", (0, 0, 160, 60))
    requests = []
    dark = failing = False

    def snapshot(*args, flash=0, parameters=None, expected_mac=None):
        if parameters is None:
            return native_camera.CameraFrame(encode_jpeg(detail), FIRMWARE_VERSION, "abc")
        requests.append((flash, parameters["compensation"]))
        if failing and len(requests) > 1:
            raise native_camera.PhotoTimeout("No photo")
        if dark:
            bright = parameters["compensation"] == 2
            image = detail if bright else Image.new("RGB", detail.size, (8, 8, 8))
        else:
            image = glare if flash > 20 else detail
        return native_camera.CameraFrame(encode_jpeg(image), FIRMWARE_VERSION, "abc")

    monkeypatch.setattr(native_camera, "probe", AsyncMock(return_value="abc"))
    monkeypatch.setattr(native_camera, "snapshot", snapshot)
    app = create_app(Settings(data_dir=tmp_path, api_token="secret", local_camera=True))
    headers = {"Authorization": "Bearer secret"}
    with TestClient(app, headers=headers) as client:
        device, meter = setup(client)
        photos = device + "/photo-settings"
        app.state.builds.identity(device.split("/")[-1], create=True)
        client.put(device + "/connection", json={"host": "192.168.10.4"}).raise_for_status()
        initial = client.get(photos).json()

        def photo():
            requests.clear()
            job = client.post(meter + "/capture").json()
            for _ in range(200):
                job = client.get("/api/v1/jobs/" + job["id"]).json()
                if job["state"] in {"succeeded", "failed"}:
                    break
                time.sleep(0.02)
            assert job["state"] == "succeeded"
            return list(requests)

        # Strong reflections: dim the light step by step and remember the result.
        assert photo() == [(100, 0), (40, 0), (16, 0)]
        assert client.get(photos).json()["flash"] == 16
        assert photo() == [(16, 0)]

        # Settings chosen by a person stay as they are.
        client.put(photos, json={**initial, "flash": 80}).raise_for_status()
        assert photo() == [(80, 0)]
        assert client.get(photos).json()["flash"] == 80

        # A lost connection during the correction keeps the first photo and the settings.
        client.put(photos, json=initial).raise_for_status()
        failing = True
        assert photo() == [(100, 0), (40, 0)]
        assert client.get(photos).json() == initial
        failing = False

        # The brighter photo shows no meter either, so other light is tried but not kept.
        dark = True
        assert photo() == [(100, 0), (100, 2), (40, 2)]
        assert client.get(photos).json()["exposure_compensation"] == 2


def test_trial_photos_show_other_settings_without_saving_anything(tmp_path, monkeypatch):
    from backend.app.builds import FIRMWARE_VERSION
    from backend.app.imaging import decode_jpeg, encode_jpeg

    requests = []
    failures: list[Exception] = []

    def snapshot(*args, flash=0, parameters=None, expected_mac=None):
        if parameters is not None:
            requests.append(parameters["flash_percent"])
            if failures:
                raise failures.pop(0)
        image = Image.new("RGB", (160, 120), (flash, flash, flash))
        return native_camera.CameraFrame(encode_jpeg(image), FIRMWARE_VERSION, "abc")

    monkeypatch.setattr(native_camera, "probe", AsyncMock(return_value="abc"))
    monkeypatch.setattr(native_camera, "snapshot", snapshot)
    app = create_app(Settings(data_dir=tmp_path, api_token="secret", local_camera=True))
    with TestClient(app, headers={"Authorization": "Bearer secret"}) as client:
        device, meter = setup(client)
        trial = device + "/trial-photo"
        saved = client.get(device + "/photo-settings").json()
        assert client.post(trial, json={**saved, "flash": 60}).status_code == 409
        app.state.builds.identity(device.split("/")[-1], create=True)
        client.put(device + "/connection", json={"host": "192.168.10.4"}).raise_for_status()
        saved = client.get(device + "/photo-settings").json()

        photo = client.post(trial, json={**saved, "flash": 60}, params={"rotation": 90})
        image = decode_jpeg(photo.content)
        assert image.size == (120, 160)
        assert abs(image.getpixel((60, 80))[0] - 60) < 3
        # Brightness is applied on the server, so the same photo can be used again.
        photo = client.post(trial, json={**saved, "flash": 60, "brightness": 200})
        assert abs(decode_jpeg(photo.content).getpixel((60, 60))[0] - 120) < 3
        assert requests == [60]
        # Somebody who asks for a new photo gets one.
        client.post(trial, json={**saved, "flash": 60}, params={"fresh": True}).raise_for_status()
        assert requests == [60, 60]
        requests.clear()

        # A brief interruption is retried, a missing photo is reported.
        failures.append(native_camera.CameraUnavailable("Away"))
        assert client.post(trial, json={**saved, "flash": 30}).status_code == 200
        failures.append(native_camera.PhotoTimeout("No photo"))
        failed = client.post(trial, json={**saved, "flash": 20})
        assert failed.status_code == 502
        assert failed.json()["error"]["code"] == "photo_timeout"
        assert requests == [30, 30, 20]

        assert client.get(device + "/photo-settings").json() == saved
        assert client.get(meter + "/captures").json()["items"] == []


def test_current_photo_is_exactly_what_the_camera_sends(tmp_path, monkeypatch):
    from backend.app.builds import FIRMWARE_VERSION
    from backend.app.imaging import encode_jpeg

    sent = encode_jpeg(Image.new("RGB", (160, 120), (60, 70, 80)))
    lights = []
    failures: list[Exception] = []

    def snapshot(*args, flash=0, parameters=None, expected_mac=None):
        if parameters is not None:
            lights.append(parameters["flash_percent"])
            if failures:
                raise failures.pop(0)
        return native_camera.CameraFrame(sent, FIRMWARE_VERSION, "abc")

    monkeypatch.setattr(native_camera, "probe", AsyncMock(return_value="abc"))
    monkeypatch.setattr(native_camera, "snapshot", snapshot)
    app = create_app(Settings(data_dir=tmp_path, api_token="secret", local_camera=True))
    with TestClient(app, headers={"Authorization": "Bearer secret"}) as client:
        device, meter = setup(client)
        current = device + "/current-photo"
        assert client.post(current).status_code == 409
        app.state.builds.identity(device.split("/")[-1], create=True)
        client.put(device + "/connection", json={"host": "192.168.10.4"}).raise_for_status()
        saved = client.get(device + "/photo-settings").json()
        saved |= {"flash": 60, "brightness": 200, "sharpness": 300}
        client.put(device + "/photo-settings", json=saved).raise_for_status()

        assert client.post(current).content == sent
        # Another light is only tried.
        assert client.post(current, params={"flash": 90}).content == sent
        assert lights == [60, 90]
        assert client.post(current, params={"flash": 101}).status_code == 422
        failures.append(native_camera.CameraUnavailable("Away"))
        assert client.post(current).content == sent
        failures.append(native_camera.PhotoTimeout("No photo"))
        failed = client.post(current)
        assert failed.status_code == 502
        assert failed.json()["error"]["code"] == "photo_timeout"

        assert client.get(device + "/photo-settings").json() == saved
        assert client.get(meter + "/captures").json()["items"] == []


def test_first_photo_tries_other_light_until_the_meter_is_found(tmp_path, monkeypatch):
    from backend.app.builds import FIRMWARE_VERSION
    from backend.app.imaging import encode_jpeg
    from tests.test_layout import camera_photo, meter_face

    readable = camera_photo(meter_face())
    blank = Image.new("RGB", readable.size, (120, 120, 120))
    requests = []

    def snapshot(*args, flash=0, parameters=None, expected_mac=None):
        if parameters is not None:
            requests.append(flash)
        image = readable if flash < 100 else blank
        return native_camera.CameraFrame(encode_jpeg(image), FIRMWARE_VERSION, "abc")

    monkeypatch.setattr(native_camera, "probe", AsyncMock(return_value="abc"))
    monkeypatch.setattr(native_camera, "snapshot", snapshot)
    app = create_app(Settings(data_dir=tmp_path, api_token="secret", local_camera=True))
    with TestClient(app, headers={"Authorization": "Bearer secret"}) as client:
        device, meter = setup(client)
        app.state.builds.identity(device.split("/")[-1], create=True)
        client.put(device + "/connection", json={"host": "192.168.10.4"}).raise_for_status()
        job = client.post(meter + "/capture").json()
        result = wait_for(client, "/api/v1/jobs/" + job["id"], {"succeeded", "failed"}, 3000)
        assert result["state"] == "succeeded"
        assert requests == [100, 40]
        assert client.get(device + "/photo-settings").json()["flash"] == 40


def test_unclear_digits_are_read_again_after_a_slightly_different_turn(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from backend.app import api as backend_api
    from backend.app.imaging import encode_jpeg
    from tests.test_layout import camera_photo, meter_face

    turns = []
    turn = backend_api.orient

    def orient(image, rotation, *flips):
        turns.append(rotation)
        return turn(image, rotation, *flips)

    def analyze(frame):
        return SimpleNamespace(regions=[SimpleNamespace(digit=5 if turns[-1] == -1 else None)])

    monkeypatch.setattr(backend_api, "orient", orient)
    monkeypatch.setattr(backend_api, "analyze", analyze)
    app = create_app(Settings(data_dir=tmp_path, api_token="secret", worker_enabled=False))
    with TestClient(app, headers={"Authorization": "Bearer secret"}) as client:
        _, meter = setup(client)
        meter_id = meter.rsplit("/", 1)[-1]
        photo = camera_photo(meter_face())
        capture = app.state.save_photo(meter_id, encode_jpeg(photo), photo, "snapshot")
        body = {"capture_id": capture["id"]}
        result = client.post(meter + "/area-suggestions?auto_orient=true", json=body).json()
        assert result["orientation"]["rotation"] == -1
        assert result["regions"]
        # A turn chosen by a person is never changed.
        result = client.post(meter + "/area-suggestions", json=body).json()
        assert "orientation" not in result


def test_light_is_only_saved_while_the_meter_stays_readable(tmp_path, monkeypatch):
    from backend.app.builds import FIRMWARE_VERSION
    from backend.app.imaging import encode_jpeg
    from tests.test_layout import camera_photo, meter_face

    readable = camera_photo(meter_face())
    dark = Image.new("RGB", readable.size, (4, 4, 6))

    def snapshot(*args, flash=0, parameters=None, expected_mac=None):
        image = dark if flash < 30 else readable
        return native_camera.CameraFrame(encode_jpeg(image), FIRMWARE_VERSION, "abc")

    monkeypatch.setattr(native_camera, "probe", AsyncMock(return_value="abc"))
    monkeypatch.setattr(native_camera, "snapshot", snapshot)
    app = create_app(Settings(data_dir=tmp_path, api_token="secret", local_camera=True))
    with TestClient(app, headers={"Authorization": "Bearer secret"}) as client:
        device, meter = setup(client)
        app.state.builds.identity(device.split("/")[-1], create=True)
        client.put(device + "/connection", json={"host": "192.168.10.4"}).raise_for_status()
        job = client.post(meter + "/capture").json()
        done = wait_for(client, "/api/v1/jobs/" + job["id"], {"succeeded", "failed"}, 3000)
        capture = done["capture_id"]
        found = client.post(meter + "/area-suggestions", json={"capture_id": capture}).json()
        assert found["readable"]
        regions = found["regions"]
        photos = device + "/photo-settings"
        first = client.get(photos).json()

        def trial(ident, flash):
            settings = {**first, "flash": flash}
            path = device + "/trial-photo"
            client.post(path, json=settings, params={"trial_id": ident}).raise_for_status()

        def save(ident, **more):
            body = {
                "expected_revision": 0,
                "reference_capture_id": capture,
                "regions": regions,
                "trial_id": ident,
                "accepted_unclear": [],
                **more,
            }
            return client.post(meter + "/profiles", json=body)

        # A light without a readable meter is rejected, whatever the page sends.
        trial("dark", 10)
        rejected = save("dark", accepted_unclear=[region["id"] for region in regions])
        assert rejected.status_code == 422
        assert rejected.json()["error"]["code"] == "meter_unreadable"
        lost = {"capture_id": capture, "trial_id": "dark"}
        assert not client.post(meter + "/area-suggestions", json=lost).json()["readable"]
        assert client.get(photos).json() == first
        assert client.get(meter + "/profile").status_code == 404

        # Only the latest trial photo counts.
        trial("bright", 60)
        outdated = save("dark")
        assert outdated.status_code == 409
        assert outdated.json()["error"]["code"] == "trial_outdated"

        # Areas, orientation and light are saved together with the photo that was checked.
        assert save("bright").status_code == 201
        assert client.get(photos).json()["flash"] == 60
        reference = client.get(meter + "/profile").json()["reference_capture_id"]
        assert reference != capture

        # Later on the light can be changed alone, under the same condition.
        def save_light(ident, areas=regions):
            body = {"capture_id": reference, "regions": areas, "trial_id": ident}
            return client.put(meter + "/photo-settings", json=body)

        trial("dark", 10)
        assert save_light("dark").status_code == 422
        trial("other", 50)
        assert save_light("other", []).status_code == 422
        assert save_light("other").status_code == 200
        assert client.get(photos).json()["flash"] == 50
