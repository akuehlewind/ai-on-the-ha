import pytest
from PIL import Image, ImageDraw, ImageFilter, ImageFont

from backend.recognition import glyphs
from backend.recognition.glyphs import read_wheel
from backend.recognition.templates import read_digit, read_printed_digit, signature
from tests.glyph_fixtures import glyph


def templates() -> list[tuple[int, bytes]]:
    return [
        (digit, feature)
        for digit in range(10)
        if (feature := signature(glyph(str(digit)))) is not None
    ]


def test_jpeg_glyphs_match_their_labeled_templates():
    samples = templates()
    assert len(samples) == 10
    for digit in range(10):
        assert read_digit(glyph(str(digit)), samples) == digit


def test_blank_and_low_contrast_crops_have_no_signature():
    blank = Image.new("RGB", (40, 56), "white")
    low_contrast = Image.new("RGB", (40, 56), (220, 220, 220))
    ImageDraw.Draw(low_contrast).text((12, 7), "8", fill=(205, 205, 205))
    assert signature(blank) is None
    assert signature(low_contrast) is None
    assert read_digit(blank, templates()) is None


def test_unknown_shape_is_not_forced_to_a_known_digit():
    unknown = Image.new("RGB", (40, 56), "white")
    draw = ImageDraw.Draw(unknown)
    draw.polygon(
        [(3, 5), (35, 18), (5, 28), (37, 49), (30, 52), (2, 20), (31, 10), (4, 12)], fill="black"
    )
    assert read_digit(unknown, templates()) is None


def test_equal_nearest_labels_are_ambiguous():
    image = glyph("3")
    feature = signature(image)
    assert feature is not None
    assert read_digit(image, [(3, feature), (8, feature)]) is None


def test_single_known_label_requires_a_very_close_match():
    feature = signature(glyph("4"))
    assert feature is not None
    assert read_digit(glyph("4"), [(4, feature)]) == 4
    assert read_digit(glyph("9"), [(4, feature)]) is None


def test_missing_digit_is_not_guessed_from_other_glyphs():
    known = templates()
    for digit in range(10):
        remaining = [pair for pair in known if pair[0] != digit]
        assert read_digit(glyph(str(digit)), remaining) is None


def test_reference_match_follows_visible_ink_and_rejects_split_wheels():
    from PIL import ImageEnhance

    from backend.recognition.templates import matches_reference_glyph, split_wheel

    for n in range(10):
        first, second = glyph(str(n)), glyph(str((n + 1) % 10))
        assert not split_wheel(first)
        assert matches_reference_glyph(first, ImageEnhance.Brightness(first).enhance(0.8))
        assert not matches_reference_glyph(first, second)
        partial = Image.new("RGB", first.size)
        half = first.height // 2
        partial.paste(first, (0, -half))
        partial.paste(second, (0, half))
        assert split_wheel(partial)
        assert not matches_reference_glyph(first, partial)
    assert not matches_reference_glyph(first, Image.new("RGB", first.size, "white"))


@pytest.mark.parametrize(("frame", "blur"), ((9, 3), (9, 4), (12, 3)))
def test_a_wide_blurred_frame_is_not_taken_for_a_zero(frame, blur):
    for digit in range(10):
        window = Image.new("L", (76, 102), 100)
        pen = ImageDraw.Draw(window)
        pen.rectangle((frame, frame, 75 - frame, 101 - frame), fill=226)
        font = ImageFont.load_default(size=62)
        pen.text((38, 51), str(digit), font=font, fill=30, anchor="mm")
        photo = window.filter(ImageFilter.GaussianBlur(blur))
        assert read_wheel(photo, read_printed_digit(photo)) == digit


def square_wheel(points, width, blur, glare=0.0):
    """A wheel window with a digit made of straight strokes, on a grid of 6 by 10 units.

    Glare makes the ink on the left side paler.
    """
    window = Image.new("L", (196, 308), 200)
    line = [(44 + 17.6 * x, 72 + 16.8 * y) for x, y in points]
    ImageDraw.Draw(window).line(line, fill=60, width=2 * width, joint="curve")
    small = window.resize((49, 77), Image.Resampling.LANCZOS)
    paper = Image.new("L", small.size, 200)
    pale = Image.linear_gradient("L").rotate(270).resize(small.size)
    small.paste(paper, mask=pale.point(lambda level: round(level * glare)))
    return small.filter(ImageFilter.GaussianBlur(blur))


@pytest.mark.parametrize(
    ("top", "width", "blur"),
    ((5, 14, 0), (5, 14, 1), (5, 14, 1.5), (5, 12, 1.5), (5, 10, 2), (6, 12, 2), (6, 8, 2.5)),
)
def test_a_six_that_looks_almost_like_another_digit_is_read(top, width, blur):
    points = [(top, 0), (1, 0), (0, 1), (0, 9), (1, 10), (5, 10), (6, 9), (6, 5), (5, 4), (0, 4)]
    photo = square_wheel(points, width, blur)
    assert read_wheel(photo, read_printed_digit(photo)) == 6


@pytest.mark.parametrize(
    ("glare", "width", "blur"), ((0, 6, 1), (0, 8, 0), (0.3, 10, 1), (0.4, 10, 1), (0.4, 12, 3))
)
def test_a_six_with_a_long_end_is_not_mistaken_for_an_eight(glare, width, blur):
    points = [(6, 2), (6, 1), (5, 0), (1, 0), (0, 1), (0, 9), (1, 10), (5, 10), (6, 9), (6, 6)]
    photo = square_wheel([*points, (5, 5), (0, 5)], width, blur, glare)
    assert read_wheel(photo, read_printed_digit(photo)) == 6


@pytest.mark.parametrize(
    ("digit", "stroke", "width", "blur"),
    (
        (5, 4, 32, 3.5),
        (5, 4, 36, 4),
        (5, 8, 32, 2.5),
        (5, 8, 32, 3),
        (5, 8, 36, 3.5),
        (8, 12, 36, 2.5),
    ),
)
def test_a_five_or_eight_closed_by_blur_is_not_taken_for_a_six(digit, stroke, width, blur):
    font = ImageFont.load_default(size=200)
    drawn = Image.new("L", (400, 400))
    pen = ImageDraw.Draw(drawn)
    pen.text((200, 200), str(digit), font=font, fill=255, anchor="mm", stroke_width=stroke)
    window = Image.new("L", (49, 77), 200)
    mask = drawn.crop(drawn.getbbox()).resize((width, 46))
    window.paste(60, ((49 - width) // 2, 15), mask)
    photo = window.filter(ImageFilter.GaussianBlur(blur))
    assert read_wheel(photo, read_printed_digit(photo)) in (None, digit)


def test_contradicting_outlines_give_no_digit(monkeypatch):
    """The enclosed areas can fit to no digit at all."""
    monkeypatch.setattr(glyphs, "_holes", lambda glyph: frozenset())
    photo = square_wheel([(0, 0), (6, 0), (2, 10)], 8, 1)
    assert glyphs.match_digit(photo) == (7, 0.0)
