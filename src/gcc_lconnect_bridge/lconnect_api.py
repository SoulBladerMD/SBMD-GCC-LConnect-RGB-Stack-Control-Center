from __future__ import annotations

import base64
import json
import logging
import math
from dataclasses import dataclass
from typing import Any, Iterable, Mapping
from urllib import error, parse, request

from .gcc_source import GccLightingState
from .model import RgbColor


class LConnectApiError(RuntimeError):
    pass


@dataclass(frozen=True, slots=True)
class FanGroup:
    mac: str
    fan_count: int
    name: str = ""
    led_count: int = 0

    @property
    def effective_led_count(self) -> int:
        """Return the RF LED span for this complete wireless group.

        SL Wireless / SL Wireless LCD devices report 40 lighting LEDs per
        physical fan.  Older bridge configs have no explicit led_count, so
        keep them compatible by deriving the same value from fan_count.
        """
        return self.led_count if self.led_count > 0 else self.fan_count * 40


@dataclass(frozen=True, slots=True)
class EffectDefinition:
    key: str
    label: str
    merge_mode: int | None
    group_mode: int | None
    merge_colors: tuple[int, int]
    group_colors: tuple[int, int]
    group_payload_colors: int = 0
    merge_direction: bool = False
    entire_direction: bool = False
    side_direction: bool = False

    def mode_value(self, application_mode: str) -> int:
        value = self.merge_mode if application_mode == "merged" else self.group_mode
        if value is None:
            raise LConnectApiError(
                f"{self.label} is not available in {application_mode!r} lighting mode"
            )
        return value

    def color_range(self, application_mode: str) -> tuple[int, int]:
        return self.merge_colors if application_mode == "merged" else self.group_colors

    def supports_direction(
        self,
        application_mode: str,
        *,
        group_scope: str = "entire",
    ) -> bool:
        if application_mode == "merged":
            return self.merge_direction
        return self.side_direction if group_scope in {"inner", "outer", "side"} else self.entire_direction


@dataclass(frozen=True, slots=True)
class EffectMapping:
    effect: str
    colors: tuple[str, ...] = ()
    direction: int | None = None


