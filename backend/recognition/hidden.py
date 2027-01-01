"""Read wheel digits of which a part is covered by a reflection or by the edge of the window.

Hidden pixels are left out of the comparison instead of counting as paper or ink. Every digit
is compared with the same visible pixels, so a hidden part can never speak for one of them.
"""

from functools import lru_cache

import cv2
import numpy as np
from PIL import Image

from .glyphs import drawn_digits

# Center lines of the round, narrow numerals on dark wheels, on a grid 6 units wide and 10 high.
# An arc has a center, two radii and the angles of both ends, clockwise from the right.
Line = tuple[tuple[float, float], ...]
Arc = tuple[float, float, float, float, float, float]
_ROUND_STROKES: tuple[tuple[tuple[Line, ...], tuple[Arc, ...]], ...] = (
    ((((0, 3), (0, 7)), ((6, 3), (6, 7))), ((3, 3, 3, 3, 180, 360), (3, 7, 3, 3, 0, 180))),
    ((((0.6, 2.4), (3, 0), (3, 10)),), ()),
    ((((5.8, 4), (0.5, 8.2), (0, 10), (6, 10)),), ((3, 3, 3, 3, 180, 380),)),
    (
        (((2, 4.8), (3.2, 4.8)),),
        ((3, 2.5, 2.7, 2.5, 190, 440), (3, 7.3, 3, 2.7, -80, 165)),
    ),
    ((((3.6, 0), (0, 7.4), (6, 7.4)), ((4.6, 5), (4.6, 10))), ()),
    ((((5.6, 0), (0.4, 0), (0.3, 4.9)),), ((3, 6.9, 3, 3.1, 215, 510),)),
    ((((0, 3), (0, 7)),), ((3, 3, 3, 3, 180, 335), (3, 7, 3, 3, 0, 360))),
    ((((0, 0), (6, 0), (2, 10)),), ()),
    (
        (((0, 7), (0, 7.6)), ((6, 7), (6, 7.6))),
        (
            (3, 2.35, 2.9, 2.35, 0, 360),
            (3, 7, 3, 2.4, 180, 360),
            (3, 7.6, 3, 2.4, 0, 180),
        ),
    ),
    ((((6, 3), (6, 7)),), ((3, 3, 3, 3, 0, 360), (3, 7, 3, 3, 0, 155))),
)

ROWS = 40
GLARE = 236
PAPER = 0.55  # Brightness around the digit, between the dark and the light pixels.
ROOM = 10  # Digits may reach beyond the sides of the window.
FAMILIES = (0, 0, 1, 1, 2, 2, 2, 3, 3, 3)  # Styles that belong to the same numerals.
ASPECTS = (0.45, 0.53, 0.61, 0.69)
INK = 0.45
HAZE = 11  # Wider than any line of a digit.
SIMILAR = 0.82
LEAD = 0.03  # Over the similarity of every other digit.
CLEAR = 0.24  # How far the pixels are on the side of the digit, where another one differs.
SPEAKS = 5  # The same, added up over these pixels.
SHARE = 0.55  # Part of the digit that has to be visible.


@lru_cache(maxsize=1)
def _round_digits() -> tuple[tuple[np.ndarray, ...], ...]:
    """Return the ink of the round numerals with thin, usual and thick lines."""
    digits = []
    for lines, arcs in _ROUND_STROKES:
        styles = []
        for thickness in (12, 18, 27):
            page = np.zeros((160, 120), np.uint8)
            for line in lines:
                points = np.rint(np.array(line) * 11 + 24).astype(np.int32)
                cv2.polylines(page, [points], False, 255, thickness)
            for x, y, wide, high, start, end in arcs:
                center = round(x * 11 + 24), round(y * 11 + 24)
                axes = round(wide * 11), round(high * 11)
                cv2.ellipse(page, center, axes, 0, start, end, 255, thickness)
            x, y, w, h = cv2.boundingRect(page)
            styles.append(page[y : y + h, x : x + w])
        digits.append(tuple(styles))
    return tuple(digits)


