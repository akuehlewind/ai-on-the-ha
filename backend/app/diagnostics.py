"""Generate aggregate support information without meter values or device identifiers."""

import platform
import shutil
from pathlib import Path

from firmware.generator import FIRMWARE_VERSION

from .store import SCHEMA_VERSION, Store, now


def report(store: Store, data: Path, version: str) -> dict:
    # Only emit fixed labels. Never include arbitrary database values in exports.
    def counts(table, column, labels):
        rows = store.rows(f"SELECT {column} AS label,count(*) AS n FROM {table} GROUP BY {column}")
        values = {r["label"]: r["n"] for r in rows}
        return {key: values.get(key, 0) for key in labels}

    with store.lock:
        return {
            "generated_at": now(),
            "app_version": version,
            "firmware_target": FIRMWARE_VERSION,
            "database_version": SCHEMA_VERSION,
            "architecture": platform.machine(),
            "free_storage_mib": shutil.disk_usage(data).free // 1048576,
            "meters": store.one("SELECT count(*) AS total,sum(enabled) AS scheduled FROM meters"),
            "virtual_meters": store.one(
                "SELECT count(*) AS total FROM meters m "
                "JOIN virtual_cameras v ON v.device_id=m.device_id"
            )["total"],
            "capture_jobs": counts("jobs", "state", ("queued", "running", "failed", "succeeded")),
            "capture_errors": counts(
                "jobs",
                "error_code",
                (
                    "camera_network_denied",
                    "snapshot_failed",
                    "image_too_large",
                    "interrupted_on_restart",
                    "queue_full",
                    "queue_full_on_restart",
                ),
            ),
            "estimates": counts(
                "estimates", "status", ("needs_review", "unreadable", "incompatible")
            ),
            "publications": counts(
                "publications", "state", ("pending", "failed", "sent", "superseded")
            ),
        }