# Values below come from L-Connect 3 v2.1.28's UIEffects and Slv3Effects enums.
# The two catalogs are intentionally distinct: the merge route offers a shorter
# effect list, while FanLightingSetting exposes the additional SL Wireless
# group-only effects shown by L-Connect when Merge is OFF.
EFFECT_CATALOG: dict[str, EffectDefinition] = {
    "rainbow": EffectDefinition(
        "rainbow", "Rainbow", 1, 1, (0, 0), (0, 0),
        merge_direction=True, entire_direction=True, side_direction=True,
    ),
    "rainbow_morph": EffectDefinition(
        "rainbow_morph", "Rainbow Morph", 2, 2, (0, 0), (0, 0)
    ),
    "static": EffectDefinition(
        "static", "Static Color", 3, 3, (1, 1), (1, 4), group_payload_colors=4
    ),
    "breathing": EffectDefinition(
        "breathing", "Breathing", 4, 4, (1, 1), (1, 4), group_payload_colors=4
    ),
    "runway": EffectDefinition(
        "runway", "Runway", 5, 5, (2, 2), (1, 2), group_payload_colors=2,
        merge_direction=True, entire_direction=True, side_direction=True,
    ),
    "meteor": EffectDefinition(
        "meteor", "Meteor", 6, 6, (1, 1), (1, 4), group_payload_colors=4,
        merge_direction=True, entire_direction=True, side_direction=True,
    ),
    "color_cycle": EffectDefinition(
        "color_cycle", "Color Cycle", 9, 7, (1, 6), (1, 4), group_payload_colors=3,
        merge_direction=True, entire_direction=True, side_direction=True,
    ),
    "staggered": EffectDefinition(
        "staggered", "Staggered", None, 8, (0, 0), (1, 2), group_payload_colors=2
    ),
    "tide": EffectDefinition(
        "tide", "Tide", None, 9, (0, 0), (1, 2), group_payload_colors=2
    ),
    "mixing": EffectDefinition(
        "mixing", "Mixing", None, 10, (0, 0), (1, 2), group_payload_colors=2
    ),
    "render": EffectDefinition(
        "render", "Render", None, 11, (0, 0), (1, 4), group_payload_colors=4,
        entire_direction=True, side_direction=True,
    ),
    "ping_pong": EffectDefinition(
        "ping_pong", "PingPong", None, 12, (0, 0), (1, 2), group_payload_colors=2,
        side_direction=True,
    ),
    "stack": EffectDefinition(
        "stack", "Stack", None, 13, (0, 0), (1, 4), group_payload_colors=4,
        side_direction=True,
    ),
    "ripple": EffectDefinition(
        "ripple", "Ripple", None, 14, (0, 0), (1, 4), group_payload_colors=4
    ),
    "collide": EffectDefinition(
        "collide", "Collide", None, 15, (0, 0), (1, 4), group_payload_colors=4
    ),
    "reflect": EffectDefinition(
        "reflect", "Reflect", None, 16, (0, 0), (1, 4), group_payload_colors=4
    ),
    "electric_current": EffectDefinition(
        "electric_current", "Electric Current", None, 17, (0, 0), (1, 4),
        group_payload_colors=4,
    ),
    "endless": EffectDefinition(
        "endless", "Endless", None, 18, (0, 0), (1, 2), group_payload_colors=2,
        entire_direction=True,
    ),
    "river": EffectDefinition(
        "river", "River", None, 19, (0, 0), (1, 3), group_payload_colors=3,
        entire_direction=True,
    ),
    "duel": EffectDefinition(
        "duel", "Duel", None, 20, (0, 0), (1, 2), group_payload_colors=2
    ),
    "hourglass": EffectDefinition(
        "hourglass", "Hourglass", None, 21, (0, 0), (1, 4), group_payload_colors=4
    ),
    "pioneer": EffectDefinition(
        "pioneer", "Pioneer", None, 22, (0, 0), (1, 1), group_payload_colors=1
    ),
    "shuttle_run": EffectDefinition(
        "shuttle_run", "ShuttleRun", None, 23, (0, 0), (1, 2), group_payload_colors=2,
        entire_direction=True,
    ),
    "gradient_ribbon": EffectDefinition(
        "gradient_ribbon", "GradientRibbon", None, 24, (0, 0), (0, 0),
        entire_direction=True,
    ),
    "twinkle": EffectDefinition(
        "twinkle", "Twinkle", 8, 25, (0, 6), (0, 0)
    ),
    "cover_cycle": EffectDefinition(
        "cover_cycle", "Cover Cycle", 10, None, (0, 6), (0, 0),
        merge_direction=True,
    ),
    "wave": EffectDefinition(
        "wave", "Wave", 11, None, (0, 6), (0, 0), merge_direction=True
    ),
    "meteor_shower": EffectDefinition(
        "meteor_shower", "MeteorShower", 12, None, (0, 6), (0, 0),
        merge_direction=True,
    ),
}

MERGE_EFFECT_KEYS = (
    "rainbow", "rainbow_morph", "static", "breathing", "runway", "meteor",
    "color_cycle", "cover_cycle", "wave", "meteor_shower", "twinkle",
)
GROUP_ENTIRE_EFFECT_KEYS = (
    "rainbow", "rainbow_morph", "static", "breathing", "runway", "meteor",
    "color_cycle", "render", "electric_current", "endless", "river", "duel",
    "hourglass", "pioneer", "shuttle_run", "gradient_ribbon", "twinkle",
)
GROUP_SIDE_EFFECT_KEYS = (
    "rainbow", "rainbow_morph", "static", "breathing", "runway", "meteor",
    "color_cycle", "staggered", "tide", "mixing", "render", "ping_pong",
    "stack", "ripple", "collide", "reflect", "electric_current",
)
# Backward-compatible name for callers that mean the complete-fan catalog.
GROUP_EFFECT_KEYS = GROUP_ENTIRE_EFFECT_KEYS

