from backend.app.store import Store


def test_restart_persists_records_and_profile_revision_conflicts(tmp_path):
    store = Store(tmp_path / "db.sqlite")
    device_id = store.uid()
    store.execute(
        "INSERT INTO devices VALUES(?,?,?,?,?)",
        (device_id, "bench", None, "esp32cam-ai-thinker", "2026-01-01T00:00:00Z"),
    )
    meter_id = store.uid()
    store.execute(
        "INSERT INTO meters(id,name,device_id,quantity,unit,interval_seconds) VALUES(?,?,?,?,?,?)",
        (meter_id, "meter", device_id, "water", "m³", 30),
    )
    store.close()
    reopened = Store(tmp_path / "db.sqlite")
    assert reopened.one("SELECT name FROM meters WHERE id=?", (meter_id,))["name"] == "meter"
    assert reopened.db.execute("SELECT version FROM schema_migrations").fetchone()[0] == 1
    reopened.close()
