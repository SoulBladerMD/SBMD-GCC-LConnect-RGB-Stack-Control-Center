from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from gcc_lconnect_bridge.config_manager import (
    bridge_effect_mappings,
    discover_lwireless_groups,
    effect_mappings_to_json,
    ensure_runtime_json,
    fan_groups_from_config,
    fan_groups_to_json,
    group_effect_mappings_from_config,
    group_effect_mappings_to_json,
    group_lighting_profiles_from_config,
    group_lighting_profiles_to_json,
    startup_pipeline_from_config,
    startup_pipeline_to_json,
)


class ConfigManagerTests(unittest.TestCase):
    def test_runtime_json_is_bootstrapped_from_tracked_example(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            runtime = directory / "config.json"
            example = directory / "config.example.json"
            example.write_text('{"groups": []}\n', encoding="utf-8")
            self.assertTrue(ensure_runtime_json(runtime))
            self.assertEqual(json.loads(runtime.read_text(encoding="utf-8")), {"groups": []})
            self.assertFalse(ensure_runtime_json(runtime))

    def test_legacy_startup_config_migrates_to_ordered_pipeline(self) -> None:
        items = startup_pipeline_from_config(
            {
                "enabled": {"icue": False},
                "paths": {"lconnect": r"C:\\LConnect.exe", "icue": r"C:\\iCUE.exe", "gcc": r"C:\\GCC.exe", "deepcool": r"C:\\DeepCool.exe"},
                "icue_settle_seconds": 17,
            }
        )
        self.assertEqual([item.id for item in items], ["lconnect", "icue", "gcc", "deepcool", "bridge"])
        self.assertFalse(items[1].enabled)
        self.assertEqual(items[1].settle_seconds, 17)
        self.assertEqual(startup_pipeline_to_json(items)[-1]["kind"], "bridge")

    def test_custom_startup_order_round_trips(self) -> None:
        raw = {
            "startup_pipeline": [
                {"id": "razer", "name": "Razer", "kind": "app", "enabled": True, "path": r"C:\\Razer.exe", "process_names": ["RazerAppEngine"], "settle_seconds": 9},
                {"id": "bridge", "name": "Bridge", "kind": "bridge", "enabled": True, "path": "", "process_names": [], "settle_seconds": 0},
            ]
        }
        items = startup_pipeline_from_config(raw)
        self.assertEqual([item.name for item in items], ["Razer", "Bridge"])
        self.assertEqual(startup_pipeline_to_json(items)[0]["settle_seconds"], 9)
    def test_effect_mappings_round_trip(self) -> None:
        mappings = bridge_effect_mappings(
            {
                "effect_mappings": {
                    "static": {"effect": "breathing", "colors": ["gcc"]}
                }
            }
        )
        encoded = effect_mappings_to_json(mappings)
        self.assertEqual(encoded["static"]["effect"], "breathing")
        self.assertEqual(encoded["double_flash"]["colors"], ["#FFFFFF", "gcc"])
        self.assertEqual(encoded["off"], {"effect": "static", "colors": ["gcc"]})

    def test_effect_direction_round_trips(self) -> None:
        mappings = bridge_effect_mappings(
            {
                "effect_mappings": {
                    "flash": {
                        "effect": "meteor",
                        "colors": ["gcc"],
                        "direction": 1,
                    }
                }
            }
        )
        self.assertEqual(mappings["flash"].direction, 1)
        self.assertEqual(effect_mappings_to_json(mappings)["flash"]["direction"], 1)

    def test_group_effect_profiles_round_trip_by_mac(self) -> None:
        profiles = group_effect_mappings_from_config(
            {
                "group_effect_mappings": {
                    "AA:BB:CC:DD:EE:FF": {
                        "static": {
                            "effect": "gradient_ribbon",
                            "colors": ["gcc", "#FF00FF"],
                        },
                        "off": {"effect": "river", "colors": ["gcc"]},
                    }
                }
            }
        )
        self.assertIn("aa:bb:cc:dd:ee:ff", profiles)
        self.assertEqual(profiles["aa:bb:cc:dd:ee:ff"]["static"].effect, "gradient_ribbon")
        encoded = group_effect_mappings_to_json(profiles)
        self.assertEqual(encoded["aa:bb:cc:dd:ee:ff"]["off"]["effect"], "river")

    def test_legacy_group_profile_migrates_to_entire_zone(self) -> None:
        profiles = group_lighting_profiles_from_config(
            {
                "group_effect_mappings": {
                    "AA:BB:CC:DD:EE:FF": {
                        "static": {"effect": "river", "colors": ["gcc"]}
                    }
                }
            }
        )
        profile = profiles["aa:bb:cc:dd:ee:ff"]
        self.assertEqual(profile.zone_mode, "entire")
        self.assertEqual(profile.entire["static"].effect, "river")
        self.assertEqual(profile.inner["static"].effect, "static")

    def test_split_group_profile_round_trips_independent_zone_directions(self) -> None:
        raw = {
            "group_lighting_profiles": {
                "AA:BB:CC:DD:EE:FF": {
                    "zone_mode": "split",
                    "entire": {},
                    "inner": {
                        "static": {
                            "effect": "meteor",
                            "colors": ["gcc"],
                            "direction": 1,
                        }
                    },
                    "outer": {
                        "static": {
                            "effect": "rainbow",
                            "colors": [],
                            "direction": 0,
                        }
                    },
                }
            }
        }
        profiles = group_lighting_profiles_from_config(raw)
        profile = profiles["aa:bb:cc:dd:ee:ff"]
        self.assertEqual(profile.zone_mode, "split")
        self.assertEqual(profile.inner["static"].direction, 1)
        self.assertEqual(profile.outer["static"].direction, 0)
        encoded = group_lighting_profiles_to_json(profiles)
        self.assertEqual(encoded["aa:bb:cc:dd:ee:ff"]["zone_mode"], "split")
        self.assertEqual(
            encoded["aa:bb:cc:dd:ee:ff"]["inner"]["static"]["effect"],
            "meteor",
        )

    def test_fan_groups_are_validated(self) -> None:
        groups = fan_groups_from_config(
            {"groups": [{"name": "Rear", "mac": "AA:BB:CC:DD:EE:FF", "fan_count": 1}]}
        )
        self.assertEqual(groups[0].mac, "aa:bb:cc:dd:ee:ff")
        self.assertEqual(groups[0].effective_led_count, 40)
        self.assertEqual(fan_groups_to_json(groups)[0]["led_count"], 40)
        with self.assertRaises(RuntimeError):
            fan_groups_from_config(
                {"groups": [{"name": "Bad", "mac": "not-a-mac", "fan_count": 1}]}
            )

    def test_discovers_groups_from_nested_lconnect_log_json(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            payload = {
                "d": {
                    "e": [
                        {"MacStr": "02:00:00:00:00:01", "FanNum": 1, "LedNum": 40, "LcdGroup": 1},
                        {
                            "MacStr": "02:00:00:00:00:02",
                            "FanNum": 3,
                            "LedNum": 120,
                            "LcdGroup": 2,
                            "BindLcd": True,
                        },
                    ]
                }
            }
            (directory / "L-Connect-Service-20260826.log").write_text(
                "2026-08-26 INFO " + json.dumps(payload) + "\n",
                encoding="utf-8",
            )
            groups = discover_lwireless_groups(directory)
        self.assertEqual([group.fan_count for group in groups], [1, 3])
        self.assertEqual([group.effective_led_count for group in groups], [40, 120])
        self.assertEqual(groups[1].mac, "02:00:00:00:00:02")
        self.assertIn("LCD", groups[1].name)


if __name__ == "__main__":
    unittest.main()
