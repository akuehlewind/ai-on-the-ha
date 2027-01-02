"""Locate a mechanical register and its dials regardless of lighting and camera rotation."""

from collections.abc import Sequence
from dataclasses import dataclass
from functools import lru_cache
from math import atan2, ceil, cos, degrees, hypot, radians, sin

import cv2
import numpy as np
from PIL import Image

from .glyphs import digit_templates, glyph_tile, normalized
from .hidden import dark_wheel_templates
from .scales import find_numbered_dials, numbered_ring, scale_faces

Gray = np.typing.NDArray[np.uint8]
Box = tuple[int, int, int, int]

WORKING_SIZE = 960
# Darker levels of ink, as shares of the paper.
INK = (0.5, 0.4, 0.3)


@dataclass(frozen=True)
class Glyph:
    x: float
    y: float
    width: float
    height: float


@dataclass(frozen=True)
class Dial:
    x: float
    y: float
    radius: float


def flatten(image: Image.Image, light_ink: bool = False) -> Gray:
    """Return ink on an evenly lit page, independent of brightness and color cast.

    The green channel shows black print and red needles equally dark. Light digits on
    dark wheels become dark ink as well if `light_ink` is set.
    """
    channel = np.asarray(image.convert("RGB"))[:, :, 1]
    if light_ink:
        channel = 255 - channel
    green = cv2.GaussianBlur(channel.astype(np.float32), (0, 0), max(channel.shape) / 900)
    span = max(15, round(max(green.shape) / 14)) | 1
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (span, span))
    small = cv2.resize(green, None, fx=0.25, fy=0.25, interpolation=cv2.INTER_AREA)
    kernel = cv2.resize(kernel, None, fx=0.25, fy=0.25, interpolation=cv2.INTER_NEAREST)
    paper = cv2.morphologyEx(small, cv2.MORPH_CLOSE, kernel)
    paper = cv2.GaussianBlur(paper, (0, 0), span / 8)
    paper = cv2.resize(paper, green.shape[::-1], interpolation=cv2.INTER_LINEAR)
    flat: Gray = np.clip(green / np.maximum(paper, 8) * 255, 0, 255).astype(np.uint8)
    return flat


def _blackhat(flat: Gray, size: int) -> Gray:
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (size | 1, size | 1))
    return np.asarray(cv2.morphologyEx(flat, cv2.MORPH_BLACKHAT, kernel), dtype=np.uint8)


def _ring(values: Gray, x: float, y: float, radii: np.ndarray) -> np.ndarray:
    """Sample 180 directions at the given radii. Points outside the image are zero."""
    angles = np.radians(np.arange(0, 360, 2))
    map_x = (x + radii[:, None] * np.cos(angles)).astype(np.float32)
    map_y = (y + radii[:, None] * np.sin(angles)).astype(np.float32)
    return cv2.remap(values, map_x, map_y, cv2.INTER_LINEAR)


def _hubs(ink: Gray) -> list[tuple[float, float, float]]:
    """Return centers and radii of dark, roughly round spots of possible hub size."""
    long_side = max(ink.shape)
    values = ink.astype(np.float32)
    hubs: list[tuple[float, float, float]] = []
    for share in (0.008, 0.011, 0.015, 0.021, 0.029):
        radius = share * long_side
        spot = cv2.GaussianBlur(values, (0, 0), radius * 0.6)
        contrast = spot - cv2.GaussianBlur(values, (0, 0), radius * 1.3)
        size = round(radius * 2) | 1
        peaks = (contrast == cv2.dilate(contrast, np.ones((size, size)))) & (contrast > 8)
        ys, xs = np.nonzero(peaks)
        strongest = np.argsort(-contrast[ys, xs])[:40]
        hubs.extend((float(xs[i]), float(ys[i]), radius) for i in strongest)
    return hubs


