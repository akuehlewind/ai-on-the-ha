"""Compare glyph shapes with printed digits, including the square numerals on meter wheels."""

from collections.abc import Sequence
from functools import lru_cache

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

# Center lines of square wheel numerals on a grid 6 units wide and 10 units high.
_WHEEL_STROKES: tuple[tuple[tuple[tuple[int, int], ...], ...], ...] = (
    (((1, 0), (5, 0), (6, 1), (6, 9), (5, 10), (1, 10), (0, 9), (0, 1), (1, 0)),),
    (((1, 2), (3, 0), (3, 10)),),
    (((0, 2), (0, 1), (1, 0), (5, 0), (6, 1), (6, 3), (0, 10), (6, 10)),),
    (
        ((0, 1), (1, 0), (5, 0), (6, 1), (6, 4), (5, 5), (2, 5)),
        ((5, 5), (6, 6), (6, 9), (5, 10), (1, 10), (0, 9)),
    ),
    (((4, 0), (0, 7), (6, 7)), ((4, 4), (4, 10))),
    (((6, 0), (0, 0), (0, 4), (5, 4), (6, 5), (6, 9), (5, 10), (1, 10), (0, 9)),),
    (
        ((6, 2), (6, 1), (5, 0), (1, 0), (0, 1), (0, 9), (1, 10), (5, 10), (6, 9)),
        ((6, 9), (6, 5), (5, 4), (0, 4)),
    ),
    (((0, 0), (6, 0), (2, 10)),),
    (
        ((1, 0), (5, 0), (6, 1), (6, 4), (5, 5), (1, 5), (0, 4), (0, 1), (1, 0)),
        ((1, 5), (0, 6), (0, 9), (1, 10), (5, 10), (6, 9), (6, 6), (5, 5)),
    ),
    (
        ((0, 8), (0, 9), (1, 10), (5, 10), (6, 9), (6, 1), (5, 0), (1, 0), (0, 1)),
        ((0, 1), (0, 5), (1, 6), (6, 6)),
    ),
)

# On some wheels the stem of the 4 starts just above the crossbar.
_SHORT_STEM_4 = (((4.5, 0), (0, 7.5), (6, 7.5)), ((5, 6), (5, 10)))


def normalized(tile: np.ndarray) -> np.ndarray:
    tile = tile.astype(np.float32) - float(tile.mean())
    return tile / max(1e-3, float(np.linalg.norm(tile)))


def glyph_tile(ink: np.ndarray) -> np.ndarray:
    """Center a cropped glyph at a fixed height without changing its proportions."""
    height, width = ink.shape
    columns = max(1, min(26, round(width * 30 / height)))
    canvas = np.zeros((36, 32), np.float32)
    left = (32 - columns) // 2
    canvas[3:33, left : left + columns] = cv2.resize(
        ink.astype(np.float32), (columns, 30), interpolation=cv2.INTER_AREA
    )
    return normalized(cv2.GaussianBlur(canvas, (0, 0), 1.5))


@lru_cache(maxsize=1)
def drawn_digits() -> tuple[tuple[np.ndarray, ...], ...]:
    """Return the ink of every digit in the same order of styles."""
    font = ImageFont.load_default(size=64)
    digits = []
    for digit in "0123456789":
        styles = []
        for stroke in (0, 2):
            tile = Image.new("L", (128, 128))
            ImageDraw.Draw(tile).text(
                (64, 64), digit, font=font, fill=255, anchor="mm", stroke_width=stroke
            )
            styles.append(np.asarray(tile.crop(tile.getbbox())))
        for thickness in (3, 7):
            drawn = np.zeros((128, 128), np.uint8)
            cv2.putText(drawn, digit, (40, 90), cv2.FONT_HERSHEY_SIMPLEX, 2, 255, thickness)
            x, y, w, h = cv2.boundingRect(drawn)
            styles.append(drawn[y : y + h, x : x + w])
        for unit, thickness in ((9, 13), (9, 19), (11, 15)):
            drawn = np.zeros((160, 128), np.uint8)
            for stroke_line in _WHEEL_STROKES[int(digit)]:
                points = np.array([(24 + unit * px, 24 + 11 * py) for px, py in stroke_line])
                cv2.polylines(drawn, [points.astype(np.int32)], False, 255, thickness)
            x, y, w, h = cv2.boundingRect(drawn)
            styles.append(drawn[y : y + h, x : x + w])
        digits.append(tuple(styles))
    return tuple(digits)


