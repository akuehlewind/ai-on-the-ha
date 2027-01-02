import base64
import sys
import types

import pytest
from aioesphomeapi.core import InvalidEncryptionKeyAPIError

from backend.app import native_camera

KEY = base64.b64encode(b"k" * 32).decode()


class FakeClient:
    def __init__(self, host, port, *, noise_psk, client_info, provide_time):
        assert provide_time is False
        self.host = host
        self.port = port
        self.psk = noise_psk
        self.callback = None
        self.disconnected = False
        self.name = "camera-node"
        self.version = "0.1.0-alpha.2"

    async def connect(self, *, login):
        assert login is True

    async def device_info(self):
        return types.SimpleNamespace(
            name=self.name,
            project_name="local.meter-camera",
            project_version=self.version,
            mac_address="test-mac",
        )

    def add_connection_closed_callback(self, callback):
        self.connection_closed = callback
        return lambda: setattr(self, "connection_closed", None)

    def subscribe_states(self, callback):
        self.callback = callback

    def _get_connection(self):
        return self

    def add_message_callback(self, callback, message_types):
        self.camera_chunk_callback = callback

    def request_single_image(self):
        self.callback(CameraState(b"jpeg data"))

    async def disconnect(self, *, force):
        assert force
        self.disconnected = True


class CameraState:
    def __init__(self, data):
        self.data = data


def install_fake(monkeypatch, *, device_name="camera-node", version="0.1.0-alpha.2"):
    instances = []

    def make_client(*args, **kwargs):
        client = FakeClient(*args, **kwargs)
        client.name = device_name
        client.version = version
        instances.append(client)
        return client

    module = types.ModuleType("aioesphomeapi")
    module.APIClient = make_client
    module.CameraState = CameraState
    monkeypatch.setitem(sys.modules, "aioesphomeapi", module)
    return instances


@pytest.mark.parametrize(
    "lines,ssid",
    [
        (["\x1b[0;35m[C][wifi:1473]:   SSID: \x1b[8m'Home'\x1b[28m\n  BSSID: 1\x1b[0m"], "Home"),
        (["[C][wifi:1404]:   SSID: \x1b[5m'It's: a 'Café''\x1b[6m\n"], "It's: a 'Café'"),
        (["[C][wifi:1139]: Setting up AP:\n  AP SSID: 'camera-fallback'"], None),
        (["[C][wifi:1473]:   SSID: ''"], None),
        ([], None),
    ],
)
def test_network_reads_the_wifi_name_and_build_time(monkeypatch, lines, ssid):
    import asyncio
    from datetime import UTC, datetime

    clients = install_fake(monkeypatch)
    sys.modules["aioesphomeapi"].LogLevel = types.SimpleNamespace(LOG_LEVEL_CONFIG=4)
    monkeypatch.setattr(native_camera, "NETWORK_REPORT_TIMEOUT", 0.01)
    info = FakeClient.device_info

    async def device_info(self):
        result = await info(self)
        result.compilation_time = "2026-12-13 04:00:00 +0200" if ssid else "unknown"
        return result

    def subscribe_logs(self, callback, *, log_level, dump_config):
        assert log_level == 4 and dump_config
        for line in lines:
            callback(types.SimpleNamespace(message=line.encode()))

    monkeypatch.setattr(FakeClient, "device_info", device_info)
    monkeypatch.setattr(FakeClient, "subscribe_logs", subscribe_logs, raising=False)
    seen = asyncio.run(native_camera.network("192.0.2.10", KEY, "camera-node"))
    assert seen.ssid == ssid
    assert seen.built == (datetime(2026, 12, 13, 2, tzinfo=UTC) if ssid else None)
    assert clients[0].disconnected


def test_snapshot_requests_one_image_and_disconnects(monkeypatch):
    clients = install_fake(monkeypatch)
    assert native_camera.snapshot("192.0.2.10", KEY, "camera-node").jpeg == b"jpeg data"
    assert clients[0].psk == KEY
    assert clients[0].disconnected


def test_reports_connection_failure_before_trying_to_turn_on_light(monkeypatch):
    clients = install_fake(monkeypatch)

    async def unreachable(self, *, login):
        raise TimeoutError()

    monkeypatch.setattr(FakeClient, "connect", unreachable)
    with pytest.raises(native_camera.CameraUnavailable, match="encrypted"):
        native_camera.snapshot("192.0.2.10", KEY, "camera-node", 40)
    assert clients[0].disconnected


