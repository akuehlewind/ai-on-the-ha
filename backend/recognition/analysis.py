"""Analyze a saved frame through a storage port shared by scheduled and interactive use."""

from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from decimal import Decimal
from itertools import product
from math import atan, degrees, prod
from typing import Protocol

import numpy as np
from PIL import Image, ImageStat

from .alignment import (
    AlignmentError,
    Area,
    align,
    center_shift,
    edge_room,
    registration_transform,
    warped,
)
from .carry import resting_digits, settle_wheels
from .dial import dial_digit, pointer_angle
from .exposure import brightened
from .glyphs import confirms_digit, likely_digits, read_wheel, shows_whole_digit
from .hidden import (
    digit_offset,
    has_scale,
    on_dark_wheel,
    on_paper,
    read_dark_wheel,
    read_hidden_turn,
)
from .segments import read_segments
from .templates import (
    matches_reference_glyph,
    read_digit,
    read_printed_digit,
    signature,
    split_wheel,
    wheel_samples,
)
from .turning import Turn, likely_turns
from .validation import Position, assemble, exceeds_rate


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
    limit: Decimal | None = None  # The highest increase per hour, if the last value is trusted.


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
    # How far the meter moved in the photo since the areas were saved, in pixels.
    shift: tuple[int, int] = (0, 0)
    # The space between the areas and the edge, as a share of the longer side of the photo.
    room: float | None = None


class AnalysisPort(Protocol):
    def load(self, meter_id: str, capture_id: str) -> Frame: ...
    def save(self, frame: Frame, estimate: Estimate) -> None: ...


def register_tilt(areas: tuple[Area, ...]) -> float:
    """Return the clockwise slope of a straight row of digit areas in degrees."""
    digits = [a for a in areas if a.kind == "digit"]
    if len(digits) < 3:
        return 0.0
    x = np.array([a.x + a.width / 2 for a in digits])
    y = np.array([a.y + a.height / 2 for a in digits])
    if np.ptp(x) < 2 * max(a.width for a in digits):
        return 0.0
    slope, offset = (float(v) for v in np.polyfit(x, y, 1))
    # Loosely placed frames say nothing about the photo. A few degrees do no harm.
    uneven = np.abs(y - slope * x - offset).max() > 0.08 * min(a.height for a in digits)
    tilt = degrees(atan(slope))
    return tilt if not uneven and 3 < abs(tilt) < 20 else 0.0


def upright_digit(image: Image.Image, box: tuple[int, int, int, int], tilt: float) -> Image.Image:
    """Cut out a digit and turn it upright when the whole register is tilted."""
    if not tilt:
        return image.crop(box)
    left, top, right, bottom = box
    margin = (bottom - top + right - left) // 4
    outer = max(0, left - margin), max(0, top - margin)
    around = image.crop(
        (*outer, min(image.width, right + margin), min(image.height, bottom + margin))
    )
    center = (left + right) / 2 - outer[0], (top + bottom) / 2 - outer[1]
    turned = around.rotate(tilt, resample=Image.Resampling.BICUBIC, center=center)
    x, y = left - outer[0], top - outer[1]
    return turned.crop((x, y, x + right - left, y + bottom - top))


def whole_digit(
    image: Image.Image, samples: list[tuple[int, bytes]] | None = None, dark: bool = True
) -> int | None:
    """Read a wheel that shows one digit.

    A bold 0 that fills its window looks like a light 1 on a dark wheel. So if most wheels of the
    register are light, this one is light as well.
    """
    if dark and on_dark_wheel(image):
        return read_dark_wheel(image)
    return read_wheel(image, read_printed_digit(image, samples))


def wheel_turns(image: Image.Image, last: bool, dark: bool) -> tuple[Turn, ...]:
    """Return the positions between two digits that the wheel can have."""
    if not (dark and on_dark_wheel(image)):
        return likely_turns(image)
    turn = read_hidden_turn(image, last)
    return () if turn is None else (turn,)


