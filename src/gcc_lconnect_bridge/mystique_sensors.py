"""Read live DeepCool/HWiNFO telemetry without owning the MYSTIQUE USB device."""

from __future__ import annotations

import ctypes
import json
import os
import re
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class MystiqueTelemetry:
    cpu_temp: int
    cpu_usage: int
    gpu_temp: int
    ram_usage: int
    cpu_mhz: int
    voltage_3v3: float
    voltage_5v: float
    voltage_12v: float
    fan_rpm: int
    pump_rpm: int
    source_age_seconds: float


class _FileTime(ctypes.Structure):
    _fields_ = (("low", ctypes.c_uint32), ("high", ctypes.c_uint32))

    @property
    def ticks(self) -> int:
        return (int(self.high) << 32) | int(self.low)


class WindowsCpuUsage:
    """Small stateful GetSystemTimes sampler with no third-party dependency."""

    def __init__(self) -> None:
        self.previous: tuple[int, int, int] | None = None

    def sample(self) -> float | None:
        if os.name != "nt":
            return None
        idle = _FileTime()
        kernel = _FileTime()
        user = _FileTime()
        if not ctypes.windll.kernel32.GetSystemTimes(
            ctypes.byref(idle), ctypes.byref(kernel), ctypes.byref(user)
        ):
            return None
        current = (idle.ticks, kernel.ticks, user.ticks)
        previous, self.previous = self.previous, current
        if previous is None:
            return None
        idle_delta = current[0] - previous[0]
        total_delta = current[1] - previous[1] + current[2] - previous[2]
        if total_delta <= 0:
            return None
        return max(0.0, min(100.0, (total_delta - idle_delta) * 100.0 / total_delta))


def _value(
    snapshot: dict[str, Any],
    group_pattern: str,
    sensor_name: str,
    default: float = 0.0,
) -> float:
    group_regex = re.compile(group_pattern, re.IGNORECASE)
    for group_name, sensors in snapshot.items():
        if not group_regex.search(group_name) or not isinstance(sensors, dict):
            continue
        for name, metadata in sensors.items():
            if name.casefold() != sensor_name.casefold() or not isinstance(metadata, dict):
                continue
            try:
                return float(metadata.get("VALUE", default))
            except (TypeError, ValueError):
                return default
    return default


def _cpu_clock(snapshot: dict[str, Any]) -> float:
    clocks: list[float] = []
    for group_name, sensors in snapshot.items():
        if not re.match(r"^CPU \[#0\]:.*285K$", group_name, re.IGNORECASE):
            continue
        if not isinstance(sensors, dict):
            continue
        for name, metadata in sensors.items():
            if not re.match(r"^P-core \d+ Clock$", name, re.IGNORECASE):
                continue
            try:
                clocks.append(float(metadata.get("VALUE", 0)))
            except (AttributeError, TypeError, ValueError):
                continue
        if clocks:
            return max(clocks)
        try:
            return float(sensors["Average Effective Clock"]["VALUE"])
        except (KeyError, TypeError, ValueError):
            pass
    return 0.0


def parse_sensor_snapshot(
    snapshot: dict[str, Any],
    *,
    cpu_usage: float | None,
    cpu_fan_sensor: str,
    pump_sensor: str,
    source_age_seconds: float,
) -> MystiqueTelemetry:
    board = r"GIGABYTE Z890 AORUS ELITE WIFI7 \(ITE IT8696E\)"
    cpu_temp = _value(snapshot, r"CPU \[#0\].*: DTS$", "CPU Package")
    if not cpu_temp:
        cpu_temp = _value(snapshot, r"CPU \[#0\].*: Enhanced$", "CPU Package")
    return MystiqueTelemetry(
        cpu_temp=round(cpu_temp),
        cpu_usage=round(cpu_usage or 0.0),
        gpu_temp=round(_value(snapshot, r"^GPU \[#1\]:", "GPU Temperature")),
        ram_usage=round(
            _value(snapshot, r"^System: GIGABYTE Z890 AORUS ELITE WIFI7$", "Physical Memory Load")
        ),
        cpu_mhz=round(_cpu_clock(snapshot)),
        voltage_3v3=_value(snapshot, board, "+3.3V", 3.3),
        voltage_5v=_value(snapshot, board, "+5V", 5.0),
        voltage_12v=_value(snapshot, board, "+12V", 12.0),
        fan_rpm=round(_value(snapshot, board, cpu_fan_sensor)),
        pump_rpm=round(_value(snapshot, board, pump_sensor)),
        source_age_seconds=max(0.0, source_age_seconds),
    )


class DeepCoolSensorJsonSource:
    def __init__(
        self,
        path: Path,
        *,
        cpu_fan_sensor: str = "Fan6",
        pump_sensor: str = "CPU_OPT",
    ) -> None:
        self.path = Path(path)
        self.cpu_fan_sensor = cpu_fan_sensor
        self.pump_sensor = pump_sensor
        self.cpu_usage = WindowsCpuUsage()

    def prime_cpu_usage(self) -> None:
        self.cpu_usage.sample()

    def read(self) -> MystiqueTelemetry:
        last_error: Exception | None = None
        for _ in range(4):
            try:
                stat = self.path.stat()
                snapshot = json.loads(self.path.read_text(encoding="utf-8-sig"))
                age = max(0.0, time.time() - stat.st_mtime)
                return parse_sensor_snapshot(
                    snapshot,
                    cpu_usage=self.cpu_usage.sample(),
                    cpu_fan_sensor=self.cpu_fan_sensor,
                    pump_sensor=self.pump_sensor,
                    source_age_seconds=age,
                )
            except (OSError, json.JSONDecodeError) as exc:
                last_error = exc
                time.sleep(0.05)
        raise RuntimeError(f"Could not read live SensorBridge JSON: {last_error}")
