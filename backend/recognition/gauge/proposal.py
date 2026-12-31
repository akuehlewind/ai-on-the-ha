"""Propose the scale of an unknown gauge from its circle, numbers and needle."""

from dataclasses import dataclass, replace
from itertools import pairwise

import cv2
import numpy as np
from PIL import Image

from .labels import LabelReader, Text, unit_of
from .needle import Pixels
from .reader import CLEAR_MARGIN, reference_needle
from .scale import Mark, Scale, turned

SIZE = 900
CLEAR_STROKE = 0.5
FEWEST_NUMBERS = 4
CLEAR_SIDE = 9
LARGEST_CHANGE = 3.0
CLEAR_CAP = 0.2  # Contrast of the cap in the middle, as a part of the brightness.
LOOSE_END = 12.0  # Degrees that perspective can move a number.
Numbers = np.typing.NDArray[np.float64]


@dataclass(frozen=True)
class Circle:
    x: float
    y: float
    radius: float


@dataclass(frozen=True)
class Fit:
    """Numbers that lie on one ring and rise evenly with the angle."""

    x: float
    y: float
    radius: float
    first: float  # The angle and value of the smallest number.
    low: float
    high: float
    slope: float  # Degrees for each unit of the value.
    used: tuple[int, ...]
    quality: float


@dataclass(frozen=True)
class Proposal:
    """Coordinates belong to the photo after turning it by the rotation."""

    rotation: int
    circle: Circle | None
    scales: tuple[Scale, ...] = ()
    needle: float | None = None
    unit: str | None = None


def shades(image: Pixels) -> np.typing.NDArray[np.uint8]:
    gray = cv2.cvtColor(np.clip(image, 0, 255).astype(np.uint8), cv2.COLOR_RGB2GRAY)
    light = max(20.0, float(np.percentile(gray, 95)))
    return np.asarray(np.clip(gray * (220 / light), 0, 255), dtype=np.uint8)


def circles(image: Pixels) -> list[Circle]:
    factor = 350 / max(image.shape[:2])
    small = cv2.medianBlur(cv2.resize(shades(image), None, fx=factor, fy=factor), 5)
    side = min(small.shape)
    found: list[Circle] = []
    for votes in (60, 40, 28):
        result = cv2.HoughCircles(
            small,
            cv2.HOUGH_GRADIENT,
            1.5,
            18,
            param1=110,
            param2=votes,
            minRadius=int(side * 0.18),
            maxRadius=int(side * 0.62),
        )
        if result is not None:
            found += [Circle(*(float(v) / factor for v in row[:3])) for row in result[0][:8]]
        if len(found) >= 4:
            break
    return found[:12]


def fit(texts: list[Text], values: Numbers, circle: Circle, spread: float) -> Fit | None:
    """Find the most numbers that agree on one even scale around the circle."""
    x = np.array([t.x for t in texts])
    y = np.array([t.y for t in texts])
    best: Fit | None = None
    shifts = np.array([-2, -1, 0, 1, 2]) * spread * circle.radius
    first, second = np.nonzero(values[:, None] < values[None, :])
    if not first.size:
        return None
    for dx in shifts:
        for dy in shifts:
            center = circle.x + dx, circle.y + dy
            angles = np.degrees(np.arctan2(x - center[0], center[1] - y)) % 360
            distances = np.hypot(x - center[0], y - center[1])
            sweeps = (angles[second] - angles[first]) % 360
            ring = (distances[first] + distances[second]) / 2
            slope = sweeps / (values[second] - values[first])
            turns = (values[None, :] - values[first][:, None]) * slope[:, None]
            errors = np.abs((angles[None, :] - angles[first][:, None] - turns + 180) % 360 - 180)
            fits = (
                (errors < 5)
                & (np.abs(distances[None, :] - ring[:, None]) < 0.12 * ring[:, None])
                & (np.abs(turns) < 340)
                & ((sweeps > 12) & (sweeps < 335) & (ring > 0.25 * circle.radius))[:, None]
                & (ring < 1.08 * circle.radius)[:, None]
            )
            off_center = 1.5 * float(np.hypot(dx, dy)) / circle.radius
            for pair in np.argsort(-fits.sum(axis=1))[:6]:
                used = np.flatnonzero(fits[pair])
                different = len(set(values[used]))
                if different < 3:
                    continue
                quality = (
                    different
                    - float(errors[pair, used].mean()) / 4
                    - 4 * float(np.std(distances[used])) / ring[pair]
                    - off_center
                )
                if best is None or quality > best.quality:
                    line = np.polyfit(
                        values[used],
                        turns[pair, used]
                        + (
                            (angles[used] - angles[first[pair]] - turns[pair, used] + 180) % 360
                            - 180
                        ),
                        1,
                    )
                    low, high = float(values[used].min()), float(values[used].max())
                    best = Fit(
                        *center,
                        float(distances[used].mean()),
                        float(angles[first[pair]] + np.polyval(line, low)) % 360,
                        low,
                        high,
                        float(line[0]),
                        tuple(int(i) for i in used),
                        quality,
                    )
    return best