def _wheel_numeral(lines: Sequence[Sequence[tuple[float, float]]], thickness: int) -> np.ndarray:
    drawn = np.zeros((160, 128), np.uint8)
    for line in lines:
        points = np.array([(24 + 9 * x, 24 + 11 * y) for x, y in line])
        cv2.polylines(drawn, [points.astype(np.int32)], False, 255, thickness)
    x, y, w, h = cv2.boundingRect(drawn)
    return drawn[y : y + h, x : x + w]


@lru_cache(maxsize=1)
def digit_templates() -> np.ndarray:
    """Return one row per template, with equally many templates for each digit in order."""
    rows: list[np.ndarray] = []
    for digit, styles in enumerate(drawn_digits()):
        heavy = _wheel_numeral(_SHORT_STEM_4 if digit == 4 else _WHEEL_STROKES[digit], 23)
        rows.extend(glyph_tile(ink).ravel() for ink in (*styles, heavy))
    return np.array(rows)


def _holes(glyph: np.ndarray) -> frozenset[int]:
    """Return the digits whose enclosed areas agree with a clearly closed outline.

    A narrow gap separates 6 and 9 from 8, which a blurred comparison cannot see.
    """
    allowed = frozenset(range(10))
    height = glyph.shape[0]
    counts = set()
    for level in (0.4, 0.5, 0.6):
        padded = np.pad((glyph < level).astype(np.uint8), 1, constant_values=1)
        _, _, stats, centers = cv2.connectedComponentsWithStats(padded, connectivity=4)
        holes = [
            (float(center[1]) / height, float(size[3]) / height)
            for size, center in zip(stats[2:], centers[2:], strict=True)
            if size[4] >= 0.02 * glyph.size
        ]
        counts.add(len(holes))
        if len(holes) == 2:
            # A slash divides a zero into areas that are almost side by side.
            allowed &= {8} if abs(holes[0][0] - holes[1][0]) > 0.35 else {0}
        elif len(holes) == 1:
            middle, extent = holes[0]
            # The bowl of a 6 sits low. A mark across a zero can leave only half of it open.
            zero = extent > 0.5 or 0.5 < middle < 0.63
            allowed &= {0} if zero else {0, 6} if middle > 0.5 else {0, 4, 9}
    return allowed if len(counts) == 1 else frozenset(range(10))


def _open_like_six(glyph: np.ndarray, similar: int) -> bool:
    """Tell a 6 from a 5 or an 8 whose gap or upper area was closed by blur.

    The lower left side of a 6 is as dark as its other strokes, and its upper right side is open.
    `similar` is the digit with the closest shape. A 5 needs a stricter limit than an 8, because
    only the lower left side tells it from a 6.
    """
    height, width = glyph.shape
    side = max(1, round(width * 0.35))
    left = glyph[round(height * 0.6) : round(height * 0.85), :side].max(axis=1).min()
    right = glyph[round(height * 0.15) : round(height * 0.45), -side:].max(axis=1).min()
    return bool(left >= (0.7 if similar == 8 else 0.93) and right <= 0.4)


