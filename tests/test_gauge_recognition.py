"""Read drawn gauges in good and bad photos. A wrong value is worse than none."""

import os
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest
from PIL import Image, ImageDraw

from backend.recognition.gauge import face, labels, reader
from backend.recognition.gauge.labels import CHARACTERS, LabelReader, Text
from backend.recognition.gauge.needle import BINS, DISTANCES
from backend.recognition.gauge.proposal import propose, upright
from backend.recognition.gauge.scale import Mark, Scale, difference
from backend.simulator.gauges import GAUGES, NEEDLE_HEIGHT, PRESSURE, Gauge, photograph, point
from backend.simulator.photo import (
    CONDITIONS,
    HARSH,
    MIDDLE,
    NORMAL,
    RADIUS,
    Shot,
    moved,
    view,
)
from tests.test_layout import camera_photo, meter_face

MODELS = Path(os.environ.get("METER_MODEL_DIR", "/usr/share/ai-on-the-ha/models"))


def place(shot: Shot, x: float, y: float) -> tuple[float, float]:
    across, down, depth = view(shot, 0) @ (x, y, 1)
    return float(across / depth), float(down / depth)


def true_scale(gauge: Gauge, shot: Shot = NORMAL) -> Scale:
    """What a person marks in the photo: both ends, and more marks on an uneven scale."""
    values = [gauge.low, gauge.high]
    if gauge.curve != 1:
        half = gauge.step / 2
        values = [gauge.low + half * i for i in range(round((gauge.high - gauge.low) / half) + 1)]
    reach = RADIUS - 30 if gauge.pivot == (0, 0) else RADIUS
    center = place(shot, MIDDLE + gauge.pivot[0], MIDDLE + gauge.pivot[1])
    marks = [Mark(*place(shot, *point(gauge, gauge.angle(v), reach)), v) for v in values]
    return Scale(*center, tuple(marks))


def set_up(gauge: Gauge, value: float, shot: Shot) -> tuple[Image.Image, Scale, float]:
    photo, scale = photograph(gauge, value, shot), true_scale(gauge, shot)
    needle = reader.reference_needle(photo, scale, value)
    assert needle is not None
    return photo, scale, needle.angle


def at(gauge: Gauge, part: float) -> float:
    return gauge.low + part * (gauge.high - gauge.low)


def error(gauge: Gauge, found: float, value: float) -> float:
    return abs(found - value) / (gauge.high - gauge.low)


@pytest.mark.parametrize("name", GAUGES)
def test_every_kind_of_gauge_is_read_in_later_photos(name):
    gauge = GAUGES[name]
    # Most gauges are set up while they rest at the beginning of the scale.
    reference, scale, needle = set_up(gauge, at(gauge, 0), NORMAL)
    for seed, part in enumerate((0, 0.21, 0.55, 0.97)):
        value = at(gauge, part)
        result = reader.read(
            photograph(gauge, value, moved(NORMAL, seed)), reference, scale, needle
        )
        assert result.value is not None, (name, value, result)
        assert error(gauge, result.value, value) < 0.02


@pytest.mark.parametrize("name", CONDITIONS)
def test_faults_of_small_cameras_do_not_change_the_value(name):
    if name == "lamp reflection":
        part, others = 0.3, (0.1, 0.36, 0.95)  # The lamp hides the middle of the scale.
    else:
        part, others = 0.4, (0.06, 0.62, 0.9)
    reference, scale, needle = set_up(PRESSURE, at(PRESSURE, part), CONDITIONS[name])
    for seed, other in enumerate(others):
        value = at(PRESSURE, other)
        photo = photograph(PRESSURE, value, moved(CONDITIONS[name], seed))
        result = reader.read(photo, reference, scale, needle)
        assert result.value is not None, (name, value, result)
        assert error(PRESSURE, result.value, value) < 0.02