def shifted_turn(image: Image.Image, box: tuple[int, int, int, int], tilt: float) -> Turn | None:
    """Look a little above and below for a digit that rests beside the middle of a dark wheel."""
    x, y, right, bottom = box
    height = bottom - y
    for share in (0.1, -0.1, 0.2, -0.2):
        move = round(share * height)
        window = upright_digit(image, (x, y + move, right, bottom + move), tilt)
        digit = read_dark_wheel(window) if on_dark_wheel(window) else None
        if digit is not None:
            # The next digit comes from below. Two digits are about as far apart as the window.
            below = move / height + digit_offset(window)
            return Turn((digit - 1) % 10, 1 - below) if below > 0 else Turn(digit, -below)
    return None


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


WHEEL_MOVING = "Wheel between digits. Wait for the next clear photo."


def light_may_help(estimate: Estimate) -> bool:
    """A wheel between two digits only needs time, everything else may need other light."""
    return estimate.candidate_value is None and (
        not estimate.regions
        or any(r.digit is None and r.guidance != WHEEL_MOVING for r in estimate.regions)
    )


def settle_resting(
    frame: Frame, regions: list[Reading], turns: dict[str, Turn], scaled: bool
) -> list[Reading]:
    """Read wheels that only look as if they were turning, and take them out of `turns`."""
    places = {area.id: area.decimal_place for area in frame.areas if area.kind == "digit"}
    wheels: dict[int, int | Turn] = {}
    for region in regions:
        shown = turns.get(region.id, region.digit)
        if region.id in places and shown is not None:
            wheels[places[region.id]] = shown
    digits = resting_digits(wheels, scaled)
    settled = []
    for region in regions:
        digit = digits.get(places[region.id]) if region.id in places else None
        if digit is not None:
            turns.pop(region.id)
            region = replace(region, digit=digit, guidance="")
        elif region.id in turns and not scaled and places[region.id] == min(wheels):
            # A last wheel without a scale is either moving or not in the middle of its area.
            turns.pop(region.id)
            region = replace(region, digit=None, guidance=WHEEL_MOVING)
        settled.append(region)
    return settled


def settle(
    frame: Frame, regions: list[Reading], turns: dict[str, Turn]
) -> tuple[list[Reading], list[Position]]:
    """Let the wheels show the number that belongs to the dials."""
    areas = {area.id: area for area in frame.areas}
    wheels: dict[int, int | Turn] = {}
    dials: dict[int, int] = {}
    for region in regions:
        area = areas[region.id]
        digit = turns.get(region.id, region.digit)
        if digit is None or area.kind == "segments":
            break
        if isinstance(digit, int) and area.kind == "dial":
            dials[area.decimal_place] = digit
        else:
            wheels[area.decimal_place] = digit
    if wheels and len(wheels) + len(dials) == len(regions):
        # An older photo says nothing about the values after it.
        newer = frame.baseline_at is not None and frame.captured_at > frame.baseline_at
        settled = settle_wheels(wheels, dials, frame.baseline if newer else None)
        for i, region in enumerate(regions):
            place = areas[region.id].decimal_place
            if settled is not None and place in settled:
                regions[i] = replace(region, digit=settled[place], guidance="")
            elif settled is None and place == min(wheels):
                regions[i] = replace(region, digit=None, guidance=WHEEL_MOVING)
    return regions, [
        Position(region.digit, areas[region.id].decimal_place)
        for region in regions
        if region.digit is not None
    ]


def choose_likely(
    frame: Frame,
    regions: list[Reading],
    turns: dict[str, Turn],
    choices: dict[str, frozenset[int]],
) -> list[Reading]:
    """Decide between similar digits if only one of them is possible since the last value.

    The higher the place of a wheel, the longer a whole step of it is impossible.

    The digits come from the photo. The last value never adds one or replaces a clear one,
    because a wrong last value would then confirm itself.
    """
    unclear = [i for i, r in enumerate(regions) if r.digit is None and r.id not in turns]
    if frame.limit is None or frame.baseline is None or frame.baseline_at is None:
        return regions
    elapsed = (frame.captured_at - frame.baseline_at) // timedelta(microseconds=1)
    if elapsed <= 0 or not 1 <= len(unclear) <= 2:
        return regions
    places = {area.id: area.decimal_place for area in frame.areas}
    step = Decimal(1).scaleb(min(places.values()))
    # If a wheel could have moved on by itself, the right digit may be missing in the choices.
    finest = Decimal(1).scaleb(min(places[regions[i].id] for i in unclear))
    if not exceeds_rate(Decimal(0), finest, elapsed, frame.limit):
        return regions
    # A wheel that is about to turn can lead to the same value with the old and the next digit.
    found: dict[Decimal, list[Reading]] = {}
    for digits in product(*(sorted(choices.get(regions[i].id, ())) for i in unclear)):
        attempt = list(regions)
        for i, digit in zip(unclear, digits, strict=True):
            attempt[i] = replace(regions[i], digit=digit, guidance="")
        _, positions = settle(frame, list(attempt), turns)
        if len(positions) < len(regions):
            continue
        try:
            value = assemble(positions)
        except ValueError:
            return regions
        # The last digit can move on at any moment, even if its step is more than the limit.
        if value >= frame.baseline and not exceeds_rate(
            frame.baseline, value - step, elapsed, frame.limit
        ):
            found[value] = attempt
    return next(iter(found.values())) if len(found) == 1 else regions


