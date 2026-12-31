"""Find the direction of a needle, comparing each place only with its surroundings."""

from dataclasses import dataclass

import cv2
import numpy as np

from .scale import difference

Pixels = np.typing.NDArray[np.float32]
Mask = np.typing.NDArray[np.bool_]

BINS = 720  # Half a degree each.
RINGS = 60
INNER, OUTER = 0.18, 1.12
DISTANCES = np.linspace(INNER, OUTER, RINGS)
# Half the width of the strip that is compared with the learned needle.
REACH = 9
# How much of the learned needle has to be visible, by contrast and in tenths of its length.
ENOUGH, PIECES = 0.4, 4
# The part near the center, where a needle is thick and there is hardly any print.
BASE = 0.36


@dataclass(frozen=True)
class Direction:
    angle: float
    score: float
    margin: float
    # Against the other end of the same needle. Nothing if the ends cannot be told apart.
    opposite_margin: float | None = 1.0


@dataclass(frozen=True)
class Needle:
    """What the needle looks like in the reference photo, along its axis and beside it."""

    angle: float
    look: Pixels


def contrast(image: Pixels, center: tuple[float, float], radius: float) -> Pixels:
    """Unroll the dial and return how much each place differs from both of its sides.

    The result has the axes angle, distance from the center and color. Dividing by the
    brightness nearby makes dark and bright photos alike.
    """
    angles = np.radians(np.arange(BINS) * 360 / BINS)
    x = center[0] + radius * np.outer(np.sin(angles), DISTANCES)
    y = center[1] - radius * np.outer(np.cos(angles), DISTANCES)
    strip = cv2.remap(
        image,
        x.astype(np.float32),
        y.astype(np.float32),
        cv2.INTER_LINEAR,
        borderMode=cv2.BORDER_REPLICATE,
    )
    result = np.zeros_like(strip)
    for ring, distance in enumerate(DISTANCES):
        away = int(np.clip(np.degrees(0.11 / distance) * BINS / 360, 10, 50))
        column = strip[:, ring]
        left = column - np.roll(column, away, axis=0)
        right = column - np.roll(column, -away, axis=0)
        # An edge differs from one side only. A needle differs from both sides.
        same = np.sign(left) == np.sign(right)
        smaller = np.where(np.abs(left) < np.abs(right), left, right)
        nearby = (np.roll(column, away, axis=0) + np.roll(column, -away, axis=0)) / 2
        result[:, ring] = np.where(same, smaller, 0) / (np.maximum(nearby, column) + 12)
    return np.asarray(result, dtype=np.float32)


def windows(strip: Pixels) -> Pixels:
    """Return the surroundings of every angle as an additional axis."""
    index = (np.arange(BINS)[:, None] + np.arange(-REACH, REACH + 1)) % BINS
    return np.asarray(strip[index], dtype=np.float32)


def strokes(strip: Pixels) -> Pixels:
    """Rate how far an unbroken stroke reaches from the center, for every angle."""
    channel = np.abs(strip).max(axis=2) * np.sign(strip.sum(axis=2))
    best = np.zeros(BINS, dtype=np.float32)
    for sign in (1, -1):
        on = np.clip(sign * channel, 0, 0.5)
        # A center that is slightly off bends the stroke close to the center.
        near = [
            np.maximum.reduce([np.roll(on, i, axis=0) for i in range(-w, w + 1)]) for w in (2, 5)
        ]
        on = np.where(DISTANCES < 0.45, near[1], near[0])
        level = np.quantile(on[:, 5:40], 0.97)
        lit = on > max(0.05, 0.3 * level)
        gap = np.zeros(BINS)
        alive = np.ones(BINS, dtype=bool)
        length = np.zeros(BINS)
        for ring in range(4, RINGS):
            gap = np.where(lit[:, ring], 0, gap + 1)
            alive &= gap <= 5
            length = np.where(alive & lit[:, ring], ring, length)
        covered = np.cumsum(lit, axis=1)[np.arange(BINS), length.astype(int)] / (length + 1)
        best = np.maximum(best, (length / RINGS) * covered)
    kernel = np.ones(5) / 5
    return np.asarray(
        np.convolve(np.r_[best[-2:], best, best[:2]], kernel, "valid"), dtype=np.float32
    )


def far(angle: float, distance: float) -> np.typing.NDArray[np.bool_]:
    turns = np.arange(BINS) * 360 / BINS
    return np.abs((turns - angle + 180) % 360 - 180) > distance