def _bridged(ink: np.ndarray, level: float) -> np.ndarray:
    """Keep the ink above the level and close a bright band that runs across a numeral.

    The part behind the band is as wide as the numeral and lies close to it. The next digit on a
    turning wheel is farther away or cut off by the window.
    """
    dark = np.where(ink > level, ink, 0).astype(np.float32)
    _, _, stats, _ = cv2.connectedComponentsWithStats((dark > 0).astype(np.uint8))
    height = ink.shape[0]
    parts = sorted((int(y), int(x), int(w), int(h)) for x, y, w, h, _ in stats[1:])
    for top, left, width, tall in parts:
        for below, start, across, deep in parts:
            gap = below - top - tall
            whole = below + deep - top
            if not 0 <= gap <= 0.14 * whole or not 0.38 * height <= whole <= 0.94 * height:
                continue
            if top == 0 or below + deep == height or max(tall, deep) < 0.5 * whole:
                continue
            first, last = max(left, start), min(left + width, start + across)
            if last - first < 0.55 * max(width, across) or max(width, across) > 0.9 * whole:
                continue
            upper = dark[max(0, top + tall - 6) : top + tall, first:last].max(axis=0)
            lower = dark[below : below + 3, first:last].max(axis=0)
            band = np.where(np.minimum(upper, lower) > 0, np.maximum(upper, lower), 0)
            rows = slice(top + tall - 2, below + 2)
            dark[rows, first:last] = np.maximum(dark[rows, first:last], band)
    return dark


def _central_glyph(ink: np.ndarray) -> np.ndarray | None:
    count, labels, stats, centers = cv2.connectedComponentsWithStats((ink > 0.45).astype(np.uint8))
    height, width = ink.shape
    best: tuple[float, np.ndarray] | None = None
    for index in range(1, count):
        x, y, w, h, _ = (int(v) for v in stats[index])
        # A numeral cut off by the window edge is still rolling.
        if not 0.38 * height <= h <= 0.94 * height or w > 1.1 * h or y == 0 or y + h == height:
            continue
        # A window frame looks like a zero, but it surrounds another glyph.
        inside = np.abs(centers - centers[index]) < (w / 2, h / 2)
        smaller = (stats[:, 3] >= 0.25 * h) & (stats[:, 3] < h)
        if (inside.all(axis=1) & smaller)[1:].any():
            continue
        off_center = abs(x + w / 2 - width / 2) / width + abs(y + h / 2 - height / 2) / height
        if off_center <= 0.25 and (best is None or off_center < best[0]):
            glyph = np.where(labels == index, ink, 0)[y : y + h, x : x + w]
            best = off_center, glyph
    return None if best is None else best[1]


def _pages(image: Image.Image) -> tuple[np.ndarray, np.ndarray, bool] | None:
    """Return the window with its ink darker than the paper, the plain window and the ink color."""
    gray = np.asarray(image.convert("L"))
    if min(gray.shape) < 12:
        return None
    gray = cv2.resize(gray, (max(12, round(gray.shape[1] * 64 / gray.shape[0])), 64))
    smooth = cv2.GaussianBlur(gray, (0, 0), 1).astype(np.float32)
    dark, middle, light = np.percentile(smooth, (2, 50, 98))
    # The window is mostly paper, so its median tells dark ink from light ink.
    dark_ink = bool(middle > (dark + light) / 2)
    return smooth if dark_ink else 255 - smooth, smooth, dark_ink


def match_digit(image: Image.Image) -> tuple[int, float] | None:
    """Compare the glyph in the middle of a wheel window with printed digits.

    Frames and shadows beside the digit are separate outlines and do not take part.
    Return the closest digit and its lead over the next one.
    """
    pages = _pages(image)
    if pages is None:
        return None
    page, smooth, dark_ink = pages
    if not dark_ink:
        # A bold numeral between dark edges can cover more of the window than the paper. The gap
        # inside a bold 0 then looks like a light 1, but it is smaller than the 0 around it.
        dark, middle, light = np.percentile(smooth, (2, 50, 98))
        bold = _compare(smooth) if middle > dark + 0.35 * (light - dark) else None
        gap = _compare(page) if bold is not None else None
        if bold is not None and (gap is None or gap[0].shape[0] < bold[0].shape[0]):
            return _match_page(smooth)
    match = _match_page(page)
    if match is not None and match[0] == 0 and not dark_ink:
        # Beside a wide, blurred frame, the paper around a dark digit looks like a light zero.
        inside = _match_page(smooth)
        if inside is not None and inside[0] != 0:
            return inside[0], 0.0
    return match


