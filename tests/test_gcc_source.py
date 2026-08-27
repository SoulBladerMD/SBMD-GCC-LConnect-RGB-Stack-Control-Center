from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from gcc_lconnect_bridge.gcc_source import GccStateError, parse_gcc_state


class GccSourceTests(unittest.TestCase):
    def _parse(self, param: str):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "usdata2.xml"
            path.write_text(
                f"<html><sync_setting><param {param} /></sync_setting></html>",
                encoding="utf-8",
            )
            return parse_gcc_state(path)

    def test_static_red(self) -> None:
        state = self._parse('mode="0" color="00FF0000" sp="8" bri="8"')
        self.assertEqual(state.mode, "static")
        self.assertEqual(state.color.hex, "#FF0000")

    def test_rainbow_keeps_last_color_but_maps_mode(self) -> None:
        state = self._parse('mode="69" color="000000FF" sp="6" bri="7"')
        self.assertEqual(state.mode, "rainbow")
        self.assertEqual(state.color.hex, "#0000FF")

    def test_mode_8_is_gcc_lighting_off(self) -> None:
        state = self._parse('mode="8" color="00FF0000" sp="8" bri="8"')
        self.assertEqual(state.mode, "off")
        # GCC intentionally retains the last selected color while switched off.
        self.assertEqual(state.color.hex, "#FF0000")

    def test_additional_gcc_effect_codes(self) -> None:
        expected = {
            1: "pulse",
            4: "flash",
            9: "cycle",
            11: "double_flash",
        }
        for code, mode in expected.items():
            with self.subTest(code=code):
                state = self._parse(
                    f'mode="{code}" color="00FF0000" sp="8" bri="10"'
                )
                self.assertEqual(state.mode, mode)
                self.assertEqual(state.brightness_level, 10)

    def test_unknown_mode_is_non_destructive(self) -> None:
        state = self._parse('mode="12" color="00010203" sp="1" bri="2"')
        self.assertEqual(state.mode, "unsupported")

    def test_invalid_color(self) -> None:
        with self.assertRaises(GccStateError):
            self._parse('mode="0" color="red" sp="8" bri="8"')


if __name__ == "__main__":
    unittest.main()