def _best_rim(
    lines: Gray, x: float, y: float, shifts: Sequence[float], radii: np.ndarray
) -> tuple[float, float, float, float]:
    """Score how completely a thin line surrounds each shifted center.

    Return the best score with its center and radius. All centers are sampled at once, because
    this is the slowest part of the search.
    """
    centers = np.array([(x + dx, y + dy) for dx in shifts for dy in shifts])
    angles = np.radians(np.arange(0, 360, 2))
    map_x = centers[:, 0, None, None] + radii[:, None] * np.cos(angles)
    map_y = centers[:, 1, None, None] + radii[:, None] * np.sin(angles)
    rows = (-1, len(angles))
    values = cv2.remap(
        lines,
        map_x.reshape(rows).astype(np.float32),
        map_y.reshape(rows).astype(np.float32),
        cv2.INTER_LINEAR,
    )
    dark = (values > 8).reshape(map_x.shape)
    around = np.count_nonzero(dark[:, :-2] | dark[:, 1:-1] | dark[:, 2:], axis=2) / len(angles)
    # Prefer the center where the thin rim itself lines up.
    thin = np.count_nonzero(dark[:, 1:-1], axis=2) / len(angles)
    total = (around + 0.5 * thin) / 1.5
    at = total.argmax(axis=1)
    return max(
        (float(scores[i]), float(a), float(b), float(radii[i + 1]))
        for scores, i, (a, b) in zip(total, at, centers, strict=True)
    )


def find_dials(flat: Gray) -> list[Dial]:
    """Find printed rims of one size, each around a solid hub."""
    long_side = max(flat.shape)
    lines = _blackhat(flat, round(long_side / 110))
    ink = 255 - flat
    scored = []
    for hub_x, hub_y, hub in _hubs(ink):
        low, high = max(14.0, long_side * 0.025, hub * 1.6), min(long_side * 0.1, hub * 5)
        if high < low + 4:
            continue
        shifts = list(np.arange(-0.9, 1, 0.3) * hub)
        best = _best_rim(lines, hub_x, hub_y, shifts, np.arange(low, high))
        if best[0] < 0.4:
            continue
        for step in (2, 1):
            _, x, y, radius = best
            radii = np.arange(radius * 0.92 - 1, radius * 1.08 + 2)
            best = max(best, _best_rim(lines, x, y, (-step, 0, step), radii))
        score, x, y, radius = best
        if score < 0.57:
            continue
        core = float(np.percentile(_ring(ink, x, y, np.linspace(1, radius * 0.16, 4)), 10))
        face = _ring(ink, x, y, np.linspace(radius * 0.45, radius * 0.92, 10))
        if core >= 25 and core >= np.median(face) * 2 + 10:
            scored.append((score, Dial(x, y, radius)))
    scored.sort(key=lambda item: item[0], reverse=True)
    dials: list[tuple[float, Dial]] = []
    for score, dial in scored:
        if all(hypot(dial.x - d.x, dial.y - d.y) > dial.radius + d.radius * 0.6 for _, d in dials):
            dials.append((score, dial))
    # One complete rim is needed. Fainter rims of the same size then belong to it.
    groups = [
        [(s, d) for s, d in dials if abs(d.radius / first.radius - 1) < 0.18 and s > 0.75 * top]
        for top, first in dials
        if top >= 0.85
    ]
    return [d for _, d in max(groups, key=lambda g: sum((s - 0.5) ** 2 for s, _ in g), default=[])]