DEFAULT_EFFECT_MAPPINGS: dict[str, EffectMapping] = {
    "static": EffectMapping("static", ("gcc",)),
    "pulse": EffectMapping("breathing", ("gcc",)),
    "flash": EffectMapping("meteor", ("gcc",)),
    "double_flash": EffectMapping("runway", ("#FFFFFF", "gcc")),
    "cycle": EffectMapping("rainbow_morph", ()),
    "rainbow": EffectMapping("rainbow", ()),
    # Blackout mode ignores this mapping and preserves the historical
    # Static/#000000/0% command.  Mapped mode uses it, so switching the OFF
    # policy immediately produces a visible result without editing JSON.
    "off": EffectMapping("static", ("gcc",)),
}

DEFAULT_COLOR_CYCLE_PALETTE = (
    "#FF0000",
    "#FFFF00",
    "#00FF00",
    "#00FFFF",
    "#0000FF",
    "#FF00FF",
)


def _normalize_color_token(value: object) -> str:
    token = str(value).strip()
    if token.casefold() == "gcc":
        return "gcc"
    token = token.lstrip("#")
    if len(token) != 6 or any(ch not in "0123456789abcdefABCDEF" for ch in token):
        raise LConnectApiError(
            f"Invalid effect color {value!r}; use 'gcc' or a six-digit RGB value"
        )
    return "#" + token.upper()


def _normalize_direction(value: object) -> int | None:
    if value is None:
        return None
    if isinstance(value, str):
        token = value.strip().casefold().replace("-", "_").replace(" ", "_")
        if token in {"", "inherit", "default", "auto", "none"}:
            return None
        if token in {"0", "right", "clockwise", "cw", "forward"}:
            return 0
        if token in {"1", "left", "counterclockwise", "counter_clockwise", "ccw", "reverse"}:
            return 1
        raise LConnectApiError(
            f"Invalid direction {value!r}; use right/clockwise or left/counter-clockwise"
        )
    try:
        numeric = int(value)
    except (TypeError, ValueError) as exc:
        raise LConnectApiError(f"Invalid direction {value!r}") from exc
    if numeric not in {0, 1}:
        raise LConnectApiError("direction must be 0 (right) or 1 (left)")
    return numeric


def normalize_effect_mappings(
    raw: Mapping[str, object] | None,
    *,
    legacy_cycle_effect: str = "rainbow_morph",
    application_mode: str = "merged",
    group_scope: str = "entire",
) -> dict[str, EffectMapping]:
    if application_mode not in {"merged", "parallel"}:
        raise LConnectApiError("lighting_mode must be 'merged' or 'parallel'")
    if legacy_cycle_effect not in {"rainbow_morph", "color_cycle"}:
        raise LConnectApiError(
            "cycle_effect must be 'rainbow_morph' or 'color_cycle'"
        )
    if group_scope not in {"entire", "inner", "outer", "side"}:
        raise LConnectApiError("group_scope must be entire, inner or outer")
    mappings = dict(DEFAULT_EFFECT_MAPPINGS)
    default_colors = (
        DEFAULT_COLOR_CYCLE_PALETTE[:4]
        if legacy_cycle_effect == "color_cycle" and application_mode == "parallel"
        else DEFAULT_COLOR_CYCLE_PALETTE
        if legacy_cycle_effect == "color_cycle"
        else ()
    )
    mappings["cycle"] = EffectMapping(legacy_cycle_effect, default_colors)

    if raw is None:
        return mappings
    if not isinstance(raw, Mapping):
        raise LConnectApiError("effect_mappings must be a JSON object")

    for source_mode, item in raw.items():
        if source_mode not in DEFAULT_EFFECT_MAPPINGS:
            raise LConnectApiError(f"Unsupported GCC source mode in effect_mappings: {source_mode}")
        if isinstance(item, str):
            effect_key = item.strip().casefold()
            colors: tuple[str, ...] = ()
            direction = None
        elif isinstance(item, Mapping):
            effect_key = str(item.get("effect", "")).strip().casefold()
            color_values = item.get("colors", ())
            if not isinstance(color_values, (list, tuple)):
                raise LConnectApiError(f"effect_mappings.{source_mode}.colors must be a list")
            colors = tuple(_normalize_color_token(value) for value in color_values)
            direction = _normalize_direction(item.get("direction"))
        else:
            raise LConnectApiError(f"effect_mappings.{source_mode} must be an object")

        if effect_key not in EFFECT_CATALOG:
            raise LConnectApiError(
                f"Unknown L-Connect effect {effect_key!r} for GCC mode {source_mode}"
            )
        definition = EFFECT_CATALOG[effect_key]
        definition.mode_value(application_mode)
        if application_mode == "parallel" and effect_key not in effect_catalog_for(
            "parallel", group_scope=group_scope
        ):
            zone = "inner/outer" if group_scope in {"inner", "outer", "side"} else "entire fan"
            raise LConnectApiError(f"{definition.label} is not available for the {zone} zone")
        minimum_colors, maximum_colors = definition.color_range(application_mode)
        if maximum_colors == 0:
            colors = ()
        elif not colors:
            colors = (
                DEFAULT_COLOR_CYCLE_PALETTE[:maximum_colors]
                if definition.key == "color_cycle"
                else tuple("gcc" for _ in range(max(1, minimum_colors)))
            )
        if not minimum_colors <= len(colors) <= maximum_colors:
            raise LConnectApiError(
                f"{definition.label} accepts {minimum_colors}–{maximum_colors} color(s) "
                f"in {application_mode} mode, got {len(colors)}"
            )
        mappings[source_mode] = EffectMapping(effect_key, colors, direction)
    return mappings


