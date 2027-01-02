"""Read wheel digits of which a part is covered by a reflection or by the edge of the window.

Hidden pixels are left out of the comparison instead of counting as paper or ink. Every digit
is compared with the same visible pixels, so a hidden part can never speak for one of them.
"""

from collections.abc import Sequence
from functools import lru_cache

import cv2
import numpy as np
from numpy.lib.stride_tricks import sliding_window_view
from PIL import Image

from .glyphs import digit_templates, drawn_digits, glyph_tile, read_light_digit
from .turning import Turn

# Ink, visible pixels, and the upper, lower and right end of the digit.
Part = tuple[np.ndarray, np.ndarray, int, int, int]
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
LAMP = 0.35  # A mirrored line is lighter than this beside the digit, compared with the digit.
GLARE = 236
CONTRAST = 25.0
BAND = 0.15  # The darkest part of a column under a wide reflection, compared with the digit.
COVERED = 0.6  # The same, where the reflection hides the digit.
PAPER = 0.55  # Brightness around the digit, between the dark and the light pixels.
ROOM = 10  # Digits may reach beyond the sides of the window.
FAMILIES = (0, 0, 1, 1, 2, 2, 2, 3, 3, 3)  # Styles that belong to the same numerals.
ASPECTS = (0.45, 0.53, 0.61, 0.69)
INK = 0.45
SHINE = 1.35  # Brighter than this, compared with the digit, is no paint.
MATTE = 1.25  # Paint in a mirrored line is hardly brighter than elsewhere.
HAZE = 11  # Wider than any line of a digit.
SIMILAR = 0.82
LEAD = 0.02  # Over the similarity of every other digit.
BAND_SHARE = 0.25  # Part of a digit that is enough to speak against another one there.
BAND_LEAD = 0.04  # The same, where a wide reflection hides one side of the digit.
CLEAR = 0.1  # How far the pixels are on the side of the digit, where another one differs.
SPEAKS = 5  # The same, added up over these pixels.
PAIR = 0.8
PAIR_LEAD = 0.05
PAIR_HEIGHTS = (26, 28, 30)
MIRROR = 10  # The 6 whose lower part is a mirror.
LESS = 0.03  # Without its lower part, a 6 also fits to other digits.
UPPER = [*range(10), 5, MIRROR]
LOWER = [*range(1, 10), 0, MIRROR, 7]
SHARE = 0.5  # Part of the digit that has to be visible.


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


@lru_cache(maxsize=1)
def dark_wheel_templates() -> np.ndarray:
    """Return one row per template, including the numerals that only dark wheels have."""
    tiles = []
    for styles in _round_digits():
        for drawn in styles:
            height = drawn.shape[0]
            for width in {min(drawn.shape[1], round(height * aspect)) for aspect in ASPECTS}:
                narrow = cv2.resize(drawn, (width, height), interpolation=cv2.INTER_AREA)
                tiles.append(glyph_tile(narrow / 255).ravel())
    return np.vstack((digit_templates(), tiles))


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


@lru_cache(maxsize=32)
def _shapes_by_width(height: int) -> dict[int, tuple[list[int], np.ndarray, np.ndarray]]:
    """Return for each width the numbers of its shapes, their ink in columns, and its square."""
    groups: dict[int, list[int]] = {}
    shapes = _shapes(height)
    for i, (_, _, shape) in enumerate(shapes):
        groups.setdefault(shape.shape[1], []).append(i)
    result = {}
    for width, numbers in groups.items():
        flat = np.array([shapes[i][2].ravel() for i in numbers]).T
        result[width] = numbers, flat, flat * flat
    return result


def _gray_and_frame(image: Image.Image, width: int) -> tuple[np.ndarray, np.ndarray]:
    """Return the brightness of a small copy and the pixels of a red frame."""
    rgb = np.asarray(image.convert("RGB").resize((width, ROWS), Image.Resampling.BOX))
    red, green, blue = (rgb[:, :, i].astype(np.float32) for i in range(3))
    gray = 0.3 * red + 0.59 * green + 0.11 * blue
    return gray, ((red > green + 35) & (red > blue + 35)).astype(np.uint8)


