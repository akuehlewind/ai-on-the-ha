import io

import pytest
from PIL import Image

from backend.app.imaging import ImageError, crop, decode_jpeg, orient


def jpeg() -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (20, 10), (120, 80, 40)).save(out, "JPEG")
    return out.getvalue()


def test_jpeg_decode_and_roi_bounds():
    image = decode_jpeg(jpeg())
    assert (image.width, image.height) == (20, 10)
    assert crop(image, {"x": 1, "y": 2, "width": 4, "height": 3}).size == (4, 3)
    with pytest.raises(ImageError):
        crop(image, {"x": 19, "y": 0, "width": 2, "height": 1})


@pytest.mark.parametrize("data", [b"", b"not jpeg", b"x" * (8 * 1024 * 1024 + 1)])
def test_rejects_bad_or_oversized_images(data):
    with pytest.raises(ImageError):
        decode_jpeg(data)


@pytest.mark.parametrize("kind", ["PNG", "TIFF"])
def test_other_image_formats_are_rejected(kind):
    data = io.BytesIO()
    Image.new("RGB", (4, 4)).save(data, kind)
    with pytest.raises(ImageError, match="Only JPEG"):
        decode_jpeg(data.getvalue())


def test_orientation_flips_along_the_displayed_axes_after_rotation():
    image = Image.new("L", (3, 2))
    image.putpixel((0, 0), 255)
    assert orient(image, 90).getbbox() == (1, 0, 2, 1)
    assert orient(image, 90, flip_horizontal=True).getbbox() == (0, 0, 1, 1)
    assert orient(image, 90, flip_vertical=True).getbbox() == (1, 2, 2, 3)
    assert orient(image, 90, flip_horizontal=True, flip_vertical=True).getbbox() == (0, 2, 1, 3)