def _glyphs(flat: Gray, dials: Sequence[Dial]) -> np.ndarray:
    long_side = max(flat.shape)
    block = round(long_side / 20) | 1
    binary = cv2.adaptiveThreshold(
        flat, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY_INV, block, 14
    )
    # The shadow in a deep wheel window touches the digit. Only darker levels separate them.
    pages = [binary, *(np.where(flat < level * 255, 255, 0).astype(np.uint8) for level in INK)]
    found: list[np.ndarray] = []
    for page in pages:
        for dial in dials:
            cv2.circle(page, (round(dial.x), round(dial.y)), round(dial.radius * 1.08), 0, -1)
        _, _, stats, _ = cv2.connectedComponentsWithStats(page)
        boxes = stats[1:][stats[1:, 3] > long_side * 0.014]
        if found and len(found[0]) and len(boxes):
            # A digit that already stands alone keeps its full outline.
            gaps = np.abs(boxes[:, None, :4] - found[0][None, :, :4]).max(axis=2)
            boxes = boxes[(gaps > 0.12 * found[0][:, 3]).all(axis=1)]
        found.append(boxes)
    x, y, w, h, area = np.unique(np.concatenate(found), axis=0).astype(float).T
    keep = (
        (h > long_side * 0.014)
        & (h < long_side * 0.13)
        & (w > h * 0.10)
        & (w < h * 1.15)
        & (area > 0.08 * w * h)
    )
    center_x, center_y = x + (w - 1) / 2, y + (h - 1) / 2
    for dial in dials:
        # The multiplier printed beside a dial, such as x0.01, is not a register.
        near = np.hypot(center_x - dial.x, center_y - dial.y) < 1.6 * dial.radius
        keep &= ~(near & (h < 0.45 * dial.radius))
    glyphs: np.ndarray = np.column_stack((center_x, center_y, w, h))[keep]
    return glyphs


def _best_row(flat: Gray, dials: Sequence[Dial]) -> tuple[float, tuple[Glyph, ...]]:
    """Find equally spaced digits of one height. Wheels sit farther apart than print."""
    glyphs = _glyphs(flat, dials)
    rows: list[tuple[float, tuple[Glyph, ...]]] = []
    for index, (x, y, _, h) in enumerate(glyphs):
        same = np.flatnonzero(
            (np.abs(glyphs[:, 3] / h - 1) < 0.20) & (np.arange(len(glyphs)) != index)
        )
        peers = glyphs[same]
        dx, dy = peers[:, 0] - x, peers[:, 1] - y
        for step_x, step_y in zip(dx, dy, strict=True):
            if not (0.95 * h < step_x < 2.8 * h and abs(step_y) < 0.32 * step_x):
                continue
            row = [glyphs[index]]
            slope = step_y / step_x
            pitch = step_x
            errors = []
            while True:
                last = row[-1]
                off_x = np.abs(peers[:, 0] - last[0] - pitch)
                off_y = np.abs(peers[:, 1] - last[1] - pitch * slope)
                error = np.hypot(off_x, off_y)
                nearest = int(error.argmin())
                if error[nearest] > 0.16 * pitch:
                    break
                errors.append(error[nearest] / pitch)
                row.append(peers[nearest])
                span = row[-1][:2] - row[0][:2]
                pitch, slope = span[0] / (len(row) - 1), span[1] / span[0]
            if len(row) < 3 or len(row) > 10:
                continue
            # Every second digit of a printed serial number is not a row of wheels.
            start, span = row[0][:2], row[-1][:2] - row[0][:2]
            along = (peers[:, :2] - start) @ span / (span @ span) * (len(row) - 1)
            beside = np.abs((peers[:, 1] - start[1]) - (peers[:, 0] - start[0]) * slope)
            inside = (along > 0) & (along < len(row) - 1) & (beside < 0.25 * h)
            offset = np.abs(along - np.rint(along))
            wide = peers[:, 2] > 0.45 * h
            between = len(set(np.rint(along[inside & wide & (offset > 0.3)] * 2)))
            # Every second character of M21 0301 is such a row too, with each 1 in the middle.
            ones = len(set(np.floor(along[inside & ~wide & (offset > 0.38)])))
            # A narrow 1 in between is not counted, so a short row tolerates none.
            if between > (1 if len(row) > 4 else 0) or 1 < ones < len(row) - 1:
                continue
            # Wheels that all show a 1 have nothing like it in between, but a barcode has.
            if max(g[2] for g in row) < 0.35 * h and (inside & ~wide & (offset > 0.1)).any():
                continue
            heights = np.array([g[3] for g in row])
            score = len(row) - 6 * float(np.mean(errors)) - 5 * float(heights.std() / h)
            score += min(0.6, h / 120)
            # Printed numbers stand closer together than wheels.
            score -= 5 * max(0.0, 1.2 - pitch / h)
            rows.append((score, tuple(Glyph(*map(float, g)) for g in row)))
    rows.sort(key=lambda item: item[0], reverse=True)
    ink = 255 - flat
    # Dials already prove that this is a meter. Otherwise noise can resemble a short row.
    required = 0.8 if len(dials) >= 2 else 0.86
    found: list[tuple[float, tuple[Glyph, ...]]] = []
    for score, cells in rows[:80]:
        likeness = max(
            _digit_score(ink, cells, mirror, half)
            for mirror in (False, True)
            for half in (False, True)
        )
        if likeness >= required:
            found.append((score + 10 * (likeness - 0.8), cells))
    # Approval marks are much smaller than wheels. Larger print beside small wheels is shorter.
    sizes = [(len(cells), float(np.median([g.height for g in cells]))) for _, cells in found]
    rows = [
        row
        for row, (count, height) in zip(found, sizes, strict=True)
        if not any(n >= count - 1 and 0.65 * h > height for n, h in sizes)
    ]
    return max(rows, key=lambda item: item[0], default=(0.0, ()))


