"""Decide when an unreadable scheduled photo is repeated with different light."""

from PIL import Image

from .photo_settings import PhotoSettings

MAX_PHOTOS = 2
MIN_GAP = 4 * 60
FIRST_PAUSE = 30 * 60
LONGEST_PAUSE = 6 * 60 * 60
WINS_TO_KEEP = 3


class LightSearch:
    """The attempts of one camera. A restart simply begins a new search."""

    def __init__(self) -> None:
        self.base: PhotoSettings | None = None
        self.best: PhotoSettings | None = None
        self.wins = 0
        self.failures = 0
        self.not_before = 0.0

    def candidates(
        self, settings: PhotoSettings, photo: Image.Image, moment: float
    ) -> list[PhotoSettings]:
        if settings != self.base:
            self.base, self.best = settings, None
            self.wins = self.failures = 0
            self.not_before = 0.0
        if moment < self.not_before:
            return []
        full_light = settings.model_copy(update={"flash": 100}) if settings.flash else None
        found: list[PhotoSettings] = []
        for option in (
            self.best,
            settings.corrected_for(photo),
            settings.other_light(),
            settings.longer_exposure(),
            full_light,
        ):
            if option and option != settings and option not in found:
                found.append(option)
        return found[:MAX_PHOTOS]

    def readable(self) -> None:
        """The usual light works, so there is no reason to change it."""
        self.wins = self.failures = 0

    def succeeded(self, settings: PhotoSettings, moment: float) -> bool:
        """Return whether these settings helped often enough in a row to keep them."""
        self.wins = self.wins + 1 if settings == self.best else 1
        self.best = settings
        self.failures = 0
        self.not_before = moment + MIN_GAP
        return self.wins >= WINS_TO_KEEP

    def failed(self, moment: float) -> None:
        self.wins = 0
        self.not_before = moment + min(LONGEST_PAUSE, FIRST_PAUSE * 2 ** min(self.failures, 8))
        self.failures += 1
