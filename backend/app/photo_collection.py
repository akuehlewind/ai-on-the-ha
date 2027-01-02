"""Collect photos and results for a few days, to find out why a meter is read wrongly.

People can send the file to somebody who helps them. It therefore contains no names, addresses or
network details. The photos show what the camera sees, which can include a serial number.
"""

import io
import json
import re
import shutil
import threading
import time
import zipfile
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path

from backend.recognition.analysis import Estimate

from .store import Store

DAY = 86400
DAYS = 7
# Photos taken one after the other look nearly the same. Every result is noted, but only some
# photos are kept, so that the file stays small enough to send. Photos without an accepted reading
# tell more. A little less than half an hour and ten minutes, because photos are never on time.
USUAL_SECONDS = 1770
UNCLEAR_SECONDS = 570
MAX_BYTES = 500_000_000
MIN_FREE_BYTES = 1_000_000_000

READ_ME = """Diagnostics of AI on the HA

diagnostics.json  Versions, storage and activity counts.
meter-*/          One folder per meter:
  meter.json      Meter type, reading areas, rotation, light, camera model and last photo jobs.
  results.jsonl   One line per photo: value, whether it was accepted, the digit in each area and
                  the reason if something was not read. Most photos are noted without being kept.
  reference-*.jpg The photo on which the reading areas were drawn.
  *.jpg           Some of the photos, as the camera sent them.

There are no names, addresses or Wi-Fi details in this file. The photos show what the camera sees.
That can include the serial number of the meter.
"""