def effect_catalog_for(
    application_mode: str,
    *,
    group_scope: str = "entire",
) -> dict[str, EffectDefinition]:
    if application_mode == "merged":
        keys = MERGE_EFFECT_KEYS
    elif application_mode == "parallel":
        keys = (
            GROUP_SIDE_EFFECT_KEYS
            if group_scope in {"inner", "outer", "side"}
            else GROUP_ENTIRE_EFFECT_KEYS
        )
    else:
        raise LConnectApiError("lighting mode must be 'merged' or 'parallel'")
    return {key: EFFECT_CATALOG[key] for key in keys}


def effect_for_state(
    state: GccLightingState,
    mappings: Mapping[str, EffectMapping] | None = None,
    *,
    application_mode: str = "merged",
    group_scope: str = "entire",
    off_behavior: str = "blackout",
) -> tuple[EffectDefinition, EffectMapping]:
    if off_behavior not in {"blackout", "mapped"}:
        raise LConnectApiError("off_behavior must be 'blackout' or 'mapped'")
    if state.mode == "off" and off_behavior == "blackout":
        mapping = EffectMapping("static", ("#000000",))
    else:
        mapping = (mappings or DEFAULT_EFFECT_MAPPINGS).get(state.mode)  # type: ignore[assignment]
        if mapping is None:
            raise LConnectApiError(f"Unsupported GCC lighting mode {state.mode_code}")
    definition = EFFECT_CATALOG[mapping.effect]
    definition.mode_value(application_mode)
    if application_mode == "parallel" and definition.key not in effect_catalog_for(
        "parallel", group_scope=group_scope
    ):
        raise LConnectApiError(
            f"{definition.label} is not available for {group_scope} group lighting"
        )
    return definition, mapping


def _color_from_token(token: str, gcc_color: RgbColor) -> RgbColor:
    if token == "gcc":
        return gcc_color
    value = token.lstrip("#")
    return RgbColor(int(value[:2], 16), int(value[2:4], 16), int(value[4:], 16))


def _linear_channel(value: int) -> float:
    channel = max(0, min(255, value)) / 255.0
    if channel <= 0.04045:
        return channel / 12.92
    return ((channel + 0.055) / 1.055) ** 2.4


def wpf_color(color: RgbColor) -> dict[str, Any]:
    # This is the shape L-Connect 3 v2.1.28 stores for System.Windows.Media.Color.
    return {
        "ColorContext": None,
        "A": 255,
        "R": color.r,
        "G": color.g,
        "B": color.b,
        "ScA": 1.0,
        "ScR": _linear_channel(color.r),
        "ScG": _linear_channel(color.g),
        "ScB": _linear_channel(color.b),
    }