def straight(strip: Pixels, angle: float, usable: Pixels | None = None) -> float:
    """Follow the needle outwards and return where it crosses the scale.

    The center of the scale is only known roughly, and the needle turns around its own axis.
    """
    middle = round(angle * BINS / 360)
    index = (middle + np.arange(-REACH, REACH + 1)) % BINS
    part = np.abs(strip[index]).max(axis=2)
    if usable is not None:
        part = part * usable[index]
    part = np.where(part > 0.35 * part.max(axis=0), part, 0)
    weight = part.sum(axis=0)
    keep = (DISTANCES > 0.3) & (weight > 0.25 * np.quantile(weight, 0.8))
    offsets = (part * np.arange(-REACH, REACH + 1)[:, None]).sum(axis=0) / np.maximum(weight, 1e-6)
    sideways = np.radians(offsets * 360 / BINS) * DISTANCES
    # Start where there is little print and follow the line towards the tip.
    slope, start = 0.0, 0.0
    for reach in (0.72, 0.85, 1.0, 1.0):
        if reach > 0.72:
            keep = keep & (np.abs(sideways - slope * DISTANCES - start) <= 0.02)
        used = keep & (DISTANCES <= reach)
        if used.sum() < 8:
            break
        slope, start = np.polyfit(DISTANCES[used], sideways[used], 1, w=np.sqrt(weight[used]))
    if usable is None:
        slope, start = beside_print(part, slope, start)
    correction = float(np.degrees(slope + start))
    base = middle * 360 / BINS
    return (base + max(-5.0, min(5.0, correction))) % 360


def beside_print(part: Pixels, slope: float, start: float) -> tuple[float, float]:
    """Follow the needle again without letters that stand close to it and pull the line aside."""
    rings = np.arange(RINGS)
    steps = np.arange(-REACH, REACH + 1)[:, None]
    for _ in range(4):
        line = np.degrees(slope + start / DISTANCES) * BINS / 360
        # In each ring, take only the unbroken stroke that the line touches.
        beside = np.abs(steps - line)
        at = np.where(beside <= 2, part, 0).argmax(axis=0)
        top = part[at, rings]
        lit = part > 0.5 * top
        apart = steps - steps[at, 0]
        after = np.logical_and.accumulate(lit | (apart < 0), axis=0) & (apart >= 0)
        before = np.logical_and.accumulate((lit | (apart > 0))[::-1], axis=0)[::-1] & (apart <= 0)
        stroke = part * (after | before)
        weight = stroke.sum(axis=0)
        width = (stroke > 0).sum(axis=0) * DISTANCES
        clear = (DISTANCES > 0.25) & (DISTANCES <= 1) & (top > 0)
        if clear.sum() < 8:
            break
        # A letter that touches the needle makes it look wider there.
        clear &= width <= 1.4 * np.median(width[clear]) + 0.5
        clear &= top > 0.3 * np.median(top[clear])
        if clear.sum() < 8:
            break
        offsets = (stroke * steps).sum(axis=0) / np.maximum(weight, 1e-6)
        sideways = np.radians(offsets * 360 / BINS) * DISTANCES
        away = np.abs(sideways - slope * DISTANCES - start)
        clear &= away <= max(0.004, 2.5 * float(np.median(away[clear])))
        slope, start = np.polyfit(DISTANCES[clear], sideways[clear], 1)
    return float(slope), float(start)


def search(strip: Pixels, near: float | None = None, within: float = 8) -> Direction | None:
    """Find the longest stroke without knowing the needle, optionally close to an angle."""
    rating = strokes(strip)
    allowed = rating if near is None else np.where(far(near, within), 0, rating)
    peak = float(allowed.max())
    if peak < 0.3:
        return None
    # The middle of a wide needle, not one of its sides.
    top = np.flatnonzero(allowed >= 0.93 * peak)
    first = int(allowed.argmax())
    group = [difference(i * 360 / BINS, first * 360 / BINS) for i in top]
    angle = (first * 360 / BINS + float(np.mean([g for g in group if abs(g) < 6]))) % 360
    others = rating[far(angle, 15)].max()
    return Direction(straight(strip, angle), peak, float(1 - others / peak))


