from __future__ import annotations

import colorsys
from collections import deque
from dataclasses import dataclass

from .model import IcueFrame, RgbColor


@dataclass(frozen=True, slots=True)
class DetectedLighting:
    mode: str
    color: RgbColor
    brightness_percent: int
    device_count: int
    led_count: int
    hue_spread_degrees: float
    led_rgb: tuple[tuple[int, int, int], ...]
    timestamp: float

    def to_dict(self) -> dict[str, object]:
        return {
            "timestamp": self.timestamp,
            "mode": self.mode,
            "rgb": [self.color.r, self.color.g, self.color.b],
            "hex": self.color.hex,
            "brightness_percent": self.brightness_percent,
            "device_count": self.device_count,
            "led_count": self.led_count,
            "hue_spread_degrees": round(self.hue_spread_degrees, 2),
            "led_rgb": [list(rgb) for rgb in self.led_rgb],
        }


class EffectDetector:
    """Summarize rendered iCUE frames without requesting lighting control."""

    def __init__(self, history_size: int = 18) -> None:
        self._history: deque[tuple[float, RgbColor]] = deque(maxlen=history_size)

    @staticmethod
    def _hue_spread(colors: tuple[RgbColor, ...]) -> float:
        hues: list[float] = []
        for color in colors:
            r, g, b = color.r / 255.0, color.g / 255.0, color.b / 255.0
            hue, saturation, value = colorsys.rgb_to_hsv(r, g, b)
            if saturation >= 0.30 and value >= 0.08:
                hues.append(hue * 360.0)
        if len(hues) < 2:
            return 0.0

        hues.sort()
        gaps = [hues[index + 1] - hues[index] for index in range(len(hues) - 1)]
        gaps.append(360.0 - hues[-1] + hues[0])
        return 360.0 - max(gaps)

    def push(self, frame: IcueFrame) -> DetectedLighting:
        colors = frame.all_colors
        average = RgbColor.average(colors)
        self._history.append((frame.timestamp, average))

        brightness = (
            round(100 * (sum(color.peak for color in colors) / len(colors) / 255.0))
            if colors
            else 0
        )
        spread = self._hue_spread(colors)
        spatial_delta = max((color.distance(average) for color in colors), default=0.0)
        temporal_delta = max(
            (color.distance(average) for _, color in self._history), default=0.0
        )

        if not colors or max((color.peak for color in colors), default=0) <= 3:
            mode = "off"
        elif spread >= 150.0 or (spread >= 90.0 and temporal_delta >= 35.0):
            mode = "rainbow"
        elif spatial_delta <= 12.0 and temporal_delta <= 10.0:
            mode = "static"
        else:
            mode = "dynamic"

        return DetectedLighting(
            mode=mode,
            color=average,
            brightness_percent=brightness,
            device_count=len(frame.devices),
            led_count=len(colors),
            hue_spread_degrees=spread,
            led_rgb=tuple((color.r, color.g, color.b) for color in colors),
            timestamp=frame.timestamp,
        )
