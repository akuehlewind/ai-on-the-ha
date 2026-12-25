"""Private, offline workbench snapshots for migration to clean storage."""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import sqlite3
import tempfile
from contextlib import closing
from pathlib import Path

from .mqtt_settings import SETTINGS_FILENAME
from .updates import SHARED_NETWORK

FORMAT = 1


def digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def snapshot_db(source: sqlite3.Connection, target: Path) -> None:
    with closing(sqlite3.connect(target)) as backup:
        source.backup(backup)
        if backup.execute("PRAGMA quick_check").fetchone()[0] != "ok":
            raise ValueError("Database backup failed its integrity check.")


def inventory(root: Path) -> dict[str, str]:
    path = root / "meter.sqlite3"
    if not path.is_file() or path.is_symlink():
        raise ValueError("Missing or unsafe database.")
    files = {"meter.sqlite3": digest(path)}
    broker = root / SETTINGS_FILENAME
    if broker.is_symlink() or (broker.exists() and not broker.is_file()):
        raise ValueError("Unsafe MQTT settings file.")
    if broker.is_file():
        files[SETTINGS_FILENAME] = digest(broker)
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        if (
            db.execute("PRAGMA integrity_check").fetchone()[0] != "ok"
            or db.execute("PRAGMA foreign_key_check").fetchone()
        ):
            raise ValueError("Database integrity check failed.")
        for name, expected in db.execute(
            "SELECT DISTINCT artifact,sha256 FROM captures WHERE artifact<>''"
        ):
            if not re.fullmatch(r"[a-f0-9]{64}\.jpg", name) or name != expected + ".jpg":
                raise ValueError("Unexpected image reference.")
            relative = "artifacts/" + name
            photo = root / relative
            if (
                photo.is_symlink()
                or photo.resolve().parent != root / "artifacts"
                or digest(photo) != expected
            ):
                raise ValueError("Invalid photo in data directory.")
            files[relative] = expected
        paired = {row[0] for row in db.execute("SELECT device_id FROM native_cameras")}
        devices = {row[0] for row in db.execute("SELECT id FROM devices")}
        for device_id in devices:
            if not re.fullmatch(r"[a-f0-9-]{36}", device_id):
                raise ValueError("Invalid device identifier.")
            name = f"device-keys/{device_id}.json"
            key = root / name
            if key.is_symlink() or key.resolve().parent != root / "device-keys":
                raise ValueError("Unexpected key path.")
            if key.exists() or device_id in paired:
                files[name] = digest(key)
            wifi = key.with_suffix(".wifi")
            if wifi.is_symlink():
                raise ValueError("Unexpected Wi-Fi file path.")
            if wifi.exists():
                files[f"device-keys/{device_id}.wifi"] = digest(wifi)
    relative = f"device-keys/{SHARED_NETWORK}.wifi"
    shared = root / relative
    if shared.is_symlink() or (shared.exists() and shared.resolve().parent != root / "device-keys"):
        raise ValueError("Unexpected shared Wi-Fi file path.")
    if shared.exists():
        files[relative] = digest(shared)
    return files


def copy_snapshot(source: Path, destination: Path, *, restore: bool) -> None:
    """Only operate on trusted, stopped installations. Never overwrite an installation."""
    source = source.resolve()
    destination = destination.absolute()
    if destination.exists() or destination.is_symlink() or source in destination.resolve().parents:
        raise ValueError("Choose a new directory outside the source.")
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=destination.parent) as temp:
        stage = Path(temp).resolve()
        db = source / "meter.sqlite3"
        if not db.is_file() or db.is_symlink():
            raise ValueError("Source database missing.")
        files = inventory(source)
        if restore:
            manifest = json.loads((source / "manifest.json").read_text())
            if manifest != {"format": FORMAT, "files": files}:
                raise ValueError("Snapshot manifest mismatch.")
        with closing(sqlite3.connect(db.as_uri() + "?mode=ro", uri=True)) as src:
            snapshot_db(src, stage / "meter.sqlite3")
        for name in files:
            if name == "meter.sqlite3":
                continue
            target = stage / name
            target.parent.mkdir(exist_ok=True, mode=0o700)
            shutil.copyfile(source / name, target)
            target.chmod(0o600)
        # Re-read the staged database and all referenced files before exposing it.
        staged = inventory(stage)
        if {k: v for k, v in staged.items() if k != "meter.sqlite3"} != {
            k: v for k, v in files.items() if k != "meter.sqlite3"
        }:
            raise ValueError("The source changed during the copy.")
        if not restore:
            (stage / "manifest.json").write_text(
                json.dumps({"format": FORMAT, "files": staged}, sort_keys=True)
            )
        if destination.exists():
            raise ValueError("Destination already exists.")
        stage.rename(destination)
