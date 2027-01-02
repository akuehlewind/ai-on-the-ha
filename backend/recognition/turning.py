"""Recognize a wheel between two digits by the parts of both that are visible.

The order of the digits on a wheel is known, so there are only ten pairs. The next digit comes
from below. Every position of each pair is compared with the window.
"""

from dataclasses import dataclass
from functools import lru_cache

import cv2
import numpy as np
from PIL import Image

from .glyphs import drawn_digits

ROWS, COLUMNS = 32, 16
EDGE = 3  # Rows at the top and bottom that can belong to the frame of the window.
SEEN = ROWS - 2 * EDGE
LOOP = 12  # The smallest loop in pixels, at twice the number of rows.
SHIFT = 1  # The digits can sit a little beside the middle.
HEIGHTS = range(13, 26, 2)
PITCHES = range(28, 53, 3)  # The distance of two digits on the wheel.
ROOM = max(HEIGHTS) + 4


@dataclass(frozen=True)
class Turn:
    """The wheel has left `digit` and moved by the given part to the next one."""

    digit: int
    part: float


@dataclass(frozen=True)
class _Ink:
    image: np.ndarray
    # The visible ink and its square for every position of the upper edge, from -ROOM on.
    total: np.ndarray
    power: np.ndarray


def _visible(rows: np.ndarray) -> np.ndarray:
    """Add up the rows of a digit that lie inside the window, for each of its positions."""
    summed = np.concatenate(([0.0], np.cumsum(rows)))
    top = np.arange(-ROOM, SEEN + 1)
    first = np.clip(-top, 0, len(rows))
    last = np.clip(SEEN - top, 0, len(rows))
    visible: np.ndarray = summed[last] - summed[first]
    return visible


@lru_cache(maxsize=1)
def _inks() -> tuple[tuple[tuple[_Ink, ...], ...], ...]:
    """Return every digit by height and style."""
    result = []
    for height in HEIGHTS:
        styles = []
        for style in range(len(drawn_digits()[0])):
            digits = []
            for drawn in (styles_of_digit[style] for styles_of_digit in drawn_digits()):
                width = min(COLUMNS, max(2, round(drawn.shape[1] * height / drawn.shape[0])))
                page: np.ndarray = np.zeros((height + 4, COLUMNS), np.float32)
                left = (COLUMNS - width) // 2
                page[2:-2, left : left + width] = cv2.resize(
                    drawn.astype(np.float32) / 255, (width, height), interpolation=cv2.INTER_AREA
                )
                page = cv2.GaussianBlur(page, (0, 0), 0.8, borderType=cv2.BORDER_CONSTANT)
                digits.append(
                    _Ink(page, _visible(page.sum(axis=1)), _visible((page**2).sum(axis=1)))
                )
            styles.append(tuple(digits))
        result.append(tuple(styles))
    return tuple(result)


def _window(image: Image.Image) -> tuple[np.ndarray, np.ndarray] | None:
    """Return the ink of the window with room for digits that are partly outside, and its norm."""
    gray = np.asarray(image.convert("L"))
    if min(gray.shape) < 12:
        return None
    width = round(gray.shape[1] * ROWS / gray.shape[0])
    left = (width - COLUMNS) // 2 - SHIFT
    if left < 0:
        return None
    small = cv2.resize(gray, (width, ROWS), interpolation=cv2.INTER_AREA).astype(np.float32)
    seen = small[EDGE:-EDGE, left : left + COLUMNS + 2 * SHIFT]
    dark, middle, light = np.percentile(seen, (2, 50, 98))
    if light - dark < 12:
        return None
    # The window is mostly paper.
    ink = light - seen if middle > (dark + light) / 2 else seen - dark
    page = cv2.copyMakeBorder(
        ink.astype(np.float32), ROOM, ROOM + 1, 0, 0, cv2.BORDER_CONSTANT, value=0
    )
    parts = [ink[:, s : s + COLUMNS] for s in range(2 * SHIFT + 1)]
    means = np.array([part.mean() for part in parts])
    norms = np.array([max(1e-3, float(np.linalg.norm(part - part.mean()))) for part in parts])
    return page, np.array([means, norms])