@pytest.mark.parametrize("name", HARSH)
def test_very_bad_photos_give_no_wrong_value(name):
    gauge = GAUGES["vacuum"]
    reference, scale, needle = set_up(gauge, at(gauge, 0.4), NORMAL)
    for seed, part in enumerate((0.15, 0.45, 0.8)):
        value = at(gauge, part)
        photo = photograph(gauge, value, moved(HARSH[name], seed))
        result = reader.read(photo, reference, scale, needle)
        assert result.value is None or error(gauge, result.value, value) < 0.05, (name, value)
        assert (result.value is None) == bool(result.reason)


def test_the_short_end_is_not_the_tip_while_a_reflection_hides_the_other_side():
    gauge, shot = GAUGES["vacuum"], CONDITIONS["lamp reflection"]
    reference, scale, needle = set_up(gauge, -0.97, replace(shot, seed=1001))
    photo = photograph(gauge, -0.1783, moved(shot, 100100))
    result = reader.read(photo, reference, scale, needle)
    assert result.value is None or error(gauge, result.value, -0.1783) < 0.05


@pytest.mark.parametrize("start", [3, 6.4, 7.36])
def test_a_partly_hidden_needle_is_extended_to_the_scale(start):
    """The lamp hides the tip and most of the needle, but its direction is still clear."""
    reference, scale, needle = set_up(PRESSURE, start, NORMAL)
    for value in (6.0, 6.5, 6.9, 7.3, 8.0):
        photo = photograph(PRESSURE, value, moved(CONDITIONS["lamp reflection"], round(value * 10)))
        result = reader.read(photo, reference, scale, needle)
        assert result.value is not None, (value, result)
        assert error(PRESSURE, result.value, value) < 0.01


def test_the_short_end_is_not_extended_while_something_covers_the_tip():
    gauge = GAUGES["vacuum"]
    reference, scale, needle = set_up(gauge, -0.6, NORMAL)
    for value in (-0.15, -0.13, -0.1):
        photo = photograph(gauge, value, replace(moved(HARSH["covered"], 300102), light=1.1))
        result = reader.read(photo, reference, scale, needle)
        assert result.value is None or error(gauge, result.value, value) < 0.05


@pytest.mark.parametrize("name", ["pressure 0-10 bar", "thermometer", "ring needle"])
def test_the_edge_of_something_in_front_of_the_dial_is_no_needle(name):
    gauge = GAUGES[name]
    reference, scale, needle = set_up(gauge, at(gauge, 0.4), NORMAL)
    for seed, part in enumerate((0.75, 0.95)):
        shot = replace(HARSH["covered"], glare=1.5, glare_at=(0.64, 0.38))
        photo = photograph(gauge, at(gauge, part), moved(shot, seed))
        result = reader.read(photo, reference, scale, needle)
        assert result.value is None or error(gauge, result.value, at(gauge, part)) < 0.05


def test_photos_without_this_gauge_or_its_needle_are_refused():
    reference, scale, needle = set_up(PRESSURE, 4, NORMAL)
    meter = camera_photo(meter_face()).resize(reference.size)
    others = {
        "no needle": photograph(PRESSURE, None),
        "water meter": meter,
        "other gauge": photograph(GAUGES["ammeter"], 30),
        "gray": Image.new("RGB", reference.size, (120, 120, 120)),
        "black": Image.new("RGB", reference.size),
        "far away": photograph(PRESSURE, 4, Shot(fill=0.35)),
        "upside down": photograph(PRESSURE, 4, Shot(turn=180)),
        "one mark further": photograph(PRESSURE, 4, Shot(turn=54)),
    }
    for name, photo in others.items():
        assert reader.read(photo, reference, scale, needle).value is None, name