def _light_row(flat: Gray, cut_off: bool = False) -> tuple[float, tuple[Glyph, ...]]:
    """Find light digits on dark wheels, where reflections can hide parts of some digits.

    Every pair of equally high digits is tried as the two ends of a register. Wheels that
    are about to turn sit a little higher or lower, so neighbors alone do not show its tilt.
    With `cut_off`, only rows count whose first wheel may lie beyond the left edge.
    """
    glyphs = _glyphs(flat, ())
    if len(glyphs) < 4:
        return 0.0, ()
    center_x, center_y, widths, heights = glyphs.T
    found: list[tuple[float, tuple[Glyph, ...], tuple[Glyph, ...]]] = []
    for index, (x, y, _, h) in enumerate(glyphs):
        whole = np.abs(heights / h - 1) < 0.15
        ends = whole & (center_x - x > 2.8 * h) & (np.abs(center_y - y) < 0.3 * (center_x - x))
        for end in np.flatnonzero(ends):
            length = center_x[end] - x
            slope = (center_y[end] - y) / length
            above = np.abs(center_y - y - (center_x - x) * slope)
            near = above < 0.3 * h
            for steps in range(max(3, ceil(length / (2.2 * h))), 10):
                pitch = length / steps
                if pitch < 1.1 * h:
                    break
                place = (center_x - x) / pitch
                # Half a digit at the edge is a wheel as well.
                part = near & (heights > 0.45 * h) & (place > -1.25) & (place < -0.75)
                if cut_off and x > (1.5 if part.any() else 1) * pitch:
                    continue
                off = np.abs(place - np.rint(place))
                complete, row = [], []
                for step in range(steps + 1):
                    here = near & (np.rint(place) == step)
                    fits = np.flatnonzero(here & whole & (off < 0.16))
                    if len(fits):
                        nearest = fits[off[fits].argmin()]
                        row.append(Glyph(*map(float, glyphs[nearest])))
                        complete.append((row[-1], off[nearest]))
                    elif (here & (off < 0.25) & (heights > 0.45 * h)).any():
                        # A reflection or a turning wheel leaves only a part of a digit.
                        row.append(Glyph(x + step * pitch, y + step * pitch * slope, 0.6 * h, h))
                    else:
                        break
                if len(row) <= steps or len(complete) < max(3 if cut_off else 4, 0.6 * len(row)):
                    continue
                between = (place > 0) & (place < steps) & (off > 0.3) & near & whole
                if (between & (widths > 0.3 * h)).any():
                    continue
                digits = tuple(glyph for glyph, _ in complete)
                score = len(complete) - 6 * float(np.mean([error for _, error in complete]))
                score += min(0.6, h / 120)
                found.append((score, tuple(row), digits))
    ink = 255 - flat
    for score, cells, digits in sorted(found, key=lambda item: item[0], reverse=True)[:20]:
        likeness = max(
            _digit_score(ink, digits, mirror, half)
            for mirror in (False, True)
            for half in (False, True)
        )
        if likeness >= (0.8 if cut_off else 0.86):
            return score, cells
    return 0.0, ()