@lru_cache(maxsize=32)
def _shapes(height: int) -> tuple[tuple[int, int, np.ndarray], ...]:
    """Return digit, family of numerals and ink for this height, with a margin of paper."""
    shapes = []
    for digit, styles in enumerate(zip(drawn_digits(), _round_digits(), strict=True)):
        for family, drawn in zip(FAMILIES, (*styles[0], *styles[1]), strict=True):
            # Meters use narrow and wide numerals. Only a 1 keeps its own proportions.
            widths = {round(height * aspect) for aspect in ASPECTS}
            if digit == 1:
                widths = {max(3, round(drawn.shape[1] * height / drawn.shape[0]))}
            for width in sorted(widths):
                page = np.zeros((height + 6, width + 6), np.float32)
                page[3:-3, 3:-3] = cv2.resize(
                    drawn.astype(np.float32) / 255, (width, height), interpolation=cv2.INTER_AREA
                )
                shapes.append((digit, family, cv2.GaussianBlur(page, (0, 0), 0.9)))
    return tuple(shapes)


def _visible(image: Image.Image) -> tuple[np.ndarray, np.ndarray] | None:
    """Return the light ink of a dark wheel and a mask of the pixels that show the wheel."""
    width = round(image.width * ROWS / max(1, image.height))
    if min(image.size) < 12 or width < ROWS // 3:
        return None
    rgb = np.asarray(image.convert("RGB").resize((width, ROWS), Image.Resampling.BOX))
    red, green, blue = (rgb[:, :, i].astype(np.float32) for i in range(3))
    gray = 0.3 * red + 0.59 * green + 0.11 * blue
    glare = (gray > GLARE).astype(np.uint8)
    frame = ((red > green + 35) & (red > blue + 35)).astype(np.uint8)
    hidden = cv2.dilate(glare | frame, np.ones((3, 3), np.uint8))
    # A large reflection also brightens its surroundings.
    spot = cv2.morphologyEx(glare, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    hidden = np.maximum(hidden, cv2.dilate(spot, np.ones((7, 7), np.uint8)))
    if hidden.mean() > 0.55:
        return None
    dark, middle, light = np.percentile(gray[hidden == 0], (10, 50, 97))
    if light - dark < 40 or middle > (dark + light) / 2:
        return None
    # Haze from a lamp is wider than the lines of a digit.
    haze = cv2.morphologyEx(gray, cv2.MORPH_OPEN, np.ones((HAZE, HAZE), np.uint8))
    haze = cv2.GaussianBlur(haze, (0, 0), HAZE / 4)
    lines = np.maximum(gray - haze, 0)
    strong = float(np.percentile(lines[hidden == 0], 97))
    if strong < 40:
        return None
    ink = np.clip(lines / strong, 0, 1)
    # A light source is mirrored as a thin line across the whole wheel.
    thick = cv2.morphologyEx(ink, cv2.MORPH_OPEN, np.ones((4, 1), np.uint8))
    thin = np.where(hidden == 0, ink - thick, 0)
    columns = np.flatnonzero(hidden.mean(axis=0) < 0.5)
    if len(columns) < ROWS // 4:
        return ink.astype(np.float32), np.zeros_like(ink, np.float32)
    line = thin[:, columns] > 0.12
    ends = line[:, :4].all(axis=1) & line[:, -3:].all(axis=1)
    mirrored = ends & (line.mean(axis=1) > 0.7)
    for side in (columns[1:6], columns[-6:-1]):
        rows = np.flatnonzero(np.median(thin[:, side], axis=1) > 0.12)
        marks = np.count_nonzero(np.diff(rows, prepend=-9) > 1)
        if marks >= 3:
            # The last wheel can have a scale beside its digits.
            edge = _scale_end(ink, side[0] < width / 2)
            hidden[:, edge] = 1
        elif (ink[:, side] > 0.4).mean() < 0.2:
            # A digit at the edge of the window has bars of its own.
            mirrored[rows] = True
    # A solid line of a digit is still visible behind such a thin one.
    behind = ((thin > 0.12) & mirrored[:, None]).astype(np.uint8)
    hidden = np.maximum(hidden, cv2.dilate(behind, np.ones((3, 3), np.uint8)))
    # Frames and reflections reach from the upper to the lower end of the window.
    upright = ((ink > INK).mean(axis=0) > 0.9).astype(np.uint8)
    hidden = np.maximum(hidden, cv2.dilate(upright[None], np.ones((1, 3), np.uint8)))
    return ink.astype(np.float32), (hidden == 0).astype(np.float32)


def _scale_end(ink: np.ndarray, left: bool) -> slice:
    """Return the columns beside the digit that hold the lines of a scale."""
    width = ink.shape[1]
    lined = np.array([np.count_nonzero(np.diff((c > 0.3).astype(int)) == 1) >= 4 for c in ink.T])
    third = width // 3
    if left:
        return slice(0, int(np.flatnonzero(lined[:third]).max(initial=0)) + 2)
    return slice(width - int(np.flatnonzero(lined[::-1][:third]).max(initial=0)) - 2, width)


def _glyph(ink: np.ndarray, seen: np.ndarray, level: float) -> tuple[int, int, int] | None:
    """Return the upper, lower and right end of the digit, which can consist of several parts."""
    solid = ((ink > level) & (seen > 0)).astype(np.uint8)
    count, _, stats, _ = cv2.connectedComponentsWithStats(solid)
    width = ink.shape[1]
    parts = [
        (x, y, w, h)
        for x, y, w, h, area in stats[1:count].tolist()
        # The neighbors on the wheel touch the upper or lower end of the window.
        if y > 0
        and y + h < ROWS
        and area >= 12
        and w > 2
        and abs(x + w / 2 - width / 2) < width / 3
    ]
    if not parts:
        return None
    top = min(y for _, y, _, _ in parts)
    bottom = max(y + h for _, y, _, h in parts)
    right = max(x + w for x, _, w, _ in parts)
    return (top, bottom, right) if 0.5 * ROWS <= bottom - top <= 0.92 * ROWS else None


def _similarity(
    ink: np.ndarray, seen: np.ndarray, top: int, height: int
) -> tuple[np.ndarray, np.ndarray]:
    """Return how well every digit fits to the visible pixels, and how it would look there.

    Both are separate for each family of numerals.
    """
    size = (ROOM,) * 4
    values = cv2.copyMakeBorder(ink * seen, *size, cv2.BORDER_CONSTANT, value=0)
    mask = cv2.copyMakeBorder(seen, *size, cv2.BORDER_CONSTANT, value=0)
    pixels = float(seen.sum())
    mean = float(values.sum()) / pixels
    spread = float((((ink - mean) ** 2) * seen).sum())
    best = np.full((10, max(FAMILIES) + 1), -1.0)
    drawn = np.zeros((*best.shape, *values.shape), np.float32)
    for tall in (height, height - 1, height + 1):
        # The exact height only matters for the digits that can still win.
        near = best >= best.max() - 0.25
        # The margin of a shape is 3 pixels. Its upper end can be one pixel off.
        first = ROOM + top - 4
        rows = slice(first, first + tall + 8)
        for digit, family, shape in _shapes(tall):
            if shape.shape[1] > values.shape[1] or not near[digit, family]:
                continue
            fit = cv2.matchTemplate(values[rows], shape, cv2.TM_CCORR)
            total = cv2.matchTemplate(mask[rows], shape, cv2.TM_CCORR)
            power = cv2.matchTemplate(mask[rows], shape * shape, cv2.TM_CCORR)
            norm = np.sqrt(np.maximum(1e-2, power - total**2 / pixels) * max(1e-2, spread))
            scores = np.where(power > 0.5 * (shape**2).sum(), (fit - mean * total) / norm, -1)
            if scores.max() > best[digit, family]:
                best[digit, family] = float(scores.max())
                y, x = np.unravel_index(int(scores.argmax()), scores.shape)
                page = np.zeros_like(values)
                page[first + y : first + y + shape.shape[0], x : x + shape.shape[1]] = shape
                drawn[digit, family] = page
    inner = slice(ROOM, -ROOM)
    return best, drawn[:, :, inner, inner]


def _stands_out(ink: np.ndarray, seen: np.ndarray, scores: np.ndarray, drawn: np.ndarray) -> bool:
    """Compare the best digit with every similar one, only where the two look different."""
    digit, family = np.unravel_index(int(scores.argmax()), scores.shape)
    shape = drawn[digit, family]
    if (seen * shape).sum() < SHARE * shape.sum():
        return False
    if scores.max() - np.delete(scores, digit, axis=0).max() < LEAD:
        return False
    for other, numerals in zip(*np.nonzero(scores > scores.max() - 0.15), strict=True):
        if other == digit:
            continue
        gap = seen * (shape - drawn[other, numerals])
        weight = float((gap**2).sum())
        # 1 means exactly this digit, -1 exactly the other one.
        side = 2 * float((gap * (ink - (shape + drawn[other, numerals]) / 2)).sum()) / weight
        if side < CLEAR or side * weight < SPEAKS:
            return False
    return True


def is_covered(image: Image.Image) -> bool:
    """Tell whether a bright reflection lies on the window."""
    gray = np.asarray(image.convert("L").resize((ROWS, ROWS), Image.Resampling.BOX))
    spot = cv2.morphologyEx(
        (gray > GLARE).astype(np.uint8), cv2.MORPH_OPEN, np.ones((3, 3), np.uint8)
    )
    return bool(spot.any())


def _on_paper(image: Image.Image) -> bool:
    """Tell whether light paper surrounds the digit, which a blurred dark frame can hide."""
    gray = np.asarray(image.convert("L").resize((ROWS, ROWS), Image.Resampling.BOX), np.float32)
    clear = gray[gray <= GLARE]
    if not clear.size:
        return True
    dark, light = np.percentile(clear, (10, 97))
    gray = np.where(gray > GLARE, dark, gray)
    # The frame can be a few pixels wide, so the lightest pixel near every edge counts.
    along, across = slice(6, -6), slice(8, -8)
    ring = (
        gray[along, 2:9].max(axis=1),
        gray[along, -9:-2].max(axis=1),
        gray[2:8, across].max(axis=0),
        gray[-8:-2, across].max(axis=0),
    )
    return bool(np.percentile(np.concatenate(ring), 20) > dark + PAPER * (light - dark))


def on_dark_wheel(image: Image.Image) -> bool:
    """Tell whether the window shows light ink on a dark wheel."""
    return not _on_paper(image) and _visible(image) is not None


def read_hidden(image: Image.Image) -> int | None:
    """Return a light digit on a dark wheel only if its visible part fits to no other digit."""
    visible = _visible(image)
    if visible is None:
        return None
    ink, seen = visible
    # A darker haze can connect the digit with the edge of the window.
    glyph = _glyph(ink, seen, INK) or _glyph(ink, seen, 1.5 * INK)
    if glyph is None:
        return None
    top, bottom, right = glyph
    # The neighbors on the wheel say nothing about this digit.
    seen[: max(0, top - 2)] = 0
    seen[bottom + 2 :] = 0
    # The right side of a digit can end at the edge of the window, which nothing else shows.
    # So the digit has to be the same with and without a hidden side.
    covered = seen.copy()
    covered[:, right:] = 0
    plain, _ = _similarity(ink, seen, top, bottom - top)
    scores, drawn = _similarity(ink, covered, top, bottom - top)
    digit = int(scores.max(axis=1).argmax())
    if scores.max() < SIMILAR or plain.max(axis=1).argmax() != digit:
        return None
    return digit if _stands_out(ink, covered, scores, drawn) else None
