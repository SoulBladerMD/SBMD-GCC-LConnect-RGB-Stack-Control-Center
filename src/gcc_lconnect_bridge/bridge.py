from __future__ import annotations

import argparse
import ctypes
import json
import logging
import os
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .config_manager import (
    GroupLightingProfile,
    ensure_runtime_json,
    fan_groups_from_config,
    group_lighting_profiles_from_config,
)
from .gcc_source import GccLightingState, GccStateError, parse_gcc_state
from .lconnect_api import (
    DEFAULT_COLOR_CYCLE_PALETTE,
    EFFECT_CATALOG,
    EffectMapping,
    FanGroup,
    LConnectApi,
    LConnectApiError,
    effect_for_state,
    map_brightness,
    map_speed,
    normalize_effect_mappings,
)
from .model import RgbColor


DEFAULT_GCC_PATH = Path(r"C:\Program Files\GIGABYTE\Control Center\usdata2.xml")

@dataclass(slots=True)
class BridgeConfig:
    gcc_state_path: Path
    lconnect_url: str
    poll_interval: float
    controller_type_id: str | None
    groups: tuple[FanGroup, ...]
    direction: int
    brightness_override: int | None
    speed_override: int | None
    lighting_mode: str = "merged"
    off_behavior: str = "blackout"
    cycle_effect: str = "rainbow_morph"
    effect_mappings: dict[str, EffectMapping] | None = None
    group_lighting_profiles: dict[str, GroupLightingProfile] | None = None


def _optional_int(value: Any) -> int | None:
    return None if value is None else int(value)


def load_config(path: Path) -> BridgeConfig:
    ensure_runtime_json(path)
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError) as exc:
        raise RuntimeError(f"Unable to load {path}: {exc}") from exc

    groups = tuple(fan_groups_from_config(data))
    if not groups:
        raise RuntimeError("config.json contains no L-Wireless fan groups")

    controller = data.get("controller_type_id")
    if controller in (None, "", "auto"):
        controller = None
    cycle_effect = str(data.get("cycle_effect", "rainbow_morph")).strip().casefold()
    if cycle_effect not in {"rainbow_morph", "color_cycle"}:
        raise RuntimeError(
            "config.json cycle_effect must be 'rainbow_morph' or 'color_cycle'"
        )
    lighting_mode = str(data.get("lighting_mode", "merged")).strip().casefold()
    if lighting_mode not in {"merged", "parallel"}:
        raise RuntimeError("config.json lighting_mode must be 'merged' or 'parallel'")
    off_behavior = str(data.get("off_behavior", "blackout")).strip().casefold()
    if off_behavior not in {"blackout", "mapped"}:
        raise RuntimeError("config.json off_behavior must be 'blackout' or 'mapped'")
    try:
        effect_mappings = normalize_effect_mappings(
            data.get("effect_mappings"),
            legacy_cycle_effect=cycle_effect,
            application_mode=lighting_mode,
        )
    except LConnectApiError as exc:
        raise RuntimeError(f"Invalid effect mapping: {exc}") from exc
    group_lighting_profiles = group_lighting_profiles_from_config(data)
    return BridgeConfig(
        gcc_state_path=Path(data.get("gcc_state_path") or DEFAULT_GCC_PATH),
        lconnect_url=str(data.get("lconnect_url", "http://127.0.0.1:11021/")),
        poll_interval=max(0.15, int(data.get("poll_interval_ms", 350)) / 1000.0),
        controller_type_id=controller,
        groups=groups,
        direction=1 if int(data.get("direction", 0)) else 0,
        brightness_override=_optional_int(data.get("brightness_override")),
        speed_override=_optional_int(data.get("speed_override")),
        lighting_mode=lighting_mode,
        off_behavior=off_behavior,
        cycle_effect=cycle_effect,
        effect_mappings=effect_mappings,
        group_lighting_profiles=group_lighting_profiles,
    )


