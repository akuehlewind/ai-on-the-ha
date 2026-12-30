"""Requests for setting up a gauge and for showing its values."""

import logging
from collections.abc import Callable
from datetime import date, datetime
from decimal import Decimal
from math import isfinite
from pathlib import Path
from threading import Lock
from typing import Annotated, Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import cv2
from fastapi import APIRouter, Depends, HTTPException
from PIL import Image
from pydantic import AfterValidator, BaseModel, ConfigDict, Field

from backend.recognition.gauge import reader
from backend.recognition.gauge.labels import LabelReader
from backend.recognition.gauge.proposal import Proposal, propose
from backend.recognition.gauge.scale import Mark, Scale

from .analysis_store import AnalysisError
from .gauges import GaugeStore
from .imaging import orient
from .measurements import Measurements, course
from .units import MeterUnit
from .usage import UsagePeriod

logger = logging.getLogger(__name__)
UNITS = ("bar", "mbar", "psi", "kPa", "MPa", "°C", "°F", "%", "A", "V")
Finite = Annotated[float, AfterValidator(lambda value: finite(value))]


def finite(value: float) -> float:
    if not isfinite(value) or abs(value) >= 1_000_000_000:
        raise ValueError("Enter a smaller number.")
    return value


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class GaugeMark(Input):
    x: Finite
    y: Finite
    value: Finite


class GaugeScale(Input):
    """The center and at least both ends of the scale, clockwise, in the turned photo."""

    x: Finite
    y: Finite
    marks: list[GaugeMark] = Field(min_length=2, max_length=40)


class GaugePhoto(Input):
    capture_id: str
    # Look at this unsaved trial photo of the same camera instead.
    trial_id: str | None = None


class GaugeDraft(GaugePhoto):
    rotation: int = Field(default=0, ge=-180, le=180)
    scale: GaugeScale
    # What a person reads on the instrument. It tells the two ends of the needle apart.
    value: Finite | None = None


class GaugeSave(GaugeDraft):
    expected_revision: int = Field(ge=0)
    value: Finite
    # The unit on the dial. It cannot change anymore once there are readings.
    unit: MeterUnit | None = None


class GaugeReading(BaseModel):
    value: str | None = None
    # Where the needle points to, in degrees clockwise from the top.
    needle: float | None = None
    problem: str | None = None


class GaugeCircle(BaseModel):
    x: float
    y: float
    radius: float


class GaugeSuggestion(BaseModel):
    rotation: int
    width: int
    height: int
    circle: GaugeCircle | None = None
    # Instruments with two units have two scales. The most complete one comes first.
    scales: list[GaugeScale]
    readings: list[GaugeReading]
    unit: str | None = None


class GaugeSetup(BaseModel):
    revision: int
    capture_id: str
    rotation: int
    scale: GaugeScale
    needle: float


def to_scale(body: GaugeScale) -> Scale:
    try:
        return Scale(body.x, body.y, tuple(Mark(**mark.model_dump()) for mark in body.marks))
    except ValueError as exc:
        raise AnalysisError(422, "scale_invalid", str(exc)) from exc


def from_scale(scale: Scale) -> GaugeScale:
    marks = [GaugeMark(x=mark.x, y=mark.y, value=mark.value) for mark in scale.marks]
    return GaugeScale(x=scale.x, y=scale.y, marks=marks)


def inside(image: Image.Image, scale: Scale) -> bool:
    """Allow a dial that is cut off a little."""
    spare = max(image.size) / 4
    return all(
        -spare <= point.x <= image.width + spare and -spare <= point.y <= image.height + spare
        for point in (scale, *scale.marks)
    )


def look(image: Image.Image, scale: Scale, value: float | None) -> tuple[GaugeReading, float]:
    """Read the needle of a photo that is about to become the reference."""
    if not inside(image, scale):
        return GaugeReading(problem=reader.FACE_UNCLEAR), 0
    if value is not None and not scale.low <= value <= scale.high:
        return GaugeReading(problem="The value is not on the scale."), 0
    found = reader.reference_needle(image, scale, value)
    if not found:
        return GaugeReading(problem=reader.NEEDLE_UNCLEAR), 0
    result = scale.value(found.angle)
    if result is None:
        return GaugeReading(needle=found.angle, problem=reader.OFF_SCALE), found.angle
    return GaugeReading(value=scale.settled(result, None), needle=found.angle), found.angle


