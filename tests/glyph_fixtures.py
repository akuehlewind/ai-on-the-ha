"""Drawn digits. The published image runs a test with them and has no pytest."""

from io import BytesIO

from PIL import Image, ImageDraw, ImageFont


def glyph(digit: str) -> Image.Image:
    image = Image.new("RGB", (40, 56), "white")
    ImageDraw.Draw(image).text((12, 7), digit, fill="black", font=ImageFont.load_default(size=38))
    stream = BytesIO()
    image.save(stream, format="JPEG", quality=95)
    stream.seek(0)
    return Image.open(stream).copy()