def setup_logging(verbose: bool = False) -> Path:
    root = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "SBMD-GCC-LConnect-Bridge"
    root.mkdir(parents=True, exist_ok=True)
    log_path = root / "bridge.log"
    handlers: list[logging.Handler] = [
        logging.FileHandler(log_path, encoding="utf-8")
    ]
    # pythonw.exe has no stderr.  Keeping a console handler in that case causes
    # logging errors even though the file handler works correctly.
    if sys.stderr is not None:
        handlers.append(logging.StreamHandler())
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        handlers=handlers,
    )
    return log_path


def _discover(api: LConnectApi, configured: str | None) -> tuple[str, str]:
    if configured:
        return configured, "config"
    return api.discover_lwireless_controller()


def _effect_label(
    state: GccLightingState,
    config: BridgeConfig,
    mappings: dict[str, EffectMapping] | None = None,
    group_scope: str = "entire",
) -> str:
    definition, _ = effect_for_state(
        state,
        mappings or config.effect_mappings,
        application_mode=config.lighting_mode,
        group_scope=group_scope,
        off_behavior=config.off_behavior,
    )
    return definition.label


def _speed_value(
    config: BridgeConfig,
    state: GccLightingState,
    mappings: dict[str, EffectMapping] | None = None,
    group_scope: str = "entire",
) -> int:
    definition, _ = effect_for_state(
        state,
        mappings or config.effect_mappings,
        application_mode=config.lighting_mode,
        group_scope=group_scope,
        off_behavior=config.off_behavior,
    )
    if definition.key == "static" and config.speed_override is None:
        return 7
    if config.speed_override is not None:
        return max(3, min(7, int(config.speed_override)))
    return map_speed(state.speed_level)


def _brightness_value(config: BridgeConfig, state: GccLightingState) -> int:
    if state.mode == "off" and config.off_behavior == "blackout":
        return 0
    if config.brightness_override is not None:
        return max(0, min(255, int(config.brightness_override)))
    return map_brightness(state.brightness_level)


def apply_state(
    api: LConnectApi,
    config: BridgeConfig,
    controller_id: str,
    state: GccLightingState,
    groups: tuple[FanGroup, ...] | None = None,
) -> None:
    if state.mode == "unsupported":
        raise GccStateError(
            f"GCC mode {state.mode_code} is not mapped yet; current fan lighting was kept"
        )
    target_groups = config.groups if groups is None else groups
    if config.lighting_mode == "merged":
        api.set_fan_merge_lighting(
            controller_id,
            target_groups,
            state,
            direction=config.direction,
            brightness_override=config.brightness_override,
            speed_override=config.speed_override,
            cycle_effect=config.cycle_effect,
            effect_mappings=config.effect_mappings,
            off_behavior=config.off_behavior,
        )
        route_label = "merged sequence"
        command_count = 1
    else:
        for group in target_groups:
            profile = (config.group_lighting_profiles or {}).get(group.mac.casefold())
            if profile is None:
                routes = (("entire", config.effect_mappings),)
                profile_label = "inherited entire profile"
            elif profile.zone_mode == "split":
                routes = (("inner", profile.inner), ("outer", profile.outer))
                profile_label = "custom split profile"
            elif profile.zone_mode == "inner":
                routes = (("inner", profile.inner),)
                profile_label = "custom inner-only profile"
            elif profile.zone_mode == "outer":
                routes = (("outer", profile.outer),)
                profile_label = "custom outer-only profile"
            else:
                routes = (("entire", profile.entire),)
                profile_label = "custom entire profile"

            for scope, mappings in routes:
                api.set_fan_lighting(
                    controller_id,
                    group,
                    state,
                    scope=scope,
                    direction=config.direction,
                    brightness_override=config.brightness_override,
                    speed_override=config.speed_override,
                    effect_mappings=mappings,
                    off_behavior=config.off_behavior,
                )
                speed_percent = {7: 0, 6: 25, 5: 50, 4: 75, 3: 100}[
                    _speed_value(config, state, mappings, group_scope=scope)
                ]
                brightness_percent = round(_brightness_value(config, state) * 100 / 255)
                logging.info(
                    "Applied native parallel %s zone %s for GCC %s %s, speed=%d%%, "
                    "brightness=%d%% to %s [%s] (RF FanNum=0, LedNum=0, 1 command / %s)",
                    scope,
                    _effect_label(state, config, mappings, group_scope=scope),
                    state.mode,
                    "#000000"
                    if state.mode == "off" and config.off_behavior == "blackout"
                    else state.color.hex,
                    speed_percent,
                    brightness_percent,
                    group.name or group.mac,
                    group.mac,
                    profile_label,
                )
        return
    speed_percent = {7: 0, 6: 25, 5: 50, 4: 75, 3: 100}[
        _speed_value(config, state)
    ]
    brightness_percent = round(_brightness_value(config, state) * 100 / 255)
    logging.info(
        "Applied native %s %s for GCC %s %s, speed=%d%%, brightness=%d%% "
        "to %d L-Wireless groups (%d command%s)",
        route_label,
        _effect_label(state, config),
        state.mode,
        "#000000"
        if state.mode == "off" and config.off_behavior == "blackout"
        else state.color.hex,
        speed_percent,
        brightness_percent,
        len(target_groups),
        command_count,
        "" if command_count == 1 else "s",
    )


