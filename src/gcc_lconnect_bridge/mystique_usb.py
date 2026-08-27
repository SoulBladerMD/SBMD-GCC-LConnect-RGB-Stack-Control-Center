"""Direct, opt-in WinUSB diagnostic for DeepCool MYSTIQUE 240/360.

The protocol in this module is based on public USB captures documented by the
``mymymy1303/qt-deepcool`` project.  It is deliberately separate from the RGB
bridge: importing or running the normal bridge never opens the MYSTIQUE device.
"""

from __future__ import annotations

import argparse
import ctypes
import os
import re
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Sequence

from .mystique_sensors import DeepCoolSensorJsonSource


VID = 0x3633
PID = 0x0009
PACKET_SIZE = 48
MYSTIQUE_WINUSB_INTERFACE_GUID = "{889BF6D2-B5A9-42AF-9364-DCC1B727885B}"

INIT_COMMANDS: tuple[tuple[int, bytes], ...] = (
    (0x12, b""),
    (0x02, bytes.fromhex("0100000124")),
    (0x03, bytes.fromhex("01")),
    (0x04, bytes.fromhex("05000001")),
    (0x07, bytes.fromhex("0002")),
    (0x08, bytes.fromhex("0004")),
    (0x05, bytes.fromhex("0101")),
    (0x0B, b""),
    (0x06, bytes.fromhex("01")),
    (0x15, bytes.fromhex("2d2d")),
    (0x16, bytes.fromhex("2d2d")),
    (0x17, bytes.fromhex("2d2d")),
    (0x0A, bytes.fromhex("ea070202022721")),
)

ROTATION_DEGREES_TO_CODE = {0: 0, 90: 1, 180: 2, 270: 3}


class MystiqueUsbError(RuntimeError):
    """A Windows discovery, WinUSB, or protocol operation failed."""


def build_packet(command: int, payload: bytes = b"") -> bytes:
    """Build the 48-byte MYSTIQUE command packet and little-endian checksum."""
    if not 0 <= command <= 0xFF:
        raise ValueError("command must be a byte")
    if len(payload) > 39:
        raise ValueError("payload must fit in the 39-byte command area")

    packet = bytearray(PACKET_SIZE)
    packet[0:3] = bytes((0xAA, 0x2E, command))
    packet[3 : 3 + len(payload)] = payload
    packet[42:46] = b"HIDC"
    checksum = sum(packet[:46]) & 0xFFFF
    packet[46] = checksum & 0xFF
    packet[47] = checksum >> 8
    return bytes(packet)


def build_config_payload(rotation_degrees: int) -> bytes:
    """Build the documented command-0x02 payload for a fixed orientation."""
    try:
        rotation_code = ROTATION_DEGREES_TO_CODE[int(rotation_degrees)]
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError("rotation must be one of 0, 90, 180 or 270 degrees") from exc
    return bytes((0x01, 0x00, rotation_code, 0x01, 0x24))


@dataclass(frozen=True)
class MachineInfoStatus:
    """Decoded fields from a documented command-0x10 response, when present."""

    valid: bool
    rotation_degrees: int | None
    mode: int | None


def decode_machine_info_status(response: bytes) -> MachineInfoStatus:
    """Decode a status response without trusting undocumented ACK variants."""
    if len(response) < 6 or response[0:3] != bytes((0x55, 0x2E, 0x10)):
        return MachineInfoStatus(False, None, None)
    rotation_code = int(response[4])
    rotation_degrees = rotation_code * 90 if 0 <= rotation_code <= 3 else None
    return MachineInfoStatus(True, rotation_degrees, int(response[5]))


