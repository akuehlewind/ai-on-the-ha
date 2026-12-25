"""Generate labeled adjacent-digit transitions and evaluate a synthetic template reader."""

import argparse
import csv
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

# Keep the entire font and capture style of the holdout out of the training bank.
STYLES = {
    "train-simple": (cv2.FONT_HERSHEY_SIMPLEX, 2, False),
    "train-duplex": (cv2.FONT_HERSHEY_DUPLEX, 2, True),
    "test-complex": (cv2.FONT_HERSHEY_COMPLEX, 2, False),
}


def wheel(digit: int, percent: int, style: str) -> Image.Image:
    """Render a window sliding over consecutive glyphs on a continuous vertical strip."""
    font, thickness, inverted = STYLES[style]
    width, height = 48, 64
    strip = np.full((2 * height, width), 224, dtype=np.uint8)
    for index, value in enumerate((digit, (digit + 1) % 10)):
        text = str(value)
        (w, h), _ = cv2.getTextSize(text, font, 1.65, thickness)
        origin = ((width - w) // 2, index * height + (height + h) // 2)
        cv2.putText(strip, text, origin, font, 1.65, 28, thickness, cv2.LINE_AA)
    y = round(height * percent / 100)
    crop = strip[y : y + height]
    if inverted:
        crop = 255 - crop
    if style == "test-complex":
        crop = cv2.GaussianBlur(crop, (3, 3), 0.8)
        _, jpeg = cv2.imencode(".jpg", crop, [cv2.IMWRITE_JPEG_QUALITY, 60])
        crop = cv2.imdecode(jpeg, cv2.IMREAD_GRAYSCALE)
    return Image.fromarray(crop)


def feature(image: Image.Image) -> np.ndarray:
    small = np.asarray(image.resize((16, 24)), dtype=np.float32)
    ink = abs(small - np.median(small))
    return (ink / max(float(np.linalg.norm(ink)), 1.0)).ravel()


def generate(directory: Path) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    bank, labels, holdout = [], [], []
    with (directory / "labels.csv").open("w", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(("file", "split", "old_digit", "next_digit", "travel_percent"))
        for style in STYLES:
            split = style.split("-")[0]
            target = directory / style
            target.mkdir(exist_ok=True)
            for digit in range(10):
                for percent in range(0, 100, 5):
                    image = wheel(digit, percent, style)
                    path = target / f"{digit}-{percent:02d}.png"
                    image.save(path)
                    writer.writerow(
                        (path.relative_to(directory), split, digit, (digit + 1) % 10, percent)
                    )
                    if split == "train":
                        bank.append(feature(image))
                        labels.append((digit, percent))
                    else:
                        holdout.append((feature(image), digit, percent))
    matrix = np.stack(bank)
    np.savez_compressed(directory / "templates.npz", features=matrix, labels=np.asarray(labels))
    correct = transitions = transition_correct = 0
    for vector, digit, percent in holdout:
        predicted, _ = labels[int(np.argmax(matrix @ vector))]
        correct += predicted == digit
        if 25 <= percent <= 75:
            transitions += 1
            transition_correct += predicted == digit
    print(
        f"Holdout: correct outgoing digit {correct}/{len(holdout)}; "
        f"at 25–75% travel {transition_correct}/{transitions}."
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    generate(parser.parse_args().directory)
