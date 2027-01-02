"""SQLite persistence for the local workbench."""

from __future__ import annotations

import sqlite3
import tempfile
import threading
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from . import doubts, readings
from .recovery import snapshot_db

SCHEMA_VERSION = 22


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


class Store:
    def __init__(self, path: Path):
        self.path = path
        self.lock = threading.RLock()
        self.inflight_photos: set[str] = set()
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA foreign_keys=ON")
        try:
            self.migrate()
        except BaseException:
            self.db.close()
            raise

    def migrate(self) -> None:
        with self.lock:
            if self.db.execute(
                "SELECT 1 FROM sqlite_master WHERE name='schema_migrations'"
            ).fetchone():
                previous = (
                    self.db.execute("SELECT max(version) FROM schema_migrations").fetchone()[0] or 0
                )
                if previous > SCHEMA_VERSION:
                    raise ValueError(
                        "Database is newer than this app. Restore a compatible backup."
                    )
                if previous < SCHEMA_VERSION:
                    backups = self.path.parent / "before-upgrade"
                    backups.mkdir(mode=0o700, exist_ok=True)
                    with tempfile.TemporaryDirectory(dir=backups) as work:
                        snapshot = Path(work) / "meter.sqlite3"
                        snapshot_db(self.db, snapshot)
                        snapshot.chmod(0o600)
                        snapshot.rename(backups / f"schema-{previous}-{uuid.uuid4()}.sqlite3")
            self.db.executescript(
                """
                BEGIN IMMEDIATE;
                CREATE TABLE IF NOT EXISTS schema_migrations(
                    version INTEGER PRIMARY KEY,
                    applied_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS devices(
                    id TEXT PRIMARY KEY, name TEXT NOT NULL, snapshot_url TEXT,
                    board TEXT NOT NULL, created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS setup_drafts(
                    device_id TEXT PRIMARY KEY REFERENCES devices(id) ON DELETE CASCADE
                );
                INSERT OR IGNORE INTO schema_migrations
                    VALUES(8, strftime('%Y-%m-%dT%H:%M:%SZ', 'now'));
                CREATE TABLE IF NOT EXISTS native_cameras(
                    device_id TEXT PRIMARY KEY REFERENCES devices(id), host TEXT NOT NULL,
                    mac TEXT NOT NULL UNIQUE, version TEXT NOT NULL, checked_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS allowed_cameras(
                    device_id TEXT PRIMARY KEY REFERENCES devices(id) ON DELETE CASCADE,
                    host TEXT NOT NULL
                );
                INSERT OR IGNORE INTO schema_migrations
                    VALUES(19, strftime('%Y-%m-%dT%H:%M:%SZ', 'now'));
                CREATE TABLE IF NOT EXISTS virtual_cameras(
                    device_id TEXT PRIMARY KEY REFERENCES devices(id) ON DELETE CASCADE,
                    instrument TEXT NOT NULL, value TEXT NOT NULL, since REAL NOT NULL,
                    per_hour TEXT NOT NULL, moving INTEGER NOT NULL, publish INTEGER NOT NULL,
                    picture TEXT NOT NULL
                );
                -- Meters of virtual cameras that Home Assistant knows. An entry outlives its
                -- meter until the sensors are removed.
                CREATE TABLE IF NOT EXISTS test_sensors(meter_id TEXT PRIMARY KEY);
                INSERT OR IGNORE INTO schema_migrations
                    VALUES(22, strftime('%Y-%m-%dT%H:%M:%SZ', 'now'));
                CREATE TABLE IF NOT EXISTS update_plans(
                    device_id TEXT PRIMARY KEY REFERENCES devices(id) ON DELETE CASCADE,
                    time TEXT, zone TEXT NOT NULL, attempted TEXT, result TEXT
                );
                CREATE TABLE IF NOT EXISTS update_settings(
                    id INTEGER PRIMARY KEY CHECK(id=1), time TEXT NOT NULL, zone TEXT NOT NULL,
                    network_migrated INTEGER NOT NULL DEFAULT 0
                );
                INSERT OR IGNORE INTO update_settings(id,time,zone)
                    SELECT 1, p.time, p.zone FROM update_plans p
                    JOIN devices d ON p.device_id=d.id WHERE p.time IS NOT NULL
                    ORDER BY d.created_at, d.id LIMIT 1;
                INSERT OR IGNORE INTO update_settings(id,time,zone) VALUES(1, '03:00', 'UTC');
                -- 1: the saved Wi-Fi of the camera is the one in its firmware.
                -- 0: the camera uses a network that is not saved.
                CREATE TABLE IF NOT EXISTS camera_networks(
                    device_id TEXT PRIMARY KEY REFERENCES devices(id) ON DELETE CASCADE,
                    known INTEGER NOT NULL
                );
                -- Automatic updates are on unless someone turned them off.
                CREATE TABLE IF NOT EXISTS automatic_updates_off(
                    device_id TEXT PRIMARY KEY REFERENCES devices(id) ON DELETE CASCADE
                );
                INSERT OR IGNORE INTO schema_migrations
                    VALUES(15, strftime('%Y-%m-%dT%H:%M:%SZ', 'now'));
                INSERT OR IGNORE INTO schema_migrations
                    VALUES(6, strftime('%Y-%m-%dT%H:%M:%SZ', 'now'));
                CREATE TABLE IF NOT EXISTS photo_settings(
                    device_id TEXT PRIMARY KEY REFERENCES devices(id) ON DELETE CASCADE,
                    settings TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS automatic_light(
                    device_id TEXT PRIMARY KEY REFERENCES devices(id) ON DELETE CASCADE
                );
                -- Cameras that still use the original light were never adjusted by hand.
                INSERT INTO automatic_light SELECT device_id FROM photo_settings
                    WHERE NOT EXISTS(SELECT 1 FROM schema_migrations WHERE version=17)
                    AND settings='{"flash":100,"brightness":100,"contrast":100,"sharpness":100,'
                    || '"exposure_mode":"auto","exposure_value":300,"exposure_compensation":0,'
                    || '"sensor_gain":-1,"light_settle_ms":750}';
                INSERT OR IGNORE INTO schema_migrations
                    VALUES(17, strftime('%Y-%m-%dT%H:%M:%SZ', 'now'));
                INSERT OR IGNORE INTO schema_migrations
                    VALUES(5, strftime('%Y-%m-%dT%H:%M:%SZ', 'now'));
                CREATE TABLE IF NOT EXISTS meters(
                    id TEXT PRIMARY KEY, name TEXT NOT NULL,
                    device_id TEXT NOT NULL REFERENCES devices(id), quantity TEXT NOT NULL,
                    unit TEXT NOT NULL, interval_seconds INTEGER NOT NULL,
                    enabled INTEGER NOT NULL DEFAULT 0, profile_revision INTEGER NOT NULL DEFAULT 0,
                    baseline_value TEXT, baseline_at TEXT, last_capture_id TEXT,
                    last_capture_at TEXT
                );
                CREATE TABLE IF NOT EXISTS automatic_views(
                    meter_id TEXT PRIMARY KEY REFERENCES meters(id) ON DELETE CASCADE,
                    revision INTEGER NOT NULL, turn INTEGER NOT NULL DEFAULT 0,
                    width INTEGER, height INTEGER, zoom REAL, x INTEGER, y INTEGER
                );
                CREATE TABLE IF NOT EXISTS photo_views(
                    meter_id TEXT PRIMARY KEY REFERENCES meters(id) ON DELETE CASCADE,
                    zoom REAL NOT NULL, x INTEGER NOT NULL, y INTEGER NOT NULL
                );
                INSERT OR IGNORE INTO schema_migrations
                    VALUES(16, strftime('%Y-%m-%dT%H:%M:%SZ', 'now'));
                CREATE TABLE IF NOT EXISTS meter_camera_changes(
                    meter_id TEXT PRIMARY KEY REFERENCES meters(id) ON DELETE CASCADE,
                    previous_capture_rowid INTEGER NOT NULL,
                    previous_job_rowid INTEGER NOT NULL
                );
                INSERT OR IGNORE INTO schema_migrations
                    VALUES(14, strftime('%Y-%m-%dT%H:%M:%SZ', 'now'));
                CREATE TABLE IF NOT EXISTS captures(
                    id TEXT PRIMARY KEY, meter_id TEXT NOT NULL REFERENCES meters(id),
                    width INTEGER NOT NULL, height INTEGER NOT NULL, sha256 TEXT NOT NULL,
                    created_at TEXT NOT NULL, source TEXT NOT NULL, freshness TEXT NOT NULL,
                    artifact TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS storage_settings(
                    id INTEGER PRIMARY KEY CHECK(id=1), keep_per_meter INTEGER NOT NULL
                    CHECK(keep_per_meter IN (1,3,10))
                );
                INSERT OR IGNORE INTO schema_migrations
                    VALUES(12, strftime('%Y-%m-%dT%H:%M:%SZ', 'now'));
                CREATE TABLE IF NOT EXISTS autonomous_capture_state(
                    meter_id TEXT PRIMARY KEY REFERENCES meters(id) ON DELETE CASCADE,
                    frame_id TEXT NOT NULL
                );
                INSERT OR IGNORE INTO schema_migrations
                    VALUES(11, strftime('%Y-%m-%dT%H:%M:%SZ', 'now'));
                CREATE TABLE IF NOT EXISTS profiles(
                    meter_id TEXT NOT NULL REFERENCES meters(id), revision INTEGER NOT NULL,
                    reference_capture_id TEXT NOT NULL REFERENCES captures(id),
                    regions TEXT NOT NULL,
                    created_at TEXT NOT NULL, PRIMARY KEY(meter_id, revision)
                );
                CREATE TABLE IF NOT EXISTS profile_orientation(
                    meter_id TEXT NOT NULL, revision INTEGER NOT NULL,
                    degrees INTEGER NOT NULL CHECK(degrees BETWEEN -180 AND 180),
                    PRIMARY KEY(meter_id, revision),
                    FOREIGN KEY(meter_id, revision) REFERENCES profiles(meter_id, revision)
                );
                INSERT OR IGNORE INTO schema_migrations
                    VALUES(7, strftime('%Y-%m-%dT%H:%M:%SZ', 'now'));
                CREATE TABLE IF NOT EXISTS gauge_scales(
                    meter_id TEXT NOT NULL, revision INTEGER NOT NULL, scale TEXT NOT NULL,
                    PRIMARY KEY(meter_id, revision),
                    FOREIGN KEY(meter_id, revision) REFERENCES profiles(meter_id, revision)
                        ON DELETE CASCADE
                );
                INSERT OR IGNORE INTO schema_migrations
                    VALUES(20, strftime('%Y-%m-%dT%H:%M:%SZ', 'now'));
                CREATE TABLE IF NOT EXISTS digit_examples(
                    meter_id TEXT NOT NULL, revision INTEGER NOT NULL,
                    capture_id TEXT NOT NULL REFERENCES captures(id),
                    region_id TEXT NOT NULL, digit INTEGER NOT NULL CHECK(digit BETWEEN 0 AND 9),
                    feature BLOB NOT NULL,
                    PRIMARY KEY(meter_id, revision, capture_id, region_id),
                    FOREIGN KEY(meter_id, revision) REFERENCES profiles(meter_id, revision)
                );
                CREATE TABLE IF NOT EXISTS baseline_events(
                    id TEXT PRIMARY KEY, meter_id TEXT NOT NULL REFERENCES meters(id),
                    value TEXT NOT NULL, reason TEXT NOT NULL, created_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS baseline_events_meter_recent
                    ON baseline_events(meter_id,created_at DESC);
                -- Keeps finding the latest entry fast with a long history of frequent photos.
                CREATE INDEX IF NOT EXISTS baseline_events_meter ON baseline_events(meter_id);
                CREATE TABLE IF NOT EXISTS baseline_history_metadata(
                    event_id TEXT PRIMARY KEY REFERENCES baseline_events(id) ON DELETE CASCADE,
                    interval_seconds INTEGER NOT NULL, edited INTEGER NOT NULL DEFAULT 0
                );
                CREATE TABLE IF NOT EXISTS publications(
                    event_id TEXT PRIMARY KEY REFERENCES baseline_events(id),state TEXT NOT NULL,
                    attempts INTEGER NOT NULL,retry_at REAL NOT NULL,updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS estimates(
                    capture_id TEXT PRIMARY KEY REFERENCES captures(id) ON DELETE CASCADE,
                    revision INTEGER NOT NULL, candidate TEXT, status TEXT NOT NULL,
                    reason TEXT NOT NULL, checked_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS reading_reviews(
                    capture_id TEXT PRIMARY KEY REFERENCES captures(id),
                    event_id TEXT UNIQUE NOT NULL REFERENCES baseline_events(id),
                    revision INTEGER NOT NULL, candidate TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS reading_limits(
                    meter_id TEXT PRIMARY KEY REFERENCES meters(id) ON DELETE CASCADE,
                    max_increase_per_hour TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS reading_resets(
                    event_id TEXT PRIMARY KEY REFERENCES baseline_events(id) ON DELETE CASCADE
                );
                INSERT OR IGNORE INTO schema_migrations
                    VALUES(9, strftime('%Y-%m-%dT%H:%M:%SZ', 'now'));
                CREATE INDEX IF NOT EXISTS captures_live ON captures(meter_id,created_at)
                    WHERE artifact<>'';
                CREATE INDEX IF NOT EXISTS captures_recent ON captures(meter_id,created_at);
                CREATE INDEX IF NOT EXISTS captures_artifact ON captures(artifact)
                    WHERE artifact<>'';
                INSERT OR IGNORE INTO schema_migrations
                    VALUES(4, strftime('%Y-%m-%dT%H:%M:%SZ', 'now'));
                CREATE TABLE IF NOT EXISTS jobs(
                    id TEXT PRIMARY KEY, meter_id TEXT NOT NULL REFERENCES meters(id),
                    state TEXT NOT NULL, error_code TEXT, capture_id TEXT, idempotency_key TEXT,
                    created_at TEXT NOT NULL, updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS scheduled_capture_jobs(
                    job_id TEXT PRIMARY KEY REFERENCES jobs(id) ON DELETE CASCADE
                );
                CREATE INDEX IF NOT EXISTS jobs_recent ON jobs(meter_id,created_at);
                CREATE UNIQUE INDEX IF NOT EXISTS jobs_idempotency
                    ON jobs(meter_id, idempotency_key) WHERE idempotency_key IS NOT NULL;
                INSERT OR IGNORE INTO schema_migrations
                    VALUES(1, strftime('%Y-%m-%dT%H:%M:%SZ', 'now'));
                INSERT OR IGNORE INTO schema_migrations
                    VALUES(3, strftime('%Y-%m-%dT%H:%M:%SZ', 'now'));
                INSERT OR IGNORE INTO schema_migrations
                    VALUES(2, strftime('%Y-%m-%dT%H:%M:%SZ', 'now'));
                """
                + readings.SCHEMA
                + doubts.SCHEMA
            )
            columns = {row[1] for row in self.db.execute("PRAGMA table_info(profile_orientation)")}
            for name in ("flip_horizontal", "flip_vertical", "auto_register"):
                if name not in columns:
                    self.db.execute(
                        f"ALTER TABLE profile_orientation ADD COLUMN {name} "
                        "INTEGER NOT NULL DEFAULT 0"
                    )
            self.db.execute(
                "INSERT OR IGNORE INTO schema_migrations "
                "VALUES(10, strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))"
            )
            self.db.execute(
                "INSERT OR IGNORE INTO schema_migrations "
                "VALUES(13, strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))"
            )
            if not self.db.execute("SELECT 1 FROM schema_migrations WHERE version=18").fetchone():
                readings.condense(self.db)
                self.db.execute(
                    "INSERT INTO schema_migrations "
                    "VALUES(18, strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))"
                )
            self.db.commit()

    def _delete_meter_rows(self, meter_id: str) -> set[str]:
        """Called inside the caller's locked transaction."""
        args = (meter_id,)
        if self.one(
            "SELECT 1 FROM jobs WHERE meter_id=? AND state IN ('queued','running')", args
        ) or any(
            self.one("SELECT 1 FROM captures WHERE id=? AND meter_id=?", (cap, meter_id))
            for cap in self.inflight_photos
        ):
            raise ValueError("Wait for the camera's current photo capture to finish.")
        names = {
            row["artifact"]
            for row in self.rows("SELECT DISTINCT artifact FROM captures WHERE meter_id=?", args)
        }
        self.db.execute(
            "DELETE FROM publications WHERE event_id IN "
            "(SELECT id FROM baseline_events WHERE meter_id=?)",
            args,
        )
        self.db.execute(
            "DELETE FROM reading_reviews WHERE capture_id IN "
            "(SELECT id FROM captures WHERE meter_id=?)",
            args,
        )
        for table in (
            "baseline_events",
            "jobs",
            "digit_examples",
            "profile_orientation",
            "profiles",
            "captures",
        ):
            self.db.execute(f"DELETE FROM {table} WHERE meter_id=?", args)
        self.db.execute("DELETE FROM meters WHERE id=?", args)
        return names

    def remove_meter(self, meter_id: str) -> set[str]:
        with self.lock, self.db:
            return self._delete_meter_rows(meter_id)

    def remove_camera(self, ident: str, *, draft_only: bool) -> set[str]:
        """Remove one camera and its dependent meter data in one transaction."""
        args = (ident,)
        with self.lock, self.db:
            if draft_only and not self.one("SELECT 1 FROM setup_drafts WHERE device_id=?", args):
                raise ValueError("This camera setup has already been saved.")
            names: set[str] = set()
            for row in self.rows("SELECT id FROM meters WHERE device_id=?", args):
                names.update(self._delete_meter_rows(row["id"]))
            self.db.execute("DELETE FROM native_cameras WHERE device_id=?", args)
            self.db.execute("DELETE FROM devices WHERE id=?", args)
            return names

    def close(self) -> None:
        with self.lock:
            self.db.close()

    def rows(self, sql: str, args: tuple[Any, ...] | dict[str, Any] = ()) -> list[dict[str, Any]]:
        with self.lock:
            return [dict(r) for r in self.db.execute(sql, args)]

    def one(self, sql: str, args: tuple[Any, ...] | dict[str, Any] = ()) -> dict[str, Any] | None:
        with self.lock:
            r = self.db.execute(sql, args).fetchone()
            return dict(r) if r else None

    def execute(self, sql: str, args: tuple[Any, ...] = ()) -> sqlite3.Cursor:
        with self.lock:
            cur = self.db.execute(sql, args)
            self.db.commit()
            return cur

    @staticmethod
    def uid() -> str:
        return str(uuid.uuid4())

    def capture_from_current_camera(self, meter_id: str, capture_id: str) -> bool:
        return (
            self.one(
                "SELECT 1 FROM captures c LEFT JOIN meter_camera_changes m "
                "ON m.meter_id=c.meter_id "
                "WHERE c.meter_id=? AND c.id=? AND c.rowid>COALESCE(m.previous_capture_rowid,0)",
                (meter_id, capture_id),
            )
            is not None
        )

    def add_capture(
        self,
        meter_id: str,
        width: int,
        height: int,
        digest: str,
        source: str,
        artifact: str,
        *,
        frame_id: str | None = None,
        captured_at: str | None = None,
    ) -> dict[str, Any]:
        cap = dict(
            id=self.uid(),
            meter_id=meter_id,
            width=width,
            height=height,
            sha256=digest,
            created_at=captured_at or now(),
            source=source,
            freshness="unverified",
            artifact=artifact,
        )
        with self.lock, self.db:
            self.db.execute(
                "INSERT INTO captures VALUES("
                ":id,:meter_id,:width,:height,:sha256,:created_at,:source,:freshness,:artifact)",
                cap,
            )
            self.db.execute(
                "UPDATE meters SET last_capture_id=?,last_capture_at=? WHERE id=? "
                "AND (last_capture_at IS NULL OR last_capture_at<=?)",
                (cap["id"], cap["created_at"], meter_id, cap["created_at"]),
            )
            if frame_id is not None:
                self.db.execute(
                    "INSERT INTO autonomous_capture_state VALUES(?,?) ON CONFLICT(meter_id) "
                    "DO UPDATE SET frame_id=excluded.frame_id",
                    (meter_id, frame_id),
                )
        return cap

    def create_job(
        self, meter_id: str, key: str | None, *, scheduled: bool = False
    ) -> dict[str, Any]:
        with self.lock, self.db:
            if key:
                existing = self.one(
                    "SELECT * FROM jobs WHERE meter_id=? AND idempotency_key=?", (meter_id, key)
                )
                if existing:
                    existing["_created"] = False
                    return existing
            t = now()
            job = dict(
                id=self.uid(),
                meter_id=meter_id,
                state="queued",
                error_code=None,
                capture_id=None,
                idempotency_key=key,
                created_at=t,
                updated_at=t,
            )
            self.db.execute(
                "INSERT INTO jobs VALUES("
                ":id,:meter_id,:state,:error_code,:capture_id,:idempotency_key,:created_at,:updated_at)",
                job,
            )
            if scheduled:
                self.db.execute("INSERT INTO scheduled_capture_jobs VALUES(?)", (job["id"],))
            job["_created"] = True
            return job

    def job(self, row: dict[str, Any]) -> dict[str, Any]:
        return {
            k: row[k] for k in ("id", "meter_id", "state", "error_code", "capture_id", "created_at")
        }
