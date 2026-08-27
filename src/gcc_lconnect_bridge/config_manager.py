from __future__ import annotations

import json
import re
import shutil
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .lconnect_api import EffectMapping, FanGroup, normalize_effect_mappings


SOURCE_MODES = (
    "static",
    "pulse",
    "flash",
    "double_flash",
    "cycle",
    "rainbow",
    "off",
)
MAC_PATTERN = re.compile(r"^(?:[0-9a-fA-F]{2}:){5}[0-9a-fA-F]{2}$")


@dataclass(slots=True)
class StartupItem:
    id: str
    name: str
    kind: str
    enabled: bool
    path: str
    process_names: tuple[str, ...]
    settle_seconds: int


@dataclass(slots=True)
class GroupLightingProfile:
    """One per-MAC Parallel profile, including the SLV3 physical LED zones."""

    zone_mode: str
    entire: dict[str, EffectMapping]
    inner: dict[str, EffectMapping]
    outer: dict[str, EffectMapping]


STARTUP_PRESETS: dict[str, dict[str, object]] = {
    "lconnect": {"name": "L-Connect 3", "kind": "lconnect", "path": r"C:\Program Files\Lian-Li\L-Connect 3\L-Connect 3.exe", "process_names": ["L-Connect 3"], "settle_seconds": 0},
    "gcc": {"name": "Gigabyte Control Center", "kind": "gcc", "path": r"C:\Program Files\GIGABYTE\Control Center\GCC.exe", "process_names": ["GCC"], "settle_seconds": 12},
    "icue": {"name": "Corsair iCUE", "kind": "app", "path": r"C:\Program Files\Corsair\Corsair iCUE5 Software\iCUE.exe", "process_names": ["iCUE"], "settle_seconds": 20},
    "deepcool": {"name": "DeepCool", "kind": "deepcool", "path": r"C:\DeepCool\DeepCool.exe", "process_names": ["DeepCool"], "settle_seconds": 15},
    "armoury_crate": {"name": "ASUS Armoury Crate", "kind": "app", "path": "", "process_names": ["ArmouryCrate", "ArmouryCrate.UserSessionHelper"], "settle_seconds": 15},
    "razer_synapse": {"name": "Razer Synapse", "kind": "app", "path": "", "process_names": ["RazerAppEngine", "Razer Synapse 3"], "settle_seconds": 15},
    "razer_cortex": {"name": "Razer Cortex", "kind": "app", "path": "", "process_names": ["CortexLauncher", "RazerCortex"], "settle_seconds": 10},
    "msi_center": {"name": "MSI Center", "kind": "app", "path": "", "process_names": ["DCv2", "MSI.CentralServer"], "settle_seconds": 15},
    "asrock_polychrome": {"name": "ASRock Polychrome RGB", "kind": "app", "path": "", "process_names": ["AsrPolychromeRGB"], "settle_seconds": 15},
    "logitech_ghub": {"name": "Logitech G HUB", "kind": "app", "path": "", "process_names": ["lghub"], "settle_seconds": 10},
    "steelseries_gg": {"name": "SteelSeries GG", "kind": "app", "path": "", "process_names": ["SteelSeriesGG"], "settle_seconds": 10},
    "nzxt_cam": {"name": "NZXT CAM", "kind": "app", "path": "", "process_names": ["NZXT CAM"], "settle_seconds": 15},
    "signalrgb": {"name": "SignalRGB", "kind": "app", "path": "", "process_names": ["SignalRgb"], "settle_seconds": 15},
    "openrgb": {"name": "OpenRGB", "kind": "app", "path": "", "process_names": ["OpenRGB"], "settle_seconds": 10},
    "bridge": {"name": "SBMD RGB Bridge", "kind": "bridge", "path": "", "process_names": [], "settle_seconds": 0},
}


def ensure_runtime_json(path: Path) -> bool:
    """Create a private runtime JSON file from its tracked example once.

    Public clones keep machine-specific MAC addresses and executable paths out
    of Git.  The first UI, bridge, or startup run creates ``config.json`` from
    ``config.example.json`` (and likewise for ``startup-config.json``).
    """
    if path.exists():
        return False
    example_path = path.with_name(f"{path.stem}.example{path.suffix}")
    if not example_path.is_file():
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(example_path, path)
    return True


