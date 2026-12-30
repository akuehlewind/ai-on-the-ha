import httpx
import pytest
from fastapi.testclient import TestClient

from backend.app import camera_networks, native_camera
from backend.app.config import Settings
from backend.app.main import create_app

PEER = ("172.30.32.2", 37899)
SETUP = {
    "name": "Water",
    "quantity": "water",
    "device": {"name": "Hall", "snapshot_url": None, "board": "esp32cam-ai-thinker"},
}


def interface(*addresses, connected=True):
    return {"connected": connected, "ipv4": {"address": list(addresses), "ready": True}}


def network_info(*interfaces):
    return {"interfaces": list(interfaces), "docker": {"address": "172.30.32.0/23"}}


@pytest.fixture
def supervisor(monkeypatch):
    """Answer the Supervisor's network request with a changeable result."""
    answer = {"info": network_info(interface("192.168.10.2/24")), "status": 200, "calls": 0}

    def get(url, **kwargs):
        if url != "http://supervisor/network/info":  # The app also asks for an MQTT broker.
            return httpx.Response(404, request=httpx.Request("GET", url))
        assert kwargs["headers"] == {"Authorization": "Bearer test-token"}
        assert not kwargs["follow_redirects"] and not kwargs["trust_env"]
        answer["calls"] += 1
        return httpx.Response(
            answer["status"], json={"data": answer["info"]}, request=httpx.Request("GET", url)
        )

    monkeypatch.setenv("SUPERVISOR_TOKEN", "test-token")
    monkeypatch.setattr(camera_networks.httpx, "get", get)
    return answer


@pytest.mark.parametrize(
    ("interfaces", "expected"),
    [
        ([interface("192.168.10.2/24")], ["192.168.10.0/24"]),
        (
            [interface("10.1.2.3/16"), interface("192.168.10.2/24")],
            ["10.1.0.0/16", "192.168.10.0/24"],
        ),
        ([interface("192.168.10.2/24"), interface("192.168.10.3/24")], ["192.168.10.0/24"]),
        ([interface("192.168.10.2/24", connected=False)], []),
        ([{"connected": True, "ipv4": None}], []),
        # Public, link-local and overly wide networks stay blocked.
        ([interface("203.0.113.5/24", "169.254.1.2/16", "192.168.10.2/0")], []),
        # So does the container network of the other apps.
        ([interface("172.30.32.1/23"), interface("172.16.0.5/12")], []),
        ([interface("172.20.0.5/24")], ["172.20.0.0/24"]),
    ],
)
def test_only_private_home_networks_are_detected(interfaces, expected):
    assert camera_networks.home_networks(network_info(*interfaces)) == expected


def test_unusable_supervisor_answers_allow_nothing(supervisor, monkeypatch):
    supervisor["status"] = 403
    assert camera_networks.detect() is None
    supervisor["status"] = 200
    for info in (None, {}, network_info(interface("not-an-address"))):
        supervisor["info"] = info
        assert camera_networks.detect() is None
    monkeypatch.delenv("SUPERVISOR_TOKEN")
    assert camera_networks.detect() is None


def connect(client, host):
    """Return the status of pairing a prepared camera at this address."""
    device = client.post("/api/v1/setup", json=SETUP).json()["device_id"]
    client.app.state.builds.identity(device, create=True)
    response = client.put(f"/api/v1/devices/{device}/connection", json={"host": host})
    return response.status_code


@pytest.fixture
def contacted(monkeypatch):
    hosts = []

    def snapshot(host, *_args, **_kwargs):
        hosts.append(host)
        raise native_camera.CameraUnavailable("unreachable")

    monkeypatch.setattr(native_camera, "snapshot", snapshot)
    return hosts


def open_app(tmp_path, **settings):
    app = create_app(Settings(data_dir=tmp_path, worker_enabled=False, **settings))
    return TestClient(app, client=PEER, headers={"X-Meter-UI": "1"})


