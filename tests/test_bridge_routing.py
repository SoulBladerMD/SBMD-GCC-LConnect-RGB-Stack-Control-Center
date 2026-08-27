from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from gcc_lconnect_bridge.bridge import (
    BridgeConfig,
    apply_state,
    diagnose_parallel_all_groups,
    diagnose_parallel_first_group,
    diagnose_split_first_group,
)
from gcc_lconnect_bridge.config_manager import GroupLightingProfile
from gcc_lconnect_bridge.gcc_source import GccLightingState
from gcc_lconnect_bridge.lconnect_api import (
    FanGroup,
    effect_for_state,
    normalize_effect_mappings,
)
from gcc_lconnect_bridge.model import RgbColor


class CaptureGroupApi:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str, str, str]] = []

    def set_fan_lighting(self, controller_id, group, state, **options):
        definition, _mapping = effect_for_state(
            state,
            options["effect_mappings"],
            application_mode="parallel",
            group_scope=options["scope"],
            off_behavior=options["off_behavior"],
        )
        self.calls.append((controller_id, group.mac, options["scope"], definition.key))
        return ""


class CaptureDiagnosticApi:
    def __init__(self) -> None:
        self.group_calls = []
        self.merge_calls = []

    def set_fan_lighting(self, controller_id, group, state, **options):
        self.group_calls.append((controller_id, group, state, options))
        return ""

    def set_fan_merge_lighting(self, controller_id, groups, state, **options):
        self.merge_calls.append((controller_id, groups, state, options))
        return ""