def self_test(api: LConnectApi, config: BridgeConfig) -> int:
    print("SBMD GCC -> L-Connect Bridge v0.7.0 beta 1 self-test (read-only)")
    print(f"GCC state file: {config.gcc_state_path}")
    state = parse_gcc_state(config.gcc_state_path)
    print(
        f"GCC: mode={state.mode}({state.mode_code}) color={state.color.hex} "
        f"speed={state.speed_level} brightness={state.brightness_level}"
    )
    controller_id, source = _discover(api, config.controller_type_id)
    print(f"L-Connect API: OK ({config.lconnect_url})")
    print(f"L-Wireless controller: {controller_id} [{source}]")
    print(f"Lighting route: {config.lighting_mode}")
    print(f"GCC OFF behavior: {config.off_behavior}")
    for group in config.groups:
        print(
            f"Group: {group.name or group.mac} / {group.mac} / "
            f"{group.fan_count} fan(s) / {group.effective_led_count} LEDs"
        )
    print("Configured effect mappings:")
    for source_mode, mapping in (config.effect_mappings or {}).items():
        label = EFFECT_CATALOG[mapping.effect].label
        colors = ", ".join(mapping.colors) if mapping.colors else "no color payload"
        print(f"  GCC {source_mode} -> {label} ({colors})")
    if config.group_lighting_profiles:
        print("Custom parallel group profiles:")
        for mac, profile in config.group_lighting_profiles.items():
            print(f"  {mac}: {profile.zone_mode}")
    print("No RGB, LCD, PWM or firmware command was sent.")
    return 0


def _parse_test_color(color_hex: str) -> RgbColor:
    value = color_hex.strip().lstrip("#")
    if len(value) != 6 or any(ch not in "0123456789abcdefABCDEF" for ch in value):
        raise RuntimeError("Test color must be RRGGBB, for example FF0000")
    return RgbColor(int(value[:2], 16), int(value[2:4], 16), int(value[4:], 16))


def _test_state(
    mode: str,
    color_hex: str,
    *,
    speed_level: int = 8,
    brightness_level: int = 8,
) -> GccLightingState:
    if not 0 <= speed_level <= 10:
        raise RuntimeError("Test speed must be between 0 and 10")
    if not 0 <= brightness_level <= 10:
        raise RuntimeError("Test brightness must be between 0 and 10")
    mode_codes = {
        "static": 0,
        "pulse": 1,
        "flash": 4,
        "off": 8,
        "cycle": 9,
        "double_flash": 11,
        "rainbow": 69,
    }
    return GccLightingState(
        mode_code=mode_codes[mode],
        mode=mode,
        color=_parse_test_color(color_hex),
        speed_level=speed_level,
        brightness_level=brightness_level,
    )