def test_dials_that_look_alike_at_every_mark_are_refused():
    plain = np.zeros((face.SIZE, face.SIZE), dtype=np.float32)
    y, x = np.mgrid[: face.SIZE, : face.SIZE] - face.CENTER[0]
    ticks = np.cos(np.radians(np.degrees(np.arctan2(y, x)) * 12))
    here, elsewhere = face.print_turns(plain + ticks.astype(np.float32), ticks.astype("f4"), 0)
    assert elsewhere > 0.9 * here


def test_a_needle_beside_the_scale_counts_only_close_to_its_ends():
    reference, scale, needle = set_up(PRESSURE, 4, NORMAL)
    below = photograph(PRESSURE, -0.2)
    assert reader.read(below, reference, scale, needle).value == 0
    outside = reader.read(photograph(PRESSURE, 11.5), reference, scale, needle)
    assert (outside.value, outside.reason) == (None, reader.OFF_SCALE)


def test_a_typed_value_selects_the_tip_but_never_replaces_the_needle():
    gauge = replace(PRESSURE, needle="counterweight")
    photo, scale = photograph(gauge, 4), true_scale(gauge)
    found = reader.reference_needle(photo, scale, 4.2)
    assert found and error(gauge, scale.value(found.angle), 4) < 0.01
    assert reader.reference_needle(photo, scale, 8) is None
    assert reader.reference_needle(photograph(gauge, None), scale, 4) is None
    without_help = reader.reference_needle(photo, scale, None)
    assert without_help and error(gauge, scale.value(without_help.angle), 4) < 0.01


@pytest.mark.parametrize("change", [-0.05, -0.04, 0.04, 0.05])
def test_small_changes_are_read(change):
    photo, scale, needle = set_up(PRESSURE, 4, NORMAL)
    value = 4 + 10 * change
    result = reader.read(photograph(PRESSURE, value, moved(NORMAL, 1)), photo, scale, needle)
    assert result.value is not None and error(PRESSURE, result.value, value) < 0.02


def test_a_heavy_short_end_does_not_hide_the_value():
    gauge = GAUGES["vacuum"]
    photo, scale, needle = set_up(gauge, -0.05, NORMAL)
    for seed, value in enumerate((-0.8, -0.5, -0.2)):
        result = reader.read(photograph(gauge, value, moved(NORMAL, seed)), photo, scale, needle)
        assert result.value is not None and error(gauge, result.value, value) < 0.02


@pytest.mark.parametrize(
    ("name", "start", "beside"),
    [("thermometer", 0.7, 0.03), ("pressure 0-10 bar", 0.7, 0.03), ("ammeter", 0.83, 0)],
)
def test_a_second_hand_is_never_read_instead_of_the_needle(name, start, beside):
    """A hand for the highest value is at the needle during setup and then stays behind."""
    gauge = GAUGES[name]

    def with_hand(part, shot):
        image = photograph(gauge, at(gauge, part), shot)
        angle = gauge.angle(at(gauge, start + beside))
        hand = [place(shot, *point(gauge, angle, reach)) for reach in (0, 330)]
        ImageDraw.Draw(image).line(hand, (20, 20, 20), 4 if beside else 6)
        return image

    reference, scale = with_hand(start, NORMAL), true_scale(gauge)
    needle = reader.reference_needle(reference, scale, at(gauge, start))
    assert needle
    for part in (0.2, 0.45, 0.6):
        photo = with_hand(part, moved(NORMAL, round(part * 100)))
        value = reader.read(photo, reference, scale, needle.angle).value
        assert value is None or error(gauge, value, at(gauge, part)) < 0.03


def test_scale_converts_in_both_directions():
    marks = (Mark(-100, 0, 20), Mark(0, -100, 60), Mark(100, 0, 220))
    scale = Scale(0, 0, marks)
    assert (scale.low, scale.high, scale.sweep, scale.radius) == (20, 220, 180, 100)
    for angle, value in ((270, 20), (315, 40), (0, 60), (45, 140), (90, 220)):
        assert scale.value(angle) == pytest.approx(value)
        assert scale.angle(value) == pytest.approx(angle)
    assert scale.value(262) == 20 and scale.value(98) == 220
    assert scale.value(180) is None
    with pytest.raises(ValueError):
        scale.angle(19)
    falling = Scale(0, 0, (Mark(-100, 0, 0), Mark(100, 0, -30)))
    assert falling.value(0) == pytest.approx(-15) and (falling.low, falling.high) == (-30, 0)