def build_display_packet(
    *,
    cpu_temp: int,
    cpu_usage: int,
    gpu_temp: int,
    ram_usage: int,
    cpu_mhz: int,
    fan_rpm: int | None = None,
    pump_rpm: int | None = None,
    voltage_3v3: float = 3.05,
    voltage_5v: float = 5.06,
    voltage_12v: float = 12.07,
) -> bytes:
    """Build one Machine Info update using the reverse-engineered field map.

    The two trailing 16-bit values are used by the Fan+Pump layout.  They are
    optional so older Temperature-layout tests retain their captured payload.
    A dedicated field-map test supplies distinct values before the names are
    relied on by the permanent controller.
    """
    clamp = lambda value, low, high: max(low, min(high, int(value)))
    cpu_temp = clamp(cpu_temp, 0, 127)
    cpu_usage = clamp(cpu_usage, 0, 100)
    gpu_temp = clamp(gpu_temp, 0, 127)
    ram_usage = clamp(ram_usage, 0, 100)
    cpu_mhz = clamp(cpu_mhz, 0, 0xFFFF)

    display_integer = clamp(cpu_mhz // 1000, 0, 0xFF)
    decimal_hundredths = int(((cpu_mhz / 1000.0) - display_integer) * 100)
    display_decimal = clamp(decimal_hundredths * 100, 0, 0xFFFF)
    fan_rpm = display_decimal if fan_rpm is None else clamp(fan_rpm, 0, 0xFFFF)
    pump_rpm = display_decimal if pump_rpm is None else clamp(pump_rpm, 0, 0xFFFF)
    fractional_byte = (cpu_mhz % 1000) // 10
    if fractional_byte < 10:
        fractional_byte = 0x0A

    packet = bytearray(build_packet(0x01))
    packet[3] = cpu_temp
    packet[6] = cpu_usage
    packet[9] = ram_usage
    def voltage_parts(value: float, maximum_integer: int = 0xFF) -> tuple[int, int]:
        value = max(0.0, min(float(maximum_integer) + 0.99, float(value)))
        integer = int(value)
        hundredths = clamp(round((value - integer) * 100), 0, 99)
        return integer, hundredths

    v3_integer, v3_hundredths = voltage_parts(voltage_3v3)
    v5_integer, v5_hundredths = voltage_parts(voltage_5v)
    v12_integer, v12_hundredths = voltage_parts(voltage_12v)

    packet[11] = v3_hundredths
    packet[12] = v3_integer
    packet[14] = gpu_temp
    packet[15] = v5_integer
    packet[17] = v5_hundredths
    packet[18] = v12_integer
    packet[20] = v12_hundredths
    packet[21] = display_integer
    packet[23] = fractional_byte
    packet[24:26] = fan_rpm.to_bytes(2, "little")
    packet[27:29] = pump_rpm.to_bytes(2, "little")

    checksum = sum(packet[:46]) & 0xFFFF
    packet[46:48] = checksum.to_bytes(2, "little")
    return bytes(packet)


def response_summary(response: bytes) -> str:
    if not response:
        return "<no response>"
    return response[:16].hex(" ")


@dataclass(frozen=True)
class InterfaceCandidate:
    guid: str
    path: str


def _extract_guid_strings(value: object) -> list[str]:
    if isinstance(value, (tuple, list)):
        text = " ".join(str(item) for item in value)
    else:
        text = str(value)
    found: list[str] = []
    for match in re.findall(
        r"\{?[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-"
        r"[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\}?",
        text,
    ):
        normalized = "{" + str(uuid.UUID(match.strip("{}"))).upper() + "}"
        if normalized not in found:
            found.append(normalized)
    return found


def _registry_mystique_guids() -> list[str]:
    if os.name != "nt":
        return []
    import winreg

    enum_root = r"SYSTEM\CurrentControlSet\Enum\USB"
    guids: list[str] = []
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, enum_root) as root:
            device_index = 0
            while True:
                try:
                    device_key_name = winreg.EnumKey(root, device_index)
                except OSError:
                    break
                device_index += 1
                if not device_key_name.upper().startswith("VID_3633&PID_0009"):
                    continue
                with winreg.OpenKey(root, device_key_name) as device_key:
                    instance_index = 0
                    while True:
                        try:
                            instance_name = winreg.EnumKey(device_key, instance_index)
                        except OSError:
                            break
                        instance_index += 1
                        instance_path = enum_root + "\\" + device_key_name + "\\" + instance_name
                        for suffix in ("", r"\Device Parameters"):
                            try:
                                with winreg.OpenKey(
                                    winreg.HKEY_LOCAL_MACHINE, instance_path + suffix
                                ) as candidate_key:
                                    for value_name in (
                                        "DeviceInterfaceGUIDs",
                                        "DeviceInterfaceGUID",
                                    ):
                                        try:
                                            value, _ = winreg.QueryValueEx(candidate_key, value_name)
                                        except OSError:
                                            continue
                                        for guid in _extract_guid_strings(value):
                                            if guid not in guids:
                                                guids.append(guid)
                            except OSError:
                                continue
    except OSError:
        return []
    return guids


def _all_registered_interface_guids() -> list[str]:
    """Fallback list used only when MYSTIQUE exposes no registry GUID value."""
    if os.name != "nt":
        return []
    import winreg

    path = r"SYSTEM\CurrentControlSet\Control\DeviceClasses"
    guids: list[str] = []
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, path) as root:
            index = 0
            while True:
                try:
                    name = winreg.EnumKey(root, index)
                except OSError:
                    break
                index += 1
                guids.extend(g for g in _extract_guid_strings(name) if g not in guids)
    except OSError:
        pass
    return guids


class _Guid(ctypes.Structure):
    _fields_ = (
        ("Data1", ctypes.c_uint32),
        ("Data2", ctypes.c_uint16),
        ("Data3", ctypes.c_uint16),
        ("Data4", ctypes.c_ubyte * 8),
    )

    @classmethod
    def parse(cls, text: str) -> "_Guid":
        return cls.from_buffer_copy(uuid.UUID(text.strip("{}")).bytes_le)


