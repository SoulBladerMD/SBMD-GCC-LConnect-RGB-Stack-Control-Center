from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from gcc_lconnect_bridge.gcc_source import GccLightingState
from gcc_lconnect_bridge.lconnect_api import (
    EffectMapping,
    FanGroup,
    LConnectApi,
    LConnectApiError,
    build_merge_payload,
    build_group_payload,
    effect_catalog_for,
    map_brightness,
    map_speed,
    normalize_effect_mappings,
)
from gcc_lconnect_bridge.model import RgbColor


class FakeApi(LConnectApi):
    def __init__(self, response):
        super().__init__()
        self.response = response

    def _post(self, query, body=None):
        return self.response


class CaptureApi(LConnectApi):
    def __init__(self):
        super().__init__()
        self.query = None
        self.body = None

    def _post(self, query, body=None):
        self.query = query
        self.body = body
        return "OK"


class LConnectApiTests(unittest.TestCase):
    def test_v218_merge_and_group_catalogs_are_distinct(self) -> None:
        merge = effect_catalog_for("merged")
        group = effect_catalog_for("parallel")
        self.assertEqual(len(merge), 11)
        self.assertEqual(len(group), 17)
        self.assertIn("cover_cycle", merge)
        self.assertNotIn("cover_cycle", group)
        self.assertEqual(group["gradient_ribbon"].group_mode, 24)
        self.assertEqual(group["twinkle"].group_mode, 25)

    def test_merge_catalog_matches_lconnect_screen_order_and_labels(self) -> None:
        merge = effect_catalog_for("merged")
        self.assertEqual(
            [definition.label for definition in merge.values()],
            [
                "Rainbow",
                "Rainbow Morph",
                "Static Color",
                "Breathing",
                "Runway",
                "Meteor",
                "Color Cycle",
                "Cover Cycle",
                "Wave",
                "MeteorShower",
                "Twinkle",
            ],
        )

    def test_group_catalog_matches_lconnect_screen_order_and_labels(self) -> None:
        group = effect_catalog_for("parallel")
        self.assertEqual(
            [definition.label for definition in group.values()],
            [
                "Rainbow",
                "Rainbow Morph",
                "Static Color",
                "Breathing",
                "Runway",
                "Meteor",
                "Color Cycle",
                "Render",
                "Electric Current",
                "Endless",
                "River",
                "Duel",
                "Hourglass",
                "Pioneer",
                "ShuttleRun",
                "GradientRibbon",
                "Twinkle",
            ],
        )

    def test_side_catalog_matches_inner_outer_lconnect_menu(self) -> None:
        side = effect_catalog_for("parallel", group_scope="inner")
        self.assertEqual(len(side), 17)
        self.assertEqual(
            [definition.label for definition in side.values()],
            [
                "Rainbow", "Rainbow Morph", "Static Color", "Breathing",
                "Runway", "Meteor", "Color Cycle", "Staggered", "Tide",
                "Mixing", "Render", "PingPong", "Stack", "Ripple",
                "Collide", "Reflect", "Electric Current",
            ],
        )
        self.assertNotIn("endless", side)
        self.assertNotIn("gradient_ribbon", side)

    def test_parallel_group_static_accepts_four_color_palette(self) -> None:
        state = GccLightingState(0, "static", RgbColor(255, 0, 128), 6, 8)
        mappings = normalize_effect_mappings(
            {"static": {"effect": "static", "colors": ["gcc", "#00FF00", "#0000FF", "#FFFFFF"]}},
            application_mode="parallel",
        )
        payload = build_group_payload(
            FanGroup("aa:bb:cc:dd:ee:ff", 3), state, effect_mappings=mappings
        )
        self.assertEqual(payload["MacStr"], "aa:bb:cc:dd:ee:ff")
        self.assertEqual(payload["FanCount"], 0)
        self.assertEqual(payload["LedNum"], 0)
        self.assertEqual(payload["SLV3Mode"], 3)
        self.assertEqual(len(payload["Color"]), 4)

    def test_parallel_whole_group_payload_matches_v218_contract(self) -> None:
        state = GccLightingState(0, "static", RgbColor(255, 0, 0), 8, 8)
        payload = build_group_payload(
            FanGroup("02:00:00:00:00:02", 3, "SL W_LCDG2"), state
        )
        self.assertEqual(payload["FanCount"], 0)
        self.assertEqual(payload["Scope"], 2)
        self.assertEqual(payload["MergeMode"], 3)
        self.assertEqual(payload["SLV4Mode"], 1)
        self.assertEqual(payload["TLV2Mode"], 11)
        self.assertEqual(payload["SLINFWMode"], 34)
        self.assertEqual(payload["CLMode"], 1)
        self.assertEqual(payload["H2Mode"], 1)
        self.assertEqual(payload["LC217Mode"], 0)
        self.assertEqual(payload["P28Mode"], 1)
        self.assertEqual(payload["LedNum"], 0)
        self.assertEqual(len(payload["Color"]), 4)
        self.assertFalse(payload["UpDownSwap"])

    def test_parallel_payload_uses_mac_derived_span_for_every_group_size(self) -> None:
        state = GccLightingState(0, "static", RgbColor(255, 0, 0), 8, 8)
        payload = build_group_payload(
            FanGroup("02:00:00:00:00:01", 1, "SL W_G1", 40), state
        )
        self.assertEqual(payload["FanCount"], 0)
        self.assertEqual(payload["LedNum"], 0)

    def test_parallel_static_repeats_one_selected_color_to_official_four_slots(self) -> None:
        state = GccLightingState(0, "static", RgbColor(12, 34, 56), 8, 8)
        payload = build_group_payload(FanGroup("aa:bb:cc:dd:ee:ff", 1), state)
        self.assertEqual(len(payload["Color"]), 4)
        self.assertEqual(
            [(item["R"], item["G"], item["B"]) for item in payload["Color"]],
            [(12, 34, 56)] * 4,
        )

    def test_inner_and_outer_scopes_use_exact_enum_values(self) -> None:
        state = GccLightingState(0, "static", RgbColor(0, 0, 255), 8, 8)
        group = FanGroup("aa:bb:cc:dd:ee:ff", 3)
        self.assertEqual(build_group_payload(group, state, scope="inner")["Scope"], 1)
        self.assertEqual(build_group_payload(group, state, scope="outer")["Scope"], 0)

    def test_direction_is_independent_for_inner_and_outer(self) -> None:
        state = GccLightingState(0, "static", RgbColor(255, 0, 0), 8, 8)
        inner = normalize_effect_mappings(
            {"static": {"effect": "meteor", "colors": ["gcc"], "direction": "left"}},
            application_mode="parallel",
            group_scope="inner",
        )
        outer = normalize_effect_mappings(
            {"static": {"effect": "rainbow", "colors": [], "direction": "right"}},
            application_mode="parallel",
            group_scope="outer",
        )
        group = FanGroup("aa:bb:cc:dd:ee:ff", 3)
        self.assertEqual(
            build_group_payload(group, state, scope="inner", effect_mappings=inner)["Direction"],
            1,
        )
        self.assertEqual(
            build_group_payload(group, state, scope="outer", effect_mappings=outer)["Direction"],
            0,
        )

    def test_parallel_write_uses_group_service_route(self) -> None:
        api = CaptureApi()
        state = GccLightingState(0, "static", RgbColor(255, 0, 0), 8, 8)
        api.set_fan_lighting("controller", FanGroup("aa:bb:cc:dd:ee:ff", 1), state)
        self.assertEqual(api.query["type"], "FanLightingSetting")
        self.assertEqual(api.body["SLV3Mode"], 3)

    def test_group_only_effect_is_rejected_in_merged_mode(self) -> None:
        with self.assertRaises(LConnectApiError):
            normalize_effect_mappings(
                {"pulse": {"effect": "endless", "colors": ["gcc"]}},
                application_mode="merged",
            )
    def test_discovers_fixed_wireless_id(self) -> None:
        response = json.dumps(
            [{"ControllerTypeID": "LWireless-Controller", "IsVisible": True}]
        )
        controller, source = FakeApi(response).discover_lwireless_controller()
        self.assertEqual(controller, "LWireless-Controller")
        self.assertEqual(source, "controller-list")

    def test_discovers_lwireless_hid_path(self) -> None:
        response = json.dumps(
            [{"ControllerTypeID": r"\\?\hid#vid_0416&pid_8040#abc"}]
        )
        controller, source = FakeApi(response).discover_lwireless_controller()
        self.assertIn("vid_0416", controller)
        self.assertEqual(source, "controller-list")

    def test_discovers_real_v218_controller_map_key(self) -> None:
        lwireless = r"usb\vid_0416&pid_8040\7&1234567&0&3"
        response = json.dumps(
            {
                r"usb\vid_1cbe&pid_0005\lcd-one": 16977920,
                lwireless: 16973824,
            }
        )
        controller, source = FakeApi(response).discover_lwireless_controller()
        self.assertEqual(controller, lwireless)
        self.assertEqual(source, "controller-list-map-key")

    def test_level_maps(self) -> None:
        self.assertEqual(map_speed(0), 7)
        self.assertEqual(map_speed(2), 6)
        self.assertEqual(map_brightness(8), 255)
        self.assertEqual(map_speed(8), 3)
        self.assertEqual(map_brightness(4), 128)
        self.assertEqual(map_speed(4), 5)
        self.assertEqual(map_speed(6), 4)

    def test_static_merge_payload_matches_lconnect_merge_shape(self) -> None:
        state = GccLightingState(0, "static", RgbColor(255, 0, 0), 8, 8)
        groups = (FanGroup("aa:bb", 1), FanGroup("cc:dd", 3))
        payload = build_merge_payload(groups, state)
        self.assertEqual(payload["PortOrderList"], ["aa:bb", "cc:dd"])
        self.assertEqual(payload["DirectionList"], [0, 0])
        self.assertEqual(payload["MergeMode"], 3)
        self.assertEqual(payload["Scope"], 2)
        self.assertEqual(payload["Speed"], 7)
        self.assertEqual(payload["Brightness"], 255)
        self.assertEqual(payload["Color"][0]["R"], 255)

    def test_rainbow_merge_payload_uses_animated_speed(self) -> None:
        state = GccLightingState(69, "rainbow", RgbColor(0, 0, 255), 4, 8)
        payload = build_merge_payload((FanGroup("aa:bb", 1),), state)
        self.assertEqual(payload["MergeMode"], 1)
        self.assertEqual(payload["Speed"], 5)
        self.assertEqual(payload["Color"], [])

    def test_merged_mapping_can_reverse_direction_for_all_groups(self) -> None:
        state = GccLightingState(69, "rainbow", RgbColor(0, 0, 255), 4, 8)
        mappings = normalize_effect_mappings(
            {"rainbow": {"effect": "rainbow", "colors": [], "direction": "left"}}
        )
        payload = build_merge_payload(
            (FanGroup("aa:bb", 1), FanGroup("cc:dd", 3)),
            state,
            direction=0,
            effect_mappings=mappings,
        )
        self.assertEqual(payload["Direction"], 1)
        self.assertEqual(payload["DirectionList"], [1, 1])

    def test_additional_gcc_effect_mappings(self) -> None:
        expected = {
            "pulse": 4,
            "flash": 6,
            "double_flash": 5,
        }
        for mode, ui_effect in expected.items():
            with self.subTest(mode=mode):
                state = GccLightingState(1, mode, RgbColor(255, 0, 0), 8, 8)
                payload = build_merge_payload((FanGroup("aa:bb", 1),), state)
                self.assertEqual(payload["MergeMode"], ui_effect)
                self.assertEqual(payload["Color"][-1]["R"], 255)

    def test_double_flash_runway_uses_white_and_gcc_color(self) -> None:
        state = GccLightingState(11, "double_flash", RgbColor(255, 0, 128), 6, 8)
        payload = build_merge_payload((FanGroup("aa:bb", 1),), state)
        self.assertEqual(payload["MergeMode"], 5)
        self.assertEqual(len(payload["Color"]), 2)
        self.assertEqual(
            (payload["Color"][0]["R"], payload["Color"][0]["G"], payload["Color"][0]["B"]),
            (255, 255, 255),
        )
        self.assertEqual(
            (payload["Color"][1]["R"], payload["Color"][1]["G"], payload["Color"][1]["B"]),
            (255, 0, 128),
        )

    def test_flash_meteor_uses_only_the_gcc_color(self) -> None:
        state = GccLightingState(4, "flash", RgbColor(0, 64, 255), 6, 8)
        payload = build_merge_payload((FanGroup("aa:bb", 1),), state)
        self.assertEqual(payload["MergeMode"], 6)
        self.assertEqual(len(payload["Color"]), 1)
        self.assertEqual(
            (payload["Color"][0]["R"], payload["Color"][0]["G"], payload["Color"][0]["B"]),
            (0, 64, 255),
        )

    def test_cycle_defaults_to_rainbow_morph(self) -> None:
        state = GccLightingState(9, "cycle", RgbColor(255, 0, 0), 8, 8)
        payload = build_merge_payload((FanGroup("aa:bb", 1),), state)
        self.assertEqual(payload["MergeMode"], 2)
        self.assertEqual(payload["Color"], [])

    def test_cycle_can_preserve_old_color_cycle_palette(self) -> None:
        state = GccLightingState(9, "cycle", RgbColor(255, 0, 0), 8, 8)
        payload = build_merge_payload(
            (FanGroup("aa:bb", 1),), state, cycle_effect="color_cycle"
        )
        self.assertEqual(payload["MergeMode"], 9)
        self.assertEqual(len(payload["Color"]), 6)

    def test_cycle_rejects_unknown_mapping(self) -> None:
        state = GccLightingState(9, "cycle", RgbColor(255, 0, 0), 8, 8)
        with self.assertRaises(LConnectApiError):
            build_merge_payload(
                (FanGroup("aa:bb", 1),), state, cycle_effect="unknown"
            )

    def test_custom_static_source_can_target_breathing(self) -> None:
        state = GccLightingState(0, "static", RgbColor(12, 34, 56), 4, 8)
        mappings = normalize_effect_mappings(
            {"static": {"effect": "breathing", "colors": ["gcc"]}}
        )
        payload = build_merge_payload(
            (FanGroup("aa:bb", 1),), state, effect_mappings=mappings
        )
        self.assertEqual(payload["MergeMode"], 4)
        self.assertEqual(payload["Speed"], 5)
        self.assertEqual(
            (payload["Color"][0]["R"], payload["Color"][0]["G"], payload["Color"][0]["B"]),
            (12, 34, 56),
        )

    def test_custom_pulse_source_can_target_runway(self) -> None:
        state = GccLightingState(1, "pulse", RgbColor(255, 0, 128), 6, 8)
        mappings = normalize_effect_mappings(
            {"pulse": {"effect": "runway", "colors": ["gcc", "#00FF00"]}}
        )
        payload = build_merge_payload(
            (FanGroup("aa:bb", 1),), state, effect_mappings=mappings
        )
        self.assertEqual(payload["MergeMode"], 5)
        self.assertEqual(len(payload["Color"]), 2)
        self.assertEqual(payload["Color"][0]["R"], 255)
        self.assertEqual(payload["Color"][1]["G"], 255)

    def test_custom_effect_mapping_rejects_invalid_color(self) -> None:
        with self.assertRaises(LConnectApiError):
            normalize_effect_mappings(
                {"flash": {"effect": "meteor", "colors": ["red"]}}
            )

    def test_custom_color_cycle_accepts_palette(self) -> None:
        state = GccLightingState(9, "cycle", RgbColor(255, 0, 0), 8, 8)
        mappings = normalize_effect_mappings(
            {
                "cycle": {
                    "effect": "color_cycle",
                    "colors": ["#FF0000", "#00FF00", "#0000FF"],
                }
            }
        )
        payload = build_merge_payload(
            (FanGroup("aa:bb", 1),), state, effect_mappings=mappings
        )
        self.assertEqual(payload["MergeMode"], 9)
        self.assertEqual(len(payload["Color"]), 3)

    def test_gcc_off_uses_black_and_zero_brightness(self) -> None:
        state = GccLightingState(8, "off", RgbColor(255, 0, 0), 8, 8)
        payload = build_merge_payload((FanGroup("aa:bb", 1),), state)
        self.assertEqual(payload["MergeMode"], 3)
        self.assertEqual(payload["Brightness"], 0)
        self.assertEqual(payload["Speed"], 7)
        self.assertEqual(payload["Color"][0]["R"], 0)
        self.assertEqual(payload["Color"][0]["G"], 0)
        self.assertEqual(payload["Color"][0]["B"], 0)

    def test_gcc_off_can_run_a_mapped_merge_effect(self) -> None:
        state = GccLightingState(8, "off", RgbColor(255, 0, 128), 8, 8)
        mappings = normalize_effect_mappings(
            {"off": {"effect": "breathing", "colors": ["gcc"]}}
        )
        payload = build_merge_payload(
            (FanGroup("aa:bb", 1),),
            state,
            effect_mappings=mappings,
            off_behavior="mapped",
        )
        self.assertEqual(payload["MergeMode"], 4)
        self.assertEqual(payload["Brightness"], 255)
        self.assertEqual((payload["Color"][0]["R"], payload["Color"][0]["B"]), (255, 128))

    def test_gcc_off_can_run_a_mapped_group_effect(self) -> None:
        state = GccLightingState(8, "off", RgbColor(0, 255, 255), 6, 8)
        mappings = normalize_effect_mappings(
            {"off": {"effect": "river", "colors": ["gcc"]}},
            application_mode="parallel",
        )
        payload = build_group_payload(
            FanGroup("aa:bb:cc:dd:ee:ff", 3),
            state,
            effect_mappings=mappings,
            off_behavior="mapped",
        )
        self.assertEqual(payload["SLV3Mode"], 19)
        self.assertEqual(payload["Brightness"], 255)
        self.assertEqual(len(payload["Color"]), 3)

    def test_merge_payload_requires_a_group(self) -> None:
        state = GccLightingState(0, "static", RgbColor(255, 0, 0), 8, 8)
        with self.assertRaises(Exception):
            build_merge_payload((), state)

    def test_merge_write_uses_merge_service_request(self) -> None:
        api = CaptureApi()
        state = GccLightingState(0, "static", RgbColor(255, 0, 0), 8, 8)
        api.set_fan_merge_lighting(
            "LWireless-Controller", (FanGroup("aa:bb", 1),), state
        )
        self.assertEqual(api.query["action"], "Device")
        self.assertEqual(api.query["type"], "FanMergeLightingSetting")
        self.assertEqual(api.body["PortOrderList"], ["aa:bb"])
        self.assertNotIn("MacStr", api.body)

    def test_merge_write_rejects_false_service_response(self) -> None:
        api = FakeApi("false")
        state = GccLightingState(0, "static", RgbColor(255, 0, 0), 8, 8)
        with self.assertRaises(LConnectApiError):
            api.set_fan_merge_lighting(
                "LWireless-Controller", (FanGroup("aa:bb", 1),), state
            )

    def test_merge_write_accepts_empty_success_response(self) -> None:
        api = FakeApi("")
        state = GccLightingState(0, "static", RgbColor(255, 0, 0), 8, 8)
        response = api.set_fan_merge_lighting(
            "LWireless-Controller", (FanGroup("aa:bb", 1),), state
        )
        self.assertEqual(response, "")


if __name__ == "__main__":
    unittest.main()
