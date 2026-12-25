"""Conservative reader for a single seven-segment digit in a fixed cell."""

from PIL import Image, ImageStat

_PATTERNS: dict[int, tuple[int, ...]] = {
    0: (1, 1, 1, 1, 1, 1, 0),
    1: (0, 1, 1, 0, 0, 0, 0),
    2: (1, 1, 0, 1, 1, 0, 1),
    3: (1, 1, 1, 1, 0, 0, 1),
    4: (0, 1, 1, 0, 0, 1, 1),
    5: (1, 0, 1, 1, 0, 1, 1),
    6: (1, 0, 1, 1, 1, 1, 1),
    7: (1, 1, 1, 0, 0, 0, 0),
    8: (1, 1, 1, 1, 1, 1, 1),
    9: (1, 1, 1, 1, 0, 1, 1),
}


def read_segments(image: Image.Image) -> int | None:
    """Read an isolated seven-segment digit, rejecting blank or uncertain cells."""
    if image.width < 30 or image.height < 50:
        return None
    gray = image.convert("L")
    # Normalize contrast and infer which polarity is foreground from the cell edge.
    border = [gray.getpixel((x, 0)) for x in range(gray.width)]
    border += [gray.getpixel((x, gray.height - 1)) for x in range(gray.width)]
    border += [gray.getpixel((0, y)) for y in range(gray.height)]
    border += [gray.getpixel((gray.width - 1, y)) for y in range(gray.height)]
    border_values = [value for value in border if isinstance(value, (int, float))]
    background = sum(border_values) / len(border_values)
    # Segment centers avoid edges and the diagonal overlap zones.
    w, h = gray.size
    zones = (
        (0.32, 0.09, 0.68, 0.15),
        (0.72, 0.20, 0.88, 0.44),
        (0.72, 0.56, 0.88, 0.80),
        (0.32, 0.85, 0.68, 0.91),
        (0.12, 0.56, 0.28, 0.80),
        (0.12, 0.20, 0.28, 0.44),
        (0.32, 0.43, 0.68, 0.57),
    )
    observed: list[int] = []
    for x0, y0, x1, y1 in zones:
        crop = gray.crop((int(w * x0), int(h * y0), int(w * x1), int(h * y1)))
        mean = ImageStat.Stat(crop).mean[0]
        contrast = abs(background - mean)
        if contrast < 45:
            observed.append(0)
        elif contrast > 120:
            observed.append(1)
        else:
            observed.append(-1)
    if -1 in observed:
        return None
    matches = [digit for digit, pattern in _PATTERNS.items() if tuple(observed) == pattern]
    return matches[0] if len(matches) == 1 else None