class _SpDeviceInterfaceData(ctypes.Structure):
    _fields_ = (
        ("cbSize", ctypes.c_uint32),
        ("InterfaceClassGuid", _Guid),
        ("Flags", ctypes.c_uint32),
        ("Reserved", ctypes.c_void_p),
    )


class _Overlapped(ctypes.Structure):
    _fields_ = (
        ("Internal", ctypes.c_size_t),
        ("InternalHigh", ctypes.c_size_t),
        ("Offset", ctypes.c_uint32),
        ("OffsetHigh", ctypes.c_uint32),
        ("hEvent", ctypes.c_void_p),
    )


class _WinUsbApi:
    DIGCF_PRESENT = 0x00000002
    DIGCF_DEVICEINTERFACE = 0x00000010
    ERROR_NO_MORE_ITEMS = 259
    ERROR_INSUFFICIENT_BUFFER = 122
    ERROR_IO_PENDING = 997
    ERROR_IO_INCOMPLETE = 996
    WAIT_OBJECT_0 = 0
    WAIT_TIMEOUT = 258
    GENERIC_READ = 0x80000000
    GENERIC_WRITE = 0x40000000
    FILE_SHARE_READ = 0x00000001
    FILE_SHARE_WRITE = 0x00000002
    OPEN_EXISTING = 3
    FILE_ATTRIBUTE_NORMAL = 0x00000080
    FILE_FLAG_OVERLAPPED = 0x40000000
    INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value
    PIPE_TRANSFER_TIMEOUT = 3

    def __init__(self) -> None:
        if os.name != "nt":
            raise MystiqueUsbError("The direct MYSTIQUE test is available only on Windows")

        self.setupapi = ctypes.WinDLL("setupapi", use_last_error=True)
        self.kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        self.winusb = ctypes.WinDLL("winusb", use_last_error=True)

        self.setupapi.SetupDiGetClassDevsW.argtypes = (
            ctypes.POINTER(_Guid),
            ctypes.c_wchar_p,
            ctypes.c_void_p,
            ctypes.c_uint32,
        )
        self.setupapi.SetupDiGetClassDevsW.restype = ctypes.c_void_p
        self.setupapi.SetupDiEnumDeviceInterfaces.argtypes = (
            ctypes.c_void_p,
            ctypes.c_void_p,
            ctypes.POINTER(_Guid),
            ctypes.c_uint32,
            ctypes.POINTER(_SpDeviceInterfaceData),
        )
        self.setupapi.SetupDiEnumDeviceInterfaces.restype = ctypes.c_int
        self.setupapi.SetupDiGetDeviceInterfaceDetailW.argtypes = (
            ctypes.c_void_p,
            ctypes.POINTER(_SpDeviceInterfaceData),
            ctypes.c_void_p,
            ctypes.c_uint32,
            ctypes.POINTER(ctypes.c_uint32),
            ctypes.c_void_p,
        )
        self.setupapi.SetupDiGetDeviceInterfaceDetailW.restype = ctypes.c_int
        self.setupapi.SetupDiDestroyDeviceInfoList.argtypes = (ctypes.c_void_p,)
        self.setupapi.SetupDiDestroyDeviceInfoList.restype = ctypes.c_int

        self.kernel32.CreateFileW.argtypes = (
            ctypes.c_wchar_p,
            ctypes.c_uint32,
            ctypes.c_uint32,
            ctypes.c_void_p,
            ctypes.c_uint32,
            ctypes.c_uint32,
            ctypes.c_void_p,
        )
        self.kernel32.CreateFileW.restype = ctypes.c_void_p
        self.kernel32.CloseHandle.argtypes = (ctypes.c_void_p,)
        self.kernel32.CloseHandle.restype = ctypes.c_int
        self.kernel32.CreateEventW.argtypes = (
            ctypes.c_void_p,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_wchar_p,
        )
        self.kernel32.CreateEventW.restype = ctypes.c_void_p
        self.kernel32.WaitForSingleObject.argtypes = (ctypes.c_void_p, ctypes.c_uint32)
        self.kernel32.WaitForSingleObject.restype = ctypes.c_uint32
        self.kernel32.GetOverlappedResult.argtypes = (
            ctypes.c_void_p,
            ctypes.POINTER(_Overlapped),
            ctypes.POINTER(ctypes.c_uint32),
            ctypes.c_int,
        )
        self.kernel32.GetOverlappedResult.restype = ctypes.c_int
        self.kernel32.CancelIoEx.argtypes = (
            ctypes.c_void_p,
            ctypes.POINTER(_Overlapped),
        )
        self.kernel32.CancelIoEx.restype = ctypes.c_int

        self.winusb.WinUsb_Initialize.argtypes = (
            ctypes.c_void_p,
            ctypes.POINTER(ctypes.c_void_p),
        )
        self.winusb.WinUsb_Initialize.restype = ctypes.c_int
        self.winusb.WinUsb_Free.argtypes = (ctypes.c_void_p,)
        self.winusb.WinUsb_Free.restype = ctypes.c_int
        self.winusb.WinUsb_ReadPipe.argtypes = (
            ctypes.c_void_p,
            ctypes.c_ubyte,
            ctypes.POINTER(ctypes.c_ubyte),
            ctypes.c_uint32,
            ctypes.c_void_p,
            ctypes.POINTER(_Overlapped),
        )
        self.winusb.WinUsb_ReadPipe.restype = ctypes.c_int
        self.winusb.WinUsb_WritePipe.argtypes = self.winusb.WinUsb_ReadPipe.argtypes
        self.winusb.WinUsb_WritePipe.restype = ctypes.c_int
        self.winusb.WinUsb_SetPipePolicy.argtypes = (
            ctypes.c_void_p,
            ctypes.c_ubyte,
            ctypes.c_uint32,
            ctypes.c_uint32,
            ctypes.c_void_p,
        )
        self.winusb.WinUsb_SetPipePolicy.restype = ctypes.c_int
        self.winusb.WinUsb_AbortPipe.argtypes = (ctypes.c_void_p, ctypes.c_ubyte)
        self.winusb.WinUsb_AbortPipe.restype = ctypes.c_int
        self.winusb.WinUsb_FlushPipe.argtypes = (ctypes.c_void_p, ctypes.c_ubyte)
        self.winusb.WinUsb_FlushPipe.restype = ctypes.c_int
        self.winusb.WinUsb_ResetPipe.argtypes = (ctypes.c_void_p, ctypes.c_ubyte)
        self.winusb.WinUsb_ResetPipe.restype = ctypes.c_int

    @staticmethod
    def _win_error(prefix: str) -> MystiqueUsbError:
        code = ctypes.get_last_error()
        return MystiqueUsbError(f"{prefix}: {ctypes.WinError(code)}")

    def enumerate_paths(self, guid_text: str) -> list[str]:
        guid = _Guid.parse(guid_text)
        handle = self.setupapi.SetupDiGetClassDevsW(
            ctypes.byref(guid),
            None,
            None,
            self.DIGCF_PRESENT | self.DIGCF_DEVICEINTERFACE,
        )
        if handle == self.INVALID_HANDLE_VALUE:
            return []

        paths: list[str] = []
        try:
            index = 0
            while True:
                interface_data = _SpDeviceInterfaceData()
                interface_data.cbSize = ctypes.sizeof(interface_data)
                ok = self.setupapi.SetupDiEnumDeviceInterfaces(
                    handle,
                    None,
                    ctypes.byref(guid),
                    index,
                    ctypes.byref(interface_data),
                )
                if not ok:
                    if ctypes.get_last_error() == self.ERROR_NO_MORE_ITEMS:
                        break
                    break
                index += 1

                required = ctypes.c_uint32()
                self.setupapi.SetupDiGetDeviceInterfaceDetailW(
                    handle,
                    ctypes.byref(interface_data),
                    None,
                    0,
                    ctypes.byref(required),
                    None,
                )
                if required.value == 0:
                    continue
                detail = ctypes.create_string_buffer(required.value)
                ctypes.c_uint32.from_buffer(detail).value = 8 if ctypes.sizeof(ctypes.c_void_p) == 8 else 6
                ok = self.setupapi.SetupDiGetDeviceInterfaceDetailW(
                    handle,
                    ctypes.byref(interface_data),
                    detail,
                    required.value,
                    ctypes.byref(required),
                    None,
                )
                if not ok:
                    continue
                path = ctypes.wstring_at(ctypes.addressof(detail) + 4)
                paths.append(path)
        finally:
            self.setupapi.SetupDiDestroyDeviceInfoList(handle)
        return paths

    def create_file(self, path: str) -> ctypes.c_void_p:
        handle = self.kernel32.CreateFileW(
            path,
            self.GENERIC_READ | self.GENERIC_WRITE,
            self.FILE_SHARE_READ | self.FILE_SHARE_WRITE,
            None,
            self.OPEN_EXISTING,
            self.FILE_ATTRIBUTE_NORMAL | self.FILE_FLAG_OVERLAPPED,
            None,
        )
        if handle == self.INVALID_HANDLE_VALUE:
            raise self._win_error("CreateFile(MYSTIQUE) failed")
        return handle

    def initialize(self, device_handle: ctypes.c_void_p) -> ctypes.c_void_p:
        interface_handle = ctypes.c_void_p()
        if not self.winusb.WinUsb_Initialize(device_handle, ctypes.byref(interface_handle)):
            raise self._win_error("WinUsb_Initialize failed")
        return interface_handle

    def close(self, device_handle: object, interface_handle: object) -> None:
        if interface_handle:
            self.winusb.WinUsb_Free(interface_handle)
        if device_handle and device_handle != self.INVALID_HANDLE_VALUE:
            self.kernel32.CloseHandle(device_handle)

    def set_timeout(self, interface_handle: object, pipe_id: int, milliseconds: int) -> None:
        value = ctypes.c_uint32(milliseconds)
        self.winusb.WinUsb_SetPipePolicy(
            interface_handle,
            pipe_id,
            self.PIPE_TRANSFER_TIMEOUT,
            ctypes.sizeof(value),
            ctypes.byref(value),
        )

    def reset_pipe(self, interface_handle: object, pipe_id: int) -> None:
        self.winusb.WinUsb_AbortPipe(interface_handle, pipe_id)
        if pipe_id & 0x80:
            self.winusb.WinUsb_FlushPipe(interface_handle, pipe_id)
        self.winusb.WinUsb_ResetPipe(interface_handle, pipe_id)

    def _finish_overlapped(
        self,
        *,
        started: bool,
        device_handle: object,
        overlapped: _Overlapped,
        timeout_ms: int,
        operation: str,
    ) -> int:
        if not started and ctypes.get_last_error() != self.ERROR_IO_PENDING:
            raise self._win_error(f"{operation} failed")

        wait = self.kernel32.WaitForSingleObject(overlapped.hEvent, timeout_ms)
        if wait == self.WAIT_TIMEOUT:
            self.kernel32.CancelIoEx(device_handle, ctypes.byref(overlapped))
            # Keep the OVERLAPPED structure, event, and transfer buffer alive
            # until Windows has completed the cancellation.
            cancelled = ctypes.c_uint32()
            self.kernel32.GetOverlappedResult(
                device_handle,
                ctypes.byref(overlapped),
                ctypes.byref(cancelled),
                True,
            )
            raise MystiqueUsbError(f"{operation} timed out after {timeout_ms} ms")
        if wait != self.WAIT_OBJECT_0:
            raise self._win_error(f"{operation} wait failed")

        transferred = ctypes.c_uint32()
        if not self.kernel32.GetOverlappedResult(
            device_handle,
            ctypes.byref(overlapped),
            ctypes.byref(transferred),
            False,
        ):
            raise self._win_error(f"{operation} completion failed")
        return transferred.value

    def write(
        self,
        device_handle: object,
        interface_handle: object,
        pipe_id: int,
        data: bytes,
        timeout_ms: int,
    ) -> int:
        event = self.kernel32.CreateEventW(None, True, False, None)
        if not event:
            raise self._win_error("CreateEvent for WinUSB write failed")
        try:
            overlapped = _Overlapped()
            overlapped.hEvent = event
            buffer = (ctypes.c_ubyte * len(data)).from_buffer_copy(data)
            started = bool(
                self.winusb.WinUsb_WritePipe(
                    interface_handle,
                    pipe_id,
                    buffer,
                    len(data),
                    None,
                    ctypes.byref(overlapped),
                )
            )
            return self._finish_overlapped(
                started=started,
                device_handle=device_handle,
                overlapped=overlapped,
                timeout_ms=timeout_ms,
                operation=f"WinUSB write pipe 0x{pipe_id:02X}",
            )
        finally:
            self.kernel32.CloseHandle(event)

    def read(
        self,
        device_handle: object,
        interface_handle: object,
        pipe_id: int,
        length: int,
        timeout_ms: int,
    ) -> bytes:
        event = self.kernel32.CreateEventW(None, True, False, None)
        if not event:
            raise self._win_error("CreateEvent for WinUSB read failed")
        try:
            overlapped = _Overlapped()
            overlapped.hEvent = event
            buffer = (ctypes.c_ubyte * length)()
            started = bool(
                self.winusb.WinUsb_ReadPipe(
                    interface_handle,
                    pipe_id,
                    buffer,
                    length,
                    None,
                    ctypes.byref(overlapped),
                )
            )
            transferred = self._finish_overlapped(
                started=started,
                device_handle=device_handle,
                overlapped=overlapped,
                timeout_ms=timeout_ms,
                operation=f"WinUSB read pipe 0x{pipe_id:02X}",
            )
            return bytes(buffer[:transferred])
        finally:
            self.kernel32.CloseHandle(event)