@pytest.mark.parametrize(
    ("reported_name", "expected_error"),
    [
        ("old-setup", native_camera.CameraIdentityError),
        ("camera-node", native_camera.CameraAuthenticationError),
    ],
)
def test_snapshot_distinguishes_wrong_setup_and_key(monkeypatch, reported_name, expected_error):
    clients = install_fake(monkeypatch)

    async def rejected(self, *, login):
        raise InvalidEncryptionKeyAPIError(received_name=reported_name)

    monkeypatch.setattr(FakeClient, "connect", rejected)
    with pytest.raises(expected_error):
        native_camera.snapshot("192.0.2.10", KEY, "camera-node")
    assert clients[0].disconnected


def test_snapshot_rejects_wrong_device_name_and_disconnects(monkeypatch):
    clients = install_fake(monkeypatch, device_name="other")
    with pytest.raises(native_camera.CameraError, match="name"):
        native_camera.snapshot("192.0.2.10", KEY, "camera-node")
    assert clients[0].disconnected


def test_snapshot_rejects_oversized_camera_response(monkeypatch):
    clients = install_fake(monkeypatch)

    def oversized(self):
        self.callback(CameraState(b"x" * (8 * 1024 * 1024 + 1)))

    monkeypatch.setattr(FakeClient, "request_single_image", oversized)
    with pytest.raises(native_camera.CameraError, match="8 MiB"):
        native_camera.snapshot("192.0.2.10", KEY, "camera-node")
    assert clients[0].disconnected


def test_snapshot_rejects_invalid_key_before_connecting(monkeypatch):
    with pytest.raises(native_camera.CameraError, match="encryption key"):
        native_camera.snapshot("192.0.2.10", "bad", "camera-node")


@pytest.mark.parametrize("fail", [False, True])
@pytest.mark.parametrize("settled_capture", [False, True])
def test_light_is_switched_off_even_when_capture_fails(monkeypatch, fail, settled_capture):
    from firmware.generator import SETTLED_CAPTURE_VERSION

    clients = install_fake(
        monkeypatch, version=SETTLED_CAPTURE_VERSION if settled_capture else "0.1.0-alpha.2"
    )
    module = sys.modules["aioesphomeapi"]
    module.LightInfo = types.SimpleNamespace
    module.ColorMode = types.SimpleNamespace(BRIGHTNESS=3)
    calls = []

    async def entities(self):
        return [module.LightInfo(key=7, supported_color_modes=[3])], []

    def command(self, key, **options):
        calls.append((key, options))

    frames = iter([b"fresh"] if settled_capture else [b"old", b"fresh"])

    def capture(self):
        if fail:
            raise OSError()
        if settled_capture:
            self.camera_chunk_callback(types.SimpleNamespace(data=b"jpeg start"))
        self.callback(CameraState(next(frames)))

    monkeypatch.setattr(FakeClient, "list_entities_services", entities, raising=False)
    monkeypatch.setattr(FakeClient, "light_command", command, raising=False)
    monkeypatch.setattr(FakeClient, "request_single_image", capture)
    if fail:
        with pytest.raises(native_camera.CameraError):
            native_camera.snapshot("192.0.2.10", KEY, "camera-node", 40)
    else:
        assert native_camera.snapshot("192.0.2.10", KEY, "camera-node", 40).jpeg == b"fresh"
    assert calls == [(7, {"state": True, "brightness": 0.4}), (7, {"state": False})]
    assert clients[0].disconnected


def test_lit_capture_can_finish_transferring_after_light_deadline(monkeypatch):
    import asyncio

    from firmware.generator import SETTLED_CAPTURE_VERSION

    install_fake(monkeypatch, version=SETTLED_CAPTURE_VERSION)
    module = sys.modules["aioesphomeapi"]
    module.LightInfo = types.SimpleNamespace
    module.ColorMode = types.SimpleNamespace(BRIGHTNESS=3)
    calls = []

    async def entities(self):
        return [module.LightInfo(key=7, supported_color_modes=[3])], []

    def command(self, key, *, state, **options):
        calls.append(state)

    def capture(self):
        self.camera_chunk_callback(types.SimpleNamespace(data=b"jpeg start"))
        asyncio.get_running_loop().call_later(0.06, self.callback, CameraState(b"complete"))

    monkeypatch.setattr(FakeClient, "list_entities_services", entities, raising=False)
    monkeypatch.setattr(FakeClient, "light_command", command, raising=False)
    monkeypatch.setattr(FakeClient, "request_single_image", capture)
    monkeypatch.setattr(native_camera, "LIGHT_CAPTURE_WINDOW", 0.02)

    assert native_camera.snapshot("192.0.2.10", KEY, "camera-node", 20).jpeg == b"complete"
    assert calls == [True, False]


