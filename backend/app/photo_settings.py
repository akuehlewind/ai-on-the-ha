"""Per-camera capture controls. Existing images are never rewritten."""

from typing import Literal

from PIL import Image, ImageEnhance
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
