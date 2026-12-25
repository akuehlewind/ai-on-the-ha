import hashlib
import sqlite3
import stat
from contextlib import closing

import pytest

from backend.app.builds import Builds
from backend.app.mqtt_settings import SETTINGS_FILENAME, BrokerInput, BrokerSettings
from backend.app.recovery import copy_snapshot
from backend.app.store import SCHEMA_VERSION, Store
from backend.app.updates import SHARED_NETWORK


def test_private_snapshot_restores_photos_keys_profiles_and_ids(tmp_path):
    root = tmp_path / "old"
    store = Store(root / "meter.sqlite3")
    device, meter = store.uid(), store.uid()
    keys = Builds(root).identity(device, create=True)
    store.execute("INSERT INTO devices VALUES(?,?,?,?,?)", (device, "Meter", None, "board", "now"))
    store.execute(
        "INSERT INTO native_cameras VALUES(?,?,?,?,?)", (device, "192.168.1.1", "mac", "1", "now")
    )
    store.execute(
        "INSERT INTO meters(id,device_id,name,quantity,unit,interval_seconds,"
        "baseline_value,profile_revision) VALUES(?,?,?,?,?,?,?,?)",
        (meter, device, "Main", "water", "m³", 60, "17", 1),
    )
    data = b"photo"
    digest = hashlib.sha256(data).hexdigest()
    filename = digest + ".jpg"
    (root / "artifacts").mkdir()
    (root / "artifacts" / filename).write_bytes(data)
    photo = store.add_capture(meter, 100, 100, digest, "upload", filename)
    store.execute("INSERT INTO profiles VALUES(?,?,?,?,?)", (meter, 1, photo["id"], "[]", "now"))
    store.close()
    (root / "api-token").write_text("do not copy")
    (root / "device-keys" / (device + ".wifi")).write_bytes(b"private")
    shared = f"device-keys/{SHARED_NETWORK}.wifi"
    (root / shared).write_bytes(b"shared-private")
    BrokerSettings(root, addon=False).save(
        BrokerInput(host="broker.local", port=8883, username="meter", tls=True, password="private")
    )
    backup = tmp_path / "private"
    copy_snapshot(root, backup, restore=False)
    assert not (backup / "api-token").exists()
    new = tmp_path / "new"
    copy_snapshot(backup, new, restore=True)
    restored = Store(new / "meter.sqlite3")
    assert BrokerSettings(new, addon=False).effective()["password"] == "private"
    assert stat.S_IMODE((new / SETTINGS_FILENAME).stat().st_mode) == 0o600
    assert (
        restored.one("SELECT baseline_value FROM meters WHERE id=?", (meter,))["baseline_value"]
        == "17"
    )
    assert (
        restored.one("SELECT reference_capture_id FROM profiles")["reference_capture_id"]
        == photo["id"]
    )
    assert Builds(new).identity(device) == keys
    assert (new / "device-keys" / (device + ".wifi")).read_bytes() == b"private"
    assert (new / shared).read_bytes() == b"shared-private"
    assert stat.S_IMODE((new / shared).stat().st_mode) == 0o600
    assert (new / "artifacts" / filename).read_bytes() == data
    restored.close()
    with pytest.raises(ValueError):
        copy_snapshot(backup, new, restore=True)
    (backup / "artifacts" / filename).write_bytes(b"bad")
    with pytest.raises(ValueError):
        copy_snapshot(backup, tmp_path / "bad", restore=True)
    assert not (tmp_path / "bad").exists()


def test_interrupted_restore_can_be_retried(tmp_path, monkeypatch):
    root = tmp_path / "source"
    Store(root / "meter.sqlite3").close()
    BrokerSettings(root, addon=False).save(
        BrokerInput(host="broker.local", port=1883, username="", tls=False)
    )
    backup = tmp_path / "backup"
    copy_snapshot(root, backup, restore=False)
    restored = tmp_path / "restored"

    def interrupt_copy(source, destination):
        destination.write_bytes(b"partial")
        raise OSError("copy interrupted")

    with monkeypatch.context() as patch:
        patch.setattr("backend.app.recovery.shutil.copyfile", interrupt_copy)
        with pytest.raises(OSError, match="copy interrupted"):
            copy_snapshot(backup, restored, restore=True)
    assert not restored.exists()
    copy_snapshot(backup, restored, restore=True)
    assert (restored / SETTINGS_FILENAME).read_bytes() == (root / SETTINGS_FILENAME).read_bytes()


def test_upgrade_preserves_prior_database_and_refuses_newer_schema(tmp_path):
    path = tmp_path / "meter.sqlite3"
    old = Store(path)
    old.execute("DELETE FROM schema_migrations WHERE version=?", (SCHEMA_VERSION,))
    old.execute("DROP TABLE estimates")
    old.close()
    new = Store(path)
    (snapshot,) = (tmp_path / "before-upgrade").glob("*.sqlite3")
    with closing(sqlite3.connect(snapshot)) as db:
        assert (
            db.execute("SELECT max(version) FROM schema_migrations").fetchone()[0]
            == SCHEMA_VERSION - 1
        )
        assert not db.execute("SELECT 1 FROM sqlite_master WHERE name='estimates'").fetchone()
    new.execute("INSERT INTO schema_migrations VALUES(999,'now')")
    new.close()
    with pytest.raises(ValueError, match="newer"):
        Store(path)