def discover_mystique_interfaces(api: _WinUsbApi | None = None) -> list[InterfaceCandidate]:
    if os.name != "nt":
        return []
    api = api or _WinUsbApi()
    preferred = _registry_mystique_guids()
    fallback = [
        MYSTIQUE_WINUSB_INTERFACE_GUID,  # observed on the target MYSTIQUE unit
        "{88BAE032-5A81-49F0-BC3D-A4FF138216D6}",  # USBDevice setup class
        "{A5DCBF10-6530-11D2-901F-00C04FB951ED}",  # generic USB interface
    ]
    guid_list = preferred + [guid for guid in fallback if guid not in preferred]

    candidates: list[InterfaceCandidate] = []
    for guid in guid_list:
        for path in api.enumerate_paths(guid):
            lowered = path.lower()
            if "vid_3633" in lowered and "pid_0009" in lowered:
                candidate = InterfaceCandidate(guid=guid, path=path)
                if candidate not in candidates:
                    candidates.append(candidate)

    if candidates:
        return candidates

    # Some compatible-ID WinUSB installations do not expose the GUID value in
    # the instance key. Scan registered interface classes only as a fallback.
    for guid in _all_registered_interface_guids():
        if guid in guid_list:
            continue
        for path in api.enumerate_paths(guid):
            lowered = path.lower()
            if "vid_3633" in lowered and "pid_0009" in lowered:
                candidate = InterfaceCandidate(guid=guid, path=path)
                if candidate not in candidates:
                    candidates.append(candidate)
    return candidates