def choose_turns(
    frame: Frame,
    regions: list[Reading],
    turns: dict[str, Turn],
    rivals: dict[str, tuple[Turn, ...]],
) -> dict[str, Turn]:
    """Decide between similar pairs of digits if only one of them continues the last value.

    The dials have to fit as well, and the value may only grow by less than half a step, see
    settle_wheels. So after a pause the result can be too low until the wheel has turned, but
    never too high. After more than a day, a clear photo has to decide.
    """
    if frame.limit is None or frame.baseline is None or frame.baseline_at is None:
        return {}
    waited = frame.captured_at - frame.baseline_at
    if not timedelta() < waited <= timedelta(days=1):
        return {}
    elapsed = waited // timedelta(microseconds=1)
    if prod(len(pairs) for pairs in rivals.values()) > 64:
        return {}
    found = []
    for pairs in product(*rivals.values()):
        attempt = dict(zip(rivals, pairs, strict=True))
        _, positions = settle(frame, list(regions), turns | attempt)
        if len(positions) == len(regions):
            try:
                value = assemble(positions)
            except ValueError:
                return {}
            if value >= frame.baseline and not exceeds_rate(
                frame.baseline, value, elapsed, frame.limit
            ):
                found.append(attempt)
    return found[0] if len(found) == 1 else {}


