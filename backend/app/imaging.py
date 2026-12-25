"""Bounded JPEG decoding and deterministic ROI operations."""

from __future__ import annotations

import io

from PIL import Image, UnidentifiedImageError

MAX_IMAGE_BYTES = 8 * 1024 * 1024
MAX_DIMENSION = 4096
MAX_PIXELS = 12_000_000


class ImageError(ValueError):
    pass


def decode_jpeg(data: bytes) -> Image.Image:
    if not data or len(data) > MAX_IMAGE_BYTES:
        raise ImageError("JPEG must be between 1 byte and 8 MiB")
    try:
        if not data.startswith(b"\xff\xd8"):
            raise ImageError("Only JPEG images are accepted")
        image = Image.open(io.BytesIO(data), formats=("JPEG",))
        if (
            image.width > MAX_DIMENSION
            or image.height > MAX_DIMENSION
            or image.width * image.height > MAX_PIXELS
        ):
            raise ImageError("Image dimensions exceed the supported limit")
        image.load()
        return image.convert("RGB")
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as exc:
        raise ImageError("Image data is not a valid JPEG") from exc


def encode_jpeg(image: Image.Image) -> bytes:
    output = io.BytesIO()
    image.save(output, format="JPEG", quality=90, optimize=True)
    return output.getvalue()


def crop(image: Image.Image, region: dict[str, object]) -> Image.Image:
    x, y, w, h = (int(region[k]) for k in ("x", "y", "width", "height"))
    if x < 0 or y < 0 or w <= 0 or h <= 0 or x + w > image.width or y + h > image.height:
        raise ImageError("Region is outside the reference image")
    return image.crop((x, y, x + w, y + h))


def orient(
    image: Image.Image, degrees: int, flip_horizontal: bool = False, flip_vertical: bool = False
) -> Image.Image:
    """Apply the same orientation to previews, reference photos and recognition inputs."""
    if degrees:
        image = image.rotate(-degrees, resample=Image.Resampling.BICUBIC, expand=True)
    if flip_horizontal:
        image = image.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
    if flip_vertical:
        image = image.transpose(Image.Transpose.FLIP_TOP_BOTTOM)
    return image