@pytest.mark.parametrize(
    "marks",
    [
        (Mark(-100, 0, 1),),
        (Mark(-100, 0, 1), Mark(100, 0, 1)),
        (Mark(-100, 0, 1), Mark(0, -100, 3), Mark(100, 0, 2)),
        (Mark(-1, 0, 1), Mark(100, 0, 2)),
        (Mark(-100, 0, 1), Mark(-100, -10, 2)),
        (Mark(-100, 0, 1), Mark(100, 0, 2), Mark(0, -100, 3)),
        (Mark(-100, 0, 1), Mark(-100, 0, 2), Mark(100, 0, 3)),
    ],
)
def test_impossible_scales_are_refused(marks):
    with pytest.raises(ValueError):
        Scale(0, 0, marks)


def test_values_are_rounded_and_do_not_tremble():
    scale = Scale(0, 0, (Mark(-100, 0, 0), Mark(100, 0, 360)))
    assert scale.step == 2
    assert scale.settled(101.2, None) == "102"
    assert scale.settled(100.9, 102) == "102"
    assert scale.settled(100.2, 102) == "100"
    small = Scale(0, 0, (Mark(-100, 0, -1), Mark(100, 0, 0)))
    assert small.settled(-0.5049, None) == "-0.50"
    assert small.settled(-0.001, None) == "0.00"


class DrawnLabels:
    """Know the numbers on a drawn gauge, as good label reading would find them."""

    def __init__(self, gauge: Gauge, shot: Shot, missing=(), extra=(), unsigned=False):
        self.gauge, self.shot, self.rotation = gauge, shot, 0
        self.missing, self.extra, self.unsigned = missing, extra, unsigned

    def read(self, image):
        turn = {0: 0, 1: 180, 2: 90, 3: -90}[self.rotation]
        self.rotation += 1
        if round((self.shot.turn + turn) / 90) % 4:
            return []
        factor = 900 / max(self.shot.width, self.shot.height)
        texts = list(self.extra)
        for value in self.gauge.marks():
            if value in self.missing:
                continue
            x, y = place(self.shot, *point(self.gauge, self.gauge.angle(value), RADIUS - 100))
            width, height = self.shot.width, self.shot.height
            for _ in range(round(turn / 90) % 4):
                x, y, width, height = height - y, x, height, width
            name = f"{abs(value) if self.unsigned else value:g}"
            texts.append(Text(name, x * factor, y * factor))
        return [*texts, Text(self.gauge.unit, 450, 450), Text("CL 1.6", 450, 480)]


@pytest.mark.parametrize(
    ("name", "turn"),
    [("pressure 0-360 bar", 0), ("thermometer", 90), ("dark dial", 180), ("uneven scale", -90)],
)
def test_scale_unit_and_needle_are_proposed(name, turn):
    gauge, shot = GAUGES[name], Shot(turn=turn)
    photo = photograph(gauge, at(gauge, 0.6), shot)
    found = propose(photo, DrawnLabels(gauge, shot))
    assert (found.rotation + turn) % 360 == 0
    assert found.unit == gauge.unit
    [scale] = found.scales
    assert (scale.low, scale.high) == (gauge.low, gauge.high)
    assert found.needle is not None
    assert error(gauge, scale.value(found.needle), at(gauge, 0.6)) < 0.02
    assert upright(photo, found.rotation).size == (
        photo.size if turn % 180 == 0 else photo.size[::-1]
    )


