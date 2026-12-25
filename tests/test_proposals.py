from pathlib import Path

from PIL import Image, ImageDraw, ImageFont
from test_dial import dial
from test_segments import make_jpeg

from backend.recognition.proposals import suggest_regions


def test_proposes_existing_meter_geometry_and_flags_unresolved_places():
    with Image.open(Path(__file__).parent / "fixtures" / "printed-meter-face.png") as source:
        areas, uncertain = suggest_regions(source)
        assert all(area.inside(source, 0, 0) for area in areas)
    wheels = [area for area in areas if area.kind == "digit"]
    dials = [area for area in areas if area.kind == "dial"]
    assert len(wheels) == 5
    assert len(dials) == 4
    assert [area.decimal_place for area in wheels] == [4, 3, 2, 1, 0]
    assert [area.decimal_place for area in dials] == [-1, -2, -3, -4]
    assert set(uncertain) == {area.id for area in areas}
    for wheel, center in zip(wheels, [173, 209, 245, 281, 317], strict=True):
        assert abs(wheel.x + wheel.width / 2 - center) < 6
        assert abs(wheel.y + wheel.height / 2 - 168) < 6


def _wheel_bank(frac: bool, blank: bool = False) -> Image.Image:
    image = Image.new("RGB", (480, 220), "white")
    pen = ImageDraw.Draw(image)
    for i in range(5):
        x = 90 + 55 * i
        marked = frac and i >= 3
        pen.rectangle(
            (x, 85, x + 44, 140), outline="black", width=2, fill="red" if marked else "white"
        )
        if not blank:
            pen.text(
                (x + 22, 112),
                str(i + 3),
                font=ImageFont.load_default(size=38),
                fill="white" if marked else "black",
                anchor="mm",
            )
    return image


def test_red_wheels_determine_decimal_places():
    areas, uncertain = suggest_regions(_wheel_bank(True))
    assert [area.decimal_place for area in areas] == [2, 1, 0, -1, -2]
    assert uncertain == []


def test_proposes_seven_segment_cells():
    display = Image.new("L", (600, 260), 245)
    for i, digit in enumerate([8, 2, 3, 5]):
        display.paste(make_jpeg(digit, False), (30 + i * 125, 50))
    areas, uncertain = suggest_regions(display)
    assert len(areas) == 4
    assert all(area.kind == "segments" for area in areas)
    assert set(uncertain) == {area.id for area in areas}


def test_blank_images_and_unmarked_windows_do_not_propose_regions():
    assert suggest_regions(Image.new("RGB", (20, 20), "white")) == ([], [])
    assert suggest_regions(Image.new("RGB", (480, 320), "white")) == ([], [])
    assert suggest_regions(_wheel_bank(False, blank=True)) == ([], [])
    face = Image.new("RGB", (480, 320), "white")
    pen = ImageDraw.Draw(face)
    for x in (100, 200, 300):
        pen.ellipse((x, 100, x + 70, 170), outline="black", width=3)
    assert suggest_regions(face) == ([], [])


def test_dial_multiplier_sets_place_and_is_not_reported_as_a_digit_row():
    face = Image.new("RGB", (400, 400), "white")
    face.paste(dial(60).resize((100, 100)), (150, 160))
    ImageDraw.Draw(face).text(
        (200, 145), "x0.01", font=ImageFont.load_default(size=20), fill="black", anchor="mm"
    )
    areas, uncertain = suggest_regions(face)
    assert len(areas) == 1
    assert areas[0].kind == "dial"
    assert areas[0].decimal_place == -2
    assert uncertain == []


def test_separated_and_overlapping_wheel_groups_stay_distinct():
    from backend.recognition.proposals import _Cell, _rows

    cells = [_Cell(x, 12, 12, 20) for x in (4, 6, 18, 33, 100, 140, 155, 170)]
    rows = {tuple(c.x for c in row) for row in _rows(cells)}
    assert rows == {(4, 18, 33), (140, 155, 170)}


def test_decimal_dot_and_a_single_miscolored_wheel():
    import numpy as np

    from backend.recognition.proposals import _Cell, _separator

    row = [_Cell(x, 20, 20, 30) for x in (10, 40, 70)]
    tiles = np.full((90, 100, 3), 255, dtype=np.uint8)
    tiles[20:50, 40:60] = (230, 15, 15)
    assert _separator(tiles, row) is None
    tiles[44:48, 63:67] = 0
    assert _separator(tiles, row) == 2


def test_colored_dial_requires_a_directional_shaft_and_complete_face(monkeypatch):
    import numpy as np

    from backend.recognition import proposals

    centers = (10, 80, 145, 210)
    canvas = Image.new("RGB", (245, 100), "white")
    pen = ImageDraw.Draw(canvas)
    for x in centers:
        pen.ellipse((x - 24, 21, x + 24, 69), outline="black", width=2)
        pen.ellipse((x - 2, 43, x + 2, 47), fill="red")
    pen.line((125, 45, 165, 45), fill="red", width=3)
    pen.line((210, 45, 230, 45), fill="red", width=3)
    circles = np.array([[[x, 45, 24] for x in centers]])
    monkeypatch.setattr(proposals.cv2, "HoughCircles", lambda *a, **k: circles)
    assert proposals._red_dials(np.asarray(canvas), np.asarray(canvas.convert("L")), 1.0) == [
        (186, 21, 234, 69, 90)
    ]


def test_cropped_display_handles_partially_visible_digits_at_edges():
    display = Image.new("L", (460, 160), 245)
    for i, digit in enumerate([8, 2, 3, 5]):
        display.paste(make_jpeg(digit, False), (i * 125 - 60, -8))
    areas, _ = suggest_regions(display)
    assert all(area.inside(display, 0, 0) for area in areas)


def test_unreadable_or_conflicting_dial_legends_leave_place_open():
    import numpy as np

    from backend.recognition.proposals import _dial_multiplier

    font = ImageFont.load_default(size=20)
    for above, below in [("x", ""), ("x       0.001", ""), ("x0.01", "x0.001")]:
        face = Image.new("L", (240, 240), 255)
        pen = ImageDraw.Draw(face)
        pen.text((120, 55), above, font=font, anchor="mm", fill=0)
        pen.text((120, 184), below, font=font, anchor="mm", fill=0)
        assert _dial_multiplier(np.asarray(face), (70, 70, 170, 170)) is None


def test_neighboring_dials_can_have_overlapping_bounding_box_corners(monkeypatch):
    from backend.recognition import proposals

    canvas = Image.new("RGB", (400, 400), "white")
    monkeypatch.setattr(
        proposals,
        "dial_proposals",
        lambda _image: [
            (210, 100, 310, 200, 30),
            (145, 180, 245, 280, 60),
            (140, 180, 240, 280, 60),
        ],
    )
    areas, _ = proposals.suggest_regions(canvas)
    assert [(area.x, area.y, area.kind) for area in areas] == [
        (210, 100, "dial"),
        (145, 180, "dial"),
    ]


def test_initial_orientation_restores_quarter_turns_and_mirroring():
    from backend.app.imaging import orient
    from backend.recognition.proposals import initial_orientation

    bank = _wheel_bank(False)
    for angle in (0, 90, 180, 270):
        for mirror in (False, True):
            photo = orient(bank, angle, mirror)
            rotation, flip = initial_orientation(photo)
            restored = orient(photo, rotation, flip)
            assert restored.size == bank.size and restored.tobytes() == bank.tobytes()
    assert initial_orientation(_wheel_bank(False, blank=True)) == (0, False)
    assert initial_orientation(dial(60)) == (0, False)