def centered(found: Fit, texts: list[Text], values: Numbers) -> Fit:
    """Move the center to where the numbers agree best, as the first comparison is coarse."""
    places = np.array([(text.x, text.y) for text in texts])
    unit = 90 / abs(found.slope)  # Makes the unknowns similar in size.
    turns = (values - found.low) / unit
    state = np.array(
        [found.x, found.y, found.radius, np.radians(found.first), np.radians(found.slope * unit)]
    )
    used = np.array(found.used)
    for step in range(20):
        right, down = np.sin(state[3] + state[4] * turns), -np.cos(state[3] + state[4] * turns)
        misses = places - state[:2] - state[2] * np.column_stack((right, down))
        if step in (6, 12):
            # More numbers can agree with the better center.
            agree = np.hypot(misses[:, 0], misses[:, 1]) < 0.05 * state[2]
            used = np.flatnonzero(agree & (np.abs(state[4] * turns) < 6))
            if len(used) < len(found.used):
                return found
        change = np.zeros((len(texts), 2, 5))
        change[:, 0, 0] = change[:, 1, 1] = 1
        change[:, 0, 2], change[:, 1, 2] = right, down
        change[:, 0, 3], change[:, 1, 3] = -state[2] * down, state[2] * right
        change[..., 4] = change[..., 3] * turns[:, None]
        size = np.array([1, 1, 1, 1 / state[2], 1 / state[2]])
        equations = (change[used] * size).reshape(-1, 5)
        state += size * np.linalg.lstsq(equations, misses[used].ravel(), rcond=None)[0]
        if not 0.5 < state[2] / found.radius < 2:
            return found
    slope = float(np.degrees(state[4])) / unit
    low, high = float(values[used].min()), float(values[used].max())
    first = float(np.degrees(state[3])) + slope * (low - found.low)
    return Fit(
        float(state[0]),
        float(state[1]),
        float(state[2]),
        first % 360,
        low,
        high,
        slope,
        tuple(int(i) for i in used),
        found.quality,
    )


def extended(found: Fit, texts: list[Text], values: Numbers) -> Fit:
    """Add ends of the scale that perspective moved too far for the first comparison."""
    known = sorted({float(values[i]) for i in found.used})
    steps = np.diff(known)
    step = float(np.median(steps))
    low, high = found.low, found.high
    used = set(found.used)
    for index, text in enumerate(texts):
        right, down = turned(found.first + found.slope * (values[index] - found.low))
        away = np.hypot(
            text.x - found.x - found.radius * right, text.y - found.y - found.radius * down
        )
        if away < 0.25 * found.radius:
            for end, change in ((low, -step), (high, step)):
                if abs(values[index] - end - change) < 0.01 * step:
                    used.add(index)
                    low, high = min(low, values[index]), max(high, values[index])
    if (np.abs(steps - low) < 0.01 * step).any() and (high - 0) * found.slope < 330:
        low = 0.0  # A scale that shows 2, 4, 6 begins at 0, even if the 0 is not readable.
    return replace(
        found,
        first=(found.first + found.slope * (low - found.low)) % 360,
        low=float(low),
        high=float(high),
        used=tuple(used),
    )