def pivot_distance(gauge: Gauge, shot: Shot, scale: Scale) -> float:
    """The distance from the visible axis of the needle, as a part of the dial's radius."""
    across, down, depth = view(shot, NEEDLE_HEIGHT) @ (
        MIDDLE + gauge.pivot[0],
        MIDDLE + gauge.pivot[1],
        1,
    )
    away = np.hypot(scale.x - across / depth, scale.y - down / depth)
    return float(away / (shot.fill * shot.height / 2))


@pytest.mark.parametrize(
    "condition", ["clear", "dark and blue", "small dial", "seen from the side"]
)
@pytest.mark.parametrize("name", GAUGES)
def test_the_scale_turns_around_the_axis_of_the_needle(name, condition):
    gauge, shot = GAUGES[name], CONDITIONS[condition]
    value = at(gauge, 0.63)
    photo = photograph(gauge, value, shot)
    scale = propose(photo, DrawnLabels(gauge, shot)).scales[0]
    assert pivot_distance(gauge, shot, scale) < 0.01
    needle = reader.reference_needle(photo, scale, None)
    assert needle is not None
    assert error(gauge, scale.value(needle.angle), value) < 0.03


@pytest.mark.parametrize("name", ["pressure 0-10 bar", "ammeter", "uneven scale"])
def test_the_numbers_show_the_axis_while_its_cap_is_hidden(name):
    gauge = GAUGES[name]
    photo = photograph(gauge, None)
    scale = propose(photo, DrawnLabels(gauge, NORMAL)).scales[0]
    assert pivot_distance(gauge, NORMAL, scale) < 0.02


def test_a_low_axis_gives_values_in_later_photos():
    gauge = GAUGES["ammeter"]
    photo = photograph(gauge, 24.9)
    found = propose(photo, DrawnLabels(gauge, NORMAL))
    assert found.needle is not None
    for value in (3, 18, 41, 57):
        later = photograph(gauge, value, moved(NORMAL, value))
        result = reader.read(later, photo, found.scales[0], found.needle)
        assert result.value is not None
        assert error(gauge, result.value, value) < 0.02


@pytest.mark.parametrize("condition", ["clear", "seen from the side"])
@pytest.mark.parametrize(
    ("name", "values"),
    [
        ("ammeter", (25.2, 27.2, 34.8)),
        ("pressure 0-360 bar", (108, 237.6)),
        ("two scales", (4.2,)),
        ("thermometer 0-120", (98.4,)),
    ],
)
def test_letters_beside_the_needle_do_not_turn_it(name, values, condition):
    gauge, shot = GAUGES[name], CONDITIONS[condition]
    axis, height = (MIDDLE + gauge.pivot[0], MIDDLE + gauge.pivot[1], 1), NEEDLE_HEIGHT
    for value in values:
        photo = photograph(gauge, value, shot)
        found = propose(photo, DrawnLabels(gauge, shot))
        assert found.needle is not None
        near, tip = (
            view(shot, height) @ place
            for place in (axis, (*point(gauge, gauge.angle(value), 300), 1))
        )
        across, down = tip[:2] / tip[2] - near[:2] / near[2]
        true = np.degrees(np.arctan2(across, -down))
        assert abs(difference(found.needle, true)) < 0.4


def test_missing_numbers_and_signs_are_completed():
    photo = photograph(PRESSURE, 5)
    [scale] = propose(photo, DrawnLabels(PRESSURE, NORMAL, missing=(0,))).scales
    assert (scale.low, scale.high) == (0, 10)
    gauge = GAUGES["vacuum"]
    photo = photograph(gauge, -0.5)
    [scale] = propose(photo, DrawnLabels(gauge, NORMAL, unsigned=True)).scales
    assert (scale.low, scale.high) == (-1, 0)