class MystiqueDevice:
    def __init__(self, timeout_ms: int = 1200) -> None:
        self.timeout_ms = timeout_ms
        self.api = _WinUsbApi()
        self.device_handle: object = None
        self.interface_handle: object = None
        self.candidate: InterfaceCandidate | None = None

    def __enter__(self) -> "MystiqueDevice":
        candidates = discover_mystique_interfaces(self.api)
        if not candidates:
            raise MystiqueUsbError(
                "No WinUSB interface path was found for VID_3633/PID_0009. "
                "Run 22-Probe-MYSTIQUE-USB.cmd and collect v0.3.7 diagnostics."
            )

        failures: list[str] = []
        for candidate in candidates:
            device_handle: object = None
            interface_handle: object = None
            try:
                device_handle = self.api.create_file(candidate.path)
                interface_handle = self.api.initialize(device_handle)
                self.device_handle = device_handle
                self.interface_handle = interface_handle
                self.candidate = candidate
                for pipe in (0x01, 0x81, 0x02, 0x82):
                    self.api.set_timeout(interface_handle, pipe, self.timeout_ms)
                return self
            except Exception as exc:
                failures.append(f"{candidate.guid}: {exc}")
                self.api.close(device_handle, interface_handle)

        joined = "; ".join(failures)
        raise MystiqueUsbError(
            "MYSTIQUE was discovered but could not be opened through WinUSB. "
            "Make sure DeepCool.exe and its services are stopped. " + joined
        )

    def __exit__(self, exc_type, exc, traceback) -> None:
        self.api.close(self.device_handle, self.interface_handle)
        self.device_handle = None
        self.interface_handle = None

    def recover_pipes(self) -> None:
        for pipe in (0x01, 0x81, 0x02, 0x82):
            self.api.reset_pipe(self.interface_handle, pipe)

    def exchange(
        self,
        *,
        out_pipe: int,
        in_pipe: int,
        packet: bytes,
        response_required: bool = False,
    ) -> bytes:
        written = self.api.write(
            self.device_handle,
            self.interface_handle,
            out_pipe,
            packet,
            self.timeout_ms,
        )
        if written != len(packet):
            raise MystiqueUsbError(
                f"Short WinUSB write on pipe 0x{out_pipe:02X}: {written}/{len(packet)}"
            )
        try:
            return self.api.read(
                self.device_handle,
                self.interface_handle,
                in_pipe,
                64,
                self.timeout_ms,
            )
        except MystiqueUsbError:
            self.api.reset_pipe(self.interface_handle, in_pipe)
            if response_required:
                raise
            return b""

    def read_machine_info_status(self) -> bytes:
        """Query live display status on the documented data endpoint pair."""
        return self.exchange(
            out_pipe=0x02,
            in_pipe=0x82,
            packet=build_packet(0x10),
        )

    def initialize_machine_info(self, rotation_degrees: int) -> bytes:
        config_payload = build_config_payload(rotation_degrees)
        for index, (command, payload) in enumerate(INIT_COMMANDS, start=1):
            if command == 0x02:
                payload = config_payload
            response = self.exchange(
                out_pipe=0x01,
                in_pipe=0x81,
                packet=build_packet(command, payload),
            )
            print(
                f"  init {index:02d}/{len(INIT_COMMANDS)} cmd=0x{command:02X} "
                f"response={response_summary(response)}"
            )
            if command in (0x12, 0x02, 0x06, 0x0A):
                time.sleep(0.01)
        time.sleep(0.10)
        return self.read_machine_info_status()

    def update_display(self, packet: bytes) -> None:
        self.exchange(
            out_pipe=0x02,
            in_pipe=0x82,
            packet=build_packet(0x10),
        )
        self.exchange(out_pipe=0x02, in_pipe=0x82, packet=packet)