def read_light_digit(image: Image.Image) -> int | None:
    """Return a clear digit with light ink, where the paper is known to be dark."""
    pages = _pages(image)
    match = None if pages is None or pages[2] else _match_page(pages[0])
    return match[0] if match is not None and match[1] >= 0.03 else None


def likely_digits(image: Image.Image) -> frozenset[int]:
    """Return the digits that an unclear wheel can show. Without a known shape, there are none."""
    pages = _pages(image)
    if pages is None:
        return frozenset()
    page, smooth, dark_ink = pages
    likely: frozenset[int] = frozenset()
    for page in (page,) if dark_ink else (page, smooth):
        # As in match_digit, the paper around a blurred digit can look like a light zero.
        compared = _compare(page) if likely <= {0} else None
        if compared is not None:
            scores = compared[1]
            likely |= {int(digit) for digit in np.flatnonzero(scores >= scores.max() - 0.05)}
    return likely


def shows_whole_digit(image: Image.Image) -> bool:
    """Tell whether one clear numeral stands in the window, not the parts of two."""
    match = match_digit(image)
    return match is not None and match[1] >= 0.03


def confirms_digit(image: Image.Image, digit: int) -> bool:
    """Tell whether the shape in the window is known and is this digit."""
    match = match_digit(image)
    return match is not None and match[0] == digit


def _compare(page: np.ndarray) -> tuple[np.ndarray, np.ndarray] | None:
    """Return the glyph that is darker than its page and how well every digit fits to it."""
    low, high = np.percentile(page, (2, 80))
    if high - low < 12:
        return None
    ink = np.clip((high - page) / (high - low), 0, 1)
    # A reflection can cut a numeral in two. An 8 without its lower edge looks like a 9.
    plain = _best_fit([_central_glyph(_bridged(ink, 0.45))])
    if plain is not None:
        return plain
    # The shadow in a deep window touches the digit. It is not as dark as the print.
    return _best_fit([_central_glyph(_bridged(ink, level)) for level in (0.6, 0.7, 0.8)])


def _best_fit(glyphs: Sequence[np.ndarray | None]) -> tuple[np.ndarray, np.ndarray] | None:
    """Return the glyph that is most similar to a digit, with its similarity to every digit."""
    fits = []
    for glyph in glyphs:
        if glyph is not None:
            scores = (digit_templates() @ glyph_tile(glyph).ravel()).reshape(10, -1).max(axis=1)
            if scores.max() >= 0.86:
                fits.append((glyph, scores))
    if not fits:
        return None
    best = max(fits, key=lambda fit: float(fit[1].max()))
    digit = int(best[1].argmax())
    # Only the stem of a blurred 3 is dark enough for a strict level. It then looks like a 1.
    # The enclosed areas tell a 6 from an 8 later.
    found = {digit, *(int(scores.argmax()) for _, scores in fits)}
    return best if len(found) == 1 or found == {6, 8} else None


def _match_page(page: np.ndarray) -> tuple[int, float] | None:
    """Return the closest digit and its lead, as in match_digit."""
    compared = _compare(page)
    if compared is None:
        return None
    glyph, scores = compared
    order = [int(digit) for digit in np.argsort(-scores)]
    closest = float(scores[order[0]])
    possible = _holes(glyph)
    digit = next((d for d in order if d in possible), order[0])
    if not possible or closest - scores[digit] > 0.03:
        # Shape and enclosed areas contradict each other.
        return order[0], 0.0
    if digit == 6 != order[0] and not _open_like_six(glyph, order[0]):
        # Blur closes the lower half of a 5 and the small upper area of an 8. Both then have the
        # enclosed area of a 6, so the areas alone do not decide.
        return digit, 0.0
    others = [float(scores[d]) - 0.2 * (d not in possible) for d in order if d != digit]
    return digit, float(scores[digit]) - max(others)


def read_wheel(image: Image.Image, fallback: int | None) -> int | None:
    """Confirm or replace a tentative digit using the outline in the middle of the window."""
    match = match_digit(image)
    if match is None:
        return fallback
    digit, lead = match
    if lead >= 0.03:
        return digit
    # Two readers that disagree must not produce a reading.
    return fallback if fallback in (None, digit) else None
