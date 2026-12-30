"""Release old photos while retaining the reading history."""

from pathlib import Path

from .readings import AUTOMATIC
from .store import Store

# Enough to follow recent photos, for example for the current flow. Readings stay for good.
KEEP_RECORDS = 100


def _artifact(root: Path, name: str) -> Path | None:
    path = root / name
    if Path(name).name != name or path.suffix != ".jpg" or path.is_symlink():
        return None
    return path


def usage(store: Store, artifacts: Path) -> dict:
    with store.lock:
        rows = store.rows("SELECT DISTINCT artifact FROM captures WHERE artifact<>''")
        files = (_artifact(artifacts, r["artifact"]) for r in rows)
        return {
            "capture_count": store.one("SELECT count(*) n FROM captures WHERE artifact<>''")["n"],
            "artifact_bytes": sum(p.stat().st_size for p in files if p and p.is_file()),
        }


def remove_unused_artifacts(store: Store, artifacts: Path, names: set[str]) -> int:
    with store.lock:
        removed = 0
        for name in names:
            if store.one("SELECT 1 FROM captures WHERE artifact<>'' AND artifact=?", (name,)):
                continue
            path = _artifact(artifacts, name)
            if path and path.is_file():
                path.unlink()
                removed += 1
        return removed


def prune(store: Store, artifacts: Path, keep: int) -> dict:
    """Detach expired images, and forget old photos that nothing refers to."""
    if keep not in (1, 3, 10):
        raise ValueError("Invalid photo retention count")
    with store.lock:
        db = store.db
        with db:
            db.execute("BEGIN IMMEDIATE")
            rows = []
            for meter in db.execute("SELECT id,profile_revision FROM meters"):
                rows.extend(
                    db.execute(
                        """
                    SELECT id,artifact FROM captures WHERE meter_id=:meter AND artifact<>''
                    AND id NOT IN (
                        SELECT id FROM (SELECT id FROM captures WHERE meter_id=:meter
                            ORDER BY created_at DESC,rowid DESC LIMIT :keep)
                        UNION SELECT reference_capture_id FROM profiles
                            WHERE meter_id=:meter AND revision=:revision
                        UNION SELECT id FROM (SELECT c.id FROM captures c
                            JOIN reading_reviews r ON r.capture_id=c.id
                            JOIN baseline_events b ON b.id=r.event_id
                            WHERE c.meter_id=:meter AND c.artifact<>''
                              AND b.reason='Automatic camera reading'
                            ORDER BY c.created_at DESC,c.rowid DESC LIMIT 1)
                    )
                """,
                        {"meter": meter["id"], "revision": meter["profile_revision"], "keep": keep},
                    )
                )
            rows = [r for r in rows if r["id"] not in store.inflight_photos]
            db.executemany("UPDATE captures SET artifact='' WHERE id=?", [(r["id"],) for r in rows])
            forget_old_photos(store)
        removed = remove_unused_artifacts(store, artifacts, {r["artifact"] for r in rows})
        return {"released_captures": len(rows), "deleted_artifacts": removed}


def forget_old_photos(store: Store) -> None:
    """Called inside the caller's locked transaction."""
    for meter in store.rows("SELECT id FROM meters"):
        for table in ("captures", "jobs"):
            oldest = store.one(
                f"SELECT created_at FROM {table} WHERE meter_id=? "
                "ORDER BY created_at DESC LIMIT 1 OFFSET ?",
                (meter["id"], KEEP_RECORDS - 1),
            )
            if oldest is None:
                continue
            args = {"meter": meter["id"], "oldest": oldest["created_at"], "reason": AUTOMATIC}
            if table == "jobs":
                store.db.execute(
                    "DELETE FROM jobs WHERE meter_id=:meter AND created_at<:oldest "
                    "AND state NOT IN ('queued','running')",
                    args,
                )
                continue
            # An automatic reading keeps its value and time without the photo.
            store.db.execute(
                "DELETE FROM reading_reviews WHERE capture_id IN (SELECT c.id FROM captures c "
                "JOIN reading_reviews r ON r.capture_id=c.id "
                "JOIN baseline_events b ON b.id=r.event_id "
                "LEFT JOIN reading_confirmations x ON x.event_id=b.id "
                "WHERE c.meter_id=:meter AND c.created_at<:oldest AND c.artifact='' "
                "AND b.reason=:reason AND c.created_at=COALESCE(x.last_at,b.created_at) "
                "AND NOT EXISTS(SELECT 1 FROM baseline_history_metadata h "
                "WHERE h.event_id=b.id AND h.edited=1))",
                args,
            )
            store.db.executemany(
                "DELETE FROM captures WHERE id=?",
                [
                    (row["id"],)
                    for row in store.rows(
                        "SELECT c.id FROM captures c WHERE c.meter_id=:meter "
                        "AND c.created_at<:oldest AND c.artifact='' "
                        "AND NOT EXISTS(SELECT 1 FROM reading_reviews WHERE capture_id=c.id) "
                        "AND c.id NOT IN (SELECT reference_capture_id FROM profiles) "
                        "AND c.id NOT IN (SELECT capture_id FROM digit_examples)",
                        {"meter": meter["id"], "oldest": oldest["created_at"]},
                    )
                    if row["id"] not in store.inflight_photos
                ],
            )


def sweep_orphans(store: Store, artifacts: Path) -> None:
    """Retry JPEG unlinks interrupted after the database commit."""
    with store.lock:
        used = {
            r["artifact"]
            for r in store.rows("SELECT DISTINCT artifact FROM captures WHERE artifact<>''")
        }
        for path in artifacts.glob("*.jpg"):
            if path.name not in used and _artifact(artifacts, path.name):
                path.unlink(missing_ok=True)