def run_probe() -> int:
    print("SBMD MYSTIQUE WinUSB probe v0.3.9 (read-only)")
    print(f"Target: VID={VID:04X} PID={PID:04X}")
    if os.name != "nt":
        print("ERROR: This probe must be run on Windows.")
        return 2
    registry_guids = _registry_mystique_guids()
    print("Registry interface GUIDs:")
    if registry_guids:
        for guid in registry_guids:
            print(f"  {guid}")
    else:
        print("  <none; fallback interface-class scan will be used>")
    try:
        candidates = discover_mystique_interfaces()
    except Exception as exc:
        print(f"ERROR: Interface discovery failed: {exc}")
        return 2
    print("MYSTIQUE interface paths:")
    if not candidates:
        print("  <none>")
        print("No USB handle was opened and no command was sent.")
        return 2
    for candidate in candidates:
        print(f"  GUID={candidate.guid}")
        print(f"  PATH={candidate.path}")
    print("No USB handle was opened and no command was sent.")
    return 0


def _telemetry_test_pattern(second: int) -> tuple[bytes, str]:
    cpu_temp = 40 + (second % 10)
    cpu_usage = (second * 13) % 101
    gpu_temp = 32 + (second % 8)
    ram_usage = 35 + (second % 6)
    cpu_mhz = 5000 + (second % 6) * 100
    packet = build_display_packet(
        cpu_temp=cpu_temp,
        cpu_usage=cpu_usage,
        gpu_temp=gpu_temp,
        ram_usage=ram_usage,
        cpu_mhz=cpu_mhz,
    )
    description = (
        f"CPU={cpu_temp}C/{cpu_usage}% GPU={gpu_temp}C "
        f"RAM={ram_usage}% CPUCLK={cpu_mhz}MHz"
    )
    return packet, description