def diagnose_parallel_first_group(api: LConnectApi, config: BridgeConfig) -> int:
    """Exercise one individual MAC briefly and restore the known-good merge route."""
    controller_id, source = _discover(api, config.controller_type_id)
    group = config.groups[0]
    test_state = _test_state("static", "0000FF")
    restore_state: GccLightingState
    try:
        restore_state = parse_gcc_state(config.gcc_state_path)
        if restore_state.mode == "unsupported":
            restore_state = _test_state("static", "FF0000")
    except GccStateError:
        restore_state = _test_state("static", "FF0000")

    logging.info("L-Wireless controller=%s (%s)", controller_id, source)
    logging.info(
        "Parallel first-group diagnostic: %s [%s], discovered fans=%d/LEDs=%d, RF FanNum=0/LedNum=0",
        group.name or group.mac,
        group.mac,
        group.fan_count,
        group.effective_led_count,
    )
    print("\nPARALLEL DIAGNOSTIC")
    print(
        f"Target: {group.name or group.mac} [{group.mac}] / "
        f"discovered fans={group.fan_count} / LEDs={group.effective_led_count} / "
        "RF FanNum=0 / LedNum=0"
    )
    print("Only this first group should become BLUE for 10 seconds.")
    print("The known-good Merge route will then restore all configured groups.\n")
    try:
        api.set_fan_lighting(
            controller_id,
            group,
            test_state,
            scope="entire",
            effect_mappings=normalize_effect_mappings(
                None, application_mode="parallel"
            ),
            off_behavior="mapped",
        )
        print("Observe the first group now...")
        time.sleep(10.0)
    finally:
        api.set_fan_merge_lighting(
            controller_id,
            config.groups,
            restore_state,
            direction=config.direction,
            brightness_override=config.brightness_override,
            speed_override=config.speed_override,
            effect_mappings=normalize_effect_mappings(
                None, application_mode="merged"
            ),
            off_behavior=config.off_behavior,
        )
        logging.info("Parallel diagnostic completed; restored all groups via Merge route")
        print("All groups were restored through the Merge route.")
    return 0


def diagnose_parallel_all_groups(api: LConnectApi, config: BridgeConfig) -> int:
    """Apply the official whole-zone contract to every MAC, then restore Merge."""
    controller_id, source = _discover(api, config.controller_type_id)
    test_state = _test_state("static", "0000FF")
    try:
        restore_state = parse_gcc_state(config.gcc_state_path)
        if restore_state.mode == "unsupported":
            restore_state = _test_state("static", "FF0000")
    except GccStateError:
        restore_state = _test_state("static", "FF0000")
    mappings = normalize_effect_mappings(None, application_mode="parallel")

    logging.info("L-Wireless controller=%s (%s)", controller_id, source)
    print("\nPARALLEL ALL-GROUP DIAGNOSTIC")
    print("Every configured group should become BLUE for 10 seconds.")
    print("Each MAC receives the official Entire payload independently.\n")
    try:
        for group in config.groups:
            logging.info(
                "Official Entire diagnostic target: %s [%s], discovered fans=%d/LEDs=%d",
                group.name or group.mac,
                group.mac,
                group.fan_count,
                group.effective_led_count,
            )
            api.set_fan_lighting(
                controller_id,
                group,
                test_state,
                scope="entire",
                effect_mappings=mappings,
                off_behavior="mapped",
            )
        print("Observe all configured groups now...")
        time.sleep(10.0)
    finally:
        api.set_fan_merge_lighting(
            controller_id,
            config.groups,
            restore_state,
            direction=config.direction,
            brightness_override=config.brightness_override,
            speed_override=config.speed_override,
            effect_mappings=normalize_effect_mappings(None, application_mode="merged"),
            off_behavior=config.off_behavior,
        )
        logging.info("All-group diagnostic completed; restored all groups via Merge route")
        print("All groups were restored through the Merge route.")
    return 0


