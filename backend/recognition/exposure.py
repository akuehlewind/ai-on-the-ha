"""Make underexposed photos usable without another exposure."""

import numpy as np
from PIL import Image

# Below the first limit a photo only contains noise, above the second it needs no help.
BLACK, DARK = 12, 70
PAPER = 130
MAX_GAIN = 8


def brightened(image: Image.Image) -> Image.Image:
    """Lift a dark photo linearly, which keeps its colors and contrast relations."""
    paper = float(np.percentile(np.asarray(image.convert("L")), 95))
    if not BLACK <= paper < DARK:
        return image
    gain = min(MAX_GAIN, PAPER / paper)
    return image.point(lambda value: min(255, round(value * gain)))
