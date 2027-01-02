"""Store the scale of a gauge and decide which of its readings count.

Gauges share the photos, readings and deliveries of all meters. Their recognition is separate:
the digit reader never sees a gauge, and this module refuses every other meter.
"""

import json
from dataclasses import asdict, dataclass, replace
from datetime import datetime, timedelta
from typing import Any

from PIL import Image

from backend.recognition.analysis import Estimate
from backend.recognition.gauge import reader
from backend.recognition.gauge.scale import Mark, Scale

from . import readings
from .analyses import Priority
from .analysis_store import AnalysisError, AnalysisStore
from .flow import expires_after
from .imaging import ImageError, decode_jpeg, orient
from .store import now

# A change of more than this part of the scale has to show on a second photo.
JUMP = 0.25
WAITING = "The value changed a lot. The next photo has to confirm it."


@dataclass(frozen=True)
class GaugeFrame:
    meter_id: str
    capture_id: str
    revision: int
    image: Image.Image
    reference: Image.Image
    scale: Scale
    needle: float
    captured_at: datetime
    previous: float | None
    examples: tuple[()] = ()


def dump_scale(scale: Scale, needle: float) -> str:
    return json.dumps({**asdict(scale), "needle": needle})


def load_scale(text: str) -> tuple[Scale, float]:
    row = json.loads(text)
    return Scale(row["x"], row["y"], tuple(Mark(**m) for m in row["marks"])), row["needle"]


def read_gauge(frame: GaugeFrame) -> Estimate:
    result = reader.read(frame.image, frame.reference, frame.scale, frame.needle)
    value = None if result.value is None else frame.scale.settled(result.value, frame.previous)
    return Estimate(
        frame.capture_id,
        frame.revision,
        "unreadable" if value is None else "needs_review",
        result.reason or "Check the value against the photo.",
        value,
    )


def area(scale: Scale, size: tuple[int, int]) -> dict[str, Any]:
    """Describe the dial as a reading area, so that a meter counts as set up."""
    reach = 1.15 * scale.radius
    left, top = max(0, int(scale.x - reach)), max(0, int(scale.y - reach))
    right, bottom = min(size[0], int(scale.x + reach)), min(size[1], int(scale.y + reach))
    return {
        "id": "gauge",
        "label": "Gauge",
        "x": left,
        "y": top,
        "width": right - left,
        "height": bottom - top,
        "kind": "gauge",
        "decimal_place": 0,
        "zero_degrees": 0,
        "clockwise": True,
    }


