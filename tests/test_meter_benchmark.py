import pytest
from PIL import Image

from scripts.recognition_eval.benchmark import score
from scripts.recognition_eval.candidates import red_needle, segments
from scripts.recognition_eval.wheels import wheel_candidate
from tests.test_segments import make_jpeg


@pytest.mark.parametrize("digit", range(10))
@pytest.mark.parametrize("inverted", (True, False))
def test_offline_segment_candidate_on_reduced_contrast(digit, inverted):
    image = make_jpeg(digit, inverted).point(lambda value: 65 + value // 4)
    assert segments(image) == digit


def test_rejection_and_wrong_digit_are_counted_separately():
    assert score("123", [1, 0, None], "wheel") == {
        "correct": 1,
        "wrong": 1,
        "abstain": 1,
        "region_group": "abstain",
    }
    assert score("12?", [1, 2, 5], "wheel")["region_group"] == "unscored"
    assert score([359], [1], "dial")["region_group"] == "correct"
    assert score("", [0], "blank")["negative"] == "false output"
    blank = Image.new("RGB", (90, 90), "gray")
    assert all(reader(blank) is None for reader in (red_needle, segments, wheel_candidate))