def diagnose_split_first_group(api: LConnectApi, config: BridgeConfig) -> int:
    """Show independent inner/outer effects on one MAC, then restore Merge."""
    controller_id, source = _discover(api, config.controller_type_id)
    group = config.groups[0]
    test_state = _test_state("static", "0000FF", speed_level=6, brightness_level=8)
    try:
        restore_state = parse_gcc_state(config.gcc_state_path)
        if restore_state.mode == "unsupported":
            restore_state = _test_state("static", "FF0000")
    except GccStateError:
        restore_state = _test_state("static", "FF0000")

    inner = normalize_effect_mappings(
        {
            "static": {
                "effect": "meteor",
                "colors": ["gcc"],
                "direction": "left",
            }
        },
        application_mode="parallel",
        group_scope="inner",
    )
    outer = normalize_effect_mappings(
        {
            "static": {
                "effect": "rainbow",
                "colors": [],
                "direction": "right",
            }
        },
        application_mode="parallel",
        group_scope="outer",
    )
    logging.info("L-Wireless controller=%s (%s)", controller_id, source)
    logging.info(
        "Split first-group diagnostic: %s [%s], Inner=Meteor/left, Outer=Rainbow/right",
        group.name or group.mac,
        group.mac,
    )
    print("\nSPLIT-ZONE DIAGNOSTIC")
    print(f"Target: {group.name or group.mac} [{group.mac}]")
    print("INNER should run BLUE METEOR to the LEFT.")
    print("OUTER should run RAINBOW to the RIGHT for 12 seconds.\n")
    try:
        api.set_fan_lighting(
            controller_id,
            group,
            test_state,
            scope="inner",
            effect_mappings=inner,
            off_behavior="mapped",
        )
        api.set_fan_lighting(
            controller_id,
            group,
            test_state,
            scope="outer",
            effect_mappings=outer,
            off_behavior="mapped",
        )
        print("Observe the first group now...")
        time.sleep(12.0)
    finally:
        api.set_fan_merge_lighting(
            controller_id,
            config.groups,
            restore_state,
            direction=config.direction,
            brightness_override=config.brightness_override,
            speed_override=config.speed_override,
            effect_mappings=normalize_effect_mappings(None, application_mode="merged"),
            off_behavior=config.off_behavior,
        )
        logging.info("Split diagnostic completed; restored all groups via Merge route")
        print("All groups were restored through the Merge route.")
    return 0


def _acquire_bridge_mutex() -> tuple[Any, int] | None:
    """Prevent two continuously running bridge processes on Windows."""
    if os.name != "nt":
        return (None, 0)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_bool, ctypes.c_wchar_p]
    kernel32.CreateMutexW.restype = ctypes.c_void_p
    kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
    kernel32.CloseHandle.restype = ctypes.c_bool
    handle = kernel32.CreateMutexW(
        None, False, "Local\\SBMD-GCC-LConnect-Bridge-Continuous"
    )
    if not handle:
        raise RuntimeError(f"CreateMutexW failed with Win32 error {ctypes.get_last_error()}")
    if ctypes.get_last_error() == 183:  # ERROR_ALREADY_EXISTS
        kernel32.CloseHandle(handle)
        return None
    return kernel32, int(handle)


def _run_bridge_loop(api: LConnectApi, config: BridgeConfig) -> int:
    controller_id: str | None = None
    last_applied: tuple[int, int, int, int, int, int] | None = None
    last_unsupported: int | None = None
    logging.info("Native-effect bridge started; Ctrl+C stops it")

    while True:
        try:
            state = parse_gcc_state(config.gcc_state_path)
            if state.mode == "unsupported":
                if last_unsupported != state.mode_code:
                    logging.warning(
                        "GCC mode %d is not mapped; fan lighting was left unchanged",
                        state.mode_code,
                    )
                    last_unsupported = state.mode_code
                time.sleep(config.poll_interval)
                continue
            last_unsupported = None

            if controller_id is None:
                controller_id, source = _discover(api, config.controller_type_id)
                logging.info("L-Wireless controller=%s (%s)", controller_id, source)
                if config.lighting_mode == "parallel":
                    logging.info(
                        "Parallel route uses the captured L-Connect v2.1.28 contract: "
                        "FanLightingSetting with RF FanNum=0/LedNum=0 per MAC; split profiles "
                        "send independent Inner and Outer scope commands"
                    )
            if state.signature != last_applied:
                apply_state(api, config, controller_id, state)
                last_applied = state.signature
        except GccStateError as exc:
            logging.debug("GCC state not ready: %s", exc)
        except LConnectApiError as exc:
            logging.error("%s; retrying in 3 seconds", exc)
            controller_id = None
            last_applied = None
            time.sleep(3.0)
        time.sleep(config.poll_interval)


