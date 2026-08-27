from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from xml.etree import ElementTree

from .model import RgbColor


class GccStateError(RuntimeError):
    pass


@dataclass(frozen=True, slots=True)
class GccLightingState:
    mode_code: int
    mode: str
    color: RgbColor
    speed_level: int
    brightness_level: int

    @property
    def signature(self) -> tuple[int, int, int, int, int, int]:
        return (
            self.mode_code,
            self.color.r,
            self.color.g,
            self.color.b,
            self.speed_level,
            self.brightness_level,
        )


MODE_NAMES = {
    0: "static",
    1: "pulse",
    4: "flash",
    8: "off",
    9: "cycle",
    11: "double_flash",
    69: "rainbow",
}


def _level(value: str | None, name: str) -> int:
    try:
        number = int(value or "0")
    except ValueError as exc:
        raise GccStateError(f"Invalid GCC {name} value: {value!r}") from exc
    # GCC currently stores these sliders on a 0..10 scale. Earlier snapshots
    # used 8, while the latest diagnostics use 10 for maximum brightness.
    return max(0, min(10, number))


def parse_gcc_state(path: Path) -> GccLightingState:
    try:
        root = ElementTree.parse(path).getroot()
    except (OSError, ElementTree.ParseError) as exc:
        raise GccStateError(f"Unable to read GCC state file {path}: {exc}") from exc

    param = root.find(".//sync_setting/param")
    if param is None:
        raise GccStateError("GCC sync_setting/param was not found in usdata2.xml")

    try:
        mode_code = int(param.get("mode", "-1"))
    except ValueError as exc:
        raise GccStateError(f"Invalid GCC mode: {param.get('mode')!r}") from exc

    raw_color = (param.get("color") or "").strip().lstrip("#")
    if len(raw_color) != 8 or any(ch not in "0123456789abcdefABCDEF" for ch in raw_color):
        raise GccStateError(f"Invalid GCC color: {raw_color!r}; expected 00RRGGBB")
    rgb = raw_color[-6:]

    return GccLightingState(
        mode_code=mode_code,
        mode=MODE_NAMES.get(mode_code, "unsupported"),
        color=RgbColor(int(rgb[0:2], 16), int(rgb[2:4], 16), int(rgb[4:6], 16)),
        speed_level=_level(param.get("sp"), "speed"),
        brightness_level=_level(param.get("bri"), "brightness"),
    )