def _rotate(image: Gray, angle: float) -> Gray:
    """Turn clockwise on a canvas that holds the whole image."""
    turned = Image.fromarray(image).rotate(
        -angle, resample=Image.Resampling.BILINEAR, expand=True, fillcolor=255
    )
    return np.asarray(turned)


def _complete(
    row: tuple[Glyph, ...], glyphs: np.ndarray, width: int, on_dark: bool = False
) -> tuple[Glyph, ...]:
    """Add neighbors in the same rhythm whose outline merged with a frame or half-turned digit."""
    height = float(np.median([g.height for g in row]))
    step_x = (row[-1].x - row[0].x) / (len(row) - 1)
    step_y = (row[-1].y - row[0].y) / (len(row) - 1)
    cells = list(row)
    for side in (-1, 1):
        # A part of the first digit is enough, because its place must not get lost.
        smallest = 0.45 if on_dark and side < 0 else 0.78
        while len(cells) < 10:
            edge = cells[0] if side < 0 else cells[-1]
            x, y = edge.x + side * step_x, edge.y + side * step_y
            near = (
                (np.abs(glyphs[:, 0] - x) < 0.22 * step_x)
                & (np.abs(glyphs[:, 1] - y) < 0.2 * height)
                & (glyphs[:, 3] > smallest * height)
                & (glyphs[:, 3] < 2.2 * height)
            )
            if not near.any() or not step_x / 2 < x < width - step_x / 2:
                break
            cell = Glyph(x, y, height * 0.7, height)
            cells.insert(0, cell) if side < 0 else cells.append(cell)
    return tuple(cells)


def _last_wheel(row: tuple[Glyph, ...], glyphs: np.ndarray) -> tuple[Glyph, ...]:
    """Place the frame of the last wheel, which can be wider and stand farther away."""
    step = (row[-2].x - row[0].x) / (len(row) - 2)
    height = float(np.median([g.height for g in row]))
    last = row[-1]
    for base, cells in ((last, row), (row[-2], row[:-1])):
        x, y, w, h = glyphs.T
        here = (x - base.x > 0.8 * step) & (x - base.x < 1.35 * step)
        here &= (np.abs(y - base.y) < 0.3 * height) & (np.abs(h / height - 1) < 0.15)
        if (here & (w < 0.9 * height)).any():
            index = np.flatnonzero(here & (w < 0.9 * height))[0]
            return (*cells, Glyph(*map(float, glyphs[index])))
    return row


def _turn(dial: Dial, before: tuple[int, ...], after: tuple[int, ...], angle: float) -> Dial:
    c, s = cos(radians(angle)), sin(radians(angle))
    dx, dy = dial.x - (before[1] - 1) / 2, dial.y - (before[0] - 1) / 2
    return Dial(
        (after[1] - 1) / 2 + c * dx - s * dy, (after[0] - 1) / 2 + s * dx + c * dy, dial.radius
    )


@lru_cache(maxsize=1)
def _scale_templates() -> np.ndarray:
    ring = numbered_ring()
    return np.array([normalized(face[ring]) for face in scale_faces()])


def _annulus(face: np.ndarray) -> np.ndarray:
    smooth: np.ndarray = cv2.GaussianBlur(face.astype(np.float32), (0, 0), 1.6)
    values: np.ndarray = smooth[numbered_ring()]
    return values


def _digit_score(
    ink: Gray, row: tuple[Glyph, ...], mirror: bool, half: bool = False, on_dark: bool = False
) -> float:
    """Return the mean similarity of the cells to their closest printed digits."""
    tiles = []
    for g in row:
        x, y = round(g.x - (g.width - 1) / 2), round(g.y - (g.height - 1) / 2)
        tile = ink[max(0, y) : y + round(g.height), max(0, x) : x + round(g.width)]
        tile = tile[:: -1 if half else 1, :: -1 if mirror != half else 1]
        tiles.append(glyph_tile(tile).ravel())
    templates = dark_wheel_templates() if on_dark else digit_templates()
    return float((np.array(tiles) @ templates.T).max(axis=1).mean())