class PhotoCollection:
    """Photos in a folder of their own. The limits for stored photos do not apply to them."""

    def __init__(self, store: Store, folder: Path, artifacts: Path):
        self.store = store
        self.folder = folder
        self.artifacts = artifacts
        self.lock = threading.RLock()
        self.latest: dict[tuple[str, bool], float] = {}
        self.until = self._read_until()
        self._measure()

    def _measure(self) -> None:
        files = list(self.folder.glob("*/*"))
        self.count = sum(path.suffix == ".jpg" for path in files)
        self.bytes = sum(path.stat().st_size for path in files)

    def _read_until(self) -> float:
        try:
            return float(json.loads((self.folder / "state.json").read_text())["until"])
        except (OSError, ValueError, KeyError, TypeError):
            return 0.0

    def _save_until(self, until: float) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        temp = self.folder / "state.tmp"
        temp.write_text(json.dumps({"until": until}))
        temp.replace(self.folder / "state.json")
        self.until = until

    def _full(self) -> bool:
        return (
            self.bytes >= MAX_BYTES or shutil.disk_usage(self.folder.parent).free < MIN_FREE_BYTES
        )

    def status(self) -> dict:
        with self.lock:
            active = self.until > time.time()
            return {
                "active": active,
                "until": _stamp(self.until) if active else None,
                "deleted_at": _stamp(self.until + DAYS * DAY)
                if self.count and not active
                else None,
                "photo_count": self.count,
                "photo_bytes": self.bytes,
                "full": self._full(),
            }

    def switch(self, active: bool) -> None:
        with self.lock:
            running = self.until > time.time()
            if active != running:
                self._save_until(time.time() + (DAYS * DAY if active else 0))

    def add(self, capture: dict, data: bytes, estimate: Estimate | None) -> None:
        """Note the result of a photo, and keep the photo itself now and then."""
        with self.lock:
            if self.until <= time.time() or self._full():
                return
            meter = capture["meter_id"]
            row = self.store.one(
                "SELECT e.candidate,e.status,e.reason,e.revision,"
                "r.capture_id IS NOT NULL AS accepted FROM captures c "
                "LEFT JOIN estimates e ON e.capture_id=c.id "
                "LEFT JOIN reading_reviews r ON r.capture_id=c.id WHERE c.id=?",
                (capture["id"],),
            )
            if row is None:
                return
            folder = self.folder / meter
            folder.mkdir(parents=True, exist_ok=True)
            accepted = bool(row["accepted"])
            pause = USUAL_SECONDS if accepted else UNCLEAR_SECONDS
            moment = time.monotonic()
            name = None
            if moment - self.latest.get((meter, accepted), -pause) >= pause:
                taken = re.sub(r"[^0-9TZ]", "-", capture["created_at"])
                name = f"{taken}_{capture['id'][:8]}.jpg"
                (folder / name).write_bytes(data)
                self.latest[meter, accepted] = moment
                self.count += 1
                self.bytes += len(data)
            result = {
                "taken_at": capture["created_at"],
                "source": capture["source"],
                "photo": name,
                "accepted": accepted,
                "value": row["candidate"],
                "status": row["status"],
                "reason": row["reason"],
                "areas_revision": row["revision"],
            }
            if estimate:
                if estimate.room is not None:
                    result["moved"] = list(estimate.shift)
                    result["room"] = estimate.room
                result["warnings"] = list(estimate.warnings)
                result["areas"] = [
                    {
                        "id": area.id,
                        "digit": area.digit,
                        "brightness": round(area.mean_brightness),
                        "guidance": area.guidance,
                    }
                    for area in estimate.regions
                ]
            line = json.dumps(result, ensure_ascii=False) + "\n"
            with (folder / "results.jsonl").open("a", encoding="utf-8") as stream:
                stream.write(line)
            self.bytes += len(line.encode())

    def remove(self) -> None:
        """Delete everything that was collected. The switch stays as it is."""
        with self.lock:
            for folder in self.folder.glob("*/"):
                shutil.rmtree(folder)
            self.latest.clear()
            self._measure()

    def forget_removed_meters(self) -> None:
        with self.lock:
            known = {row["id"] for row in self.store.rows("SELECT id FROM meters")}
            for folder in self.folder.glob("*/"):
                if folder.name not in known:
                    shutil.rmtree(folder)
            self._measure()

    def expire(self) -> None:
        """Forget photos that nobody needed for a while after the collection ended."""
        with self.lock:
            if self.bytes and self.until + DAYS * DAY < time.time():
                self.remove()

    def _about(self, meter: dict) -> tuple[dict, dict[str, Path]]:
        """Describe how a meter is set up, without anything that identifies its owner."""
        ident = (meter["id"],)
        profiles = self.store.rows(
            "SELECT p.revision,p.regions,p.created_at,o.degrees,o.flip_horizontal,o.flip_vertical,"
            "o.auto_register,c.artifact,c.width,c.height FROM profiles p "
            "LEFT JOIN profile_orientation o USING(meter_id,revision) "
            "LEFT JOIN captures c ON c.id=p.reference_capture_id "
            "WHERE p.meter_id=? ORDER BY p.revision",
            ident,
        )
        references = {}
        for profile in profiles:
            regions = json.loads(profile["regions"])
            # People can rename an area.
            profile["regions"] = [{k: v for k, v in r.items() if k != "label"} for r in regions]
            artifact = profile.pop("artifact")
            if artifact:
                references[f"reference-{profile['revision']}.jpg"] = self.artifacts / artifact
        camera = self.store.one(
            "SELECT d.board,n.version AS firmware,s.settings AS light,"
            "a.device_id IS NOT NULL AS automatic_light,v.device_id IS NOT NULL AS virtual "
            "FROM devices d LEFT JOIN native_cameras n ON n.device_id=d.id "
            "LEFT JOIN photo_settings s ON s.device_id=d.id "
            "LEFT JOIN automatic_light a ON a.device_id=d.id "
            "LEFT JOIN virtual_cameras v ON v.device_id=d.id WHERE d.id=?",
            (meter["device_id"],),
        )
        if camera:
            camera["light"] = json.loads(camera["light"]) if camera["light"] else None
        view = self.store.one("SELECT turn FROM automatic_views WHERE meter_id=?", ident)
        limit = self.store.one(
            "SELECT max_increase_per_hour AS value FROM reading_limits WHERE meter_id=?", ident
        )
        about = {
            "quantity": meter["quantity"],
            "unit": meter["unit"],
            "interval_seconds": meter["interval_seconds"],
            "automatic_reading": bool(meter["enabled"]),
            "current_value": meter["baseline_value"],
            "current_value_at": meter["baseline_at"],
            "max_increase_per_hour": limit["value"] if limit else None,
            "areas_revision": meter["profile_revision"],
            "areas": profiles,
            "camera_turned_since_setup": view["turn"] if view else 0,
            "camera": camera,
            "gauge_scales": [
                {"revision": row["revision"], **json.loads(row["scale"])}
                for row in self.store.rows(
                    "SELECT revision,scale FROM gauge_scales WHERE meter_id=?", ident
                )
            ],
            "last_photo_jobs": self.store.rows(
                "SELECT created_at,state,error_code FROM jobs WHERE meter_id=? "
                "ORDER BY created_at DESC LIMIT 100",
                ident,
            ),
        }
        return about, references

    def _files(self) -> Iterator[tuple[str, Path | bytes]]:
        for number, meter in enumerate(self.store.rows("SELECT * FROM meters ORDER BY rowid"), 1):
            place = f"meter-{number}-{meter['quantity']}"
            about, references = self._about(meter)
            yield f"{place}/meter.json", json.dumps(about, indent=2).encode()
            for name, path in references.items():
                yield f"{place}/{name}", path
            for path in sorted((self.folder / meter["id"]).glob("*")):
                yield f"{place}/{path.name}", path

    def archive(self, report: dict) -> Iterator[bytes]:
        """Yield a ZIP file piece by piece, so that it never needs memory or space of its own."""
        with self.lock:
            files = list(self._files())
        pipe = _Pipe()
        with zipfile.ZipFile(pipe, "w", zipfile.ZIP_STORED) as archive:
            archive.writestr("README.txt", READ_ME)
            archive.writestr("diagnostics.json", json.dumps(report, indent=2))
            for name, source in files:
                try:
                    data = source if isinstance(source, bytes) else source.read_bytes()
                except OSError:
                    # The photo was deleted in the meantime.
                    continue
                archive.writestr(name, data)
                yield pipe.take()
        yield pipe.take()


class _Pipe(io.RawIOBase):
    """Collect what was written until somebody takes it."""

    def __init__(self) -> None:
        super().__init__()
        self.pieces: list[bytes] = []

    def writable(self) -> bool:
        return True

    def write(self, data) -> int:  # type: ignore[no-untyped-def]
        self.pieces.append(bytes(data))
        return len(data)

    def take(self) -> bytes:
        data = b"".join(self.pieces)
        self.pieces.clear()
        return data


def _stamp(seconds: float) -> str:
    return datetime.fromtimestamp(seconds, UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
