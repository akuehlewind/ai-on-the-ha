"""Read the numbers and the unit on a dial with two small neural networks."""

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from .needle import Pixels

DETECTION = "PP-OCRv6_det_small.onnx"
RECOGNITION = "PP-OCRv6_rec_small.onnx"
# The characters on gauges and their places in the output of the recognition network.
CHARACTERS = {
    **{33 + i: str(i) for i in range(10)},
    **{43 + i: chr(ord("A") + i) for i in range(26)},
    **{69 + i: chr(ord("a") + i) for i in range(26)},
    **{5: "%", 11: "+", 12: ",", 13: "-", 14: ".", 15: "/", 108: "°", 110: "²", 118: "°"},
    **{698: "-", 777: "°C", 778: "°F", 946: "-"},
}
CLEAR_TEXT = 0.5
MOST_TEXTS = 60
UNITS = (
    ("mbar", r"mbar"),
    ("bar", r"bar"),
    ("psi", r"psi|lbs?/"),
    ("hPa", r"hpa"),
    ("kPa", r"kpa"),
    ("MPa", r"mpa"),
    ("kg/cm²", r"k[gp]f?/cm"),
    ("°C", r"°c$|celsius"),
    ("°F", r"°f$|fahrenheit"),
    ("%", r"%"),
    ("mA", r"^ma$"),
    ("A", r"^a$|amper"),
    ("V", r"^v$|volt"),
)


@dataclass(frozen=True)
class Text:
    text: str
    x: float
    y: float

    @property
    def number(self) -> float | None:
        plain = self.text.replace(",", ".").replace("O", "0").replace("o", "0")
        if not re.fullmatch(r"-?\d{1,4}(\.\d{1,3})?", plain):
            return None
        # A number such as 05 is a part of something else.
        return None if re.match(r"-?0\d", plain) else float(plain)


def unit_of(texts: list[Text]) -> str | None:
    for unit, pattern in UNITS:
        if any(re.search(pattern, text.text.lower()) for text in texts):
            return unit
    return None


class LabelReader:
    """The networks need much memory, so keep a reader only as long as it is used."""

    def __init__(self, folder: Path):
        self.detection = cv2.dnn.readNetFromONNX(str(folder / DETECTION))
        self.recognition = cv2.dnn.readNetFromONNX(str(folder / RECOGNITION))

    @staticmethod
    def available(folder: Path) -> bool:
        return (folder / DETECTION).is_file() and (folder / RECOGNITION).is_file()

    def read(self, image: Pixels) -> list[Text]:
        """Expect an upright photo whose longer side has about 900 pixels."""
        found = []
        for box in self.boxes(image)[:MOST_TEXTS]:
            text, certainty = self.text(cut(image, box))
            if text and certainty >= CLEAR_TEXT:
                x, y = box.mean(axis=0)
                found.append(Text(text, float(x), float(y)))
        return found

    def boxes(self, image: Pixels) -> list[Pixels]:
        height, width = (max(32, round(side / 32) * 32) for side in image.shape[:2])
        self.detection.setInput(network_input(np.asarray(cv2.resize(image, (width, height)))))
        likely = self.detection.forward()[0, 0]
        mask = cv2.dilate((likely > 0.3).astype(np.uint8), np.ones((2, 2), np.uint8))
        outlines, _ = cv2.findContours(mask, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
        found = []
        for outline in outlines:
            (x, y), (w, h), angle = cv2.minAreaRect(outline)
            inside = np.zeros(mask.shape, np.uint8)
            cv2.drawContours(inside, [outline], -1, 1, -1)
            if min(w, h) < 3 or likely[inside > 0].mean() < 0.5:
                continue
            # The network marks the core of a text only.
            margin = 1.6 * w * h / (w + h)
            corners = cv2.boxPoints(((x, y), (w + margin, h + margin), angle))
            stretch = image.shape[1] / width, image.shape[0] / height
            found.append(np.asarray(corners * np.array(stretch), dtype=np.float32))
        return found

    def text(self, crop: Pixels) -> tuple[str, float]:
        width = max(16, round(48 * crop.shape[1] / crop.shape[0]))
        line = np.zeros((48, max(320, width), 3), dtype=np.float32) + 127.5
        line[:, :width] = cv2.resize(crop, (width, 48))
        self.recognition.setInput(network_input(line))
        steps = self.recognition.forward()[0]
        best = steps.argmax(axis=1)
        keep = (best > 0) & (best != np.r_[-1, best[:-1]])
        if not keep.any():
            return "", 0.0
        certainty = float(steps.max(axis=1)[keep].mean())
        return "".join(CHARACTERS.get(int(i), "?") for i in best[keep]), certainty


def network_input(image: np.typing.NDArray[Any]) -> Pixels:
    # The networks were trained with the color order blue, green, red.
    return np.asarray(
        cv2.dnn.blobFromImage(image / 127.5 - 1, swapRB=True, ddepth=cv2.CV_32F), dtype=np.float32
    )


def cut(image: Pixels, box: Pixels) -> Pixels:
    """Cut out a text and turn it level."""
    left = box[np.argsort(box[:, 0])]
    (top_left, bottom_left), (top_right, bottom_right) = (
        pair[np.argsort(pair[:, 1])] for pair in (left[:2], left[2:])
    )
    width = max(8, round(float(np.linalg.norm(top_right - top_left))))
    height = max(8, round(float(np.linalg.norm(bottom_left - top_left))))
    target = np.array([[0, 0], [width, 0], [width, height], [0, height]], dtype=np.float32)
    source = np.stack((top_left, top_right, bottom_right, bottom_left))
    matrix = cv2.getPerspectiveTransform(source, target)
    return np.asarray(
        cv2.warpPerspective(image, matrix, (width, height), borderMode=cv2.BORDER_REPLICATE)
    )