def _fan_pump_field_map_pattern(second: int) -> tuple[bytes, str]:
    """Vary the two candidate RPM fields independently in three clear phases."""
    phase = second % 30
    if phase < 10:
        fan_rpm = 1100 + phase * 25
        pump_rpm = 3333
        phase_name = "A varies / B fixed"
    elif phase < 20:
        fan_rpm = 1444
        pump_rpm = 3000 + (phase - 10) * 50
        phase_name = "A fixed / B varies"
    else:
        fan_rpm = 1200 + (phase - 20) * 25
        pump_rpm = 3200 + (phase - 20) * 50
        phase_name = "A and B vary"

    packet = build_display_packet(
        cpu_temp=42,
        cpu_usage=17,
        gpu_temp=33,
        ram_usage=44,
        cpu_mhz=5400,
        fan_rpm=fan_rpm,
        pump_rpm=pump_rpm,
    )
    description = (
        f"field-A(bytes24-25)={fan_rpm} "
        f"field-B(bytes27-28)={pump_rpm} [{phase_name}]"
    )
    return packet, description


def _test_pattern(second: int, pattern: str = "telemetry") -> tuple[bytes, str]:
    if pattern == "fan-pump-map":
        return _fan_pump_field_map_pattern(second)
    return _telemetry_test_pattern(second)


def _live_sensor_pattern(source: DeepCoolSensorJsonSource) -> tuple[bytes, str]:
    telemetry = source.read()
    packet = build_display_packet(
        cpu_temp=telemetry.cpu_temp,
        cpu_usage=telemetry.cpu_usage,
        gpu_temp=telemetry.gpu_temp,
        ram_usage=telemetry.ram_usage,
        cpu_mhz=telemetry.cpu_mhz,
        fan_rpm=telemetry.fan_rpm,
        pump_rpm=telemetry.pump_rpm,
        voltage_3v3=telemetry.voltage_3v3,
        voltage_5v=telemetry.voltage_5v,
        voltage_12v=telemetry.voltage_12v,
    )
    description = (
        f"CPU={telemetry.cpu_temp}C/{telemetry.cpu_usage}%/{telemetry.cpu_mhz}MHz "
        f"RAM={telemetry.ram_usage}% GPU={telemetry.gpu_temp}C "
        f"V={telemetry.voltage_3v3:.2f}/{telemetry.voltage_5v:.2f}/"
        f"{telemetry.voltage_12v:.2f} "
        f"FAN={telemetry.fan_rpm} PUMP={telemetry.pump_rpm}RPM "
        f"sensor_age={telemetry.source_age_seconds:.1f}s"
    )
    return packet, description


