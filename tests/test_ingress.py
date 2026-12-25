from fastapi.testclient import TestClient

from backend.app.config import Settings
from backend.app.main import create_app


def test_ingress_rejects_spoofed_peer(tmp_path):
    app = create_app(Settings(data_dir=tmp_path, ingress=True, worker_enabled=False))
    with TestClient(app) as client:
        for path in ["/", "/api/v1/meters", "/health"]:
            assert client.get(path, headers={"X-Forwarded-For": "172.30.32.2"}).status_code == 403


def test_ingress_setup_and_persistence(tmp_path):
    settings = Settings(data_dir=tmp_path, ingress=True, worker_enabled=False)
    payload = {
        "name": "Grid",
        "quantity": "energy",
        "device": {"name": "Hall", "snapshot_url": None, "board": "esp32cam-ai-thinker"},
    }
    peer = ("172.30.32.2", 37899)
    with TestClient(create_app(settings), client=peer) as client:
        assert client.post("/api/v1/setup", json=payload).status_code == 403
        client.headers.update({"X-Meter-UI": "1"})
        assert client.post("/api/v1/setup", json={**payload, "name": " "}).status_code == 422
        assert not client.get("/api/v1/devices").json()["items"]
        meter = client.post("/api/v1/setup", json=payload).json()
        assert meter["unit"] == "kWh" and not meter["enabled"]
    with TestClient(create_app(settings), client=peer) as client:
        assert client.get("/api/v1/meters").json()["items"] == [meter]


def test_diagnostics_do_not_export_user_content(tmp_path):
    app = create_app(Settings(data_dir=tmp_path, ingress=True, worker_enabled=False))
    with TestClient(app, client=("172.30.32.2", 37899), headers={"X-Meter-UI": "1"}) as client:
        meter = client.post(
            "/api/v1/setup",
            json={
                "name": "private-meter",
                "quantity": "water",
                "device": {
                    "name": "private-room",
                    "board": "esp32cam-ai-thinker",
                    "snapshot_url": "http://192.168.10.1/image.jpg",
                },
            },
        ).json()
        event = client.post(
            f"/api/v1/meters/{meter['id']}/baseline-events",
            json={"value": "764.233", "reason": "private-reason"},
        )
        assert event.is_success
        response = client.get("/api/v1/diagnostics")
        assert "no-store" in response.headers["cache-control"].split(", ")
        assert response.json()["meters"]["total"] == 1
        for secret in ("private-", meter["id"], meter["device_id"], "764.233", str(tmp_path)):
            assert secret not in response.text