def _visible(image: Image.Image) -> tuple[np.ndarray, np.ndarray] | None:
    """Return the light ink of a dark wheel and a mask of the pixels that show the wheel."""
    width = round(image.width * ROWS / max(1, image.height))
    if min(image.size) < 12 or width < ROWS // 3:
        return None
    gray, frame = _gray_and_frame(image, width)
    gray, band = _without_side_band(gray, frame)
    glare = (gray > GLARE).astype(np.uint8)
    frame[:, band] = 1
    if band[0] and band[-1]:
        return None
    hidden = cv2.dilate(glare | frame, np.ones((3, 3), np.uint8))
    # A large reflection also brightens its surroundings.
    spot = cv2.morphologyEx(glare, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    hidden = np.maximum(hidden, cv2.dilate(spot, np.ones((7, 7), np.uint8)))
    if hidden[:, ~band].mean() > 0.55:
        return None
    dark, middle, light = np.percentile(gray[hidden == 0], (10, 50, 97))
    if light - dark < CONTRAST or middle > (dark + light) / 2:
        return None
    # Haze from a lamp is wider than the lines of a digit.
    haze = cv2.morphologyEx(gray, cv2.MORPH_OPEN, np.ones((HAZE, HAZE), np.uint8))
    haze = cv2.GaussianBlur(haze, (0, 0), HAZE / 4)
    lines = np.maximum(gray - haze, 0)
    strong = float(np.percentile(lines[hidden == 0], 97))
    if strong < CONTRAST:
        return None
    ink = np.clip(lines / strong, 0, 1)
    # Paint is evenly light. A brighter line across it is a light source in the mirror.
    paint = float(np.median(lines[(hidden == 0) & (ink > INK)]))
    mirror = ((lines > SHINE * paint) & (hidden == 0)).astype(np.uint8)
    if mirror.any():
        ink = np.clip(lines / max(CONTRAST, min(strong, 1.2 * paint)), 0, 1)
        hidden = np.maximum(hidden, cv2.dilate(mirror, np.ones((3, 3), np.uint8)))
    # A light source is mirrored as a thin line across the whole wheel.
    thick = cv2.morphologyEx(ink, cv2.MORPH_OPEN, np.ones((4, 1), np.uint8))
    thin = np.where(hidden == 0, ink - thick, 0)
    columns = np.flatnonzero(hidden.mean(axis=0) < 0.5)
    if len(columns) < ROWS // 4:
        return None if band.any() else (ink.astype(np.float32), np.zeros_like(ink, np.float32))
    # Beside a wide reflection, the digit and not the bare wheel begins.
    sides = [
        side for side, covered in ((columns[:6], band[0]), (columns[-6:], band[-1])) if not covered
    ]
    if band.any():
        sides = [side[:3] if side[0] == columns[0] else side[-3:] for side in sides]
    line = _mirror_line(lines / max(CONTRAST, paint), columns, sides)
    hidden[line] = 1
    mirrored = np.zeros(ROWS, bool)
    for side in (side[1:] if side[0] == columns[0] else side[:-1] for side in sides):
        rows = np.flatnonzero(np.median(thin[:, side], axis=1) > 0.12)
        marks = np.count_nonzero(np.diff(rows, prepend=-9) > 1)
        if marks >= 3:
            # The last wheel can have a scale beside its digits.
            edge = _scale_end(ink, side[0] < width / 2)
            hidden[:, edge] = 1
        elif (ink[:, side] > 0.4).mean() < 0.2 and not (band.any() and line.any()):
            # A digit at the edge of the window has bars of its own.
            mirrored[rows] = True
    # A solid line of a digit is still visible behind such a thin one.
    behind = ((thin > 0.12) & mirrored[:, None]).astype(np.uint8)
    hidden = np.maximum(hidden, cv2.dilate(behind, np.ones((3, 3), np.uint8)))
    # Frames and reflections reach from the upper to the lower end of the window.
    upright = ((ink > INK).mean(axis=0) > 0.9).astype(np.uint8)
    hidden = np.maximum(hidden, cv2.dilate(upright[None], np.ones((1, 3), np.uint8)))
    gloss = _gloss(lines / max(CONTRAST, paint), line, hidden == 0)
    ink[gloss] = 0
    hidden[gloss] = 0
    return ink.astype(np.float32), (hidden == 0).astype(np.float32)


def _without_side_band(gray: np.ndarray, frame: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Remove a wide reflection along the left or right side of the window.

    It is light from the upper to the lower end, where a digit always leaves some dark wheel.
    Where it fades out, the digit is still visible in it. Also return the columns where it is not.
    """
    band = np.zeros(gray.shape[1], bool)
    usable = (frame == 0).mean(axis=0) > 0.5
    if usable.sum() < ROWS // 4:
        return gray, band
    floor = np.percentile(gray, 15, axis=0)
    dark, light = np.percentile(gray[:, usable], (10, 97))
    share = np.where(usable, (floor - dark) / max(1.0, light - dark), 0)
    half = len(band) // 2
    clean = gray.copy()
    for columns in (np.arange(half), np.arange(len(band) - 1, half, -1)):
        lit = np.flatnonzero(share[columns] > BAND)
        if not len(lit):
            continue
        covered = np.flatnonzero(share[columns] > COVERED)
        if not len(covered) or covered.max() < len(band) // 5:
            # A narrow one lies beside the digit.
            continue
        band[columns[: covered.max() + 1]] = True
        for column in columns[covered.max() + 1 : lit.max() + 2]:
            # Here the haze adds light to the wheel, but hardly to the paint.
            room = max(1.0, light - floor[column])
            clean[:, column] = dark + (gray[:, column] - floor[column]) * (light - dark) / room
    clean[:, band] = dark
    return np.clip(clean, 0, 255), band


def _gloss(light: np.ndarray, line: np.ndarray, seen: np.ndarray) -> np.ndarray:
    """Return the pixels of a mirrored line that lie on the glossy wheel and not on paint.

    Digits are often printed in matte paint, which mirrors nothing. Where the line shines, there
    is no ink then. Strokes that cross the line have to show that the paint is matte, and the bare
    wheel on both sides of them has to shine. Otherwise the line says nothing.
    """
    none = np.zeros_like(line)
    if not line.any():
        return none
    ink = (light > INK) & seen & ~line
    rows = np.arange(len(light))[:, None]
    first = np.where(line, rows, ROWS).min(axis=0)
    last = np.where(line, rows, -1).max(axis=0)
    above = (ink & (rows < first) & (rows >= first - 4)).any(axis=0)
    below = (ink & (rows > last) & (rows <= last + 4)).any(axis=0)
    strokes = np.flatnonzero(above & below)
    bright = np.where(line, light, 0).max(axis=0)
    if len(strokes) < 3 or np.median(bright[strokes]) > MATTE:
        return none
    beside = bright[: strokes[0]], bright[strokes[-1] + 1 :]
    if min(side.max(initial=0) for side in beside) < MATTE:
        return none
    return line & (light > SHINE)


def _mirror_line(light: np.ndarray, columns: np.ndarray, sides: Sequence[np.ndarray]) -> np.ndarray:
    """Return the pixels of a straight line of light across the whole wheel.

    A wheel is round, so a lamp is mirrored along its highest line. Inside the digit it looks
    like ink, but only a mirrored line also reaches both sides of the window.
    """
    hidden = np.zeros(light.shape, bool)
    solid = cv2.morphologyEx(light, cv2.MORPH_OPEN, np.ones((7, 1), np.uint8))
    thin = light - solid
    wide = cv2.dilate(thin, np.ones((3, 1), np.uint8))
    across = (np.arange(light.shape[1]) - columns.mean()) / max(1, np.ptp(columns))
    found = (0.0, 0, 0)
    for slope in range(-4, 5):
        offsets = np.rint(slope * across).astype(int)
        for row in range(4, ROWS - 4):
            values = wide[np.clip(row + offsets[columns], 0, ROWS - 1), columns]
            ends = min(values[:3].min(), values[-3:].min())
            if ends > 0.12 and (values > 0.12).mean() > 0.6 and values.sum() > found[0]:
                found = (float(values.sum()), row, slope)
    if not found[0]:
        return hidden
    _, row, slope = found
    center = row + np.rint(slope * across).astype(int)
    # The line is equally thick everywhere. Beside the digit, nothing else is light.
    beside = np.concatenate([s[:3] if s[0] == columns[0] else s[-3:] for s in sides])
    if len(sides) < 2:
        beside = beside[:2] if beside[0] == columns[0] else beside[-2:]
    levels = np.array(
        [np.median(light[np.clip(center[beside] + k, 0, ROWS - 1), beside]) for k in range(-6, 7)]
    )
    if len(sides) < 2 and levels.max() > SHINE:
        # The digit can reach the free side as well, but its paint is darker than the line.
        reach = np.flatnonzero(levels > levels.max() - LAMP) - 6
        low, high = reach.min() - 1, reach.max() + 1
    else:
        reach = np.flatnonzero(levels > LAMP) - 6
        low, high = (reach.min(), reach.max()) if len(reach) else (0, 0)
    rows = np.arange(ROWS)[:, None]
    hidden[(rows >= center + low) & (rows <= center + high)] = True
    return hidden


def digit_offset(image: Image.Image) -> float:
    """Return how far below the middle the digit stands, compared with the height of the image."""
    part = _visible_part(image)
    if part is None:
        return 0.0
    _, _, top, bottom, _ = part
    return (top + bottom - ROWS) / 2 / ROWS


def has_scale(image: Image.Image) -> bool:
    """Tell whether the even lines of a scale stand beside the digit of a dark wheel."""
    visible = _visible(image)
    if visible is None:
        return False
    ink, _ = visible
    side = ink.shape[1] // 4
    starts = np.diff((ink > 0.3).astype(int), axis=0) == 1
    near = cv2.dilate(starts.astype(np.uint8), np.ones((3, 1), np.uint8)) > 0
    for gap in np.arange(6, 8.1, 0.25):
        most = [0, 0]
        for first in np.arange(1, gap + 1, 0.5):
            lines = np.rint(np.arange(first, ROWS - 2, gap)).astype(int)
            # A reflection can hide one line.
            lined = near[lines].sum(axis=0) >= len(lines) - 1
            most = [
                max(most[0], int(lined[:side].sum())),
                max(most[1], int(lined[-side:].sum())),
            ]
        # An area beside the middle shows only one side. Strokes of a digit match in one column.
        if min(most) >= 2 or max(most) >= 4:
            return True
    return False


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
        and not (h < 6 and not 3 < y + h / 2 < ROWS - 4)
        and area >= 12
        and w > 2
        and abs(x + w / 2 - width / 2) < width / 3
    ]
    if not parts:
        return None
    top = min(y for _, y, _, _ in parts)
    bottom = max(y + h for _, y, _, h in parts)
    right = max(x + w for x, _, w, _ in parts)
    # The upper loop of a 9 that is cut off below would look like a 0.
    return (top, bottom, right) if 0.6 * ROWS <= bottom - top <= 0.92 * ROWS else None


def _similarity(
    ink: np.ndarray, seen: np.ndarray, top: int, heights: tuple[int, ...], least: float = SHARE
) -> tuple[np.ndarray, np.ndarray]:
    """Return how well every digit fits to the visible pixels, and how it would look there.

    Both are separate for each family of numerals. Digits of which less than the share `least` is
    visible do not count.
    """
    size = (ROOM,) * 4
    values = cv2.copyMakeBorder(ink * seen, *size, cv2.BORDER_CONSTANT, value=0)
    mask = cv2.copyMakeBorder(seen, *size, cv2.BORDER_CONSTANT, value=0)
    pixels = float(seen.sum())
    mean = float(values.sum()) / pixels
    spread = float((((ink - mean) ** 2) * seen).sum())
    best = np.full((10, max(FAMILIES) + 1), -1.0)
    drawn = np.zeros((*best.shape, *values.shape), np.float32)
    for tall in heights:
        # The exact height only matters for the digits that can still win.
        near = best >= best.max() - 0.15
        # The margin of a shape is 3 pixels. Its upper end can be one pixel off.
        first = ROOM + top - 4
        rows = slice(first, first + tall + 8)
        shapes = _shapes(tall)
        found: dict[int, tuple[float, int, int]] = {}
        for width, (numbers, flat, squares) in _shapes_by_width(tall).items():
            if width > values.shape[1]:
                continue
            chosen = np.array([near[shapes[i][:2]] for i in numbers])
            if not chosen.any():
                continue
            flat, squares = flat[:, chosen], squares[:, chosen]
            # Every row is a place for the shape, so one product compares all shapes everywhere.
            places = [
                sliding_window_view(page[rows], (tall + 6, width)).reshape(-1, len(flat))
                for page in (values, mask)
            ]
            fit, total, power = places[0] @ flat, places[1] @ flat, places[1] @ squares
            norm = np.sqrt(np.maximum(1e-2, power - total**2 / pixels) * max(1e-2, spread))
            shown = power > least * squares.sum(axis=0)
            scores = np.where(shown, (fit - mean * total) / norm, -1)
            across = values.shape[1] - width + 1
            for i, at, score in zip(
                np.array(numbers)[chosen], scores.argmax(axis=0), scores.max(axis=0), strict=True
            ):
                found[int(i)] = (float(score), *divmod(int(at), across))
        for i, (score, y, x) in sorted(found.items()):
            digit, family, shape = shapes[i]
            if score > best[digit, family]:
                best[digit, family] = score
                page = np.zeros_like(values)
                page[first + y : first + y + shape.shape[0], x : x + shape.shape[1]] = shape
                drawn[digit, family] = page
    inner = slice(ROOM, -ROOM)
    return best, drawn[:, :, inner, inner]


def _advantage(
    ink: np.ndarray, seen: np.ndarray, scores: np.ndarray, drawn: np.ndarray
) -> tuple[float, float]:
    """Return the visible part of the best digit, and its advantage over every similar one.

    Only the pixels count where two digits look different. 1 means exactly the best digit, -1
    exactly another one.
    """
    digit, family = np.unravel_index(int(scores.argmax()), scores.shape)
    shape = drawn[digit, family]
    share = float((seen * shape).sum() / shape.sum())
    lowest = 1.0
    for other, numerals in zip(*np.nonzero(scores > scores.max() - 0.15), strict=True):
        if other == digit:
            continue
        gap = seen * (shape - drawn[other, numerals])
        weight = float((gap**2).sum())
        if weight < SPEAKS:
            return share, -1.0
        side = 2 * float((gap * (ink - (shape + drawn[other, numerals]) / 2)).sum()) / weight
        lowest = min(lowest, side)
    return share, lowest


def on_paper(image: Image.Image) -> bool:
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
    return not on_paper(image) and _visible(image) is not None


def read_dark_wheel(image: Image.Image) -> int | None:
    """Return the digit of a dark wheel, which a reflection may cover in part.

    A light source in the mirror looks like ink, for example like the middle of an 8 in a 0. So
    a digit that seems clear only counts if the pixels without reflections do not disagree.
    """
    wide = _has_side_band(image)
    clear = None if wide or _has_spot(image) else read_light_digit(image)
    part = _visible_part(image)
    if part is None:
        return clear
    ink, seen, top, bottom, right = part
    if clear is not None:
        scores, _ = _similarity(ink, seen, top, (bottom - top,))
        if scores.max(axis=1).argmax() == clear:
            return clear
    parts = [part]
    width, height = image.size
    for left, upper in ((1, 0), (0, 1), (1, 1), (0, 0)):
        # One pixel decides about a thin line, so the other pixels have a say as well.
        moved = image.crop((left, upper, width - 1 + left, height - 1 + upper))
        if (other := _visible_part(moved)) is not None:
            parts.append(other)
    return _read_parts(parts, wide) if len(parts) > 2 else None


def _has_spot(image: Image.Image) -> bool:
    """Tell whether a bright reflection lies on the window."""
    gray = np.asarray(image.convert("L").resize((ROWS, ROWS), Image.Resampling.BOX))
    spot = cv2.morphologyEx(
        (gray > GLARE).astype(np.uint8), cv2.MORPH_OPEN, np.ones((3, 3), np.uint8)
    )
    return bool(spot.any())


def _has_side_band(image: Image.Image) -> bool:
    """Tell whether a wide reflection covers one side of the window."""
    width = max(1, round(image.width * ROWS / max(1, image.height)))
    return bool(_without_side_band(*_gray_and_frame(image, width))[1].any())


def _visible_part(image: Image.Image) -> Part | None:
    """Return the ink, the pixels that show the digit, and its upper, lower and right end."""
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
    return ink, seen, top, bottom, right


def _read_parts(parts: Sequence[Part], wide: bool) -> int | None:
    """Return the digit only if all samples show it and no other one fits on average."""
    found: list[tuple[np.ndarray, tuple[float, float]]] = []
    # Under a wide reflection, more than half of the true digit can be hidden.
    lead, least = (BAND_LEAD, BAND_SHARE) if wide else (LEAD, SHARE)
    for ink, seen, top, bottom, right in parts:
        # The right side of a digit can end at the edge of the window, which nothing else shows.
        # So the digit has to be the same with and without a hidden side.
        covered = seen.copy()
        covered[:, right:] = 0
        height = bottom - top
        scores, drawn = _similarity(ink, covered, top, (height, height - 1, height + 1), least)
        best = scores.max(axis=1)
        if found and best.argmax() != found[0][0].argmax():
            return None
        found.append((best, _advantage(ink, covered, scores, drawn)))
    mean = np.mean([best for best, _ in found], axis=0)
    digit = int(mean.argmax())
    if mean[digit] < SIMILAR or mean[digit] - np.delete(mean, digit).max() < lead:
        return None
    share, advantage = np.mean([clarity for _, clarity in found], axis=0)
    if share < SHARE or advantage < CLEAR:
        return None
    ink, seen, top, bottom, _ = parts[0]
    plain, _ = _similarity(ink, seen, top, (bottom - top,))
    return digit if plain.max(axis=1).argmax() == digit else None


def read_hidden_turn(image: Image.Image, last: bool = False) -> Turn | None:
    """Return the two digits between which a dark wheel stands, from their visible parts only.

    The last wheel never rests on a digit, so there all positions count.
    """
    scores = hidden_pair_scores(image, last)
    turn = None if scores is None else clear_pair(*scores)
    if turn is None or last:
        return turn
    # The housing can cover the right side of the digits, so a 9 could look like a 6.
    scores = hidden_pair_scores(image, last, open_side=True)
    return turn if scores is not None and int(scores[0].argmax()) == turn.digit else None


def clear_pair(best: np.ndarray, parts: np.ndarray) -> Turn | None:
    """Return the position between two digits only if no other pair fits nearly as well."""
    digit = int(best.argmax())
    part = float(parts[digit])
    # A digit right in the middle belongs to both pairs.
    same = (digit + 1) % 10 if part > 0.8 else (digit - 1) % 10 if part < 0.2 else digit
    if best[digit] < PAIR or best[digit] - np.delete(best, [digit, same]).max() < PAIR_LEAD:
        return None
    return Turn(digit, part)


def hidden_pair_scores(
    image: Image.Image, last: bool = False, open_side: bool = False
) -> tuple[np.ndarray, np.ndarray] | None:
    """Return for each upper digit how well its pair fits, and how far the wheel has moved."""
    visible = _visible(image)
    if visible is None:
        return None
    ink, seen = visible
    if open_side:
        inked = np.flatnonzero(((ink > INK) & (seen > 0)).sum(axis=0) > 1)
        seen[:, int(inked.max(initial=0)) + 1 :] = 0
    if seen.mean() < 0.35:
        return None
    rows, columns = PAIR_HEIGHTS[-1] + 8, ROOM
    border = (rows, rows, columns, columns)
    values = cv2.copyMakeBorder(ink * seen, *border, cv2.BORDER_CONSTANT, value=0)
    mask = cv2.copyMakeBorder(seen, *border, cv2.BORDER_CONSTANT, value=0)
    pages = (mask, values, values * values)
    sums = np.array([float(page.sum()) for page in pages])
    least = 0.0 if last else 0.1
    best, parts = np.full(10, -1.0), np.zeros(10)
    for height in PAIR_HEIGHTS:
        # The middle of the window as a position of the upper edge of a digit.
        center = rows + ROWS / 2 - 3 - height / 2
        for shapes, unknown in _wheel_shapes(height):
            width = shapes.shape[2]
            # The digits stand near the middle of the window.
            left = max(0, (values.shape[1] - width) // 2 - 5)
            near = slice(left, left + width + 10)
            maps = np.array([_fits([page[:, near] for page in pages], shape) for shape in shapes])
            blank = np.zeros((len(shapes), 3, *maps.shape[2:]), np.float32)
            blank[MIRROR] = [
                cv2.matchTemplate(page[:, near], unknown, cv2.TM_CCORR) for page in pages
            ]
            maps = np.concatenate((maps, blank), axis=1)
            for pitch in range(round(1.02 * height), round(1.4 * height) + 1):
                tops = np.arange(
                    round(center - (1 - least) * pitch), round(center - least * pitch) + 1
                )
                tops = tops[tops >= 0]
                lower = np.minimum(tops + pitch, maps.shape[2] - 1)
                both = maps[UPPER][:, :, tops] + maps[LOWER][:, :, lower]
                fit, total, power = both[:, 0], both[:, 1], both[:, 2]
                pixels, light, squares = (sums[k] - both[:, 3 + k] for k in range(3))
                pixels = np.maximum(pixels, 1)
                norm = np.sqrt(
                    np.maximum(1e-2, power - total**2 / pixels)
                    * np.maximum(1e-2, squares - light**2 / pixels)
                )
                scores = (fit - light * total / pixels) / norm
                scores[10:] -= LESS
                scores = scores.max(axis=2)
                at = scores.argmax(axis=1)
                for pair, digit in enumerate(UPPER):
                    digit = 6 if digit == MIRROR else digit
                    if scores[pair, at[pair]] > best[digit]:
                        best[digit] = scores[pair, at[pair]]
                        parts[digit] = (center - tops[at[pair]]) / pitch
    return best, parts


def _fits(pages: list[np.ndarray], shape: np.ndarray) -> list[np.ndarray]:
    """Return the sums of a masked comparison for every position of the shape."""
    mask, values, _ = pages
    return [
        cv2.matchTemplate(page, kernel, cv2.TM_CCORR)
        for page, kernel in ((values, shape), (mask, shape), (mask, shape * shape))
    ]


@lru_cache(maxsize=8)
def _wheel_shapes(height: int) -> tuple[tuple[np.ndarray, np.ndarray], ...]:
    """Return all digits with a common width, and the pixels hidden by the mirror in the 6.

    Gas meters can have a small mirror in the 6 of the last wheel, which sensors use to count
    the turns. Its brightness depends on the light, so the 6 exists with and without it.
    """
    groups = []
    numerals = [*zip(*_round_digits(), strict=True), *list(zip(*drawn_digits(), strict=True))[:1]]
    for style in numerals:
        for aspect in (0.45, 0.53, 0.61):
            width = round(height * aspect)
            digits = []
            for digit, drawn in enumerate(style):
                wide = width if digit != 1 else max(3, width // 2)
                page = np.zeros((height + 6, width + 6), np.float32)
                left = 3 + (width - wide) // 2
                page[3:-3, left : left + wide] = cv2.resize(
                    drawn.astype(np.float32) / 255, (wide, height), interpolation=cv2.INTER_AREA
                )
                digits.append(cv2.GaussianBlur(page, (0, 0), 0.9))
            mirror = np.zeros_like(digits[6])
            # The next digit begins right below it.
            mirror[3 + round(0.38 * height) : height + 2, 2:-2] = 1
            groups.append((np.array([*digits, digits[6] * (1 - mirror)]), mirror))
    return tuple(groups)