def pair_scores(image: Image.Image) -> tuple[np.ndarray, np.ndarray] | None:
    """Return for each upper digit how well its pair fits, and how far the wheel has moved."""
    window = _window(image)
    if window is None:
        return None
    page, (means, norms) = window
    best, parts = np.full(10, -1.0), np.zeros(10)
    pixels = SEEN * COLUMNS
    for height, styles in zip(HEIGHTS, _inks(), strict=True):
        # The middle of the window as a position of the upper edge of a digit.
        center = SEEN / 2 - (height + 4) / 2
        # All positions of the upper digit for every distance to the next one. A digit below the
        # window is as good as one that just touches it.
        ranges = [
            (
                pitch,
                np.arange(
                    max(-ROOM, round(center - 0.88 * pitch)), round(center - 0.12 * pitch) + 1
                ),
            )
            for pitch in PITCHES
            if pitch >= height + 3
        ]
        tops = np.concatenate([places for _, places in ranges])
        pitches = np.concatenate([np.full(len(places), pitch) for pitch, places in ranges])
        for digits in styles:
            fits = np.array(
                [cv2.matchTemplate(page, d.image, cv2.TM_CCORR)[: ROOM + SEEN + 1] for d in digits]
            )
            totals = np.array([d.total for d in digits])
            powers = np.array([d.power for d in digits])
            # The digit below is the next one on the wheel.
            next_fits, next_totals, next_powers = (
                np.roll(values, -1, axis=0) for values in (fits, totals, powers)
            )
            upper, lower = tops + ROOM, np.minimum(tops + pitches, SEEN) + ROOM
            total = totals[:, upper] + next_totals[:, lower]
            power = powers[:, upper] + next_powers[:, lower]
            fit = fits[:, upper] + next_fits[:, lower]
            norm = np.sqrt(np.maximum(1e-3, power - total**2 / pixels))
            scores = ((fit - total[..., None] * means) / norms).max(axis=2) / norm
            rows = scores.argmax(axis=1)
            found = scores[np.arange(10), rows]
            better = found > best
            best[better] = found[better]
            parts[better] = ((center - tops[rows]) / pitches[rows])[better]
    return best, parts


def _shows_loop(image: Image.Image, part: float) -> bool:
    """Tell whether the upper digit is closed at the bottom, like an 8 but unlike a 9."""
    gray = np.asarray(image.convert("L"))
    width = round(gray.shape[1] * 2 * ROWS / gray.shape[0])
    small = cv2.resize(gray, (width, 2 * ROWS), interpolation=cv2.INTER_AREA)
    seen = small[2 * EDGE : -2 * EDGE].astype(np.float32)
    dark, paper, light = np.percentile(seen, (2, 50, 98))
    if paper > (dark + light) / 2:
        ink = seen < (dark + paper) / 2
    else:
        ink = seen > (paper + light) / 2
    _, _, regions, _ = cv2.connectedComponentsWithStats((~ink).astype(np.uint8), connectivity=4)
    return any(
        left > 0
        and top > 0
        and left + wide < ink.shape[1]
        and top + high < (1 - part) * len(ink)
        and area >= LOOP
        for left, top, wide, high, area in regions[1:]
    )


def likely_turns(image: Image.Image) -> tuple[Turn, ...]:
    """Return the pairs of digits that fit about equally well, or none without a good one."""
    found = pair_scores(image)
    if found is None or found[0].max() < 0.8:
        return ()
    scores, parts = found
    near = [Turn(int(i), float(parts[i])) for i in np.flatnonzero(scores >= scores.max() - 0.05)]
    if len(near) > 1:
        # Once the upper half has left the window, only these digits still have a loop.
        near = [
            turn
            for turn in near
            if turn.digit in (0, 4, 6, 8)
            or not 0.3 <= turn.part <= 0.6
            or not _shows_loop(image, turn.part)
        ]
    return tuple(near)


def read_turn(image: Image.Image) -> Turn | None:
    """Return the pair of digits only when no other pair fits nearly as well."""
    turns = likely_turns(image)
    return turns[0] if len(turns) == 1 else None