def analyze(frame: Frame) -> Estimate:
    image = brightened(frame.image)
    same = frame.reference is frame.image
    frame = replace(frame, image=image, reference=image if same else brightened(frame.reference))
    try:
        dx, dy = align(frame.reference, frame.image, frame.areas)
        matrix = registration_transform(
            frame.reference, frame.image, frame.areas, force=frame.auto_register
        )
    except AlignmentError as exc:
        return Estimate(
            frame.capture_id, frame.revision, "unreadable", str(exc), warnings=("alignment_failed",)
        )
    if matrix is None:
        matrix = np.array([[1, 0, dx], [0, 1, dy]], dtype=float)
    else:
        image = warped(frame.image, matrix, frame.reference.size)
    shift = center_shift(matrix, frame.areas)
    room = edge_room(matrix, frame.areas, frame.image.size)
    samples = [(digit, feature) for _, _, digit, feature in frame.examples]
    labels = {
        region: digit for capture, region, digit, _ in frame.examples if capture == frame.capture_id
    }
    angles = {
        a.decimal_place: pointer_angle(image.crop(a.box(dx, dy)))
        for a in frame.areas
        if a.kind == "dial"
    }
    dial_digits: dict[int, int] = {}
    finer_phases: dict[int, int] = {}
    # Read from the finest dial upwards, so that each corrected digit guides the next one.
    for a in sorted(frame.areas, key=lambda area: area.decimal_place):
        angle = angles.get(a.decimal_place) if a.kind == "dial" else None
        if angle is None:
            continue
        finer = finer_phases.get(a.decimal_place - 1)
        dial_number = dial_digit(angle, a.zero_degrees, a.clockwise, finer)
        if dial_number is None:
            continue
        phase = ((angle - a.zero_degrees) * (1 if a.clockwise else -1)) % 360
        dial_digits[a.decimal_place] = dial_number
        # A pointer just before its mark already counts as the next digit.
        rest = phase % 36 if phase // 36 == dial_number else 0
        finer_phases[a.decimal_place] = 36 * dial_number + (
            rest if finer is None else round(finer / 10)
        )
    tilt = register_tilt(frame.areas)
    cells = [image.crop(a.box(dx, dy)) for a in frame.areas if a.kind == "digit"]
    # A reflection can hide that a wheel is dark, but its neighbors still show it.
    dark = 2 * sum(on_dark_wheel(cell) for cell in cells) > len(cells)
    reference_digits = {}
    reference_samples = []
    if frame.reference is not frame.image:
        for a in frame.areas:
            if a.kind == "digit":
                crop = upright_digit(frame.reference, a.box(), tilt)
                on_dark = on_dark_wheel(crop)
                known = whole_digit(crop, dark=dark) if on_dark else read_printed_digit(crop)
                if known is not None and not split_wheel(crop):
                    reference_digits[a.id] = (known, crop)
                    reference_samples.extend(wheel_samples(crop, known))
    finest = min((a.decimal_place for a in frame.areas if a.kind != "anchor"), default=0)
    # While the first dial passes zero, several wheels can turn. Their digits can then be readable
    # but cut off: the lower half of a 6 looks like a 0.
    lowest = min((a.decimal_place for a in frame.areas if a.kind == "digit"), default=0)
    passing = dial_digits.get(lowest - 1) in (9, 0)
    regions = []
    turns: dict[str, Turn] = {}
    rivals: dict[str, tuple[Turn, ...]] = {}
    scaled = False
    choices: dict[str, frozenset[int]] = {}
    wheels: list[tuple[Image.Image, int]] = []
    for area in frame.areas:
        if area.kind == "anchor":
            continue
        roi = image.crop(area.box(dx, dy))
        upright = upright_digit(image, area.box(dx, dy), tilt)
        can_label = covered = False
        if area.kind == "dial":
            digit = dial_digits.get(area.decimal_place)
            guidance = "Center the red pointer and include the whole dial."
        elif area.kind == "segments":
            digit = read_segments(roi)
            guidance = "Frame one full seven-segment cell."
        elif area.kind == "digit" and dark and not (on_dark_wheel(upright) or on_paper(upright)):
            digit = None
            covered = True
            guidance = "Check contrast and frame a single digit."
        elif area.kind == "digit" and split_wheel(upright) and not shows_whole_digit(upright):
            digit = None
            guidance = WHEEL_MOVING
        elif area.kind == "digit":
            can_label = signature(roi) is not None
            digit = read_digit(roi, samples) if can_label else None
            if digit is None:
                digit = whole_digit(upright, reference_samples, dark)
            if digit is None and area.id in reference_digits:
                known, crop = reference_digits[area.id]
                if matches_reference_glyph(crop, upright):
                    digit = known
            if digit is None:
                choices[area.id] = likely_digits(upright)
            else:
                wheels.append((upright, digit))
            guidance = (
                "Center one complete digit inside the frame."
                if can_label
                else "Check contrast and frame a single digit."
            )
        else:
            raise ValueError("Unsupported area kind.")
        if area.kind == "digit" and not covered and (digit is None or passing):
            last = dark and area.decimal_place == finest
            if last:
                # The lines of a scale can end at the edge of the area.
                x, y, right, bottom = area.box(dx, dy)
                room = round(0.1 * area.width)
                last = has_scale(upright_digit(image, (x - room, y, right + room, bottom), tilt))
            scaled |= last
            pairs = wheel_turns(upright, last, dark)
            if dark and not last and digit is None and not pairs:
                beside = shifted_turn(image, area.box(dx, dy), tilt)
                pairs = () if beside is None else (beside,)
            if not any(digit in (turn.digit, (turn.digit + 1) % 10) for turn in pairs):
                if len(pairs) == 1:
                    turns[area.id] = pairs[0]
                elif pairs:
                    rivals[area.id] = pairs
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
    # In a badly blurred photo, the other digits are not reliable either.
    if choices and all(confirms_digit(image, digit) for image, digit in wheels):
        regions = choose_likely(frame, regions, turns, choices)
    if rivals:
        turns |= choose_turns(frame, regions, turns, rivals)
    if dark:
        regions = settle_resting(frame, regions, turns, scaled)
    regions, positions = settle(frame, regions, turns)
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
        shift,
        room,
    )


def evaluate(port: AnalysisPort, meter_id: str, capture_id: str) -> Estimate:
    frame = port.load(meter_id, capture_id)
    result = analyze(frame)
    port.save(frame, result)
    return result
