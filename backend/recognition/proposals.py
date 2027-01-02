"""Conservative suggestions for reading regions in an oriented reference image."""

from collections.abc import Sequence
from dataclasses import dataclass, replace
from functools import lru_cache
from math import atan, degrees
from uuid import uuid4

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from .alignment import Area
from .dial import dial_proposals
from .hidden import clear_pair, hidden_pair_scores, on_dark_wheel
from .layout import find_layout, rank_orientations, register_is_cut_off
from .segments import read_segments
from .templates import read_printed_digit


@dataclass(frozen=True)
class _Cell:
    x: int
    y: int
    w: int
    h: int
    kind: str = "digit"

    @property
    def center(self) -> tuple[float, float]:
        return self.x + self.w / 2, self.y + self.h / 2

    @property
    def box(self) -> tuple[int, int, int, int]:
        return self.x, self.y, self.x + self.w, self.y + self.h


def _rows(cells: list[_Cell]) -> list[list[_Cell]]:
    rows = []
    for first in cells:
        _, cy = first.center
        group = [
            c
            for c in cells
            if abs(c.center[1] - cy) <= max(first.h, c.h) * 0.35
            and 0.65 <= c.h / first.h <= 1.5
            and 0.55 <= c.w / first.w <= 1.8
        ]
        group.sort(key=lambda c: c.center[0])
        row: list[_Cell] = []
        for cell in group:
            if row and cell.center[0] - row[-1].center[0] < min(cell.w, row[-1].w) * 0.6:
                continue
            if row and cell.x - (row[-1].x + row[-1].w) > first.w * 1.25:
                if len(row) >= 3:
                    rows.append(row)
                row = []
            row.append(cell)
        if len(row) >= 3:
            rows.append(row)
    return rows


