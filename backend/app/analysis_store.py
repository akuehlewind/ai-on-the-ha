"""SQLite and local image adapter for meter analysis."""

import json
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from decimal import Decimal
from functools import lru_cache
from pathlib import Path
from threading import Lock
from typing import Any

import numpy as np
from PIL import Image

from backend.recognition.alignment import (
    AlignmentError,
    Area,
    align,
    registration_transform,
    turned,
    upright_turn,
)
from backend.recognition.analysis import Estimate, Frame, analyze

from . import doubts, readings
from .analyses import Analyses, Closed, Priority, Unfinished
from .camera_movement import CameraMovement
from .imaging import ImageError, decode_jpeg, orient
from .store import Store, now

UNFINISHED = "analysis_unfinished"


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


@dataclass(frozen=True)
class Placement:
    """How the saved areas lie in a photo that is shown as upright as the reference."""

    rotation: int
    turn: int
    width: int
    height: int
    saved_width: int
    saved_height: int
    matrix: tuple[tuple[float, float, float], tuple[float, float, float]]
    review: bool
    # Readings and photos follow the camera without the help of a person.
    automatic: bool


class AnalysisStore:
    def __init__(self, store: Store, artifacts: Path, analyses: Analyses | None = None):
        self.store = store
        self.artifacts = artifacts
        self.movement = CameraMovement()
        self.analyses = analyses or Analyses()
        self._placement_lock = Lock()
        self._placements = lru_cache(maxsize=64)(self._find_placement)

    def calculate[T](
        self,
        function: Callable[..., T],
        *arguments: Any,
        priority: Priority,
        meter_id: str,
        replaces: str | None = None,
    ) -> T:
        """Run a calculation in a process of its own. The database must not be locked meanwhile."""
        try:
            return self.analyses.run(
                function, *arguments, priority=priority, meter_id=meter_id, replaces=replaces
            )
        except Unfinished as exc:
            raise AnalysisError(503, UNFINISHED, "This did not work. Try again.") from exc
        except Closed as exc:
            raise AnalysisError(503, "app_stopped", "This did not work. Try again.") from exc

    def read_photo(
        self,
        frame: Any,
        function: Callable[..., Estimate],
        *arguments: Any,
        priority: Priority,
    ) -> Estimate:
        """Read a saved photo. One that cannot be finished counts as unreadable."""
        try:
            return self.calculate(function, *arguments, priority=priority, meter_id=frame.meter_id)
        except AnalysisError as exc:
            if exc.code != UNFINISHED or priority > Priority.SCHEDULED:
                raise
            return Estimate(
                frame.capture_id, frame.revision, "unreadable", "The last photo could not be read."
            )

    def placement(
        self, meter_id: str, capture_id: str, revision: int, *, search: bool = False
    ) -> Placement:
        """Follow a moved or turned camera.

        `search` also looks for the meter where readings do not follow it by themselves.
        """
        # The photo and its areas are requested together and share one search.
        with self._placement_lock:
            found = self._placements(meter_id, capture_id, revision, False)
            if search and (isinstance(found, str) or not found.automatic):
                found = self._placements(meter_id, capture_id, revision, True)
        if isinstance(found, str):
            raise AlignmentError(found)
        return found

    def _find_placement(
        self, meter_id: str, capture_id: str, revision: int, search: bool
    ) -> Placement | str:
        frame = self.load(meter_id, capture_id, with_reference=search)
        if frame.revision != revision:
            raise AnalysisError(409, "revision_conflict", "Refresh to see the new reading areas.")
        areas = frame.areas
        follows = frame.auto_register or any(
            a.kind == "anchor" or a.kind == "dial" and a.width >= 40 for a in areas
        )
        try:
            try:
                dx, dy = align(frame.reference, frame.image, areas)
            except AlignmentError:
                if not search:
                    raise
                # Fixed landmarks cannot follow a turned camera, but the meter face can.
                areas = tuple(replace(a, kind="digit") if a.kind == "anchor" else a for a in areas)
                dx, dy = 0, 0
                follows = False
            matrix = registration_transform(
                frame.reference, frame.image, areas, force=search or frame.auto_register
            )
        except AlignmentError as exc:
            return str(exc)
        if matrix is None:
            matrix = np.array([[1, 0, dx], [0, 1, dy]], dtype=float)
        saved = self.store.one(
            "SELECT c.width,c.height,coalesce(o.degrees,0) AS degrees,"
            "coalesce(o.flip_horizontal,0)<>coalesce(o.flip_vertical,0) AS mirrored "
            "FROM captures c LEFT JOIN profile_orientation o ON o.meter_id=? AND o.revision=? "
            "WHERE c.id=?",
            (meter_id, revision, capture_id),
        )
        known = self.store.one(
            "SELECT turn FROM automatic_views WHERE meter_id=? AND revision=?", (meter_id, revision)
        )
        turn = upright_turn(matrix, known["turn"] if known else 0)
        if not known or known["turn"] != turn:
            # The part of the photo that is shown stays as long as it still fits the meter.
            self.store.execute(
                "INSERT INTO automatic_views(meter_id,revision,turn) VALUES(?,?,?) "
                "ON CONFLICT(meter_id) DO UPDATE SET revision=excluded.revision,turn=excluded.turn",
                (meter_id, revision, turn),
            )
        # A photo is turned first and then mirrored, which reverses the direction.
        rotation = saved["degrees"] + (-turn if saved["mirrored"] else turn)
        rotation = (rotation + 180) % 360 - 180
        size = orient(Image.new("1", (saved["width"], saved["height"])), rotation).size
        matrix = turned(matrix, turn, frame.image.size, size)
        centers = np.array([[a.x + a.width / 2, a.y + a.height / 2, 1] for a in areas])
        distance = np.abs(centers @ matrix.T - centers[:, :2]).max()
        smallest = min(min(a.width, a.height) for a in areas)
        first, second = ((float(a), float(b), float(c)) for a, b, c in matrix)
        return Placement(
            rotation=rotation,
            turn=turn,
            width=size[0],
            height=size[1],
            saved_width=frame.image.width,
            saved_height=frame.image.height,
            matrix=(first, second),
            automatic=frame.auto_register,
            review=search
            and bool(
                (turn and not frame.auto_register) or (not follows and distance > smallest / 4)
            ),
        )

    def examples(self, meter_id: str, revision: int) -> tuple[tuple[str, str, int, bytes], ...]:
        rows = self.store.rows(
            "SELECT capture_id,region_id,digit,feature FROM digit_examples "
            "WHERE meter_id=? AND revision=? ORDER BY capture_id,region_id",
            (meter_id, revision),
        )
        return tuple((r["capture_id"], r["region_id"], r["digit"], r["feature"]) for r in rows)

    def load(
        self,
        meter_id: str,
        capture_id: str,
        other_photo: Image.Image | None = None,
        *,
        with_reference: bool = False,
    ) -> Frame:
        """Load a saved photo, or another one of the same meter that is not saved yet."""
        with self.store.lock:
            meter = self.store.one(
                "SELECT m.*,l.max_increase_per_hour FROM meters m "
                "LEFT JOIN reading_limits l ON l.meter_id=m.id WHERE m.id=?",
                (meter_id,),
            )
            if not meter:
                raise AnalysisError(404, "not_found", "Meter was not found.")
            if meter["quantity"] == "gauge":
                raise AnalysisError(409, "gauge", "This action is not available for a gauge.")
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
                with_reference
                or profile["auto_register"]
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
            trusted = doubts.trusted(self.store, meter, doubts.face(areas))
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
            limit=Decimal(reading_limit(meter)) if trusted else None,
        )

    def digits(self, meter_id: str, capture_id: str, revision: int) -> dict[str, int | None]:
        """Return what each area of a saved photo showed, without changing its result."""
        frame = self.load(meter_id, capture_id)
        if frame.revision != revision:
            raise AnalysisError(409, "revision_conflict", "Refresh to see the new reading areas.")
        known = self.store.one(
            "SELECT candidate FROM estimates WHERE capture_id=? AND revision=? "
            "AND candidate IS NOT NULL",
            (capture_id, revision),
        )
        if not known:
            estimate = self.calculate(analyze, frame, priority=Priority.PREVIEW, meter_id=meter_id)
            return {region.id: region.digit for region in estimate.regions}
        # Later readings could change the decision about a turning wheel, so keep the first one.
        value = Decimal(known["candidate"])
        return {
            area.id: int(value.scaleb(-area.decimal_place)) % 10
            for area in frame.areas
            if area.kind != "anchor"
        }

    def evaluate(self, meter_id: str, capture_id: str, priority: Priority) -> Estimate:
        frame = self.load(meter_id, capture_id)
        estimate = self.read_photo(frame, analyze, frame, priority=priority)
        self.save(frame, estimate)
        return estimate

    def evaluate_snapshot(self, meter_id: str, capture_id: str) -> Estimate:
        frame = self.load(meter_id, capture_id)
        estimate = self.read_photo(frame, analyze, frame, priority=Priority.SCHEDULED)
        self.save(frame, estimate, accept_snapshot=True)
        return estimate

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
                "SELECT 1 FROM reading_reviews WHERE capture_id=? UNION ALL "
                "SELECT 1 FROM estimates WHERE capture_id=? AND status='confirmed'",
                (frame.capture_id, frame.capture_id),
            ):
                return
            if accept_snapshot and row["source"] == "snapshot" and estimate.room is not None:
                self.movement.add(
                    frame.meter_id,
                    frame.revision,
                    frame.captured_at,
                    estimate.room,
                )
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
            elapsed = frame.captured_at - datetime.fromisoformat(meter["baseline_at"])
            if elapsed <= timedelta():
                return replace(
                    estimate, status="invalid", reason="The photo predates the current reading."
                )
        at = frame.captured_at.isoformat().replace("+00:00", "Z")
        limit = Decimal(reading_limit(meter))
        verdict = doubts.judge(self.store, meter, candidate, at, limit, doubts.face(frame.areas))
        if verdict == "restart":
            # Nobody knows what was used in the meantime, so a new series starts here.
            event = readings.add(
                self.store,
                frame.meter_id,
                estimate.candidate_value,
                readings.AUTOMATIC,
                at,
                reset=True,
            )
            self.store.db.execute(
                "INSERT INTO reading_reviews VALUES(?,?,?,?)",
                (frame.capture_id, event, frame.revision, estimate.candidate_value),
            )
            readings.count_usage(self.store, frame.meter_id, event)
            return replace(estimate, status="confirmed", reason="Camera reading accepted.")
        if verdict != "accept":
            return replace(estimate, status="invalid", reason=verdict)
        readings.record_photo(
            self.store,
            frame.meter_id,
            frame.capture_id,
            frame.revision,
            estimate.candidate_value,
            at,
            readings.AUTOMATIC,
        )
        return replace(estimate, status="confirmed", reason="Camera reading accepted.")
