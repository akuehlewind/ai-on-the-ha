"""Small, conservative pixel templates for labeled digit crops."""

from collections.abc import Iterator
from functools import lru_cache
from typing import cast

import cv2
import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont, ImageOps

_WIDTH = 16
_HEIGHT = 24
_PIXELS = _WIDTH * _HEIGHT
_FEATURE_BYTES = (_PIXELS + 7) // 8


def signature(image: Image.Image) -> bytes | None:
    """Normalize a visible digit into a compact binary feature vector."""
    gray = ImageOps.grayscale(image)
    if gray.width < 2 or gray.height < 2:
        return None
    low, high = cast(tuple[int, int], gray.getextrema())
    if high - low < 36:
        return None

    # Treat the more common extreme as background. This handles both dark-on-light
    # and light-on-dark crops while rejecting nearly uniform images.
    histogram = gray.histogram()
    threshold = (low + high) // 2
    foreground_is_dark = sum(histogram[: threshold + 1]) <= gray.width * gray.height / 2
    mask = gray.point(
        lambda value: (
            255 if (value <= threshold if foreground_is_dark else value >= threshold) else 0
        )
    )
    bounds = mask.getbbox()
    if bounds is None:
        return None
    glyph = mask.crop(bounds)
    if glyph.width * glyph.height < 4:
        return None

    # Preserve the glyph's proportions, then center it in a fixed-size canvas.
    scale = min((_WIDTH - 2) / glyph.width, (_HEIGHT - 2) / glyph.height)
    size = (max(1, round(glyph.width * scale)), max(1, round(glyph.height * scale)))
    glyph = glyph.resize(size, Image.Resampling.NEAREST)
    canvas = Image.new("L", (_WIDTH, _HEIGHT), 0)
    canvas.paste(glyph, ((_WIDTH - size[0]) // 2, (_HEIGHT - size[1]) // 2))

    bits = bytearray(_FEATURE_BYTES)
    for index, value in enumerate(canvas.get_flattened_data()):
        if value:
            bits[index // 8] |= 1 << (7 - index % 8)
    return bytes(bits)


def _distance(left: bytes, right: bytes) -> int:
    """Return the number of pixels in which two features differ."""
    return (int.from_bytes(left) ^ int.from_bytes(right)).bit_count()


def read_digit(image: Image.Image, samples: list[tuple[int, bytes]]) -> int | None:
    """Return a digit only when its nearest labeled template is sufficiently clear."""
    query = signature(image)
    if query is None or not samples:
        return None
    if any(
        type(label) is not int or not 0 <= label <= 9 or len(feature) != _FEATURE_BYTES
        for label, feature in samples
    ):
        return None

    distances: dict[int, int] = {}
    for label, feature in samples:
        distance = _distance(query, feature)
        distances[label] = min(distance, distances.get(label, _PIXELS + 1))
    ranked = sorted(distances.items(), key=lambda item: item[1])
    best_label, best_distance = ranked[0]
    # Even several known labels can leave most of the alphabet unseen.
    if best_distance / _PIXELS > 0.06:
        return None
    if len(ranked) > 1 and ranked[1][1] - best_distance < 6:
        return None
    return best_label


@lru_cache(maxsize=1)
def printed_digits() -> tuple[tuple[int, bytes], ...]:
    """Build local reference glyphs from Pillow's bundled scalable font."""
    samples = []
    for size in (18, 30, 48):
        font = ImageFont.load_default(size=size)
        for digit in range(10):
            for stroke in (0, 1):
                tile = Image.new("L", (size * 2, size * 2), 255)
                ImageDraw.Draw(tile).text(
                    (size, size), str(digit), fill=0, font=font, anchor="mm", stroke_width=stroke
                )
                feature = signature(tile)
                if feature is not None:
                    samples.append((digit, feature))
    font_bitmap = ImageFont.load_default_imagefont()
    for digit in range(10):
        tile = Image.new("L", (20, 20), 255)
        ImageDraw.Draw(tile).text((4, 3), str(digit), fill=0, font=font_bitmap)
        feature = signature(tile)
        if feature is not None:
            samples.append((digit, feature))
    return tuple(samples)


def _wheel_features(gray: Image.Image) -> Iterator[list[tuple[bytes, bool]]]:
    """Return the features of the glyph, and for each whether the whole glyph is in the window."""
    w, h = gray.size
    # Ignore the surrounding wheel bezel and remove the local lighting gradient.
    cell = gray.crop((round(0.13 * w), round(0.12 * h), round(0.87 * w), round(0.84 * h)))
    smooth = cell.filter(ImageFilter.GaussianBlur(max(2, min(cell.size) / 4)))
    contrasts = [ImageChops.subtract(smooth, cell), ImageChops.subtract(cell, smooth)]
    dark, middle, light = np.percentile(np.asarray(gray), (2, 50, 98))
    if middle > dark + 0.6 * (light - dark):
        # The window is clearly mostly paper. A bright gap in a bold 0 is not a 1.
        del contrasts[1]
    for contrast in contrasts:
        peak = cast(tuple[int, int], contrast.getextrema())[1]
        if peak < 16:
            continue
        levels = np.asarray(contrast)
        cy, cx = levels.shape
        # The first of equally light pixels counts, column by column.
        middle_part = levels[cy // 5 : 4 * cy // 5, cx // 4 : 3 * cx // 4]
        column, row = divmod(int(middle_part.T.argmax()), middle_part.shape[0])
        seed = row + cy // 5, column + cx // 4
        features: list[tuple[bytes, bool]] = []
        for fraction in (0.22, 0.30, 0.38):
            mask = (levels > max(3, peak * fraction)).astype(np.uint8)
            if not mask[seed]:
                continue
            _, labels, parts, _ = cv2.connectedComponentsWithStats(mask, connectivity=4)
            part = labels[seed]
            left, top, width, height, _ = parts[part].tolist()
            if height < cy * 0.36:
                continue
            query = signature(Image.fromarray(np.where(labels == part, 255, 0).astype(np.uint8)))
            if query is not None:
                complete = left > 0 and top > 0 and left + width < cx and top + height < cy
                features.append((query, complete))
        yield features


def wheel_samples(image: Image.Image, digit: int) -> list[tuple[int, bytes]]:
    gray = ImageOps.grayscale(image)
    gray.thumbnail((128, 160))
    if min(gray.size) < 9:
        return []
    return [
        (digit, feature)
        for group in _wheel_features(gray)
        for feature, _ in group
        if _matches_digit(feature, digit)
    ]


def _matches_digit(feature: bytes, digit: int) -> bool:
    # Only use a reference variant whose closest generic label agrees.
    distance, label = min((_distance(feature, s), n) for n, s in printed_digits())
    return label == digit and distance <= 76


def read_printed_digit(
    image: Image.Image, reference_samples: list[tuple[int, bytes]] | None = None
) -> int | None:
    gray = ImageOps.grayscale(image)
    gray.thumbnail((128, 160))
    if min(gray.size) < 9:
        return None
    samples = list(printed_digits()) + (reference_samples or [])
    direct = read_digit(gray, samples)
    if direct is not None:
        return direct
    groups = list(_wheel_features(gray))
    result = _read_wheel_features([[query for query, _ in group] for group in groups], samples)
    if result is not None:
        return result
    complete_groups = [[query for query, complete in group if complete] for group in groups]
    complete_groups = [group for group in complete_groups if len(group) >= 2]
    if not complete_groups:
        return None
    return _read_wheel_features(complete_groups, samples + list(_blurred_printed_digits()))


@lru_cache(maxsize=1)
def _blurred_printed_digits() -> tuple[tuple[int, bytes], ...]:
    """Build templates of the ink edges a defocused camera actually resolves."""
    variants = []
    font = ImageFont.load_default(size=48)
    for digit in range(10):
        for thickness in (1, 2, 3):
            tile = Image.new("L", (80, 90), 170)
            ImageDraw.Draw(tile).text(
                (40, 45),
                str(digit),
                fill=70,
                font=font,
                anchor="mm",
                stroke_width=thickness - 1,
            )
            variants.append((digit, tile))
        # Meter numeral fonts also include thin monoline strokes, which can
        # resolve as a narrow stem and full-width foot on a defocused 1.
        for thickness in (1, 2):
            tile_array = np.full((90, 80), 170, np.uint8)
            cv2.putText(
                tile_array,
                str(digit),
                (22, 60),
                cv2.FONT_HERSHEY_SIMPLEX,
                1.5,
                70,
                thickness,
                cv2.LINE_AA,
            )
            variants.append((digit, Image.fromarray(tile_array)))
    return tuple(
        (digit, feature)
        for digit, tile in variants
        for radius in (1.5, 2.5, 3.5)
        for group in _wheel_features(tile.filter(ImageFilter.GaussianBlur(radius)))
        for feature, _ in group
    )


def _read_wheel_features(groups: list[list[bytes]], samples: list[tuple[int, bytes]]) -> int | None:
    candidates = set()
    for group in groups:
        votes = []
        for query in group:
            distances = sorted(
                (
                    min(_distance(query, sample) for label, sample in samples if label == digit),
                    digit,
                )
                for digit in range(10)
            )
            (distance, value), (second, _) = distances[:2]
            if distance <= 76 and second - distance >= 12:
                votes.append(value)
        if len(votes) >= 2 and len(set(votes)) == 1:
            candidates.add(votes[0])
    return candidates.pop() if len(candidates) == 1 else None


def matches_reference_glyph(reference: Image.Image, current: Image.Image) -> bool:
    """Compare the ink inside the wheel window under different lighting."""
    size = (48, 56)
    target = np.asarray(reference.convert("L").resize(size))[9:-9, 9:-9]
    search = np.asarray(current.convert("L").resize(size))[6:-6, 6:-6]
    if min(np.ptp(target), np.ptp(search)) < 20 or target.std() < 5:
        return False
    scores = cv2.matchTemplate(search, target, cv2.TM_CCOEFF_NORMED)
    return bool(scores.max() >= 0.94)


def split_wheel(image: Image.Image) -> bool:
    """Reject two separated fragments occupying opposite edges of a wheel window."""
    gray = np.asarray(image.convert("L").resize((48, 64)))[4:-4, 9:-9]
    _, ink = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY_INV | cv2.THRESH_OTSU)
    if ink.mean() > 128:
        ink = 255 - ink
    rows = np.count_nonzero(ink, axis=1) >= 3
    return bool(rows[:16].sum() >= 5 and rows[-16:].sum() >= 5 and not rows[24:32].any())
