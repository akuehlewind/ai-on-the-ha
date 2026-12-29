"""Analyze a saved frame through a storage port shared by scheduled and interactive use."""

from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Protocol

from PIL import Image, ImageStat

from .alignment import AlignmentError, Area, align, registered_photo
from .dial import dial_digit, pointer_angle
from .glyphs import read_wheel
from .segments import read_segments
from .templates import (
    matches_reference_glyph,
    read_digit,
    read_printed_digit,
    signature,
    split_wheel,
    wheel_samples,
)
from .validation import Position, assemble


@dataclass(frozen=True)
class Frame:
    meter_id: str
    capture_id: str
    revision: int
    areas: tuple[Area, ...]
    image: Image.Image
    reference: Image.Image
    examples: tuple[tuple[str, str, int, bytes], ...]
    captured_at: datetime
    baseline: Decimal | None
    baseline_at: datetime | None
    auto_register: bool = False


@dataclass(frozen=True)
class Reading:
    id: str
    label: str
    width: int
    height: int
    mean_brightness: float
    digit: int | None
    example: int | None
    can_label: bool
    guidance: str


@dataclass(frozen=True)
class Estimate:
    capture_id: str
    profile_revision: int
    status: str
    reason: str
    candidate_value: str | None = None
    regions: tuple[Reading, ...] = ()
    learned_digits: tuple[int, ...] = ()
    dx: int = 0
    dy: int = 0
    warnings: tuple[str, ...] = ()


class AnalysisPort(Protocol):
    def load(self, meter_id: str, capture_id: str) -> Frame: ...
    def save(self, frame: Frame, estimate: Estimate) -> None: ...


def plausibility(frame: Frame, value: Decimal) -> tuple[str, ...]:
    if frame.baseline is None or frame.baseline_at is None:
        return ("baseline_required",)
    warnings = []
    elapsed = frame.captured_at - frame.baseline_at
    if elapsed <= timedelta():
        warnings.append("out_of_order")
    elif elapsed > timedelta(days=1):
        warnings.append("gap_requires_confirmation")
    if value < frame.baseline:
        warnings.append("counter_decreased")
    return tuple(warnings)


def analyze(frame: Frame) -> Estimate:
    try:
        dx, dy = align(frame.reference, frame.image, frame.areas)
        image = registered_photo(
            frame.reference, frame.image, frame.areas, force=frame.auto_register
        )
    except AlignmentError as exc:
        return Estimate(
            frame.capture_id, frame.revision, "unreadable", str(exc), warnings=("alignment_failed",)
        )
    samples = [(digit, feature) for _, _, digit, feature in frame.examples]
    labels = {
        region: digit for capture, region, digit, _ in frame.examples if capture == frame.capture_id
    }
    angles = {
        a.decimal_place: pointer_angle(image.crop(a.box(dx, dy)))
        for a in frame.areas
        if a.kind == "dial"
    }
    phases = {
        a.decimal_place: ((angle - a.zero_degrees) * (1 if a.clockwise else -1)) % 360
        for a in frame.areas
        if a.kind == "dial" and (angle := angles[a.decimal_place]) is not None
    }
    reference_digits = {}
    reference_samples = []
    if frame.reference is not frame.image:
        for a in frame.areas:
            if a.kind == "digit":
                crop = frame.reference.crop(a.box())
                known = read_printed_digit(crop)
                if known is not None and not split_wheel(crop):
                    reference_digits[a.id] = (known, crop)
                    reference_samples.extend(wheel_samples(crop, known))
    regions = []
    positions = []
    for area in frame.areas:
        if area.kind == "anchor":
            continue
        roi = image.crop(area.box(dx, dy))
        can_label = False
        if area.kind == "dial":
            angle = angles[area.decimal_place]
            digit = (
                dial_digit(
                    angle, area.zero_degrees, area.clockwise, phases.get(area.decimal_place - 1)
                )
                if angle is not None
                else None
            )
            guidance = "Center the red pointer and include the whole dial."
        elif area.kind == "segments":
            digit = read_segments(roi)
            guidance = "Frame one full seven-segment cell."
        elif area.kind == "digit" and split_wheel(roi):
            digit = None
            guidance = "Wheel between digits. Wait for the next clear photo."
        elif area.kind == "digit":
            can_label = signature(roi) is not None
            digit = read_digit(roi, samples) if can_label else None
            if digit is None:
                digit = read_wheel(roi, read_printed_digit(roi, reference_samples))
            if digit is None and area.id in reference_digits:
                known, crop = reference_digits[area.id]
                if matches_reference_glyph(crop, roi):
                    digit = known
            guidance = (
                "Center one complete digit inside the frame."
                if can_label
                else "Check contrast and frame a single digit."
            )
        else:
            raise ValueError("Unsupported area kind.")
        if digit is not None:
            positions.append(Position(digit, area.decimal_place))
        regions.append(
            Reading(
                area.id,
                area.label,
                roi.width,
                roi.height,
                round(ImageStat.Stat(roi.convert("L")).mean[0], 4),
                digit,
                labels.get(area.id),
                can_label,
                guidance if digit is None else "",
            )
        )
    value = None
    warnings: tuple[str, ...] = ()
    reason = "Check the areas marked with a question mark."
    if len(positions) == len(regions):
        try:
            number = assemble(positions)
            value = format(number, "f")
            warnings = plausibility(frame, number)
            reason = "Check the digits against the photo."
        except ValueError:
            reason = "Use each decimal place once, without gaps."
    return Estimate(
        frame.capture_id,
        frame.revision,
        "needs_review" if value is not None else "unreadable",
        reason,
        value,
        tuple(regions),
        tuple(sorted({digit for digit, _ in samples})),
        dx,
        dy,
        warnings,
    )


def evaluate(port: AnalysisPort, meter_id: str, capture_id: str) -> Estimate:
    frame = port.load(meter_id, capture_id)
    result = analyze(frame)
    port.save(frame, result)
    return result
