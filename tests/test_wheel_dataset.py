import numpy as np
import pytest
from PIL import Image

from backend.recognition.templates import split_wheel
from scripts.wheel_dataset import STYLES, wheel


@pytest.mark.parametrize("style", STYLES)
@pytest.mark.parametrize("digit", range(10))
def test_roller_geometry_and_halfway_guard(style, digit):
    start = wheel(digit, 0, style)
    stop = wheel((digit + 1) % 10, 0, style)
    assert np.array_equal(wheel(digit, 100, style), stop)
    assert not split_wheel(start)
    assert split_wheel(wheel(digit, 50, style))
    if style.startswith("train"):
        strip = Image.new("L", (48, 128))
        strip.paste(start, (0, 0))
        strip.paste(stop, (0, 64))
        for percent in range(0, 101, 5):
            y = round(64 * percent / 100)
            assert np.array_equal(wheel(digit, percent, style), strip.crop((0, y, 48, y + 64)))


def test_rollover_sequence_099_to_100():
    def row(digits, percent):
        return np.hstack([np.asarray(wheel(int(d), percent, "train-simple")) for d in digits])

    assert np.array_equal(row("099", 100), row("100", 0))
    halfway = row("099", 50)
    assert all(split_wheel(Image.fromarray(cell)) for cell in np.hsplit(halfway, 3))


def test_synthetic_reader_on_withheld_typeface(tmp_path):
    import csv

    from scripts.wheel_dataset import feature, generate

    generate(tmp_path)
    with (tmp_path / "labels.csv").open() as stream:
        samples = list(csv.DictReader(stream))
    assert len(samples) == 600
    with np.load(tmp_path / "templates.npz") as bank:
        training, labels = bank["features"], bank["labels"]
    assert training.shape[0] == 400
    holdout = [row for row in samples if row["split"] == "test"]
    assert len(holdout) == 200
    for row in holdout:
        with Image.open(tmp_path / row["file"]) as image:
            nearest = int(np.argmax(training @ feature(image)))
        digit, percent = labels[nearest]
        assert digit == int(row["old_digit"])
        assert abs(percent - int(row["travel_percent"])) <= 5
