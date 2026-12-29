"""Per-camera capture controls. Existing images are never rewritten."""

from typing import Literal

from PIL import Image, ImageEnhance, ImageStat
from pydantic import BaseModel, ConfigDict, Field


class PhotoSettings(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    flash: int = Field(default=0, ge=0, le=100)
    brightness: int = Field(default=100, ge=25, le=200)
    contrast: int = Field(default=100, ge=25, le=200)
    sharpness: int = Field(default=100, ge=0, le=300)
    exposure_mode: Literal["auto", "manual"] = "auto"
    exposure_value: int = Field(default=300, ge=1, le=1200)
    exposure_compensation: int = Field(default=0, ge=-2, le=2)
    sensor_gain: int = Field(default=-1, ge=-1, le=30)
    light_settle_ms: int = Field(default=750, ge=0, le=2000)

    def device_parameters(self, period: int) -> dict[str, int]:
        return {
            "period": period,
            "flash_percent": self.flash,
            "settle_ms": self.light_settle_ms,
            "exposure": self.exposure_value if self.exposure_mode == "manual" else -1,
            "compensation": self.exposure_compensation,
            "gain": self.sensor_gain,
        }

    def enhance(self, image: Image.Image) -> Image.Image:
        for enhancer, value in (
            (ImageEnhance.Brightness, self.brightness),
            (ImageEnhance.Contrast, self.contrast),
            (ImageEnhance.Sharpness, self.sharpness),
        ):
            if value != 100:
                image = enhancer(image).enhance(value / 100)
        return image

    def corrected_for(self, image: Image.Image) -> "PhotoSettings | None":
        """Return better camera settings when a photo has large areas without any detail."""
        gray = image.convert("L")
        gray.thumbnail((160, 160))
        if self.has_glare(image) and self.flash >= 40:
            return self.model_copy(update={"flash": self.flash * 2 // 5})
        if ImageStat.Stat(gray).mean[0] < 25:
            return self.longer_exposure()
        return None

    def other_light(self) -> "PhotoSettings | None":
        """Return a clearly different light to try when nothing was found in a photo."""
        if self.flash >= 40:
            return self.model_copy(update={"flash": self.flash * 2 // 5})
        return self.longer_exposure()

    def longer_exposure(self) -> "PhotoSettings | None":
        """Return a brighter exposure. Compensation only affects the automatic mode."""
        if self.exposure_mode == "manual":
            longer = min(1200, self.exposure_value * 2)
            return (
                self.model_copy(update={"exposure_value": longer})
                if longer != self.exposure_value
                else None
            )
        if self.exposure_compensation < 2:
            return self.model_copy(update={"exposure_compensation": 2})
        return None

    @staticmethod
    def has_glare(image: Image.Image) -> bool:
        """Overexposed digits can be mistaken for others."""
        gray = image.convert("L")
        gray.thumbnail((160, 160))
        return sum(gray.histogram()[250:]) / (gray.width * gray.height) > 0.15