class BridgeRoutingTests(unittest.TestCase):
    def test_parallel_mode_uses_independent_profile_for_each_group(self) -> None:
        first = FanGroup("aa:bb:cc:dd:ee:01", 1, "Rear")
        second = FanGroup("aa:bb:cc:dd:ee:02", 3, "Top")
        default = normalize_effect_mappings(
            {"static": {"effect": "render", "colors": ["gcc"]}},
            application_mode="parallel",
        )
        top_profile = normalize_effect_mappings(
            {"static": {"effect": "gradient_ribbon", "colors": ["gcc", "#FF00FF"]}},
            application_mode="parallel",
        )
        config = BridgeConfig(
            gcc_state_path=Path("usdata2.xml"),
            lconnect_url="http://127.0.0.1:11021/",
            poll_interval=0.35,
            controller_type_id=None,
            groups=(first, second),
            direction=0,
            brightness_override=None,
            speed_override=None,
            lighting_mode="parallel",
            effect_mappings=default,
            group_lighting_profiles={
                second.mac: GroupLightingProfile(
                    "entire",
                    top_profile,
                    normalize_effect_mappings(None, application_mode="parallel", group_scope="inner"),
                    normalize_effect_mappings(None, application_mode="parallel", group_scope="outer"),
                )
            },
        )
        state = GccLightingState(0, "static", RgbColor(255, 0, 0), 8, 8)
        api = CaptureGroupApi()
        apply_state(api, config, "controller", state)
        self.assertEqual(
            api.calls,
            [
                ("controller", first.mac, "entire", "render"),
                ("controller", second.mac, "entire", "gradient_ribbon"),
            ],
        )

    def test_split_profile_sends_independent_inner_and_outer_commands(self) -> None:
        group = FanGroup("aa:bb:cc:dd:ee:01", 3, "Top")
        entire = normalize_effect_mappings(None, application_mode="parallel")
        inner = normalize_effect_mappings(
            {"static": {"effect": "meteor", "colors": ["gcc"], "direction": 1}},
            application_mode="parallel",
            group_scope="inner",
        )
        outer = normalize_effect_mappings(
            {"static": {"effect": "rainbow", "colors": [], "direction": 0}},
            application_mode="parallel",
            group_scope="outer",
        )
        config = BridgeConfig(
            gcc_state_path=Path("usdata2.xml"),
            lconnect_url="http://127.0.0.1:11021/",
            poll_interval=0.35,
            controller_type_id=None,
            groups=(group,),
            direction=0,
            brightness_override=None,
            speed_override=None,
            lighting_mode="parallel",
            effect_mappings=entire,
            group_lighting_profiles={
                group.mac: GroupLightingProfile("split", entire, inner, outer)
            },
        )
        api = CaptureGroupApi()
        apply_state(
            api,
            config,
            "controller",
            GccLightingState(0, "static", RgbColor(255, 0, 0), 8, 8),
        )
        self.assertEqual(
            api.calls,
            [
                ("controller", group.mac, "inner", "meteor"),
                ("controller", group.mac, "outer", "rainbow"),
            ],
        )

    def test_inner_only_profile_sends_no_outer_command(self) -> None:
        group = FanGroup("aa:bb:cc:dd:ee:01", 3, "Top")
        entire = normalize_effect_mappings(None, application_mode="parallel")
        inner = normalize_effect_mappings(
            {"static": {"effect": "meteor", "colors": ["gcc"], "direction": 1}},
            application_mode="parallel",
            group_scope="inner",
        )
        outer = normalize_effect_mappings(
            None,
            application_mode="parallel",
            group_scope="outer",
        )
        config = BridgeConfig(
            gcc_state_path=Path("usdata2.xml"),
            lconnect_url="http://127.0.0.1:11021/",
            poll_interval=0.35,
            controller_type_id=None,
            groups=(group,),
            direction=0,
            brightness_override=None,
            speed_override=None,
            lighting_mode="parallel",
            effect_mappings=entire,
            group_lighting_profiles={
                group.mac: GroupLightingProfile("inner", entire, inner, outer)
            },
        )
        api = CaptureGroupApi()
        apply_state(
            api,
            config,
            "controller",
            GccLightingState(0, "static", RgbColor(255, 0, 0), 8, 8),
        )
        self.assertEqual(api.calls, [("controller", group.mac, "inner", "meteor")])

    def test_parallel_diagnostic_targets_one_group_then_restores_merge(self) -> None:
        first = FanGroup("aa:bb:cc:dd:ee:01", 1, "Rear", 40)
        second = FanGroup("aa:bb:cc:dd:ee:02", 3, "Top", 120)
        config = BridgeConfig(
            gcc_state_path=Path("missing-usdata2.xml"),
            lconnect_url="http://127.0.0.1:11021/",
            poll_interval=0.35,
            controller_type_id="controller",
            groups=(first, second),
            direction=0,
            brightness_override=None,
            speed_override=None,
            lighting_mode="parallel",
            effect_mappings=normalize_effect_mappings(None, application_mode="parallel"),
        )
        api = CaptureDiagnosticApi()
        with patch("gcc_lconnect_bridge.bridge.time.sleep") as sleep:
            diagnose_parallel_first_group(api, config)
        self.assertEqual(len(api.group_calls), 1)
        self.assertEqual(api.group_calls[0][1], first)
        self.assertEqual(len(api.merge_calls), 1)
        self.assertEqual(api.merge_calls[0][1], (first, second))
        sleep.assert_called_once_with(10.0)

    def test_all_group_diagnostic_uses_one_individual_call_per_mac(self) -> None:
        first = FanGroup("aa:bb:cc:dd:ee:01", 1, "Rear", 40)
        second = FanGroup("aa:bb:cc:dd:ee:02", 3, "Top", 120)
        config = BridgeConfig(
            gcc_state_path=Path("missing-usdata2.xml"),
            lconnect_url="http://127.0.0.1:11021/",
            poll_interval=0.35,
            controller_type_id="controller",
            groups=(first, second),
            direction=0,
            brightness_override=None,
            speed_override=None,
            lighting_mode="parallel",
            effect_mappings=normalize_effect_mappings(None, application_mode="parallel"),
        )
        api = CaptureDiagnosticApi()
        with patch("gcc_lconnect_bridge.bridge.time.sleep") as sleep:
            diagnose_parallel_all_groups(api, config)
        self.assertEqual([call[1] for call in api.group_calls], [first, second])
        self.assertTrue(all(call[3]["scope"] == "entire" for call in api.group_calls))
        self.assertEqual(len(api.merge_calls), 1)
        sleep.assert_called_once_with(10.0)

    def test_split_diagnostic_targets_two_zones_then_restores_merge(self) -> None:
        first = FanGroup("aa:bb:cc:dd:ee:01", 1, "Rear", 40)
        second = FanGroup("aa:bb:cc:dd:ee:02", 3, "Top", 120)
        config = BridgeConfig(
            gcc_state_path=Path("missing-usdata2.xml"),
            lconnect_url="http://127.0.0.1:11021/",
            poll_interval=0.35,
            controller_type_id="controller",
            groups=(first, second),
            direction=0,
            brightness_override=None,
            speed_override=None,
            lighting_mode="parallel",
            effect_mappings=normalize_effect_mappings(None, application_mode="parallel"),
        )
        api = CaptureDiagnosticApi()
        with patch("gcc_lconnect_bridge.bridge.time.sleep") as sleep:
            diagnose_split_first_group(api, config)
        self.assertEqual([call[3]["scope"] for call in api.group_calls], ["inner", "outer"])
        self.assertEqual(len(api.merge_calls), 1)
        self.assertEqual(api.merge_calls[0][1], (first, second))
        sleep.assert_called_once_with(12.0)


if __name__ == "__main__":
    unittest.main()