def test_lit_photo_timeout_still_turns_off_the_light(monkeypatch):
    clients = install_fake(monkeypatch)
    module = sys.modules["aioesphomeapi"]
    module.LightInfo = types.SimpleNamespace
    module.ColorMode = types.SimpleNamespace(BRIGHTNESS=3)
    calls = []

    async def entities(self):
        return [module.LightInfo(key=7, supported_color_modes=[3])], []

    def command(self, key, *, state, **options):
        calls.append(state)

    requests = []

    def capture(self):
        requests.append(True)
        if len(requests) == 1:
            self.callback(CameraState(b"cached frame"))

    monkeypatch.setattr(FakeClient, "list_entities_services", entities, raising=False)
    monkeypatch.setattr(FakeClient, "light_command", command, raising=False)
    monkeypatch.setattr(FakeClient, "request_single_image", capture)
    monkeypatch.setattr(native_camera, "LIGHT_CAPTURE_WINDOW", 0.05)
    monkeypatch.setattr(native_camera, "LIGHT_SETTLE_TIME", 0)
    with pytest.raises(native_camera.LitPhotoTimeout):
        native_camera.snapshot("192.0.2.10", KEY, "camera-node", 20)
    assert len(requests) == 2
    assert calls == [True, False]
    assert clients[0].disconnected


def test_reachability_does_not_subscribe_or_request_a_frame(monkeypatch):
    import asyncio

    clients = install_fake(monkeypatch)
    assert asyncio.run(native_camera.probe("192.0.2.10", KEY, "camera-node")) == "test-mac"
    assert clients[0].callback is None
    assert clients[0].disconnected


def test_current_firmware_controls_flash_and_exposure_in_one_request(monkeypatch):
    from firmware.generator import FIRMWARE_VERSION, LIT_CAPTURE_ACTION

    clients = install_fake(monkeypatch, version=FIRMWARE_VERSION)
    module = sys.modules["aioesphomeapi"]
    module.LightInfo = types.SimpleNamespace
    module.ColorMode = types.SimpleNamespace(BRIGHTNESS=3)
    action = types.SimpleNamespace(name=LIT_CAPTURE_ACTION)
    calls = []

    async def entities(self):
        return [], [action]

    async def execute(self, service, parameters):
        calls.append((service, parameters))
        self.callback(CameraState(b"lit jpeg"))

    monkeypatch.setattr(FakeClient, "list_entities_services", entities, raising=False)
    monkeypatch.setattr(FakeClient, "execute_service", execute, raising=False)
    assert native_camera.snapshot("192.0.2.10", KEY, "camera-node", 69).jpeg == b"lit jpeg"
    assert calls == [(action, {"flash_percent": 69})]
    assert clients[0].disconnected


@pytest.mark.parametrize("first_chunk", [False, True])
def test_closed_connection_ends_photo_wait_before_packet_timeout(monkeypatch, first_chunk, caplog):
    import asyncio

    caplog.set_level("INFO", logger="uvicorn.error")
    clients = install_fake(monkeypatch)

    def capture(self):
        loop = asyncio.get_running_loop()
        if first_chunk:
            loop.call_soon(self.camera_chunk_callback, types.SimpleNamespace(data=b"partial"))
        loop.call_later(0.01, self.connection_closed, types.SimpleNamespace())

    monkeypatch.setattr(FakeClient, "request_single_image", capture)
    # The overall deadline is deliberately shorter than the packet deadlines. A
    # disconnected capture must raise its own error, rather than hit that deadline.
    monkeypatch.setattr(native_camera, "CAMERA_TIMEOUT", 0.3)
    with pytest.raises(native_camera.PhotoDisconnected, match="connection closed"):
        native_camera.snapshot("192.0.2.10", KEY, "camera-node")
    assert clients[0].disconnected
    assert clients[0].connection_closed is None
    assert f"jpeg_bytes={7 if first_chunk else 0} complete=False disconnected=True" in caplog.text
    assert "192.0.2.10" not in caplog.text
    assert KEY not in caplog.text


def test_complete_photo_remains_valid_when_connection_closes(monkeypatch):
    import asyncio

    clients = install_fake(monkeypatch)

    def capture(self):
        loop = asyncio.get_running_loop()
        loop.call_soon(self.callback, CameraState(b"complete jpeg"))
        loop.call_soon(self.connection_closed, types.SimpleNamespace())

    monkeypatch.setattr(FakeClient, "request_single_image", capture)
    assert native_camera.snapshot("192.0.2.10", KEY, "camera-node").jpeg == b"complete jpeg"
    assert clients[0].disconnected