def test_an_end_that_perspective_moved_is_added():
    drawn = DrawnLabels(PRESSURE, NORMAL, missing=(10,))
    x, y = place(NORMAL, *point(PRESSURE, 135 + 9, RADIUS - 100))
    drawn.extra = [Text("10", x * 900 / 800, y * 900 / 800)]
    [scale] = propose(photograph(PRESSURE, 5), drawn).scales
    assert (scale.low, scale.high) == (0, 10)


def test_nothing_is_proposed_without_a_scale():
    photo = photograph(PRESSURE, 5)
    without_networks = propose(photo, None)
    assert without_networks.circle and not without_networks.scales
    assert abs(without_networks.circle.x - 400) < 20
    few = propose(photo, DrawnLabels(PRESSURE, NORMAL, missing=(0, 2, 4)))
    assert not few.scales and few.needle is None
    assert (
        propose(Image.new("RGB", (640, 480), "gray"), DrawnLabels(PRESSURE, NORMAL)).circle is None
    )
    # The small dials of a counter show 0 to 9 on a full circle.
    counter = Gauge(high=9, step=1, start=0, sweep=324)
    assert not propose(photograph(counter, 3), DrawnLabels(counter, NORMAL)).scales


def test_text_is_only_a_number_when_it_is_complete():
    texts = {"1,5": 1.5, "-0.6": -0.6, "1O": 10, "007": None, "3 bar": None, "12345": None}
    assert {text: Text(text, 0, 0).number for text in texts} == texts
    assert labels.unit_of([Text("kg/cm²", 0, 0)]) == "kg/cm²"
    assert labels.unit_of([Text("WIKA", 0, 0)]) is None


def test_label_networks_are_decoded(monkeypatch):
    names = {text: index for index, text in CHARACTERS.items()}

    class Network:
        def __init__(self, path):
            self.finds_texts = "det" in Path(path).name

        def setInput(self, data):
            self.shape = data.shape

        def forward(self):
            if self.finds_texts:
                likely = np.zeros((1, 1, *self.shape[2:]), dtype=np.float32)
                likely[0, 0, 100:120, 200:260] = 0.9
                likely[0, 0, 300:302, 200:202] = 0.9
                return likely
            steps = np.zeros((1, 40, 1000), dtype=np.float32)
            steps[0, :, 0] = 1
            for step, char in ((3, "1"), (4, "1"), (6, "1"), (9, ".")):
                steps[0, step, 0], steps[0, step, names[char]] = 0, 0.9
            steps[0, 12, 0], steps[0, 12, 999] = 0, 0.9
            return steps

    monkeypatch.setattr(labels.cv2.dnn, "readNetFromONNX", Network)
    found = LabelReader(Path("models")).read(np.full((640, 896, 3), 200, dtype=np.float32))
    assert [text.text for text in found] == ["11.?"]
    assert abs(found[0].x - 230) < 2 and abs(found[0].y - 110) < 2
    monkeypatch.setattr(Network, "forward", lambda self: np.eye(1, 1000)[None].astype("f4"))
    network = LabelReader(Path("models"))
    assert network.text(np.zeros((20, 40, 3), dtype=np.float32)) == ("", 0.0)


@pytest.mark.skipif(not LabelReader.available(MODELS), reason="The label networks are missing.")
@pytest.mark.parametrize("name", ["pressure 0-10 bar", "thermometer", "two scales"])
def test_real_networks_read_a_dial(name):
    gauge = GAUGES[name]
    for shot in (NORMAL, CONDITIONS["dark and blue"]):
        found = propose(photograph(gauge, at(gauge, 0.63), shot), LabelReader(MODELS))
        assert (found.scales[0].low, found.scales[0].high) == (gauge.low, gauge.high)
        assert found.unit == gauge.unit and found.needle is not None
        assert error(gauge, found.scales[0].value(found.needle), at(gauge, 0.63)) < 0.02


def test_unrolled_dial_covers_the_whole_circle():
    assert BINS % 2 == 0 and DISTANCES[0] < 0.2 < 1 < DISTANCES[-1]