def map_brightness(level: int) -> int:
    # L-Connect RF brightness enum: 0, 64, 128, 192, 255.
    index = max(0, min(4, math.ceil(max(0, min(8, level)) / 2)))
    return (0, 64, 128, 192, 255)[index]


def map_speed(level: int) -> int:
    # L-Connect RF speed enum: 7 (slowest) ... 3 (fastest).
    index = max(0, min(4, math.ceil(max(0, min(8, level)) / 2)))
    return (7, 6, 5, 4, 3)[index]


def _effective_direction(
    definition: EffectDefinition,
    mapping: EffectMapping,
    fallback: int,
    *,
    application_mode: str,
    group_scope: str = "entire",
) -> int:
    if not definition.supports_direction(
        application_mode,
        group_scope=group_scope,
    ):
        return 0
    selected = mapping.direction if mapping.direction is not None else fallback
    return 1 if selected else 0


def _group_color_tokens(
    definition: EffectDefinition,
    mapping: EffectMapping,
) -> tuple[str, ...]:
    """Build the exact palette length used by L-Connect's SLV3 RF profile.

    The UI permits fewer user-selected colors for several effects, but the
    stored LightEffectSet always contains the effect's complete fixed-width
    palette.  L-Connect repeats the last selected swatch to fill it.
    """
    required = definition.group_payload_colors
    if required <= 0:
        return ()
    tokens = list(mapping.colors or ("gcc",))
    while len(tokens) < required:
        tokens.append(tokens[-1])
    return tuple(tokens[:required])


def build_merge_payload(
    groups: tuple[FanGroup, ...],
    state: GccLightingState,
    *,
    direction: int = 0,
    brightness_override: int | None = None,
    speed_override: int | None = None,
    cycle_effect: str = "rainbow_morph",
    effect_mappings: Mapping[str, EffectMapping] | None = None,
    off_behavior: str = "blackout",
) -> dict[str, Any]:
    if not groups:
        raise LConnectApiError("A merge lighting command requires at least one group")

    if effect_mappings is None:
        effect_mappings = normalize_effect_mappings(
            None, legacy_cycle_effect=cycle_effect
        )
    definition, mapping = effect_for_state(
        state,
        effect_mappings,
        application_mode="merged",
        off_behavior=off_behavior,
    )
    effect = definition.mode_value("merged")
    colors = [wpf_color(_color_from_token(token, state.color)) for token in mapping.colors]

    brightness = (
        0
        if state.mode == "off" and off_behavior == "blackout"
        else (
            map_brightness(state.brightness_level)
            if brightness_override is None
            else max(0, min(255, int(brightness_override)))
        )
    )
    # L-Connect itself sends L1 for Static Color because speed is not used by
    # that effect. Animated effects use the GCC speed mapping.
    speed = (
        7
        if definition.key == "static" and speed_override is None
        else (
            map_speed(state.speed_level)
            if speed_override is None
            else max(3, min(7, int(speed_override)))
        )
    )
    normalized_direction = _effective_direction(
        definition,
        mapping,
        direction,
        application_mode="merged",
    )

    # This is the exact MergeLightingConfig shape consumed by
    # handleFanMergeLightingSetting. The running L-Connect UI uses this route
    # when the group's Merge toggle is ON. It ultimately calls
    # LightingEffectUtil.SetAllEffect for only the listed MAC addresses.
    return {
        "PortOrderList": [group.mac for group in groups],
        "DirectionList": [normalized_direction for _ in groups],
        "MergeMode": effect,
        "Scope": 2,
        "Speed": speed,
        "Direction": normalized_direction,
        "Brightness": brightness,
        "Color": colors,
    }


