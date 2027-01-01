import sqlite3

from fastapi.testclient import TestClient

from backend.app import readings
from backend.app.main import Settings, create_app


def test_equal_readings_keep_latest_across_gaps_and_edits(tmp_path):
    app = create_app(Settings(data_dir=tmp_path, worker_enabled=False, api_token="test"))
    with TestClient(app, headers={"Authorization": "Bearer test"}) as client:
        meter = client.post(
            "/api/v1/setup",
            json={
                "name": "Test",
                "quantity": "water",
                "device": {"name": "Test", "snapshot_url": None, "board": "esp32cam-ai-thinker"},
            },
        ).json()["id"]
        path = f"/api/v1/meters/{meter}"
        with sqlite3.connect(tmp_path / "meter.sqlite3") as db:
            for i, minute, value in [
                (0, 0, "1"),
                (1, 5, "1.00"),
                (2, 15, "1"),
                (3, 20, "1"),
                (4, 25, "2"),
            ]:
                stamp = f"2025-01-01T12:{minute:02}:00Z"
                db.execute(
                    "INSERT INTO captures VALUES(?,?,1,1,'',?,'snapshot','','')",
                    (str(i), meter, stamp),
                )
                db.execute(
                    "INSERT INTO baseline_events VALUES(?,?,?,'Automatic camera reading',?)",
                    (str(i), meter, value, stamp),
                )
                db.execute("INSERT INTO reading_reviews VALUES(?,?,1,?)", (str(i), str(i), value))
                db.execute("INSERT INTO baseline_history_metadata VALUES(?,300,0)", (str(i),))

        def groups():
            return client.get(path + "/baseline-history").json()["items"]

        assert [g["count"] for g in groups()] == [1, 4]
        assert [(g["earliest"]["id"], g["latest"]["id"]) for g in groups()] == [
            ("4", "4"),
            ("0", "3"),
        ]
        page = client.get(path + "/baseline-history?limit=1&offset=1").json()
        assert page["total"] == 2 and page["items"][0]["latest"]["id"] == "3"
        assert client.get(path + "/baseline-history?offset=2").json() == {"total": 2, "items": []}
        assert client.get(path + "/baseline-history/2").status_code == 404
        detail = client.get(path + "/baseline-history/3?limit=1&offset=1").json()
        assert detail["total"] == 4 and detail["items"][0]["id"] == "2"
        client.patch(path + "/baseline-events/2", json={"value": "2"}).raise_for_status()
        assert [g["latest"]["id"] for g in groups()] == ["4", "3", "2", "1"]
        client.patch(path + "/baseline-events/2", json={"value": "1"}).raise_for_status()
        assert [g["count"] for g in groups()] == [1, 4]


def test_notes_stay_with_their_reading_and_internal_texts_stay_hidden(tmp_path):
    app = create_app(Settings(data_dir=tmp_path, worker_enabled=False, api_token="test"))
    with TestClient(app, headers={"Authorization": "Bearer test"}) as client:
        meter = client.post(
            "/api/v1/setup",
            json={
                "name": "Test",
                "quantity": "water",
                "device": {"name": "Test", "snapshot_url": None, "board": "esp32cam-ai-thinker"},
            },
        ).json()["id"]
        path = f"/api/v1/meters/{meter}"
        with sqlite3.connect(tmp_path / "meter.sqlite3") as db:
            for i, (value, reason) in enumerate(
                [
                    ("1", readings.INITIAL),
                    ("2", readings.AUTOMATIC),
                    ("2", "First note"),
                    ("2.0", "Second note"),
                    ("2", readings.AUTOMATIC),
                    ("3", "  "),
                ]
            ):
                db.execute(
                    "INSERT INTO baseline_events VALUES(?,?,?,?,?)",
                    (str(i), meter, value, reason, f"2025-01-01T12:0{i}:00Z"),
                )

        groups = client.get(path + "/baseline-history").json()["items"]
        assert [(g["latest"]["value"], g["notes"]) for g in groups] == [
            ("3", []),
            ("2", ["Second note", "First note"]),
            ("1", []),
        ]