def _scale_score(ink: Gray, dials: Sequence[Dial], mirror: bool) -> float:
    """Return the mean similarity of the dial faces to an upright scale."""
    scores = []
    for dial in dials:
        faces = []
        for dx in (-1.5, 0, 1.5):
            for dy in (-1.5, 0, 1.5):
                center = dial.x + dx, dial.y + dy
                face = cv2.getRectSubPix(ink, (2 * round(dial.radius),) * 2, center)
                face = cv2.resize(face, (96, 96), interpolation=cv2.INTER_AREA)
                faces.append(normalized(_annulus(face[:, :: -1 if mirror else 1])))
        scores.append((np.array(faces) @ _scale_templates().T).max())
    return float(np.mean(scores))


def _upright_score(
    ink: Gray, row: tuple[Glyph, ...], dials: Sequence[Dial], mirror: bool, on_dark: bool
) -> float:
    digits = _digit_score(ink, row, mirror, on_dark=on_dark) if row else 0.0
    return digits + (_scale_score(ink, dials, mirror) if dials else 0.0)


def _prepare(image: Image.Image) -> tuple[Gray, Gray, float]:
    """Return the pages with dark and with light ink, and their scale."""
    scale = min(2.0, WORKING_SIZE / max(image.size))
    size = max(1, round(image.width * scale)), max(1, round(image.height * scale))
    small = image.resize(size, Image.Resampling.LANCZOS)
    return flatten(small), flatten(small, light_ink=True), scale


def rank_orientations(image: Image.Image) -> tuple[tuple[int, bool], bool] | None:
    """Return the most likely clockwise turn and horizontal flip, and whether it is certain.

    None means that there is neither a register nor a group of dials.
    """
    if min(image.size) < 30:
        return None
    flat, light, _ = _prepare(image)
    dials = find_dials(flat)

    def turned_by(angle: float) -> tuple[Gray, list[Dial]]:
        turned = _rotate(flat, angle)
        return turned, [_turn(d, flat.shape, turned.shape, angle) for d in dials]

    # A row reads equally well in both directions here, so half a turn is enough.
    light_rows = [(*_light_row(_rotate(light, angle)), angle) for angle in range(0, 180, 15)]
    best = max(light_rows, key=lambda found: found[0])
    # Light digits on a dark strip are wheels, while dark print and barcodes are everywhere.
    on_dark = bool(best[1])
    if not on_dark:
        rows = [(*_best_row(*turned_by(angle)), angle) for angle in range(0, 180, 15)]
        best = max(rows, key=lambda found: found[0])
    _, row, coarse = best
    angle = float(coarse)
    if row:
        angle -= _slope(row)
        # Leave photos that already sit on a quarter turn free of resampling and borders.
        if abs(angle - 90 * round(angle / 90)) < 2:
            angle = 90.0 * round(angle / 90)
        row = (_light_row(_rotate(light, angle)) if on_dark else _best_row(*turned_by(angle)))[1]
    if not row and len(dials) < 2:
        return None
    if not row:
        # Without a row there is no tilt to measure, so compare quarter turns only.
        quarters: tuple[float, ...] = (0, 90, 180, 270)
    else:
        quarters = (angle, angle + 180)
    scores = []
    for turn in quarters:
        turned, moved = turned_by(turn)
        height, width = turned.shape
        cells = row
        if turn != angle:
            cells = tuple(
                Glyph(width - 1 - g.x, height - 1 - g.y, g.width, g.height) for g in reversed(row)
            )
        # Digits such as 00808 and small scales look alike upside down. Dials sit below the wheels.
        below = bool(cells and moved) and bool(
            sum(dial.y for dial in moved) / len(moved)
            > sum(g.y for g in cells) / len(cells) + cells[0].height
        )
        for mirror in (False, True):
            # Mirrored photos are rare. Require clearer evidence for them.
            page = _rotate(light, turn) if on_dark else turned
            score = _upright_score(255 - page, cells, moved, mirror, on_dark) - 0.008 * mirror
            score += 0.08 * below
            scores.append((score, turn, mirror))
    scores.sort(key=lambda item: item[0], reverse=True)
    # Digits and dials that agree need less of a lead than either of them alone.
    needed = 0.04 if len(dials) < 2 else 0.01 if row else 0.025
    lead, turn, mirror = scores[0]
    return ((round(turn) + 180) % 360 - 180, mirror), lead - scores[1][0] >= needed