def build_group_payload(
    group: FanGroup,
    state: GccLightingState,
    *,
    scope: str = "entire",
    direction: int = 0,
    brightness_override: int | None = None,
    speed_override: int | None = None,
    effect_mappings: Mapping[str, EffectMapping] | None = None,
    off_behavior: str = "blackout",
) -> dict[str, Any]:
    if scope not in {"entire", "inner", "outer"}:
        raise LConnectApiError("group scope must be entire, inner or outer")
    if effect_mappings is None:
        effect_mappings = normalize_effect_mappings(
            None,
            application_mode="parallel",
            group_scope=scope,
        )
    definition, mapping = effect_for_state(
        state,
        effect_mappings,
        application_mode="parallel",
        group_scope=scope,
        off_behavior=off_behavior,
    )
    brightness = (
        0
        if state.mode == "off" and off_behavior == "blackout"
        else map_brightness(state.brightness_level)
        if brightness_override is None
        else max(0, min(255, int(brightness_override)))
    )
    speed = (
        7
        if definition.key == "static" and speed_override is None
        else map_speed(state.speed_level)
        if speed_override is None
        else max(3, min(7, int(speed_override)))
    )
    normalized_direction = _effective_direction(
        definition,
        mapping,
        direction,
        application_mode="parallel",
        group_scope=scope,
    )
    effect = definition.mode_value("parallel")
    scope_value = {"outer": 0, "inner": 1, "entire": 2}[scope]
    color_tokens = _group_color_tokens(definition, mapping)

    # Captured L-Connect 3 v2.1.28 state after a successful official UI apply
    # uses FanNum=0 and ledNum=0 for every SL Wireless group, including both
    # one-fan and three-fan devices.  RFController derives the physical span
    # from MacStr.  Sending the discovered 1/40 or 3/120 values instead makes
    # this route return HTTP 200 but leaves the hardware dark.
    #
    # Scope is the exact Slv3 EffectScope enum: Outer=0, Inner=1, All=2.  Split
    # lighting is represented by two sequential calls for the same MAC.
    return {
        "MacStr": group.mac,
        "FanCount": 0,
        "SLV3Mode": effect,
        "SLV4Mode": 1,
        "TLV2Mode": 11,
        "SLINFWMode": 34,
        "CLMode": 1,
        "H2Mode": 1,
        "LC217Mode": 0,
        "P28Mode": 1,
        "MergeMode": effect,
        "Scope": scope_value,
        "Speed": speed,
        "Direction": normalized_direction,
        "Brightness": brightness,
        "Color": [
            wpf_color(_color_from_token(token, state.color)) for token in color_tokens
        ],
        "LedNum": 0,
        "UpDownSwap": False,
    }


def _walk(value: Any) -> Iterable[dict[str, Any]]:
    if isinstance(value, dict):
        yield value
        for child in value.values():
            yield from _walk(child)
    elif isinstance(value, list):
        for child in value:
            yield from _walk(child)


def _looks_like_lwireless(value: str) -> bool:
    lowered = value.casefold()
    return (
        "lwireless" in lowered
        or "l-wireless" in lowered
        or ("vid_0416" in lowered and "pid_8040" in lowered)
    )