def run_bridge(api: LConnectApi, config: BridgeConfig) -> int:
    mutex = _acquire_bridge_mutex()
    if mutex is None:
        logging.info("Another continuous bridge instance is already running; exiting")
        return 0
    kernel32, handle = mutex
    try:
        return _run_bridge_loop(api, config)
    finally:
        if kernel32 is not None and handle:
            kernel32.CloseHandle(handle)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="GCC to L-Connect native RGB bridge")
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--self-test", action="store_true")
    parser.add_argument("--once", action="store_true")
    parser.add_argument(
        "--diagnose-parallel-first-group",
        action="store_true",
        help="show blue on only the first group for 10 seconds, then restore Merge",
    )
    parser.add_argument(
        "--diagnose-split-first-group",
        action="store_true",
        help="show inner Meteor left + outer Rainbow right on the first group, then restore Merge",
    )
    parser.add_argument(
        "--diagnose-parallel-all-groups",
        action="store_true",
        help="show blue independently on every group for 10 seconds, then restore Merge",
    )
    parser.add_argument("--test-static", metavar="RRGGBB")
    parser.add_argument("--test-rainbow", action="store_true")
    parser.add_argument(
        "--test-cycle",
        choices=("rainbow_morph", "color_cycle"),
        help="apply one Cycle mapping without reading the current GCC mode",
    )
    parser.add_argument(
        "--test-effect",
        choices=("pulse", "flash", "double_flash"),
        help="apply one native Breathing/Meteor/Runway test",
    )
    parser.add_argument("--test-color", default="FF0000", metavar="RRGGBB")
    parser.add_argument("--test-speed", type=int, default=8, metavar="0..10")
    parser.add_argument("--test-brightness", type=int, default=8, metavar="0..10")
    parser.add_argument(
        "--first-group",
        action="store_true",
        help="apply a one-shot/test command only to the first configured group",
    )
    parser.add_argument("--verbose", action="store_true")
    args = parser.parse_args(argv)

    log_path = setup_logging(args.verbose)
    try:
        config = load_config(args.config)
        api = LConnectApi(config.lconnect_url)
        if args.self_test:
            return self_test(api, config)
        if args.diagnose_parallel_first_group:
            return diagnose_parallel_first_group(api, config)
        if args.diagnose_split_first_group:
            return diagnose_split_first_group(api, config)
        if args.diagnose_parallel_all_groups:
            return diagnose_parallel_all_groups(api, config)

        test_state: GccLightingState | None = None
        if args.test_static:
            test_state = _test_state("static", args.test_static)
        elif args.test_rainbow:
            test_state = _test_state("rainbow", "FFFFFF", speed_level=args.test_speed)
        elif args.test_cycle:
            config.cycle_effect = args.test_cycle
            if config.effect_mappings is None:
                config.effect_mappings = normalize_effect_mappings(
                    None, application_mode=config.lighting_mode
                )
            config.effect_mappings["cycle"] = EffectMapping(
                args.test_cycle,
                DEFAULT_COLOR_CYCLE_PALETTE[:4]
                if args.test_cycle == "color_cycle" and config.lighting_mode == "parallel"
                else DEFAULT_COLOR_CYCLE_PALETTE
                if args.test_cycle == "color_cycle"
                else (),
            )
            test_state = _test_state("cycle", "FFFFFF", speed_level=args.test_speed)
        elif args.test_effect:
            test_state = _test_state(
                args.test_effect,
                args.test_color,
                speed_level=args.test_speed,
                brightness_level=args.test_brightness,
            )

        if test_state is not None:
            controller_id, source = _discover(api, config.controller_type_id)
            logging.info("L-Wireless controller=%s (%s)", controller_id, source)
            groups = config.groups[:1] if args.first_group else None
            apply_state(api, config, controller_id, test_state, groups)
            return 0

        if args.once:
            controller_id, source = _discover(api, config.controller_type_id)
            logging.info("L-Wireless controller=%s (%s)", controller_id, source)
            groups = config.groups[:1] if args.first_group else None
            apply_state(
                api,
                config,
                controller_id,
                parse_gcc_state(config.gcc_state_path),
                groups,
            )
            return 0
        return run_bridge(api, config)
    except (RuntimeError, GccStateError, LConnectApiError) as exc:
        logging.error("%s", exc)
        if sys.stderr is not None:
            print(f"Log: {log_path}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        logging.info("Bridge stopped by user")
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
