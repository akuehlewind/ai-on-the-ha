from pathlib import Path

import pytest

from backend.app.retention import prune, usage
from backend.app.store import Store


@pytest.fixture
def setup_store(tmp_path: Path):
    store = Store(tmp_path / "db.sqlite")
    artifacts = tmp_path / "artifacts"
    artifacts.mkdir()
    store.execute("INSERT INTO devices VALUES(?,?,?,?,?)", ("device", "d", None, "board", "now"))
    for meter in ("m1", "m2"):
        store.execute(
            "INSERT INTO meters(id,name,device_id,quantity,unit,interval_seconds) "
            "VALUES(?,?,?,?,?,?)",
            (meter, meter, "device", "1", "kWh", 60),
        )
    yield store, artifacts
    store.close()


def capture(store, meter, ident, artifact, when):
    store.execute(
        "INSERT INTO captures VALUES(?,?,?,?,?,?,?,?,?)",
        (ident, meter, 1, 1, ident, when, "upload", "unverified", artifact),
    )


def test_prune_preserves_history_features_and_shared_files(setup_store):
    store, artifacts = setup_store
    for ident, when in (("old", "2025-01-01"), ("new", "2025-01-03"), ("ref", "2025-01-02")):
        capture(store, "m1", ident, "shared.jpg" if ident == "old" else f"{ident}.jpg", when)
    capture(store, "m2", "m2-old", "shared.jpg", "2025-01-01")
    capture(store, "m2", "m2-new", "m2-new.jpg", "2025-01-03")
    store.execute("UPDATE meters SET last_capture_id='new',profile_revision=1 WHERE id='m1'")
    store.execute("INSERT INTO profiles VALUES(?,?,?,?,?)", ("m1", 1, "ref", "{}", "now"))
    store.execute("INSERT INTO digit_examples VALUES(?,?,?,?,?,?)", ("m1", 1, "old", "r", 1, b"x"))
    store.execute("INSERT INTO baseline_events VALUES('event','m1','1','read','now')")
    store.execute("INSERT INTO reading_reviews VALUES('old','event',1,'1')")
    for name in ("shared.jpg", "new.jpg", "ref.jpg", "m2-new.jpg"):
        (artifacts / name).write_bytes(b"abc")

    assert prune(store, artifacts, 1) == {"released_captures": 2, "deleted_artifacts": 1}
    assert not (artifacts / "shared.jpg").exists()
    assert store.one("SELECT artifact FROM captures WHERE id='old'")["artifact"] == ""
    assert store.one("SELECT feature FROM digit_examples")["feature"] == b"x"
    assert store.one("SELECT capture_id FROM reading_reviews")["capture_id"] == "old"
    assert usage(store, artifacts) == {"capture_count": 3, "artifact_bytes": 9}


def test_inflight_and_shared_artifacts(setup_store):
    store, artifacts = setup_store
    capture(store, "m1", "old", "shared.jpg", "2025-01-01")
    capture(store, "m1", "new", "new.jpg", "2025-01-03")
    capture(store, "m2", "other", "shared.jpg", "2025-01-01")
    for name in ("shared.jpg", "new.jpg"):
        (artifacts / name).write_bytes(b"pixels")
    store.inflight_photos.add("old")
    assert prune(store, artifacts, 1)["released_captures"] == 0
    store.inflight_photos.clear()
    assert prune(store, artifacts, 1) == {"released_captures": 1, "deleted_artifacts": 0}
    assert (artifacts / "shared.jpg").exists()


@pytest.mark.parametrize("keep", [-1, 0, 2, 100])
def test_invalid_keep(setup_store, keep):
    with pytest.raises(ValueError):
        prune(*setup_store, keep)


def test_last_success_survives_failures_and_is_replaced(setup_store):
    store, artifacts = setup_store
    for i in range(4):
        capture(store, "m1", str(i), f"{i}.jpg", f"2025-01-0{i + 1}")
        (artifacts / f"{i}.jpg").touch()
    for i in (0, 2):
        store.execute(
            "INSERT INTO baseline_events VALUES(?, 'm1','1','Automatic camera reading',?)",
            (f"event{i}", f"2025-01-0{i + 1}"),
        )
        store.execute("INSERT INTO reading_reviews VALUES(?,?,1,'1')", (str(i), f"event{i}"))
    prune(store, artifacts, 1)
    assert sorted(p.name for p in artifacts.iterdir()) == ["2.jpg", "3.jpg"]
    assert store.one("SELECT count(*) n FROM baseline_events")["n"] == 2