class LConnectApi:
    def __init__(self, base_url: str = "http://127.0.0.1:11021/", timeout: float = 4.0):
        self.base_url = base_url.rstrip("/") + "/"
        self.timeout = timeout

    def _post(self, query: dict[str, object], body: dict[str, Any] | None = None) -> str:
        url = self.base_url + "?" + parse.urlencode(query)
        data = b"" if body is None else json.dumps(body, separators=(",", ":")).encode("utf-8")
        logging.debug(
            "L-Connect request url=%s body=%s",
            url,
            "<empty>" if body is None else data.decode("utf-8"),
        )
        http_request = request.Request(
            url,
            data=data,
            method="POST",
            headers={"Content-Type": "application/json; charset=utf-8"},
        )
        try:
            with request.urlopen(http_request, timeout=self.timeout) as response:
                response_body = response.read().decode("utf-8-sig", errors="replace")
                logging.debug(
                    "L-Connect response status=%s body=%r",
                    getattr(response, "status", None),
                    response_body,
                )
                return response_body
        except (error.URLError, error.HTTPError, TimeoutError, OSError) as exc:
            raise LConnectApiError(f"L-Connect local API request failed: {exc}") from exc

    def get_controller_list(self) -> tuple[str, Any]:
        raw = self._post({"action": "SyncControllerList"})
        if not raw.strip():
            return raw, None
        try:
            return raw, json.loads(raw)
        except json.JSONDecodeError:
            return raw, None

    def discover_lwireless_controller(self) -> tuple[str, str]:
        raw, payload = self.get_controller_list()
        if payload is not None:
            id_keys = {
                "controllertypeid", "devicepath", "controllerid", "deviceid", "key"
            }
            for item in _walk(payload):
                # L-Connect 3 v2.1.28 normally returns a map in the form
                # {"usb\\vid_0416&pid_8040\\...": 16973824, ...}. The device
                # path is therefore the JSON property name, not its value.
                for key in item:
                    if isinstance(key, str) and _looks_like_lwireless(key):
                        return key, "controller-list-map-key"

                description = json.dumps(item, ensure_ascii=False).casefold()
                is_lwireless = _looks_like_lwireless(description)
                if not is_lwireless:
                    continue
                for key, value in item.items():
                    if key.casefold() in id_keys and isinstance(value, str) and value:
                        return value, "controller-list"
            for item in _walk(payload):
                for value in item.values():
                    if isinstance(value, str) and _looks_like_lwireless(value):
                        return value, "controller-list"

        # L-Connect uses this fixed ID for the virtual wireless controller in
        # its saved settings. The live controller list remains the preferred path.
        if not raw.strip() or raw.strip().upper() == "OK":
            return "LWireless-Controller", "known-v2.1.28-id"
        raise LConnectApiError(
            "L-Wireless controller was not found in the L-Connect controller list"
        )

    def set_fan_merge_lighting(
        self,
        controller_type_id: str,
        groups: tuple[FanGroup, ...],
        state: GccLightingState,
        *,
        direction: int = 0,
        brightness_override: int | None = None,
        speed_override: int | None = None,
        cycle_effect: str = "rainbow_morph",
        effect_mappings: Mapping[str, EffectMapping] | None = None,
        off_behavior: str = "blackout",
    ) -> str:
        encoded_id = base64.b64encode(controller_type_id.encode("utf-8")).decode("ascii")
        payload = build_merge_payload(
            groups,
            state,
            direction=direction,
            brightness_override=brightness_override,
            speed_override=speed_override,
            cycle_effect=cycle_effect,
            effect_mappings=effect_mappings,
            off_behavior=off_behavior,
        )
        response = self._post(
            {
                "action": "Device",
                "devicePath": encoded_id,
                "type": "FanMergeLightingSetting",
            },
            payload,
        )
        # L-Connect 3 v2.1.28 returns HTTP 200 with an empty body for a
        # successful FanMergeLightingSetting request. Other local handlers
        # sometimes return "true" or "OK". urllib already raises for non-2xx
        # status codes, so all three bodies are valid success responses.
        if response.strip().casefold() not in {"", "true", "ok"}:
            raise LConnectApiError(
                f"L-Connect rejected the merge lighting command: {response!r}"
            )
        return response

    def set_fan_lighting(
        self,
        controller_type_id: str,
        group: FanGroup,
        state: GccLightingState,
        *,
        scope: str = "entire",
        direction: int = 0,
        brightness_override: int | None = None,
        speed_override: int | None = None,
        effect_mappings: Mapping[str, EffectMapping] | None = None,
        off_behavior: str = "blackout",
    ) -> str:
        encoded_id = base64.b64encode(controller_type_id.encode("utf-8")).decode("ascii")
        response = self._post(
            {
                "action": "Device",
                "devicePath": encoded_id,
                "type": "FanLightingSetting",
            },
            build_group_payload(
                group,
                state,
                scope=scope,
                direction=direction,
                brightness_override=brightness_override,
                speed_override=speed_override,
                effect_mappings=effect_mappings,
                off_behavior=off_behavior,
            ),
        )
        if response.strip().casefold() not in {"", "true", "ok"}:
            raise LConnectApiError(
                f"L-Connect rejected the group lighting command for {group.mac}: {response!r}"
            )
        return response
