from __future__ import annotations

from dataclasses import dataclass
from math import sqrt
from time import time
from typing import Iterable


@dataclass(frozen=True, slots=True)
class RgbColor:
    r: int
    g: int
    b: int

    def __post_init__(self) -> None:
        object.__setattr__(self, "r", max(0, min(255, int(self.r))))
        object.__setattr__(self, "g", max(0, min(255, int(self.g))))
        object.__setattr__(self, "b", max(0, min(255, int(self.b))))

    @property
    def hex(self) -> str:
        return f"#{self.r:02X}{self.g:02X}{self.b:02X}"

    @property
    def peak(self) -> int:
        return max(self.r, self.g, self.b)

    def distance(self, other: "RgbColor") -> float:
        return sqrt(
            (self.r - other.r) ** 2
            + (self.g - other.g) ** 2
            + (self.b - other.b) ** 2
        )

    @classmethod
    def average(cls, colors: Iterable["RgbColor"]) -> "RgbColor":
        values = list(colors)
        if not values:
            return cls(0, 0, 0)
        return cls(
            round(sum(c.r for c in values) / len(values)),
            round(sum(c.g for c in values) / len(values)),
            round(sum(c.b for c in values) / len(values)),
        )


@dataclass(frozen=True, slots=True)
class IcueDeviceFrame:
    device_id: str
    model: str
    colors: tuple[RgbColor, ...]


@dataclass(frozen=True, slots=True)
class IcueFrame:
    devices: tuple[IcueDeviceFrame, ...]
    timestamp: float

    @classmethod
    def now(cls, devices: Iterable[IcueDeviceFrame]) -> "IcueFrame":
        return cls(tuple(devices), time())

    @property
    def all_colors(self) -> tuple[RgbColor, ...]:
        return tuple(color for device in self.devices for color in device.colors)
