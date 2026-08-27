import json
import tempfile
import unittest
from pathlib import Path

from gcc_lconnect_bridge.mystique_sensors import (
    DeepCoolSensorJsonSource,
    parse_sensor_snapshot,
)


def sample_snapshot():
    return {
        "CPU [#0]: Intel Core Ultra 9 285K": {
            "Average Effective Clock": {"VALUE": 4874.58},
            "P-core 0 Clock": {"VALUE": 5400.0},
            "P-core 1 Clock": {"VALUE": 5500.0},
        },
        "CPU [#0]: Intel Core Ultra 9 285K: DTS": {
            "CPU Package": {"VALUE": 55.0}
        },
        "GIGABYTE Z890 AORUS ELITE WIFI7 (ITE IT8696E)": {
            "+3.3V": {"VALUE": 3.324384},
            "+5V": {"VALUE": 5.07},
            "+12V": {"VALUE": 11.952},
            "Fan6": {"VALUE": 1403.0},
            "CPU_OPT": {"VALUE": 3341.0},
        },
        "GPU [#1]: NVIDIA GeForce RTX 5080": {
            "GPU Temperature": {"VALUE": 32.765625}
        },
        "System: GIGABYTE Z890 AORUS ELITE WIFI7": {
            "Physical Memory Load": {"VALUE": 44.2}
        },
    }


class MystiqueSensorTests(unittest.TestCase):
    def test_target_machine_snapshot_maps_all_layout_fields(self):
        telemetry = parse_sensor_snapshot(
            sample_snapshot(),
            cpu_usage=10.4,
            cpu_fan_sensor="Fan6",
            pump_sensor="CPU_OPT",
            source_age_seconds=0.25,
        )

        self.assertEqual(telemetry.cpu_temp, 55)
        self.assertEqual(telemetry.cpu_usage, 10)
        self.assertEqual(telemetry.cpu_mhz, 5500)
        self.assertEqual(telemetry.ram_usage, 44)
        self.assertEqual(telemetry.gpu_temp, 33)
        self.assertEqual(telemetry.fan_rpm, 1403)
        self.assertEqual(telemetry.pump_rpm, 3341)
        self.assertAlmostEqual(telemetry.voltage_3v3, 3.324384)
        self.assertAlmostEqual(telemetry.voltage_5v, 5.07)
        self.assertAlmostEqual(telemetry.voltage_12v, 11.952)

    def test_json_source_reads_utf8_snapshot(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "sensor.json"
            path.write_text(json.dumps(sample_snapshot()), encoding="utf-8")
            source = DeepCoolSensorJsonSource(path)
            telemetry = source.read()

        self.assertEqual(telemetry.fan_rpm, 1403)
        self.assertEqual(telemetry.pump_rpm, 3341)


if __name__ == "__main__":
    unittest.main()
