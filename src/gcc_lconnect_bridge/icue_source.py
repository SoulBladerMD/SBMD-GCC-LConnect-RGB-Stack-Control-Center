from __future__ import annotations

import threading
from dataclasses import dataclass

from .model import IcueDeviceFrame, IcueFrame, RgbColor


class IcueError(RuntimeError):
    pass


@dataclass(slots=True)
class _Device:
    device_id: str
    model: str
    led_ids: tuple[int, ...]


class IcueMemorySource:
    """Read the current Corsair memory LED state through the shared iCUE SDK."""

    def __init__(self) -> None:
        self._sdk = None
        self._api = None
        self._connected = threading.Event()
        self._connection_error: str | None = None
        self.devices: list[_Device] = []

    def connect(self, timeout: float = 10.0) -> None:
        try:
            from cuesdk import (
                CueSdk,
                CorsairDeviceFilter,
                CorsairDeviceType,
                CorsairError,
                CorsairSessionState,
            )
        except ImportError as exc:
            raise IcueError(
                "The official 'cuesdk' package is missing. Run "
                "06-Install-iCUE-Probe.cmd first."
            ) from exc

        self._api = {
            "filter": CorsairDeviceFilter,
            "type": CorsairDeviceType,
            "error": CorsairError,
            "state": CorsairSessionState,
        }
        self._sdk = CueSdk()

        def on_state_changed(event) -> None:
            if event.state == CorsairSessionState.CSS_Connected:
                self._connected.set()
            elif event.state in (
                CorsairSessionState.CSS_ConnectionRefused,
                CorsairSessionState.CSS_Timeout,
            ):
                self._connection_error = str(event.state)
                self._connected.set()

        error = self._sdk.connect(on_state_changed)
        if error != CorsairError.CE_Success:
            raise IcueError(
                f"iCUE SDK connect failed: {error}. Ensure iCUE is running, SDK "
                "access is enabled, and both programs use the same admin level."
            )

        if not self._connected.wait(timeout):
            raise IcueError("Timed out waiting for the iCUE SDK connection.")
        if self._connection_error:
            raise IcueError(f"iCUE refused the SDK session: {self._connection_error}")

        self._discover_memory()

    def _discover_memory(self) -> None:
        assert self._sdk is not None and self._api is not None
        CorsairDeviceFilter = self._api["filter"]
        CorsairDeviceType = self._api["type"]
        CorsairError = self._api["error"]

        devices, error = self._sdk.get_devices(
            CorsairDeviceFilter(device_type_mask=CorsairDeviceType.CDT_MemoryModule)
        )
        if error != CorsairError.CE_Success:
            raise IcueError(f"Unable to enumerate Corsair memory: {error}")
        if not devices:
            raise IcueError(
                "No Corsair RGB memory was exposed by iCUE. Check the SDK device "
                "permission in iCUE Settings > SDK."
            )

        found: list[_Device] = []
        for device in devices:
            positions, position_error = self._sdk.get_led_positions(device.device_id)
            if position_error != CorsairError.CE_Success or not positions:
                continue
            found.append(
                _Device(
                    device_id=device.device_id,
                    model=device.model or "Corsair memory",
                    led_ids=tuple(position.id for position in positions),
                )
            )

        if not found:
            raise IcueError("Corsair memory was found, but iCUE exposed no LED positions.")
        self.devices = found

    def read_frame(self) -> IcueFrame:
        if self._sdk is None or self._api is None:
            raise IcueError("iCUE source is not connected.")
        try:
            from cuesdk import CorsairLedColor
        except ImportError as exc:
            raise IcueError("The cuesdk package became unavailable.") from exc

        CorsairError = self._api["error"]
        frames: list[IcueDeviceFrame] = []
        for device in self.devices:
            requested = [CorsairLedColor(led_id, 0, 0, 0, 255) for led_id in device.led_ids]
            colors, error = self._sdk.get_led_colors(device.device_id, requested)
            if error != CorsairError.CE_Success or colors is None:
                raise IcueError(f"Reading LEDs from {device.model} failed: {error}")
            frames.append(
                IcueDeviceFrame(
                    device_id=device.device_id,
                    model=device.model,
                    colors=tuple(RgbColor(color.r, color.g, color.b) for color in colors),
                )
            )
        return IcueFrame.now(frames)

    def close(self) -> None:
        if self._sdk is not None:
            try:
                self._sdk.disconnect()
            except Exception:
                pass
        self._sdk = None