class GaugeStore(AnalysisStore):
    def scale(self, meter_id: str, revision: int) -> tuple[Scale, float] | None:
        row = self.store.one(
            "SELECT scale FROM gauge_scales WHERE meter_id=? AND revision=?", (meter_id, revision)
        )
        return load_scale(row["scale"]) if row else None

    def photo(self, artifact: str, rotation: int) -> Image.Image:
        try:
            if not artifact:
                raise FileNotFoundError("Photo was released")
            return orient(decode_jpeg((self.artifacts / artifact).read_bytes()), rotation)
        except (OSError, ImageError) as exc:
            raise AnalysisError(
                409, "artifact_unavailable", "Capture image is missing or invalid."
            ) from exc

    def load_gauge(self, meter_id: str, capture_id: str) -> GaugeFrame:
        with self.store.lock:
            meter = self.store.one("SELECT * FROM meters WHERE id=?", (meter_id,))
            capture = self.store.one(
                "SELECT * FROM captures WHERE id=? AND meter_id=?", (capture_id, meter_id)
            )
            if not meter or meter["quantity"] != "gauge" or not capture:
                raise AnalysisError(404, "not_found", "Capture was not found.")
            if not self.store.capture_from_current_camera(meter_id, capture_id):
                raise AnalysisError(
                    409, "camera_changed", "Choose a photo from the replacement camera."
                )
            revision = meter["profile_revision"]
            known = self.scale(meter_id, revision)
            profile = self.store.one(
                "SELECT c.width,c.height,c.artifact,o.degrees FROM profiles p "
                "JOIN captures c ON c.id=p.reference_capture_id "
                "JOIN profile_orientation o ON o.meter_id=p.meter_id AND o.revision=p.revision "
                "WHERE p.meter_id=? AND p.revision=?",
                (meter_id, revision),
            )
            if not known or not profile:
                raise AnalysisError(404, "profile_not_found", "Set up the scale of this gauge.")
            if (capture["width"], capture["height"]) != (profile["width"], profile["height"]):
                raise AnalysisError(
                    422,
                    "dimensions_mismatch",
                    "Choose a photo with the same dimensions as the saved reference.",
                )
        # Never compare a photo with itself instead of a missing reference.
        image = self.photo(capture["artifact"], profile["degrees"])
        reference = self.photo(profile["artifact"], profile["degrees"])
        value = meter["baseline_value"]
        return GaugeFrame(
            meter_id,
            capture_id,
            revision,
            image,
            reference,
            *known,
            datetime.fromisoformat(capture["created_at"]),
            float(value) if value is not None else None,
        )

    def evaluate(
        self, meter_id: str, capture_id: str, priority: Priority, *, accept: bool = False
    ) -> Estimate:
        frame = self.load_gauge(meter_id, capture_id)
        estimate = self.read_photo(frame, read_gauge, frame, priority=priority)
        self.save(frame, estimate, accept_snapshot=accept)
        return estimate

    def accept_reading(self, meter: dict, frame: Any, estimate: Estimate) -> Estimate:
        """Values may rise and fall, but a big change needs a second scheduled photo."""
        assert estimate.candidate_value is not None
        if meter["baseline_value"] is not None and meter["baseline_at"]:
            elapsed = frame.captured_at - datetime.fromisoformat(meter["baseline_at"])
            if elapsed <= timedelta():
                return replace(
                    estimate, status="invalid", reason="The photo predates the current reading."
                )
            previous, value = float(meter["baseline_value"]), float(estimate.candidate_value)
            recent = elapsed.total_seconds() < expires_after(meter["interval_seconds"])
            if (
                recent
                and self.jumps(frame.scale, previous, value)
                and not self.confirmed_by_last_photo(frame, previous, value)
            ):
                return replace(estimate, status="invalid", reason=WAITING)
        readings.record_photo(
            self.store,
            frame.meter_id,
            frame.capture_id,
            frame.revision,
            estimate.candidate_value,
            frame.captured_at.isoformat().replace("+00:00", "Z"),
            readings.AUTOMATIC,
        )
        return replace(estimate, status="confirmed", reason="Camera reading accepted.")

    @staticmethod
    def jumps(scale: Scale, previous: float, value: float) -> bool:
        return abs(value - previous) > JUMP * (scale.high - scale.low)

    def confirmed_by_last_photo(self, frame: GaugeFrame, previous: float, value: float) -> bool:
        """Pressure can keep changing, so the last photo only has to show the same direction."""
        last = self.store.one(
            "SELECT e.candidate,e.reason FROM captures c JOIN estimates e ON e.capture_id=c.id "
            "WHERE c.meter_id=? AND c.source='snapshot' AND e.revision=? AND c.created_at<? "
            "AND e.status<>'needs_review' "
            "ORDER BY c.created_at DESC,c.rowid DESC LIMIT 1",
            (
                frame.meter_id,
                frame.revision,
                frame.captured_at.isoformat().replace("+00:00", "Z"),
            ),
        )
        if not last or last["reason"] != WAITING:
            return False
        waiting = float(last["candidate"])
        return (waiting > previous) == (value > previous)

    def check_setup(
        self, meter_id: str, expected_revision: int, unit: str | None
    ) -> dict[str, Any]:
        meter = self.store.one("SELECT * FROM meters WHERE id=?", (meter_id,))
        if not meter:
            raise AnalysisError(404, "not_found", "Gauge was not found.")
        if meter["profile_revision"] != expected_revision:
            raise AnalysisError(409, "revision_conflict", "Profile changed; reload before saving.")
        if unit not in (None, meter["unit"]) and self.store.one(
            "SELECT 1 FROM baseline_events WHERE meter_id=:meter "
            "UNION ALL SELECT 1 FROM gauge_quarters WHERE meter_id=:meter",
            {"meter": meter_id},
        ):
            raise AnalysisError(
                409, "unit_fixed", "The unit cannot change once there are readings."
            )
        return meter

    def save_setup(
        self,
        meter_id: str,
        capture_id: str,
        expected_revision: int,
        rotation: int,
        scale: Scale,
        needle: float,
        unit: str | None = None,
    ) -> int:
        with self.store.lock, self.store.db as db:
            meter = self.check_setup(meter_id, expected_revision, unit)
            capture = self.store.one("SELECT * FROM captures WHERE id=?", (capture_id,))
            if not capture:
                raise AnalysisError(404, "not_found", "Capture was not found.")
            if unit is not None and unit != meter["unit"]:
                db.execute("UPDATE meters SET unit=? WHERE id=?", (unit, meter_id))
            latest = db.execute(
                "SELECT COALESCE(MAX(revision),0) FROM profiles WHERE meter_id=?", (meter_id,)
            ).fetchone()[0]
            revision = int(latest) + 1
            size = capture["width"], capture["height"]
            if rotation % 180:
                size = size[1], size[0]
            db.execute(
                "INSERT INTO profiles VALUES(?,?,?,?,?)",
                (meter_id, revision, capture_id, json.dumps([area(scale, size)]), now()),
            )
            db.execute(
                "INSERT INTO profile_orientation(meter_id,revision,degrees) VALUES(?,?,?)",
                (meter_id, revision, rotation),
            )
            db.execute(
                "INSERT INTO gauge_scales VALUES(?,?,?)",
                (meter_id, revision, dump_scale(scale, needle)),
            )
            db.execute("UPDATE meters SET profile_revision=? WHERE id=?", (revision, meter_id))
            value = scale.value(needle)
            at = capture["created_at"]
            if value is None:
                return revision
            if meter["baseline_at"] == at and self.correct_reading(
                meter_id, capture_id, scale.settled(value, None)
            ):
                return revision
            if not meter["baseline_at"] or meter["baseline_at"] < at:
                readings.record_photo(
                    self.store,
                    meter_id,
                    capture_id,
                    revision,
                    scale.settled(value, None),
                    at,
                    "Initial reading confirmed during setup",
                )
        return revision

    def correct_reading(self, meter_id: str, capture_id: str, value: str) -> bool:
        """A corrected scale also corrects the current reading if it came from this photo."""
        current = readings.latest(self.store, meter_id)
        if not current or not self.store.one(
            "SELECT 1 FROM reading_reviews WHERE event_id=? AND capture_id=?",
            (current["id"], capture_id),
        ):
            return False
        if current["value"] != value:
            readings.edit(self.store, meter_id, current["id"], value)
            self.store.db.execute(
                "UPDATE meters SET baseline_value=? WHERE id=?", (value, meter_id)
            )
            self.store.db.execute("DELETE FROM publications WHERE event_id=?", (current["id"],))
        return True
