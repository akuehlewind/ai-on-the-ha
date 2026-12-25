import stat

from fastapi.testclient import TestClient

from backend.app import mqtt
from backend.app.main import Settings, create_app

PATH = "/api/v1/settings/mqtt"
HEADERS = {"Authorization": "Bearer token"}
BROKER = {"enabled": True, "host": "broker.local", "port": 8883, "username": "meter", "tls": True}


def test_standalone_mqtt_settings_persist_and_test_without_saving(tmp_path, monkeypatch):
    monkeypatch.setenv("METER_MQTT_HOST", "fallback.local")
    settings = Settings(data_dir=tmp_path, worker_enabled=False, api_token="token", ingress=False)
    tested = []
    monkeypatch.setattr(mqtt, "test_connection", lambda values: tested.append(values) or True)
    with TestClient(create_app(settings)) as client:
        assert client.get(PATH).status_code == 401
        assert client.get(PATH, headers=HEADERS).json()["host"] == "fallback.local"
        response = client.put(PATH, headers=HEADERS, json={**BROKER, "password": " private "})
        assert response.status_code == 200
        assert response.json() == {
            **BROKER,
            "source": "standalone",
            "editable": True,
            "configured": True,
            "password_set": True,
        }
        candidate = {**BROKER, "host": "another.local", "password": "temporary"}
        assert client.post(PATH + "/test", headers=HEADERS, json=candidate).json()["ok"]
        assert tested[-1]["password"] == "temporary"
        assert client.post(
            PATH + "/test", headers=HEADERS, json={**BROKER, "host": "another.local"}
        ).json()["ok"]
        assert tested[-1]["password"] is None
        assert client.get(PATH, headers=HEADERS).json()["host"] == "broker.local"
        assert (
            client.put(PATH, headers=HEADERS, json={**BROKER, "enabled": False}).status_code == 200
        )
        assert client.get("/api/v1/system", headers=HEADERS).json()["features"]["mqtt"] is False
        assert client.post(PATH + "/test", headers=HEADERS).json()["ok"]
        assert tested[-1]["password"] == " private "
        assert stat.S_IMODE((tmp_path / "mqtt-settings.json").stat().st_mode) == 0o600

    with TestClient(create_app(settings)) as client:
        state = client.get(PATH, headers=HEADERS).json()
        assert state["host"] == "broker.local"
        assert state["enabled"] is False
        assert state["password_set"] is True
        invalid = {**BROKER, "host": "https://broker.local", "password": "never return me"}
        response = client.put(PATH, headers=HEADERS, json=invalid)
        assert response.status_code == 422
        assert "never return me" not in response.text
        assert (
            client.put(PATH, headers=HEADERS, json={**BROKER, "password": None}).json()[
                "password_set"
            ]
            is False
        )


def test_addon_mqtt_settings_read_only(tmp_path, monkeypatch):
    monkeypatch.setenv("METER_MQTT_HOST", "addon-broker.local")
    monkeypatch.setenv("METER_MQTT_PASSWORD", "private")
    app = create_app(Settings(data_dir=tmp_path, worker_enabled=False, ingress=True))
    with TestClient(app, client=("172.30.32.2", 5000), headers={"x-meter-ui": "1"}) as client:
        state = client.get(PATH).json()
        assert state["host"] == "addon-broker.local"
        assert state["source"] == "addon"
        assert state["editable"] is False
        assert "password" not in state
        assert client.put(PATH, json=BROKER).status_code == 403
        assert client.post(PATH + "/test", json=BROKER).status_code == 403


def test_fresh_mqtt_settings_are_disabled(tmp_path, monkeypatch):
    monkeypatch.delenv("METER_MQTT_HOST", raising=False)
    settings = Settings(data_dir=tmp_path, worker_enabled=False, api_token="token", ingress=False)
    with TestClient(create_app(settings)) as client:
        state = client.get(PATH, headers=HEADERS).json()
        assert state["source"] == "standalone"
        assert state["enabled"] is False
        assert state["configured"] is False