def uneven_scale(texts: list[Text], values: Numbers, found: Fit) -> Scale | None:
    """Use every number if some lie on the same ring, but not where an even scale has them."""
    ring = []
    uneven = False
    for text, value in zip(texts, values, strict=True):
        right, down = text.x - found.x, text.y - found.y
        if abs(float(np.hypot(right, down)) - found.radius) > 0.15 * found.radius:
            continue
        # Start to count in the gap after the end of the scale.
        end = found.first + found.slope * (found.high - found.low)
        turn = (float(np.degrees(np.arctan2(right, -down))) - end - LOOSE_END) % 360
        expected = (found.slope * (value - found.high) - LOOSE_END) % 360
        uneven |= abs(turn - expected) > LOOSE_END
        ring.append((turn, Mark(text.x, text.y, float(value))))
    ring.sort(key=lambda entry: entry[0])
    marks = tuple(mark for _, mark in ring)
    rising = all(a.value < b.value for a, b in pairwise(marks))
    if not uneven or not rising or len(marks) <= len(found.used):
        return None
    # The distances of real scales change little by little. A misread number breaks that.
    slopes = [(b.value - a.value) / (after - before) for (before, a), (after, b) in pairwise(ring)]
    if any(max(a, b) > LARGEST_CHANGE * min(a, b) for a, b in pairwise(slopes)):
        return None
    # The assumption of an even scale has moved the center, but all numbers are on one circle.
    points = np.array([(mark.x, mark.y, 1.0) for mark in marks])
    middle = np.linalg.lstsq(points, (points[:, :2] ** 2).sum(axis=1), rcond=None)[0] / 2
    try:
        return Scale(float(middle[0]), float(middle[1]), marks)
    except ValueError:
        return None


def even_scale(
    texts: list[Text], around: list[Circle], photo: Pixels
) -> tuple[Scale, tuple[int, ...]] | None:
    """Return the scale and the texts it uses."""
    values = np.array([t.number for t in texts], dtype=np.float64)
    options = []
    for circle in around:
        # Numbers that fall clockwise belong to a vacuum scale whose signs were not read.
        for sign in (1, -1):
            if sign < 0 and (values < 0).any():
                continue
            if found := fit(texts, sign * values, circle, 0.04):
                options.append((found.quality - (0.6 if sign < 0 else 0), sign, circle, found))
    if not options:
        return None
    _, sign, circle, best = max(options, key=lambda option: option[0])
    for spread in (0.02, 0.01):
        nearer = Circle(best.x, best.y, circle.radius)
        best = max(fit(texts, sign * values, nearer, spread) or best, best, key=lambda f: f.quality)
    numbers = len({float(values[i]) for i in best.used})
    best = extended(centered(best, texts, sign * values), texts, sign * values)
    sweep = best.slope * (best.high - best.low)
    if numbers < FEWEST_NUMBERS or not 40 <= sweep < 345:
        return None
    if sweep >= 300 and best.low >= 0 and best.high <= 9 and abs(best.slope - 36) < 3:
        # The small dials of a water or gas meter count from 0 to 9 on a full circle.
        return None
    marks = []
    for value in (best.low, best.high):
        right, down = turned(best.first + best.slope * (value - best.low))
        marks.append(Mark(best.x + best.radius * right, best.y + best.radius * down, value + 0.0))
    scale = Scale(best.x, best.y, tuple(marks))
    if cap := axis(photo, scale):
        scale = moved(scale, *cap)
        best = replace(
            best,
            x=scale.x,
            y=scale.y,
            radius=scale.radius,
            first=scale.start,
            slope=scale.sweep / (best.high - best.low),
        )
    if uneven := uneven_scale(texts, sign * values, best):
        return moved(uneven, *cap) if cap else uneven, tuple(range(len(texts)))
    return scale, best.used


