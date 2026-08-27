from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from gcc_lconnect_bridge.effect_detector import EffectDetector
from gcc_lconnect_bridge.model import IcueDeviceFrame, IcueFrame, RgbColor


def frame(colors: list[RgbColor], timestamp: float = 1.0) -> IcueFrame:
    return IcueFrame(
        devices=(IcueDeviceFrame("ram-1", "test", tuple(colors)),),
        timestamp=timestamp,
    )


class EffectDetectorTests(unittest.TestCase):
    def test_static_red(self) -> None:
        result = EffectDetector().push(frame([RgbColor(255, 0, 0)] * 10))
        self.assertEqual(result.mode, "static")
        self.assertEqual(result.color.hex, "#FF0000")

    def test_off(self) -> None:
        result = EffectDetector().push(frame([RgbColor(0, 0, 0)] * 10))
        self.assertEqual(result.mode, "off")

    def test_spatial_rainbow(self) -> None:
        colors = [
            RgbColor(255, 0, 0),
            RgbColor(255, 255, 0),
            RgbColor(0, 255, 0),
            RgbColor(0, 255, 255),
            RgbColor(0, 0, 255),
            RgbColor(255, 0, 255),
        ]
        result = EffectDetector().push(frame(colors))
        self.assertEqual(result.mode, "rainbow")
        self.assertEqual(result.brightness_percent, 100)

    def test_temporal_change_becomes_dynamic(self) -> None:
        detector = EffectDetector()
        detector.push(frame([RgbColor(255, 0, 0)] * 10, 1.0))
        result = detector.push(frame([RgbColor(0, 0, 255)] * 10, 1.1))
        self.assertEqual(result.mode, "dynamic")


if __name__ == "__main__":
    unittest.main()