def run_direct_test(
    seconds: int,
    rotation: str = "preserve",
    *,
    skip_init: bool = False,
    pattern: str = "telemetry",
    sensor_json: Path = Path(r"C:\DeepCool\resources\service\x64\sensor.json"),
    cpu_fan_sensor: str = "Fan6",
    pump_sensor: str = "CPU_OPT",
) -> int:
    if os.name != "nt":
        print("ERROR: The direct test must be run on Windows.")
        return 2
    seconds = max(5, min(120, int(seconds)))
    if pattern not in {"telemetry", "fan-pump-map", "live-sensors"}:
        raise ValueError(f"Unsupported direct-test pattern: {pattern}")
    print("SBMD MYSTIQUE direct WinUSB test v0.3.9")
    if skip_init:
        print(
            "Preserve-layout mode: no configuration or initialization command "
            "will be sent."
        )
    else:
        print("This test sends only the documented init and Machine Info commands.")
    print(f"Update duration: {seconds} seconds")
    if pattern == "fan-pump-map":
        print("Pattern: Fan+Pump 16-bit field map (synthetic display values only)")
    elif pattern == "live-sensors":
        print(f"Pattern: live SensorBridge JSON ({sensor_json})")
        print(f"RPM mapping: CPU FAN={cpu_fan_sensor}; PUMP={pump_sensor}")
    successful_updates = 0
    source = None
    if pattern == "live-sensors":
        source = DeepCoolSensorJsonSource(
            sensor_json,
            cpu_fan_sensor=cpu_fan_sensor,
            pump_sensor=pump_sensor,
        )
        source.prime_cpu_usage()
    try:
        with MystiqueDevice() as device:
            assert device.candidate is not None
            print(f"Opened: {device.candidate.path}")
            device.recover_pipes()
            before_status_raw = device.read_machine_info_status()
            before_status = decode_machine_info_status(before_status_raw)
            print(f"Pre-init status response: {response_summary(before_status_raw)}")
            if skip_init:
                print(
                    "Skipping the 13-command initialization sequence; current rotation, "
                    "layout and RGB flags are left untouched."
                )
            elif rotation == "preserve" and before_status.rotation_degrees is not None:
                selected_rotation = before_status.rotation_degrees
                print(f"Preserving detected rotation: {selected_rotation} degrees")
            elif rotation == "preserve":
                selected_rotation = 0
                print(
                    "The device did not return a documented rotation value; "
                    "using the safe 0-degree fallback."
                )
            else:
                selected_rotation = int(rotation)
                print(f"Requested fixed rotation: {selected_rotation} degrees")
            if not skip_init:
                print("Sending the captured MYSTIQUE initialization sequence...")
                status = device.initialize_machine_info(selected_rotation)
                print(f"Machine Info status response: {response_summary(status)}")
                decoded_status = decode_machine_info_status(status)
                if decoded_status.valid:
                    print(
                        f"Reported rotation: {decoded_status.rotation_degrees} degrees; "
                        f"mode byte: 0x{decoded_status.mode:02X}"
                    )
                else:
                    print(
                        "Status ACK uses an undocumented firmware variant; "
                        "display updates will be verified by their own transfers."
                    )

            start = time.monotonic()
            for second in range(seconds):
                if source is not None:
                    packet, description = _live_sensor_pattern(source)
                else:
                    packet, description = _test_pattern(second, pattern)
                try:
                    device.update_display(packet)
                    successful_updates += 1
                    print(f"  update {second + 1:02d}/{seconds}: {description}")
                except MystiqueUsbError as exc:
                    print(f"  update {second + 1:02d}/{seconds}: ERROR {exc}")
                    device.recover_pipes()
                deadline = start + second + 1
                remaining = deadline - time.monotonic()
                if remaining > 0:
                    time.sleep(remaining)
    except Exception as exc:
        print(f"ERROR: {exc}")
        return 2

    print(f"Completed: {successful_updates}/{seconds} display updates were sent.")
    return 0 if successful_updates == seconds else 2


def build_argument_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="DeepCool MYSTIQUE WinUSB diagnostic")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--probe", action="store_true", help="read-only interface discovery")
    mode.add_argument("--direct-test", action="store_true", help="send a limited test pattern")
    parser.add_argument("--seconds", type=int, default=30, help="direct-test duration (5-120)")
    parser.add_argument(
        "--rotation",
        choices=("preserve", "0", "90", "180", "270"),
        default="preserve",
        help="fixed display rotation in degrees, or preserve when status reports it",
    )
    parser.add_argument(
        "--skip-init",
        action="store_true",
        help="preserve the current layout/rotation/RGB flags and send only display updates",
    )
    parser.add_argument(
        "--pattern",
        choices=("telemetry", "fan-pump-map", "live-sensors"),
        default="telemetry",
        help="display-value pattern used by the direct test",
    )
    parser.add_argument(
        "--sensor-json",
        type=Path,
        default=Path(r"C:\DeepCool\resources\service\x64\sensor.json"),
        help="SensorBridge sensor.json path used by the live-sensors pattern",
    )
    parser.add_argument("--cpu-fan-sensor", default="Fan6")
    parser.add_argument("--pump-sensor", default="CPU_OPT")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_argument_parser().parse_args(argv)
    if args.probe:
        return run_probe()
    return run_direct_test(
        args.seconds,
        args.rotation,
        skip_init=args.skip_init,
        pattern=args.pattern,
        sensor_json=args.sensor_json,
        cpu_fan_sensor=args.cpu_fan_sensor,
        pump_sensor=args.pump_sensor,
    )


if __name__ == "__main__":
    raise SystemExit(main())
