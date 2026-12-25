from fastapi.testclient import TestClient

from backend.app import mqtt
from backend.app.main import Settings, create_app
from backend.app.publication import Publications
from backend.app.store import Store


def test_pending_delivery_survives_restart_and_supersession(tmp_path, monkeypatch):
    settings = Settings(data_dir=tmp_path, api_token="secret", worker_enabled=False)
    headers = {"Authorization": "Bearer secret"}
    monkeypatch.setattr(mqtt, "configured", lambda: True)
    calls = []

    def offline(row):
        calls.append(row["baseline_value"])
        raise OSError("offline")

    monkeypatch.setattr(mqtt, "publish", offline)
    with TestClient(create_app(settings), headers=headers) as client:
        meter = client.post(
            "/api/v1/setup",
            json={
                "name": "Test",
                "quantity": "water",
                "device": {
                    "name": "Hall",
                    "snapshot_url": "http://192.168.10.1/image.jpg",
                    "board": "esp32cam-ai-thinker",
                },
            },
        ).json()
        path = "/api/v1/meters/" + meter["id"]
        first = client.post(path + "/baseline-events", json={"value": "7"}).json()
        assert client.post(path + "/publish").status_code == 502
        assert calls == ["7"]
        assert client.get("/api/v1/meters").json()["items"][0]["publication"] == "pending"
    db = Store(tmp_path / "meter.sqlite3")
    db.execute("UPDATE publications SET retry_at=0")
    monkeypatch.setattr(mqtt, "publish", lambda row: calls.append(row["baseline_value"]))
    Publications(db).retry()
    assert calls == ["7", "7"]
    assert Publications(db).latest(meter["id"])["state"] == "sent"
    db.close()
    with TestClient(create_app(settings), headers=headers) as client:
        monkeypatch.setattr(mqtt, "publish", offline)
        assert client.post(path + "/publish").status_code == 502
        client.post(
            path + "/baseline-events", json={"value": "8", "reason": "New reading"}
        ).raise_for_status()
        assert client.post(path + "/publish?baseline_id=" + first["id"]).status_code == 409
    db = Store(tmp_path / "meter.sqlite3")
    db.execute("UPDATE publications SET retry_at=0")
    monkeypatch.setattr(mqtt, "configured", lambda: False)
    Publications(db).retry()
    assert calls == ["7", "7", "7"]
    monkeypatch.setattr(mqtt, "configured", lambda: True)
    Publications(db).retry()
    for _ in range(5):
        db.execute("UPDATE publications SET retry_at=0")
        Publications(db).retry()
    assert Publications(db).last_delivery(meter["id"])["state"] == "failed"
    monkeypatch.setattr(mqtt, "publish", lambda row: calls.append(row["baseline_value"]))
    db.execute("UPDATE publications SET retry_at=0")
    Publications(db).retry()
    Publications(db).retry()
    assert calls == ["7", "7", "7", *(["8"] * 7)]
    delivery = Publications(db).last_delivery(meter["id"])
    assert delivery["event_id"] != first["id"]
    assert delivery["state"] == "sent"
    assert delivery["attempts"] == 7
    current_id = delivery["event_id"]
    db.close()
    with TestClient(create_app(settings), headers=headers) as client:
        meter = client.get("/api/v1/meters").json()["items"][0]
        assert meter["last_delivery"] == delivery
        client.patch(
            path + "/baseline-events/" + current_id, json={"value": "8.1"}
        ).raise_for_status()
    db = Store(tmp_path / "meter.sqlite3")
    Publications(db).retry()
    assert calls[-1] == "8.1"
    assert Publications(db).last_delivery(meter["id"])["event_id"] == current_id
    db.close()