def read_json(path: Path, default: Mapping[str, Any] | None = None) -> dict[str, Any]:
    ensure_runtime_json(path)
    try:
        value = json.loads(path.read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        return dict(default or {})
    except (OSError, json.JSONDecodeError) as exc:
        raise RuntimeError(f"Unable to read {path}: {exc}") from exc
    if not isinstance(value, dict):
        raise RuntimeError(f"{path.name} must contain a JSON object")
    return value


def write_json(path: Path, value: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(
        json.dumps(value, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)


def effect_mappings_to_json(
    mappings: Mapping[str, EffectMapping],
) -> dict[str, dict[str, object]]:
    encoded: dict[str, dict[str, object]] = {}
    for source_mode in SOURCE_MODES:
        item: dict[str, object] = {
            "effect": mappings[source_mode].effect,
            "colors": list(mappings[source_mode].colors),
        }
        if mappings[source_mode].direction is not None:
            item["direction"] = mappings[source_mode].direction
        encoded[source_mode] = item
    return encoded


def bridge_effect_mappings(data: Mapping[str, Any]) -> dict[str, EffectMapping]:
    legacy_cycle = str(data.get("cycle_effect", "rainbow_morph")).strip().casefold()
    return normalize_effect_mappings(
        data.get("effect_mappings"),
        legacy_cycle_effect=legacy_cycle,
        application_mode=str(data.get("lighting_mode", "merged")).strip().casefold(),
    )


def _default_zone_mappings(scope: str) -> dict[str, EffectMapping]:
    return normalize_effect_mappings(
        None,
        application_mode="parallel",
        group_scope=scope,
    )


def group_lighting_profiles_from_config(
    data: Mapping[str, Any],
) -> dict[str, GroupLightingProfile]:
    """Load v0.7 zone profiles and migrate the v0.6 whole-fan schema.

    The old ``group_effect_mappings`` object represented only Scope=All.  It
    becomes an ``entire`` profile automatically; inner/outer are initialized
    with safe defaults and remain unused until zone_mode is changed to split.
    """
    raw_profiles = data.get("group_lighting_profiles")
    legacy = False
    if raw_profiles in (None, {}):
        raw_profiles = data.get("group_effect_mappings", {})
        legacy = bool(raw_profiles)
    if raw_profiles in (None, {}):
        return {}
    if not isinstance(raw_profiles, Mapping):
        key = "group_effect_mappings" if legacy else "group_lighting_profiles"
        raise RuntimeError(f"{key} must be a JSON object")

    profiles: dict[str, GroupLightingProfile] = {}
    for raw_mac, raw_profile in raw_profiles.items():
        mac = str(raw_mac).strip().casefold()
        if not MAC_PATTERN.fullmatch(mac):
            raise RuntimeError(
                f"Group lighting profiles contain an invalid MAC address: {raw_mac!r}"
            )
        if not isinstance(raw_profile, Mapping):
            raise RuntimeError(f"Group lighting profile {mac} must be a JSON object")
        try:
            if legacy:
                zone_mode = "entire"
                entire_raw = raw_profile
                inner_raw = None
                outer_raw = None
            else:
                zone_mode = str(raw_profile.get("zone_mode", "entire")).strip().casefold()
                if zone_mode not in {"entire", "inner", "outer", "split"}:
                    raise RuntimeError(
                        "zone_mode must be 'entire', 'inner', 'outer' or 'split'"
                    )
                entire_raw = raw_profile.get("entire")
                inner_raw = raw_profile.get("inner")
                outer_raw = raw_profile.get("outer")
                for name, raw_zone in (
                    ("entire", entire_raw),
                    ("inner", inner_raw),
                    ("outer", outer_raw),
                ):
                    if raw_zone is not None and not isinstance(raw_zone, Mapping):
                        raise RuntimeError(f"{name} zone must be a JSON object")

            profiles[mac] = GroupLightingProfile(
                zone_mode=zone_mode,
                entire=normalize_effect_mappings(
                    entire_raw,
                    application_mode="parallel",
                    group_scope="entire",
                ) if entire_raw is not None else _default_zone_mappings("entire"),
                inner=normalize_effect_mappings(
                    inner_raw,
                    application_mode="parallel",
                    group_scope="inner",
                ) if inner_raw is not None else _default_zone_mappings("inner"),
                outer=normalize_effect_mappings(
                    outer_raw,
                    application_mode="parallel",
                    group_scope="outer",
                ) if outer_raw is not None else _default_zone_mappings("outer"),
            )
        except Exception as exc:
            raise RuntimeError(
                f"Invalid RGB profile for L-Wireless group {mac}: {exc}"
            ) from exc
    return profiles


def group_lighting_profiles_to_json(
    profiles: Mapping[str, GroupLightingProfile],
) -> dict[str, dict[str, object]]:
    return {
        mac.casefold(): {
            "zone_mode": profile.zone_mode,
            "entire": effect_mappings_to_json(profile.entire),
            "inner": effect_mappings_to_json(profile.inner),
            "outer": effect_mappings_to_json(profile.outer),
        }
        for mac, profile in profiles.items()
    }


def group_effect_mappings_from_config(
    data: Mapping[str, Any],
) -> dict[str, dict[str, EffectMapping]]:
    """Compatibility view of the complete-fan portion of group profiles."""
    return {
        mac: profile.entire
        for mac, profile in group_lighting_profiles_from_config(data).items()
    }


def group_effect_mappings_to_json(
    profiles: Mapping[str, Mapping[str, EffectMapping]],
) -> dict[str, dict[str, dict[str, object]]]:
    """Encode the legacy v0.6 whole-fan shape for external callers."""
    return {
        mac.casefold(): effect_mappings_to_json(mappings)
        for mac, mappings in profiles.items()
    }


def _startup_item_from_mapping(item: Mapping[str, Any], index: int) -> StartupItem:
    item_id = re.sub(r"[^a-z0-9_-]+", "_", str(item.get("id", "")).casefold()).strip("_")
    if not item_id:
        item_id = f"app_{index}"
    kind = str(item.get("kind", "app")).strip().casefold()
    if kind not in {"app", "lconnect", "gcc", "deepcool", "bridge"}:
        raise RuntimeError(f"Startup item {index} has an unsupported kind: {kind!r}")
    name = str(item.get("name", "")).strip() or item_id
    process_names_raw = item.get("process_names", [])
    if not isinstance(process_names_raw, (list, tuple)):
        raise RuntimeError(f"Startup item {name!r} process_names must be a list")
    process_names = tuple(str(value).strip() for value in process_names_raw if str(value).strip())
    settle = int(item.get("settle_seconds", 0))
    if not 0 <= settle <= 600:
        raise RuntimeError(f"Startup item {name!r} settle_seconds must be between 0 and 600")
    path = str(item.get("path", "")).strip()
    if kind != "bridge" and not process_names and path:
        filename = re.split(r"[\\/]", path)[-1]
        process_names = (re.sub(r"(?i)\.exe$", "", filename),)
    if kind != "bridge" and not path:
        # Empty preset paths are allowed so the user can add a known app and
        # browse to a vendor-specific installation location before enabling it.
        if bool(item.get("enabled", True)):
            raise RuntimeError(f"Startup item {name!r} needs an executable path")
    return StartupItem(
        id=item_id,
        name=name,
        kind=kind,
        enabled=bool(item.get("enabled", True)),
        path=path,
        process_names=process_names,
        settle_seconds=settle,
    )


def startup_pipeline_from_config(data: Mapping[str, Any]) -> list[StartupItem]:
    raw_pipeline = data.get("startup_pipeline")
    if isinstance(raw_pipeline, list):
        result = [
            _startup_item_from_mapping(item, index)
            for index, item in enumerate(raw_pipeline, start=1)
            if isinstance(item, Mapping)
        ]
        if len({item.id for item in result}) != len(result):
            raise RuntimeError("Startup pipeline item IDs must be unique")
        return result

    enabled = data.get("enabled", {}) if isinstance(data.get("enabled"), Mapping) else {}
    paths = data.get("paths", {}) if isinstance(data.get("paths"), Mapping) else {}
    legacy_order = ("lconnect", "icue", "gcc", "deepcool", "bridge")
    legacy_delays = {
        "lconnect": 0,
        "icue": int(data.get("icue_settle_seconds", 20)),
        "gcc": int(data.get("gcc_settle_seconds", 12)),
        "deepcool": int(data.get("deepcool_settle_seconds", 15)),
        "bridge": 0,
    }
    result: list[StartupItem] = []
    for key in legacy_order:
        preset = dict(STARTUP_PRESETS[key])
        preset.update(
            {
                "id": key,
                "enabled": bool(enabled.get(key, True)),
                "path": "" if key == "bridge" else str(paths.get(key, preset.get("path", ""))),
                "settle_seconds": legacy_delays[key],
            }
        )
        result.append(_startup_item_from_mapping(preset, len(result) + 1))
    return result


def startup_pipeline_to_json(items: Iterable[StartupItem]) -> list[dict[str, object]]:
    return [
        {
            "id": item.id,
            "name": item.name,
            "kind": item.kind,
            "enabled": item.enabled,
            "path": item.path,
            "process_names": list(item.process_names),
            "settle_seconds": item.settle_seconds,
        }
        for item in items
    ]


def fan_groups_from_config(data: Mapping[str, Any]) -> list[FanGroup]:
    groups: list[FanGroup] = []
    for index, item in enumerate(data.get("groups", []), start=1):
        if not isinstance(item, Mapping):
            raise RuntimeError(f"Fan group {index} must be a JSON object")
        mac = str(item.get("mac", "")).strip().casefold()
        if not MAC_PATTERN.fullmatch(mac):
            raise RuntimeError(f"Fan group {index} has an invalid MAC address: {mac!r}")
        fan_count = int(item.get("fan_count", 0))
        if not 1 <= fan_count <= 4:
            raise RuntimeError(f"Fan group {index} fan_count must be between 1 and 4")
        led_count = int(item.get("led_count", fan_count * 40))
        if not 1 <= led_count <= 512:
            raise RuntimeError(f"Fan group {index} led_count must be between 1 and 512")
        groups.append(
            FanGroup(mac, fan_count, str(item.get("name", "")).strip(), led_count)
        )
    return groups


def fan_groups_to_json(groups: Iterable[FanGroup]) -> list[dict[str, object]]:
    return [
        {
            "name": group.name,
            "mac": group.mac.casefold(),
            "fan_count": group.fan_count,
            "led_count": group.effective_led_count,
        }
        for group in groups
    ]


def _walk_json(value: Any, depth: int = 0) -> Iterable[Mapping[str, Any]]:
    if depth > 12:
        return
    if isinstance(value, Mapping):
        yield value
        for child in value.values():
            yield from _walk_json(child, depth + 1)
    elif isinstance(value, list):
        for child in value:
            yield from _walk_json(child, depth + 1)
    elif isinstance(value, str) and value[:1] in "[{" and len(value) < 4_000_000:
        try:
            decoded = json.loads(value)
        except json.JSONDecodeError:
            return
        yield from _walk_json(decoded, depth + 1)


def _json_from_log_line(line: str) -> Any | None:
    stripped = line.strip()
    decoder = json.JSONDecoder()
    for position, character in enumerate(stripped):
        if character not in "[{":
            continue
        try:
            decoded, _ = decoder.raw_decode(stripped[position:])
            return decoded
        except json.JSONDecodeError:
            continue
    return None


def _group_name(item: Mapping[str, Any], mac: str, fan_count: int) -> str:
    for key in ("GroupName", "DeviceName", "Name", "ProductName"):
        value = str(item.get(key, "")).strip()
        if value:
            return value
    is_lcd = bool(
        item.get("BindLcd")
        or item.get("bindLcd")
        or item.get("IsLcd")
        or item.get("bind_to_master")
        or "lcd" in str(item.get("ProductName", "")).casefold()
    )
    group_number = item.get("LcdGroup") or item.get("Group") or item.get("GroupIndex")
    kind = "LCD" if is_lcd else "Fan"
    suffix = f" {group_number}" if group_number not in (None, "") else ""
    return f"SL Wireless {kind}{suffix} ({fan_count}) [{mac[-5:]}]"


def discover_lwireless_groups(
    log_directory: Path | None = None,
    *,
    max_files: int = 8,
    max_bytes_per_file: int = 8_000_000,
) -> list[FanGroup]:
    directory = log_directory or Path(
        r"C:\ProgramData\Lian-Li\L-Connect 3\logs"
    )
    if not directory.exists():
        raise RuntimeError(f"L-Connect log directory was not found: {directory}")

    files = sorted(
        directory.glob("L-Connect-Service-*.log"),
        key=lambda path: path.stat().st_mtime,
        reverse=True,
    )[:max_files]
    discovered: dict[str, FanGroup] = {}
    for path in reversed(files):
        try:
            with path.open("rb") as stream:
                size = path.stat().st_size
                if size > max_bytes_per_file:
                    stream.seek(size - max_bytes_per_file)
                    stream.readline()
                text = stream.read().decode("utf-8", errors="replace")
        except OSError:
            continue
        for line in text.splitlines():
            decoded = _json_from_log_line(line)
            if decoded is None:
                continue
            for item in _walk_json(decoded):
                mac = str(item.get("MacStr", item.get("mac", ""))).strip().casefold()
                if not MAC_PATTERN.fullmatch(mac):
                    continue
                fan_value = item.get("FanNum", item.get("fan_count", 0))
                try:
                    fan_count = int(fan_value)
                except (TypeError, ValueError):
                    continue
                if not 1 <= fan_count <= 4:
                    continue
                led_value = item.get("LedNum", item.get("led_count", fan_count * 40))
                try:
                    led_count = int(led_value)
                except (TypeError, ValueError):
                    led_count = fan_count * 40
                if not 1 <= led_count <= 512:
                    led_count = fan_count * 40
                discovered[mac] = FanGroup(
                    mac=mac,
                    fan_count=fan_count,
                    name=_group_name(item, mac, fan_count),
                    led_count=led_count,
                )
    if not discovered:
        raise RuntimeError(
            "No SL Wireless groups were found in the recent L-Connect service logs"
        )
    return list(discovered.values())