def detect_orientation(image: Image.Image) -> tuple[int, bool] | None:
    """Return the turn and flip that make the register upright, if there is a clear answer."""
    ranked = rank_orientations(image)
    return ranked[0] if ranked is not None and ranked[1] else None


def _slope(row: Sequence[Glyph]) -> float:
    return degrees(atan2(row[-1].y - row[0].y, row[-1].x - row[0].x))


def _upright_dials(image: Image.Image, flat: Gray) -> list[Dial]:
    """Find dials by their rims. Shadows and dirt can hide or shrink a rim, but not the numbers."""
    dials = find_dials(flat)
    sizes = [dial.radius for dial in dials]
    even = len(dials) >= 2 and max(sizes) < 1.06 * min(sizes)
    small = image.resize(flat.shape[::-1], Image.Resampling.LANCZOS)
    circles, similarity = find_numbered_dials(small, 255 - flat)
    numbered = [Dial(*circle) for circle in circles]
    if len(numbered) != len(dials) or similarity < 0.35:
        more, fewer = (numbered, dials) if len(numbered) > len(dials) else (dials, numbered)
        usual = float(np.median([dial.radius for dial in more])) if len(more) > 1 else 0.0
        # Each way can miss a dial that the other one sees. A missing dial moves the others.
        return more + [
            f
            for f in fewer
            if abs(f.radius - usual) < 0.12 * usual
            and all(hypot(f.x - m.x, f.y - m.y) > 1.5 * usual for m in more)
        ]
    if not even:
        return numbered
    # The scale decides the reading. A rim seen at an angle, or its shadow, can lie beside it.
    beside = any(
        min(hypot(n.x - d.x, n.y - d.y) for d in dials) > 0.08 * n.radius for n in numbered
    )
    row = _best_row(flat, dials)[1] if beside else ()
    # The numbers are compared with an upright scale, so a tilt moves their middle.
    return numbered if beside and not (row and abs(_slope(row)) > 3) else dials


def find_layout(image: Image.Image) -> tuple[list[Box], list[Box]]:
    """Return digit cells from left to right and dials in an upright photo."""
    flat, light, scale = _prepare(image)
    dials = _upright_dials(image, flat)
    _, row = _light_row(light)
    on_dark = bool(row)
    if on_dark:
        flat = light
    else:
        _, row = _best_row(flat, dials)
    cells = []
    if row:
        glyphs = _glyphs(flat, dials)
        row = _complete(row, glyphs, flat.shape[1], on_dark)
        if on_dark:
            row = _last_wheel(row, glyphs)
        height = float(np.median([g.height for g in row]))
        pitch = (row[-1].x - row[0].x) / (len(row) - 1)
        # Beside a partly covered digit, the frame needs room for the covered part.
        width = min(1.1 * height, 0.8 * pitch) if on_dark else min(0.9 * height, 0.92 * pitch)
        height *= 1.4
        cells = [
            (g.x - width / 2, g.y - height / 2, g.x + width / 2, g.y + height / 2) for g in row
        ]
    faces = [(d.x - d.radius, d.y - d.radius, d.x + d.radius, d.y + d.radius) for d in dials]

    def in_photo(box: tuple[float, float, float, float]) -> Box:
        left, top, right, bottom = (round(v / scale) for v in box)
        return max(0, left), max(0, top), min(image.width, right), min(image.height, bottom)

    return [in_photo(box) for box in cells], [in_photo(box) for box in faces]


def register_is_cut_off(image: Image.Image, height: float) -> bool:
    """Whether dark wheels reach the left edge, so that the first ones may be missing.

    Rows lower than `height` are print beside a larger register.
    """
    _, light, scale = _prepare(image)
    _, row = _light_row(light, cut_off=True)
    return bool(row) and float(np.median([g.height for g in row])) >= height * scale