def test_app_contacts_only_cameras_in_the_detected_network(tmp_path, supervisor, contacted):
    with open_app(tmp_path, ingress=True, camera_networks=[]) as client:
        assert client.get("/api/v1/system").json()["camera_networks_configured"]
        assert connect(client, "192.168.10.4") == 502
        assert connect(client, "192.168.20.4") == 422
        assert connect(client, "172.30.33.5") == 422
    assert set(contacted) == {"192.168.10.4"}


def test_configured_networks_replace_detection(tmp_path, supervisor, contacted):
    with open_app(tmp_path, ingress=True, camera_networks=["192.168.20.4/32"]) as client:
        assert connect(client, "192.168.20.4") == 502
        assert connect(client, "192.168.10.4") == 422
    assert set(contacted) == {"192.168.20.4"}
    assert supervisor["calls"] == 0


def test_standalone_does_not_detect_networks(tmp_path, supervisor):
    with open_app(tmp_path, ingress=False, api_token="secret", camera_networks=[]) as client:
        client.headers["Authorization"] = "Bearer secret"
        assert not client.get("/api/v1/system").json()["camera_networks_configured"]
    assert supervisor["calls"] == 0


def test_detection_recovers_and_keeps_the_last_known_network(tmp_path, supervisor, monkeypatch):
    import asyncio

    from backend.app import api

    real_sleep = asyncio.sleep
    waits = []

    async def sleep(seconds):
        if seconds in (30, 600):
            waits.append(seconds)
            # The first answer fails, the second succeeds, all later ones fail again.
            supervisor["status"] = 200 if len(waits) == 1 else 503
            seconds = 0.01
        await real_sleep(seconds)

    supervisor["status"] = 503
    monkeypatch.setattr(api.asyncio, "sleep", sleep)
    with open_app(tmp_path, ingress=True, camera_networks=[]) as client:
        for _ in range(200):
            if len(waits) > 3:
                break
            client.portal.call(real_sleep, 0.01)
        assert client.get("/api/v1/system").json()["camera_networks_configured"]
    assert waits[:3] == [30, 600, 600]


def test_one_camera_can_be_allowed_outside_the_known_networks(tmp_path, supervisor, contacted):
    # The home network is unknown, as in a container or after a failed detection.
    supervisor["status"] = 503
    with open_app(tmp_path, ingress=True, camera_networks=[]) as client:
        device = client.post("/api/v1/setup", json=SETUP).json()["device_id"]
        client.app.state.builds.identity(device, create=True)
        path = f"/api/v1/devices/{device}"
        denied = client.put(path + "/connection", json={"host": "192.168.20.4"})
        assert denied.status_code == 422
        assert denied.json()["error"]["code"] == "camera_network_denied"
        assert contacted == []

        allow = path + "/allowed-address"
        for host in ("8.8.8.8", "127.0.0.1", "169.254.1.1", "router.local", "172.30.33.5"):
            assert client.put(allow, json={"host": host}).status_code == 422
        assert client.put(allow, json={"host": "192.168.20.4"}).status_code == 204
        assert client.put(path + "/connection", json={"host": "192.168.20.4"}).status_code == 502
        # Its neighbours stay blocked.
        assert client.put(path + "/connection", json={"host": "192.168.20.5"}).status_code == 422
    assert set(contacted) == {"192.168.20.4"}

    with open_app(tmp_path, ingress=True, camera_networks=["10.0.0.0/24"]) as client:
        assert client.put(path + "/connection", json={"host": "192.168.20.4"}).status_code == 502
        assert client.delete(path).status_code == 204
        assert connect(client, "192.168.20.4") == 422


def test_discovery_reports_a_blocked_address_without_contacting_it(
    tmp_path, supervisor, contacted, monkeypatch
):
    async def resolve(_name):
        return ["127.0.0.1", "192.168.20.4"]

    monkeypatch.setattr(native_camera, "discover", resolve)
    with open_app(tmp_path, ingress=True, camera_networks=[]) as client:
        device = client.post("/api/v1/setup", json=SETUP).json()["device_id"]
        found = client.get(f"/api/v1/devices/{device}/discover")
        assert found.json() == {"host": "192.168.20.4"}
    assert contacted == []