def test_lit_photo_connection_close_still_switches_off_light(monkeypatch):
    import asyncio

    from firmware.generator import SETTLED_CAPTURE_VERSION

    clients = install_fake(monkeypatch, version=SETTLED_CAPTURE_VERSION)
    module = sys.modules["aioesphomeapi"]
    module.LightInfo = types.SimpleNamespace
    module.ColorMode = types.SimpleNamespace(BRIGHTNESS=3)
    calls = []

    async def entities(self):
        return [module.LightInfo(key=7, supported_color_modes=[3])], []

    def command(self, key, *, state, **options):
        calls.append(state)

    def capture(self):
        asyncio.get_running_loop().call_later(0.01, self.connection_closed, types.SimpleNamespace())

    monkeypatch.setattr(FakeClient, "list_entities_services", entities, raising=False)
    monkeypatch.setattr(FakeClient, "light_command", command, raising=False)
    monkeypatch.setattr(FakeClient, "request_single_image", capture)
    monkeypatch.setattr(native_camera, "CAMERA_TIMEOUT", 0.3)
    with pytest.raises(native_camera.PhotoDisconnected):
        native_camera.snapshot("192.0.2.10", KEY, "camera-node", 40)
    assert calls == [True, False]
    assert clients[0].disconnected


def test_slow_transfer_can_complete_while_packets_keep_arriving(monkeypatch):
    import asyncio

    install_fake(monkeypatch)

    def capture(self):
        loop = asyncio.get_running_loop()
        for delay in (0.02, 0.04, 0.06):
            loop.call_later(delay, self.camera_chunk_callback, types.SimpleNamespace(data=b"part"))
        loop.call_later(0.08, self.callback, CameraState(b"complete jpeg"))

    monkeypatch.setattr(FakeClient, "request_single_image", capture)
    monkeypatch.setattr(native_camera, "PHOTO_IDLE_TIMEOUT", 0.05)
    assert native_camera.snapshot("192.0.2.10", KEY, "camera-node").jpeg == b"complete jpeg"


@pytest.mark.parametrize("transfer", ["complete", "retry", "replaced"])
def test_latest_capture_downloads_bounded_chunks_and_skips_known_frame(monkeypatch, transfer):
    import asyncio
    import json

    from firmware.generator import AUTONOMOUS_CAPTURE_VERSION

    clients = install_fake(monkeypatch, version=AUTONOMOUS_CAPTURE_VERSION)
    jpeg = b"\xff\xd8" + b"x" * native_camera.CACHE_CHUNK_SIZE + b"\xff\xd9"
    frame_id = "deadbeef-00000001"
    calls = []

    async def entities(self):
        services = ("configure_capture", "latest_capture", "read_capture_chunk")
        return [], [types.SimpleNamespace(name=name) for name in services]

    async def action(self, service, parameters, *, return_response, timeout):
        assert return_response is True
        calls.append((service.name, parameters))
        data = {}
        if service.name == "latest_capture":
            data = {"id": frame_id, "size": len(jpeg), "age_ms": 1200}
        if service.name == "read_capture_chunk":
            assert parameters["frame_id"] == frame_id
            offset = parameters["offset"]
            if offset and transfer == "retry" and calls.count((service.name, parameters)) == 1:
                raise TimeoutError("test transfer interrupted")
            chunk = jpeg[offset : offset + native_camera.CACHE_CHUNK_SIZE]
            if offset and transfer == "replaced":
                chunk = b""
            data = {"data": base64.b64encode(chunk).decode()}
        return types.SimpleNamespace(success=True, response_data=json.dumps(data).encode())

    monkeypatch.setattr(FakeClient, "list_entities_services", entities, raising=False)
    monkeypatch.setattr(FakeClient, "execute_service", action, raising=False)
    args = ("192.0.2.10", KEY, "camera-node", "test-mac", {"period": 300})
    cached = asyncio.run(native_camera.latest_capture(*args, None))
    if transfer == "replaced":
        assert cached is None
    else:
        assert cached is not None and cached.jpeg == jpeg and cached.id == frame_id
    assert [params["offset"] for name, params in calls if name == "read_capture_chunk"] == [
        0,
        native_camera.CACHE_CHUNK_SIZE,
    ] + ([native_camera.CACHE_CHUNK_SIZE] if transfer == "retry" else [])
    calls.clear()
    assert asyncio.run(native_camera.latest_capture(*args, frame_id)) is None
    assert [name for name, _ in calls] == ["configure_capture", "latest_capture"]
    assert all(client.disconnected for client in clients)