def check_value(gauges: GaugeStore, meter: dict[str, Any], value: str) -> str:
    """Only a gauge has values below zero. They cannot be outside its scale."""
    if meter["quantity"] != "gauge":
        if value.startswith("-"):
            raise HTTPException(422, "The reading must not be negative.")
        return value
    known = gauges.scale(meter["id"], meter["profile_revision"])
    if known and not known[0].low <= float(value) <= known[0].high:
        raise HTTPException(422, "The value is not on the scale.")
    return format(abs(Decimal(value)), "f") if Decimal(value) == 0 else value


def gauge_routes(
    gauges: GaugeStore,
    models: Path,
    draft_photo: Callable[[str, Any], tuple[dict[str, Any], Image.Image]],
    keep_trial: Callable[[str, str], str],
) -> APIRouter:
    router = APIRouter(prefix="/api/v1/meters/{meter_id}")
    one_at_a_time = Lock()

    def gauge(meter_id: str) -> dict[str, Any]:
        meter = gauges.store.one("SELECT * FROM meters WHERE id=?", (meter_id,))
        if not meter or meter["quantity"] != "gauge":
            raise HTTPException(404, "Gauge was not found.")
        return meter

    Gauge = Annotated[dict[str, Any], Depends(gauge)]

    def suggest(image: Image.Image) -> Proposal:
        # The networks need much memory. A small server cannot hold them twice.
        with one_at_a_time:
            try:
                labels = LabelReader(models) if LabelReader.available(models) else None
                return propose(image, labels)
            except cv2.error:
                # Without the numbers, the scale can still be set by hand.
                logger.warning("The numbers on the gauge could not be read")
                return propose(image, None)

    @router.post("/gauge-suggestion")
    def suggest_scale(meter: Gauge, body: GaugePhoto) -> GaugeSuggestion:
        _, image = draft_photo(meter["id"], body)
        found = suggest(image)
        shown = orient(image, found.rotation)
        return GaugeSuggestion(
            rotation=found.rotation,
            width=shown.width,
            height=shown.height,
            circle=found.circle and GaugeCircle(**vars(found.circle)),
            scales=[from_scale(scale) for scale in found.scales],
            readings=[look(shown, scale, None)[0] for scale in found.scales],
            unit=found.unit,
        )

    @router.post("/gauge-preview")
    def preview_gauge(meter: Gauge, body: GaugeDraft) -> GaugeReading:
        _, image = draft_photo(meter["id"], body)
        return look(orient(image, body.rotation), to_scale(body.scale), body.value)[0]

    @router.put("/gauge")
    def save_gauge(meter: Gauge, body: GaugeSave) -> GaugeSetup:
        capture, image = draft_photo(meter["id"], body)
        scale = to_scale(body.scale)
        reading, needle = look(orient(image, body.rotation), scale, body.value)
        if reading.value is None:
            raise AnalysisError(422, "needle_unclear", reading.problem or reader.NEEDLE_UNCLEAR)
        # A refused setup must not change the light, so check before keeping the trial photo.
        gauges.check_setup(meter["id"], body.expected_revision, body.unit)
        capture_id = keep_trial(meter["id"], body.trial_id) if body.trial_id else capture["id"]
        gauges.save_setup(
            meter["id"], capture_id, body.expected_revision, body.rotation, scale, needle, body.unit
        )
        return get_gauge(gauge(meter["id"]))

    @router.get("/gauge")
    def get_gauge(meter: Gauge) -> GaugeSetup:
        revision = meter["profile_revision"]
        known = gauges.scale(meter["id"], revision)
        if not known:
            raise AnalysisError(404, "profile_not_found", "Set up the scale of this gauge.")
        row = gauges.store.one(
            "SELECT p.reference_capture_id,o.degrees FROM profiles p JOIN profile_orientation o "
            "ON o.meter_id=p.meter_id AND o.revision=p.revision "
            "WHERE p.meter_id=? AND p.revision=?",
            (meter["id"], revision),
        )
        assert row
        scale, needle = known
        return GaugeSetup(
            revision=revision,
            capture_id=row["reference_capture_id"],
            rotation=row["degrees"],
            scale=from_scale(scale),
            needle=needle,
        )

    @router.get("/measurements")
    def measurements(
        meter: Gauge, period: UsagePeriod = "day", on: date | None = None, zone: str = "UTC"
    ) -> Measurements:
        try:
            local_zone = ZoneInfo(zone)
            anchor = on or datetime.now(local_zone).date()
            if not 1970 < anchor.year < 9998:
                raise ValueError("Invalid calendar year")
            return course(gauges.store, meter["id"], period, anchor, local_zone)
        except (ValueError, ZoneInfoNotFoundError, OverflowError) as exc:
            raise HTTPException(422, "Choose a valid date and time zone.") from exc

    return router