def learn(strip: Pixels, angle: float) -> Needle:
    index = round(angle * BINS / 360) % BINS
    around = windows(strip)
    return Needle(angle, np.stack((around[index], around[(index + BINS // 2) % BINS])))


def locate(strip: Pixels, needle: Needle, usable: Pixels, static: Pixels) -> Direction:
    """Compare every direction with the learned needle, including its shorter end."""
    look = needle.look
    # Beyond its short end there is only print, which stays where it is.
    tail = np.abs(look[1]).max(axis=(0, 2)) > 0.25 * np.quantile(np.abs(look[0]), 0.98)
    tail = np.logical_and.accumulate(tail | (DISTANCES < 0.25)) & (DISTANCES < 0.7)
    around, open_places = windows(strip), windows(usable)
    product = np.zeros(BINS)
    energy = np.zeros(BINS)
    known = np.zeros(BINS)
    whole = float((look[0] ** 2).sum() + (look[1][:, tail] ** 2).sum())
    parts = np.array_split(np.arange(RINGS), 10)
    found = np.zeros((BINS, len(parts)))
    present = np.zeros((BINS, len(parts)))
    for side in (0, 1):
        turn = side * BINS // 2
        places = np.roll(open_places, -turn, axis=0) * (tail if side else 1)
        seen = np.roll(around, -turn, axis=0)
        together = np.einsum("adrc,drc,adr->ar", seen, look[side], places)
        expected = np.einsum("drc,adr->ar", look[side] ** 2, places)
        product += together.sum(axis=1)
        energy += np.einsum("adrc,adr->a", seen**2, places)
        known += expected.sum(axis=1)
        if side == 0:
            for i, part in enumerate(parts):
                found[:, i] = together[:, part].sum(axis=1)
                present[:, i] = expected[:, part].sum(axis=1)
    likeness = product / np.sqrt(np.maximum(energy * known, 1e-9))
    strength = product / np.maximum(known, 1e-9)
    # Every visible piece of the needle has to be there, not only a dark spot somewhere.
    counted = present > 0.02 * whole
    pieces = (found > 0.25 * strength[:, None] * present) & counted
    complete = pieces.sum(axis=1) / np.maximum(counted.sum(axis=1), 1)
    rating = likeness * np.minimum(1, strength / 0.35) * complete
    judged = (known > ENOUGH * whole) & (counted.sum(axis=1) >= PIECES)
    # This part alone also shows the direction, like a line that is extended to the scale.
    inner = DISTANCES < BASE
    base = look[0][:, inner]
    places = open_places[..., inner]
    shown = np.einsum("drc,adr->a", base**2, places)
    matching = np.einsum("adrc,drc,adr->a", around[:, :, inner], base, places)
    judged |= (shown > 0.6 * (base**2).sum()) & (matching > 0.6 * shown)
    rating = np.where(judged, rating, 0)
    best = int(rating.argmax())
    angle = best * 360 / BINS
    away, turned = far(angle, 12), far(angle + 180, 12)
    others = float(rating[away & turned].max())
    opposite = float(rating[~turned].max())
    score = float(rating[best])
    if score <= 0:
        return Direction(angle, 0.0, 0.0, 0.0)
    beyond = ~tail & (DISTANCES > 0.25)
    turned_margin: float | None = 1 - opposite / score
    if not judged[(best + BINS // 2) % BINS]:
        turned_margin = 1.0
    if long_end(strip, look[0], usable * beyond, best) is not True:
        # Only the part that both ends have in common is visible.
        other = best + BINS // 2
        if long_end(strip, look[0], usable * beyond, other) is not False or not uncovered(
            strip, static, other
        ):
            turned_margin = None
    return Direction(straight(strip, angle, usable), score, 1 - others / score, turned_margin)


def long_end(strip: Pixels, look: Pixels, places: Pixels, index: int) -> bool | None:
    """Whether the tip is in this direction. Nothing if too little of its place is visible."""
    rows = (index + np.arange(-REACH, REACH + 1)) % BINS
    whole = float((look[:, places.any(axis=0)] ** 2).sum())
    expected = float(np.einsum("drc,dr->", look**2, places[rows]))
    found = float(np.einsum("drc,drc,dr->", strip[rows], look, places[rows]))
    if expected <= 0.3 * whole:
        return None
    if found > 0.3 * expected:
        return True
    return False if found < 0.15 * expected else None


def uncovered(strip: Pixels, static: Pixels, index: int) -> bool:
    """Whether the print around a direction is still there, so that nothing is in front of it."""
    near = (index + np.arange(-BINS // 12, BINS // 12 + 1)) % BINS
    printed = np.where(np.abs(static[near]) > 0.12, static[near], 0)
    return bool((strip[near] * printed).sum() > 0.5 * (printed**2).sum())


def covered(strip: Pixels, static: Pixels, places: Mask, angle: float) -> bool:
    """Whether print is missing on one side, as an edge in front of the dial looks like a needle."""
    turns = (np.arange(BINS) * 360 / BINS - angle + 180) % 360 - 180
    printed = np.where((np.abs(static) > 0.12) & places[..., None], static, 0)
    known, seen = (printed**2).sum(axis=(1, 2)), (printed * strip).sum(axis=(1, 2))
    shares = [
        float(seen[side].sum() / known[side].sum())
        for side in ((turns > 8) & (turns < 70), (turns < -8) & (turns > -70))
        if known[side].sum() > 0.04 * known.sum()
    ]
    # Blurred and dark photos have weaker print on both sides.
    return len(shares) == 2 and min(shares) < 0.4 * max(shares)


def another_needle(
    strip: Pixels, static: Pixels, usable: Pixels, before: float, found: float
) -> bool:
    """Whether a needle has moved while something that looks alike stayed where it was.

    A second hand can hide the needle in the reference photo and would then be read forever.
    """
    new = (strip - static) * usable[..., None]
    elsewhere = np.logical_and.reduce(
        [far(angle + turn, 10) for angle in (before, found) for turn in (0, 180)]
    )
    rating = np.where(elsewhere, strokes(new), 0)
    best = int(rating.argmax())
    if rating[best] < 0.5:
        return False
    known = strength(static, round(before * BINS / 360))
    return strength(new, best) > 0.4 * known


def strength(strip: Pixels, index: int) -> float:
    """Return the usual contrast along a stroke. Noise has none, as its sign changes."""
    part = strip.mean(axis=2)[(index + np.arange(-6, 7)) % BINS][:, 8:38]
    return float(np.median((np.sign(part.sum()) * part).max(axis=0)))