def _windows(gray: np.ndarray) -> list[_Cell]:
    found: list[_Cell] = []
    for block in (15, 25, 35):
        binary = cv2.adaptiveThreshold(
            gray, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY_INV, block, 5
        )
        contours, _ = cv2.findContours(binary, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
        for contour in contours:
            x, y, w, h = cv2.boundingRect(contour)
            if not (10 <= w <= 110 and 14 <= h <= 135 and 0.42 <= w / h <= 1.25):
                continue
            if cv2.contourArea(contour) < 0.72 * w * h:
                continue
            inset = max(2, round(min(w, h) * 0.12))
            inner = gray[y + inset : y + h - inset, x + inset : x + w - inset]
            if np.percentile(inner, 95) - np.percentile(inner, 8) < 18:
                continue
            if len(cv2.approxPolyDP(contour, 0.035 * cv2.arcLength(contour, True), True)) != 4:
                continue
            found.append(_Cell(x, y, w, h))
    unique: list[_Cell] = []
    for cell in sorted(found, key=lambda c: c.w * c.h, reverse=True):
        if not any(
            abs(c.center[0] - cell.center[0]) < c.w * 0.25
            and abs(c.center[1] - cell.center[1]) < c.h * 0.25
            for c in unique
        ):
            unique.append(cell)
    return unique


def _glyphs(gray: np.ndarray) -> list[_Cell]:
    found: list[_Cell] = []
    for mode in (cv2.THRESH_BINARY_INV, cv2.THRESH_BINARY):
        _, binary = cv2.threshold(gray, 0, 255, mode | cv2.THRESH_OTSU)
        # Join the gaps within a seven-segment digit, keeping neighboring cells apart.
        for join in (1, 3, 7, 13, 21, 31):
            joined = cv2.morphologyEx(binary, cv2.MORPH_CLOSE, np.ones((join, join), np.uint8))
            count, _, stats, _ = cv2.connectedComponentsWithStats(joined)
            for x, y, w, h, area in stats[1:count]:
                if not (12 <= h <= 175 and 4 <= w <= 130 and 0.2 <= w / h <= 0.9):
                    continue
                if not 0.10 <= area / (w * h) <= 0.82:
                    continue
                px, py = max(2, round(h * 0.12)), max(2, round(h * 0.08))
                if x < px or y < py or x + w + px >= gray.shape[1] or y + h + py >= gray.shape[0]:
                    continue
                cell = _Cell(int(x - px), int(y - py), int(w + 2 * px), int(h + 2 * py))
                tile = Image.fromarray(gray).crop(cell.box)
                if join > 1 and read_segments(tile.resize((100, 160))) is not None:
                    cell = _Cell(*cell.box[:2], cell.w, cell.h, "segments")
                elif join > 3 or read_printed_digit(tile) is None:
                    continue
                if not any(
                    abs(c.center[0] - cell.center[0]) < 4 and abs(c.center[1] - cell.center[1]) < 4
                    for c in found
                ):
                    found.append(cell)
    return found


def _segment_rows(gray: np.ndarray) -> list[list[_Cell]]:
    rows = []
    for mode in (cv2.THRESH_BINARY_INV, cv2.THRESH_BINARY):
        _, binary = cv2.threshold(gray, 0, 255, mode | cv2.THRESH_OTSU)
        ys = np.flatnonzero(np.count_nonzero(binary, axis=1) > max(5, gray.shape[1] * 0.025))
        for band in np.split(ys, np.where(np.diff(ys) > 24)[0] + 1):
            if not len(band):
                continue
            y0, y1 = int(band[0]), int(band[-1] + 1)
            h = y1 - y0
            if not 22 <= h <= 175:
                continue
            xs = np.flatnonzero(np.count_nonzero(binary[y0:y1], axis=0) > max(2, h * 0.04))
            groups = np.split(xs, np.where(np.diff(xs) > h * 0.16)[0] + 1)
            cells = []
            for group in groups:
                if not len(group):
                    continue
                left, right = int(group[0]), int(group[-1] + 1)
                if not 0.25 <= (right - left) / h <= 0.85:
                    continue
                pad_y = round(h * 0.09)
                pad_x = max(round(h * 0.1), round((h * 0.72 - (right - left)) / 2))
                x, y = left - pad_x, y0 - pad_y
                w, height = right - left + 2 * pad_x, h + 2 * pad_y
                if not (
                    x >= 0 and y >= 0 and x + w <= gray.shape[1] and y + height <= gray.shape[0]
                ):
                    continue
                count, _, _, _ = cv2.connectedComponentsWithStats(binary[y0:y1, left:right])
                if count < 3:
                    continue
                for offset in (0, -round(h * 0.055), round(h * 0.055)):
                    start = x + offset
                    if not 0 <= start <= gray.shape[1] - w:
                        continue
                    tile = Image.fromarray(gray[y : y + height, start : start + w])
                    if read_segments(tile.resize((100, 160))) is not None:
                        cells.append(_Cell(start, y, w, height, "segments"))
                        break
            rows.extend(_rows(cells))
    return rows


def _even(row: list[_Cell]) -> list[_Cell]:
    """Widen single narrow cells. The closed outline of a bold 0 can look like its window."""
    usual = round(float(np.median([cell.w for cell in row]))) if row else 0
    return [
        replace(cell, x=max(0, cell.x - (usual - cell.w) // 2), w=usual)
        if cell.w < 0.7 * usual
        else cell
        for cell in row
    ]


def _separator(rgb: np.ndarray, row: list[_Cell], dark: bool = False) -> int | None:
    """Number of whole-number wheels, when the fractional bank is visibly red.

    The red frame around dark wheels is above and below the digits.
    """
    red = []
    # Colored light makes all wheels a little red. The first one is never a fraction.
    x, y, end, bottom = row[0].box
    first = np.median(rgb[y:bottom, x:end].astype(np.int16), axis=(0, 1))
    tint = [max(0, int(first[0] - first[other])) for other in (1, 2)]
    for cell in row:
        x, y, end, bottom = cell.box
        around = round(0.35 * cell.h) if dark else 0
        tile = rgb[max(0, y - around) : bottom + around, x:end].astype(np.int16)
        strong = (tile[:, :, 0] > tile[:, :, 1] + 30 + tint[0]) & (
            tile[:, :, 0] > tile[:, :, 2] + 30 + tint[1]
        )
        red.append(bool(strong.mean() > 0.08))
    if any(red) and not red[0]:
        boundary = red.index(True)
        # The window of the last wheel can be so wide that its frame is not beside the digit.
        if all(red[boundary:]) or (sum(red) >= 2 and all(red[boundary:-1])):
            return boundary
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    marked = []
    for i, (left, right) in enumerate(zip(row, row[1:]), 1):
        x0, x1 = left.x + left.w, right.x
        if x1 - x0 < 3:
            continue
        y0 = round(left.y + left.h * 0.65)
        y1 = min(gray.shape[0], left.y + left.h + round(left.h * 0.12))
        gap = gray[y0:y1, x0:x1]
        if gap.size == 0:
            continue
        background = float(np.median(gap))
        smallest = max(2, left.h * 0.06)
        above = gray[left.y : y0, x0:x1].astype(float)
        for sign in (-1, 1):
            if ((above - background) * sign > 32).mean() > 0.12:
                # A decimal point stands alone. Marks along the edge of a wheel do not.
                continue
            ink = ((gap.astype(float) - background) * sign > 32).astype(np.uint8)
            _, _, stats, _ = cv2.connectedComponentsWithStats(ink)
            if any(
                smallest <= w <= left.h * 0.26
                and smallest <= h <= left.h * 0.30
                and 0.45 <= w / h <= 2
                and a >= 4
                and 0 < x < gap.shape[1] - w
                for x, _, w, h, a in stats[1:]
            ):
                marked.append(i)
    # Marks beside several wheels belong to the wheels.
    return marked[0] if len(marked) == 1 else None


def _with_last_wheel(
    image: Image.Image, rgb: np.ndarray, row: list[_Cell], boundary: int, scale: float
) -> list[_Cell]:
    """Add a wheel that stands between two digits at the end of the red bank.

    A wheel that cannot be read stays out. The value is then less fine, but still right.
    """
    last = row[-1]
    step = (last.center[0] - row[0].center[0]) / max(1, len(row) - 1)
    rise = (last.center[1] - row[0].center[1]) / max(1, len(row) - 1)
    if len(row) <= boundary or len(row) >= 10:
        return row
    found: list[tuple[float, _Cell]] = []
    for distance in (1.0, 1.07, 1.14, 1.21, 1.28):
        cell = _Cell(
            round(last.x + distance * step), round(last.y + distance * rise), last.w, last.h
        )
        if cell.x + cell.w > rgb.shape[1] or _separator(rgb, [row[0], cell], True) != 1:
            continue
        x, y, right, bottom = (round(value / scale) for value in cell.box)
        tile = image.crop((x, y, right, bottom))
        scores = hidden_pair_scores(tile, True) if on_dark_wheel(tile) else None
        if scores is not None and clear_pair(*scores) is not None:
            found.append((float(scores[0].max()), cell))
    return [*row, max(found, key=lambda item: item[0])[1]] if found else row


def _red_dials(
    rgb: np.ndarray, gray: np.ndarray, scale: float
) -> list[tuple[int, int, int, int, int]]:
    """Find circles with a connected red needle that starts near the center."""
    circles = cv2.HoughCircles(
        cv2.GaussianBlur(gray, (5, 5), 0),
        cv2.HOUGH_GRADIENT,
        1,
        25,
        param1=55,
        param2=25,
        minRadius=15,
        maxRadius=65,
    )
    if circles is None:
        return []
    found = []
    for x, y, radius in np.rint(circles[0]).astype(int):
        left, top, right, bottom = x - radius, y - radius, x + radius, y + radius
        if left < 0 or top < 0 or right > gray.shape[1] or bottom > gray.shape[0]:
            continue
        tile = rgb[top:bottom, left:right].astype(np.int16)
        yy, xx = np.ogrid[: tile.shape[0], : tile.shape[1]]
        distance = np.hypot(xx - radius, yy - radius)
        red = (tile[:, :, 0] > tile[:, :, 1] + 35) & (tile[:, :, 0] > tile[:, :, 2] + 35)
        _, labels, _, _ = cv2.connectedComponentsWithStats(
            (red & (distance < radius * 0.95)).astype(np.uint8)
        )
        center = labels[radius, radius]
        if center == 0:
            continue
        shaft = (labels == center) & (distance > radius * 0.25)
        ys, xs = np.where(shaft)
        dx, dy = xs - radius, ys - radius
        length = np.hypot(dx, dy)
        if not len(length) or max(length) < radius * 0.6:
            continue
        if np.hypot(dx.sum(), dy.sum()) < 0.88 * length.sum():
            continue
        angle = round(float(np.degrees(np.arctan2(dx.sum(), -dy.sum())))) % 360
        found.append((*[round(p / scale) for p in (left, top, right, bottom)], angle))
    return found


@lru_cache(maxsize=1)
def _legend_templates() -> dict[str, list[np.ndarray]]:
    templates: dict[str, list[np.ndarray]] = {char: [] for char in "x01"}
    for char in templates:
        for stroke in (0, 1):
            glyph = Image.new("L", (64, 64))
            ImageDraw.Draw(glyph).text(
                (32, 32),
                char,
                anchor="mm",
                fill=255,
                font=ImageFont.load_default(size=40),
                stroke_width=stroke,
            )
            bounds = glyph.getbbox()
            if bounds is not None:
                templates[char].append(
                    cv2.resize(
                        np.asarray(glyph.crop(bounds)) / 255, (16, 24), interpolation=cv2.INTER_AREA
                    )
                )
    return templates


def _legend_glyph(binary: np.ndarray) -> str | None:
    glyph = cv2.resize(binary.astype(float), (16, 24), interpolation=cv2.INTER_AREA)
    scores = sorted(
        (min(float(np.mean(abs(glyph - sample))) for sample in templates), char)
        for char, templates in _legend_templates().items()
    )
    (best, char), (other, _) = scores[:2]
    return char if best < 0.26 and other - best > 0.055 else None


def _dial_multiplier(gray: np.ndarray, box: tuple[int, int, int, int]) -> int | None:
    """Recognize a nearby clear, horizontal x0.0…1 multiplier legend."""
    x, y, right, bottom = box
    diameter = bottom - y
    inset = round(diameter * 0.12)
    margin = round(diameter * 0.30)
    votes = set()
    for top, end in (
        (max(0, y - margin), y - 1),
        (bottom + 1, min(gray.shape[0], bottom + margin)),
    ):
        patch = gray[top:end, max(0, x - inset) : min(gray.shape[1], right + inset)]
        if min(patch.shape) < 8:
            continue
        for mode in (cv2.THRESH_BINARY_INV, cv2.THRESH_BINARY):
            _, binary = cv2.threshold(patch, 0, 1, mode | cv2.THRESH_OTSU)
            _, labels, stats, _ = cv2.connectedComponentsWithStats(binary)
            components = [
                (i, u, v, w, h)
                for i, (u, v, w, h, area) in enumerate(stats[1:], 1)
                if area >= 2 and 2 <= w <= diameter * 0.20 and 2 <= h <= diameter * 0.28
            ]
            for i, u, v, w, h in components:
                if (
                    h < max(7, diameter * 0.07)
                    or _legend_glyph(labels[v : v + h, u : u + w] == i) != "x"
                ):
                    continue
                neighbors = sorted(
                    (
                        c
                        for c in components
                        if c[1] > u
                        and abs(c[2] + c[4] - v - h) <= h * 0.55
                        and c[2] + c[4] > v + h * 0.65
                    ),
                    key=lambda c: c[1],
                )
                chars = []
                edge = u + w
                for index, px, py, pw, ph in neighbors:
                    if px - edge > h * 0.70:
                        break
                    edge = px + pw
                    if ph <= h * 0.45 and pw <= h * 0.55:
                        chars.append(".")
                    elif 0.65 <= ph / h <= 1.65:
                        chars.append(
                            _legend_glyph(labels[py : py + ph, px : px + pw] == index) or "?"
                        )
                    else:
                        break
                    if chars[-1] == "1":
                        break
                if (
                    3 <= len(chars) <= 8
                    and chars[:2] == ["0", "."]
                    and chars[-1] == "1"
                    and all(char == "0" for char in chars[2:-1])
                ):
                    votes.add(-(len(chars) - 2))
    return votes.pop() if len(votes) == 1 else None


def _light_range(
    gray: np.ndarray, boxes: Sequence[tuple[float, float, float, float]]
) -> np.ndarray:
    """Return the median contrast and paper brightness of equal samples of the boxes."""
    ranges = []
    for x, y, right, bottom in boxes:
        part = gray[max(0, round(y)) : round(bottom), max(0, round(x)) : round(right)]
        part = cv2.resize(part, (24, 32), interpolation=cv2.INTER_AREA)
        dark, bright = np.percentile(part, (5, 95))
        ranges.append((bright - dark, bright))
    median: np.ndarray = np.median(ranges, axis=0)
    return median


def suggest_regions(image: Image.Image) -> tuple[list[Area], list[str]]:
    """Return editable region suggestions and IDs with provisional decimal places."""
    if min(image.size) < 30:
        return [], []
    scale = min(1.0, 640 / max(image.size))
    size = max(1, round(image.width * scale)), max(1, round(image.height * scale))
    rgb = np.asarray(image.convert("RGB").resize(size, Image.Resampling.LANCZOS))
    raw = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    gray = cv2.createCLAHE(clipLimit=3).apply(raw)
    source_gray = np.asarray(image.convert("L"))
    cells, faces = find_layout(image)
    dial_boxes = list(faces)
    # Counters with light digits on dark wheels show all places on wheels. Dark print and screws
    # beside them are no pointers.
    dark = sum(on_dark_wheel(image.crop(cell)) for cell in cells) > len(cells) / 2
    # A group of equal faces is conclusive. Otherwise also accept weaker evidence.
    if len(faces) < 2 and not dark:
        for x, y, right, bottom, _ in dial_proposals(image) + _red_dials(rgb, gray, scale):
            if not any(
                abs((x + right) - (a + c)) < right - x and abs((y + bottom) - (b + d)) < bottom - y
                for a, b, c, d in dial_boxes
            ):
                dial_boxes.append((x, y, right, bottom))
    dial_boxes.sort(reverse=True)
    # Closed frames give the most exact cells. Faint or broken frames leave gaps,
    # which evenly spaced digits fill.
    candidates = [_even(row) for row in _rows(_windows(gray))]
    spaced = [
        _Cell(
            round(x * scale),
            round(y * scale),
            round((right - x) * scale),
            round((bottom - y) * scale),
        )
        for x, y, right, bottom in cells
    ]

    def beside_dial(row: list[_Cell]) -> bool:
        """The multiplier printed around a dial is not a register."""
        return any(
            all(
                x - (right - x) * 0.12 <= c.center[0] / scale <= right + (right - x) * 0.12
                and y - (bottom - y) * 0.30 <= c.center[1] / scale <= bottom + (bottom - y) * 0.30
                for c in row
            )
            for x, y, right, bottom in dial_boxes
        )

    if len(spaced) > max(map(len, candidates), default=0) and not beside_dial(spaced):
        segments = [row for row in _segment_rows(raw) if len(row) >= len(spaced)]
        candidates = segments or [spaced]
    if not candidates:
        candidates = _segment_rows(raw) or _rows(_glyphs(raw))
        candidates = [row for row in candidates if not beside_dial(row)]
    if len(faces) >= 2:
        # Stripes in the dark surroundings of the meter can look like a row of digits.
        contrast, paper = _light_range(source_gray, dial_boxes)

        def on_meter(row: list[_Cell]) -> bool:
            cells = [
                (c.x / scale, c.y / scale, (c.x + c.w) / scale, (c.y + c.h) / scale) for c in row
            ]
            row_contrast, row_paper = _light_range(source_gray, cells)
            return bool(row_contrast >= 0.5 * contrast or row_paper >= 0.6 * paper)

        candidates = [row for row in candidates if on_meter(row)]
    row = max(candidates, key=lambda group: (len(group), sum(c.w * c.h for c in group)), default=[])
    row = row[:10]
    print_height = 0.6 * float(np.median([c.h for c in row])) / scale if row else 0.0
    if (row or len(faces) < 2) and register_is_cut_off(image, print_height):
        # Without its first digits the register, or any print beside it, gives a wrong value.
        return [], []
    if not row and len(faces) >= 2:
        ranked = rank_orientations(image)
        if ranked is not None and abs(ranked[0][0]) > 45:
            # Pointers in a photo that lies on its side would give a wrong reading.
            return [], []
    tilt = 0
    if row and len(faces) >= 2:
        # The scales of the dials are turned as much as the row of digits.
        x, y = np.array([c.center for c in row]).T
        tilt = round(degrees(atan(float(np.polyfit(x, y, 1)[0]))))
    boundary = _separator(rgb, row, dark) if row else None
    if dark and boundary is not None:
        row = _with_last_wheel(image, rgb, row, boundary, scale)
    if boundary is not None:
        row = row[: boundary + 6]
    areas = []
    uncertain = []
    for i, cell in enumerate(row):
        x, y, right, bottom = (round(value / scale) for value in cell.box)
        area = Area(
            uuid4().hex,
            f"Digit {i + 1}",
            x,
            y,
            right - x,
            bottom - y,
            cell.kind,
            (boundary if boundary is not None else len(row)) - i - 1,
        )
        if boundary is None:
            uncertain.append(area.id)
        areas.append(area)
    # Dial geometry and a central needle are verified by the existing dial recognizer.
    # Without a readable multiplier legend their place is provisional. Number the
    # dials from right to left, after any fractional wheels already identified.
    finer = min((area.decimal_place for area in areas), default=0)
    next_place = min(-1, finer - 1)
    known = [
        _dial_multiplier(source_gray, (x, y, right, bottom)) for x, y, right, bottom in dial_boxes
    ]
    used = {area.decimal_place for area in areas}
    for (x, y, right, bottom), multiplier in zip(dial_boxes, known, strict=True):
        if len(areas) >= 16:
            break
        # Neighboring circular faces can have overlapping bounding boxes even
        # when neither dial obscures the other. Compare their circular geometry,
        # while still rejecting any overlap with a digit region.
        if any(
            (
                np.hypot(
                    a.x + a.width / 2 - (x + right) / 2,
                    a.y + a.height / 2 - (y + bottom) / 2,
                )
                < 0.9 * (min(a.width, a.height) + min(right - x, bottom - y)) / 2
                if a.kind == "dial"
                # The corners of its frame can reach below the wheels, but not the dial itself.
                else np.hypot(
                    (x + right) / 2 - np.clip((x + right) / 2, a.x, a.x + a.width),
                    (y + bottom) / 2 - np.clip((y + bottom) / 2, a.y, a.y + a.height),
                )
                < 0.9 * min(right - x, bottom - y) / 2
            )
            for a in areas
        ):
            continue
        confirmed = (
            multiplier is not None and known.count(multiplier) == 1 and multiplier not in used
        )
        place = multiplier if confirmed and multiplier is not None else next_place
        while place in used or (not confirmed and place in known):
            place -= 1
        if place < -6:
            continue
        area = Area(
            uuid4().hex,
            f"Dial {abs(place)}",
            x,
            y,
            right - x,
            bottom - y,
            "dial",
            place,
            tilt % 360,
        )
        areas.append(area)
        used.add(place)
        if not confirmed:
            uncertain.append(area.id)
            next_place = place - 1
    return areas, uncertain