def axis(photo: Pixels, scale: Scale) -> tuple[float, float] | None:
    """Find the round cap in the middle of the needle, which is where the needle turns.

    Its edge is equally clear on all sides, except where the needle leaves it.
    """
    size = 100 / scale.radius
    reach = 0.3 if scale.sweep < 180 else 0.2
    side = 2 * int(100 * (reach + 0.25)) + 1
    corner = side // 2
    window = cv2.warpAffine(
        cv2.GaussianBlur(photo, (0, 0), max(0.5, 0.6 / size)),
        np.array([[size, 0, corner - size * scale.x], [0, size, corner - size * scale.y]]),
        (side, side),
        flags=cv2.INTER_LINEAR,
        borderMode=cv2.BORDER_REPLICATE,
    )
    turns = np.radians(np.arange(0, 360, 10))
    right, down = np.sin(turns), -np.cos(turns)
    y, x = np.mgrid[-corner : corner + 1, -corner : corner + 1].astype(np.float32)
    away = np.hypot(x, y) / (100 * reach)
    # Screws and letters can be round too, but the numbers already show roughly where to look.
    likely = np.where(away <= 1, 1 - away / 2, 0)
    best, place = 0.0, None
    light = cv2.GaussianBlur(window.max(axis=2), (0, 0), 12) + 12
    gray = window.mean(axis=2) / light
    for radius in np.arange(3.5, 17, 1.0):
        rims = [
            [
                cv2.remap(
                    gray,
                    (x + corner + distance * a).astype(np.float32),
                    (y + corner + distance * b).astype(np.float32),
                    cv2.INTER_LINEAR,
                )
                for a, b in zip(right, down, strict=True)
            ]
            for distance in (radius - 1.5, radius + 1.5)
        ]
        edges = np.subtract(rims[1], rims[0])
        for sign in (1, -1):
            clear = likely * np.quantile(sign * edges, 0.25, axis=0)
            at = np.unravel_index(int(clear.argmax()), clear.shape)
            if clear[at] > best:
                best = float(clear[at])
                near = clear > 0.9 * best
                near &= np.hypot(x - x[at], y - y[at]) < 4
                place = float(x[near].mean()), float(y[near].mean())
    if place is None or best < CLEAR_CAP:
        return None
    return scale.x + place[0] / size, scale.y + place[1] / size


def gap_below(scale: Scale) -> bool:
    """Most dials leave their free part at the bottom."""
    middle = (scale.start - (360 - scale.sweep) / 2) % 360
    return abs(middle - 180) < 45


def upright(image: Image.Image, rotation: int) -> Image.Image:
    return image.rotate(-rotation, expand=True) if rotation else image


def propose(image: Image.Image, labels: LabelReader | None) -> Proposal:
    """Look at all four sides, because a camera can be mounted in any of them."""
    factor = SIZE / max(image.size)
    best: tuple[float, int, list[Circle], tuple[Scale, ...], list[Text]] | None = None
    fallback: Circle | None = None
    for rotation in (0, 180, 90, -90):
        turned_photo = np.asarray(upright(image, rotation).convert("RGB"), dtype=np.float32)
        way = cv2.INTER_AREA if factor < 1 else cv2.INTER_CUBIC
        photo = np.asarray(
            cv2.resize(turned_photo, None, fx=factor, fy=factor, interpolation=way),
            dtype=np.float32,
        )
        around = circles(photo)
        if rotation == 0 and around:
            first = around[0]
            fallback = Circle(first.x / factor, first.y / factor, first.radius / factor)
        if labels is None or not around:
            break
        lit = photo * max(1.0, min(8.0, 200 / max(12.0, float(np.percentile(photo, 97)))))
        texts = labels.read(np.clip(lit, 0, 255))
        numbers = [t for t in texts if t.number is not None][:40]
        scales: list[Scale] = []
        quality = 0.0
        while len(numbers) >= FEWEST_NUMBERS and len(scales) < 2:
            found = even_scale(numbers, around, photo)
            if not found:
                break
            scale, used = found
            scales.append(resized(scale, 1 / factor))
            quality += len(used)
            numbers = [n for i, n in enumerate(numbers) if i not in used]
        if not scales:
            continue
        # Digits can also be read sideways, so look for more signs of the right side.
        stands = gap_below(scales[0])
        unit = unit_of(texts) is not None
        quality += 2 * stands + 2 * unit
        if best is None or quality > best[0]:
            best = quality, rotation, around, tuple(scales), texts
        if stands and unit and quality >= CLEAR_SIDE:
            break
    if best is None:
        return Proposal(0, fallback)
    _, rotation, _, choices, texts = best
    scale = choices[0]
    needle = reference_needle(upright(image, rotation), scale, None)
    clear = needle and needle.score >= CLEAR_STROKE and needle.margin >= CLEAR_MARGIN / 2
    return Proposal(
        rotation,
        Circle(scale.x, scale.y, scale.radius),
        choices,
        needle.angle if needle and clear else None,
        unit_of(texts),
    )


def moved(scale: Scale, x: float, y: float) -> Scale:
    try:
        return replace(scale, x=x, y=y)
    except ValueError:
        return scale


def resized(scale: Scale, factor: float) -> Scale:
    marks = tuple(Mark(m.x * factor, m.y * factor, m.value) for m in scale.marks)
    return Scale(scale.x * factor, scale.y * factor, marks)
