"""SQLite and local image adapter for meter analysis."""

import json
from dataclasses import replace
from datetime import datetime
from decimal import Decimal
from pathlib import Path

from PIL import Image

from backend.recognition.alignment import Area
from backend.recognition.analysis import Estimate, Frame, analyze
from backend.recognition.validation import exceeds_rate

from .imaging import ImageError, decode_jpeg, orient
from .store import Store, now


def reading_limit(meter: dict) -> str:
    if meter["max_increase_per_hour"] is not None:
        return meter["max_increase_per_hour"]
    if meter["quantity"] == "energy":
        return "20000" if meter["unit"] == "Wh" else "20"
    return "5000" if meter["unit"] == "L" else "5"


class AnalysisError(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status = status
        self.code = code


class AnalysisStore:
    def __init__(self, store: Store, artifacts: Path):
        self.store = store
        self.artifacts = artifacts

    def examples(self, meter_id: str, revision: int) -> tuple[tuple[str, str, int, bytes], ...]:
        rows = self.store.rows(
            "SELECT capture_id,region_id,digit,feature FROM digit_examples "
            "WHERE meter_id=? AND revision=? ORDER BY capture_id,region_id",
            (meter_id, revision),
        )
        return tuple((r["capture_id"], r["region_id"], r["digit"], r["feature"]) for r in rows)

    def load(self, meter_id: str, capture_id: str, other_photo: Image.Image | None = None) -> Frame:
        """Load a saved photo, or another one of the same meter that is not saved yet."""
        with self.store.lock:
            meter = self.store.one("SELECT * FROM meters WHERE id=?", (meter_id,))
            if not meter:
                raise AnalysisError(404, "not_found", "Meter was not found.")
            revision = meter["profile_revision"]
            profile = self.store.one(
                "SELECT p.regions,c.width,c.height,c.artifact,coalesce(o.degrees,0) AS rotation,"
                "o.flip_horizontal,o.flip_vertical,o.auto_register "
                "FROM profiles p JOIN captures c ON p.reference_capture_id=c.id "
                "LEFT JOIN profile_orientation o ON p.meter_id=o.meter_id "
                "AND p.revision=o.revision "
                "WHERE p.meter_id=? AND p.revision=?",
                (meter_id, revision),
            )
            if not profile or not json.loads(profile["regions"]):
                raise AnalysisError(404, "profile_not_found", "Meter has no calibration profile.")
            cap = self.store.one("SELECT * FROM captures WHERE id=?", (capture_id,))
            if not cap:
                raise AnalysisError(404, "not_found", "Capture was not found.")
            if cap["meter_id"] != meter_id:
                raise AnalysisError(422, "capture_mismatch", "Choose a photo from this meter.")
            if not self.store.capture_from_current_camera(meter_id, capture_id):
                raise AnalysisError(
                    409, "camera_changed", "Choose a photo from the replacement camera."
                )
            size = other_photo.size if other_photo else (cap["width"], cap["height"])
            if size != (profile["width"], profile["height"]):
                raise AnalysisError(
                    422,
                    "dimensions_mismatch",
                    "Choose a photo with the same dimensions as the saved reference.",
                )
            areas = tuple(Area(**row) for row in json.loads(profile["regions"]))
            needs_ref = (
                profile["auto_register"]
                or any(a.kind == "anchor" for a in areas)
                or any(a.kind == "dial" and a.width >= 40 for a in areas)
            ) and (other_photo is not None or cap["artifact"] != profile["artifact"])
            try:
                released = other_photo is None and not cap["artifact"]
                if released or (needs_ref and not profile["artifact"]):
                    raise FileNotFoundError("Photo was released")
                raw = (
                    (self.artifacts / cap["artifact"]).read_bytes() if other_photo is None else b""
                )
                ref = (self.artifacts / profile["artifact"]).read_bytes() if needs_ref else None
            except OSError as exc:
                raise AnalysisError(
                    409, "artifact_unavailable", "Capture image is missing or invalid."
                ) from exc
            samples = self.examples(meter_id, revision)
        try:
            orientation = (
                profile["rotation"],
                profile["flip_horizontal"],
                profile["flip_vertical"],
            )
            image = orient(decode_jpeg(raw) if other_photo is None else other_photo, *orientation)
            reference = orient(decode_jpeg(ref), *orientation) if ref is not None else image
        except ImageError as exc:
            raise AnalysisError(409, "artifact_unavailable", "The saved image is damaged.") from exc
        return Frame(
            meter_id,
            capture_id,
            revision,
            areas,
            image,
            reference,
            samples,
            datetime.fromisoformat(cap["created_at"]),
            Decimal(meter["baseline_value"]) if meter["baseline_value"] else None,
            datetime.fromisoformat(meter["baseline_at"]) if meter["baseline_at"] else None,
            auto_register=bool(profile["auto_register"]),
        )

    def evaluate_snapshot(self, meter_id: str, capture_id: str) -> None:
        frame = self.load(meter_id, capture_id)
        self.save(frame, analyze(frame), accept_snapshot=True)

    def save(self, frame: Frame, estimate: Estimate, *, accept_snapshot: bool = False) -> None:
        with self.store.lock, self.store.db:
            row = self.store.one(
                "SELECT m.*, l.max_increase_per_hour, c.source FROM meters m "
                "JOIN captures c ON c.meter_id=m.id LEFT JOIN reading_limits l ON l.meter_id=m.id "
                "WHERE m.id=? AND c.id=?",
                (frame.meter_id, frame.capture_id),
            )
            if (
                not row
                or row["profile_revision"] != frame.revision
                or self.examples(frame.meter_id, frame.revision) != frame.examples
            ):
                raise AnalysisError(
                    409,
                    "revision_conflict",
                    "The profile changed. Refresh and check this photo again.",
                )
            if self.store.one(
                "SELECT 1 FROM reading_reviews WHERE capture_id=?", (frame.capture_id,)
            ):
                return
            if accept_snapshot and row["source"] == "snapshot" and estimate.candidate_value:
                estimate = self.accept_reading(row, frame, estimate)
            elif not accept_snapshot and self.store.one(
                "SELECT 1 FROM estimates WHERE capture_id=? AND revision=? AND status='invalid'",
                (frame.capture_id, frame.revision),
            ):
                return
            self.store.db.execute(
                "INSERT OR REPLACE INTO estimates VALUES(?,?,?,?,?,?)",
                (
                    frame.capture_id,
                    frame.revision,
                    estimate.candidate_value,
                    estimate.status,
                    estimate.reason,
                    now(),
                ),
            )

    def accept_reading(self, meter: dict, frame: Frame, estimate: Estimate) -> Estimate:
        assert estimate.candidate_value is not None
        candidate = Decimal(estimate.candidate_value)
        if meter["baseline_value"] is not None and meter["baseline_at"]:
            previous = Decimal(meter["baseline_value"])
            elapsed = frame.captured_at - datetime.fromisoformat(meter["baseline_at"])
            elapsed_us = (elapsed.days * 86400 + elapsed.seconds) * 1_000_000 + elapsed.microseconds
            if elapsed_us <= 0:
                return replace(
                    estimate, status="invalid", reason="The photo predates the current reading."
                )
            if candidate < previous:
                return replace(
                    estimate, status="invalid", reason="The reading is below the last valid value."
                )
            if exceeds_rate(previous, candidate, elapsed_us, Decimal(reading_limit(meter))):
                return replace(
                    estimate,
                    status="invalid",
                    reason="The reading exceeds the maximum consumption per hour.",
                )

        self.record_camera_reading(
            frame.meter_id,
            frame.capture_id,
            frame.revision,
            estimate.candidate_value,
            frame.captured_at.isoformat().replace("+00:00", "Z"),
            "Automatic camera reading",
        )
        return replace(estimate, status="confirmed", reason="Camera reading accepted.")

    def record_camera_reading(
        self, meter_id: str, capture_id: str, revision: int, value: str, stamp: str, reason: str
    ) -> None:
        event = self.store.uid()
        self.store.db.execute(
            "UPDATE publications SET state='superseded' WHERE state='pending' "
            "AND event_id IN (SELECT id FROM baseline_events WHERE meter_id=?)",
            (meter_id,),
        )
        self.store.db.execute(
            "INSERT INTO baseline_events VALUES(?,?,?,?,?)",
            (event, meter_id, value, reason, stamp),
        )
        self.store.db.execute(
            "INSERT INTO reading_reviews VALUES(?,?,?,?)",
            (capture_id, event, revision, value),
        )
        self.store.db.execute(
            "INSERT INTO baseline_history_metadata(event_id,interval_seconds) "
            "SELECT ?,interval_seconds FROM meters WHERE id=?",
            (event, meter_id),
        )
        self.store.db.execute(
            "UPDATE meters SET baseline_value=?,baseline_at=? WHERE id=?",
            (value, stamp, meter_id),
        )
