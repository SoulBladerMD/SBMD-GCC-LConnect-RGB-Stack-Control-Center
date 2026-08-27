import json
import struct
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from gcc_lconnect_bridge.deepcool_protocol_collector import (
    _find_asar_paths,
    _read_asar_index,
    _redact,
    collect_runtime_json,
    collect_sensorbridge_log_tail,
    scan_asar_sources,
    scan_file,
)


class DeepCoolProtocolCollectorTests(unittest.TestCase):
    def test_scanner_finds_ascii_and_utf16_without_returning_whole_file(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "app.asar"
            path.write_bytes(
                b"prefix CPU FanSpeed + Pump Speed suffix\x00"
                + "Gyroscopes are allowed".encode("utf-16le")
            )
            snippets = scan_file(path, "app.asar")

        keywords = {snippet.keyword for snippet in snippets}
        self.assertIn("cpu fanspeed", keywords)
        self.assertIn("gyroscope", keywords)
        self.assertTrue(all(len(snippet.text) < 4096 for snippet in snippets))

    def test_sensitive_values_are_redacted(self):
        text = _redact('token=nope password="supersecret" access_token=abcdef123456')

        self.assertNotIn("supersecret", text)
        self.assertNotIn("abcdef123456", text)

    def test_best_effort_asar_index(self):
        header = {
            "files": {
                "main.js": {"size": 4, "offset": "0"},
                "lib": {"files": {"device.js": {"size": 4, "offset": "4"}}},
            }
        }
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "app.asar"
            path.write_bytes(b"HEADER" + __import__("json").dumps(header).encode() + b"DATA")
            paths = _find_asar_paths(path)

        self.assertEqual(paths, ["lib", "lib/device.js", "main.js"])

    def test_asar_entry_offsets_and_bounded_source_scan(self):
        source = b'const dataDisplayType="CPU FanSpeed + Pump Speed";'
        header = {
            "files": {
                "out": {
                    "files": {
                        "renderer": {
                            "files": {
                                "index.js": {"size": len(source), "offset": "0"}
                            }
                        }
                    }
                }
            }
        }
        encoded = json.dumps(header, separators=(",", ":")).encode("utf-8")
        pickle_payload = struct.pack("<I", len(encoded) + 1) + encoded + b"\0"
        pickle_payload += b"\0" * ((4 - len(pickle_payload) % 4) % 4)
        header_pickle = struct.pack("<I", len(pickle_payload)) + pickle_payload
        prefix = struct.pack("<II", 4, len(header_pickle))

        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "app.asar"
            path.write_bytes(prefix + header_pickle + source)
            index = _read_asar_index(path)
            snippets, scanned = scan_asar_sources(path, "app.asar", index)

        self.assertEqual(index.content_offset, len(prefix) + len(header_pickle))
        self.assertEqual(index.entries[0].path, "out/renderer/index.js")
        self.assertEqual(scanned, 1)
        self.assertTrue(any(hit.keyword == "dataDisplayType" for hit in snippets))

    def test_runtime_json_snapshot_is_pretty_and_redacted(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            directory = root / "resources/service/x64"
            directory.mkdir(parents=True)
            (directory / "config.json").write_text(
                '{"port": 1234, "access_token": "abcdef123456"}',
                encoding="utf-8",
            )
            rendered = collect_runtime_json([root])

        self.assertIn('"port": 1234', rendered)
        self.assertIn("<redacted>", rendered)
        self.assertNotIn("abcdef123456", rendered)

    def test_sensorbridge_log_tail_keeps_only_matching_lines(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            directory = root / "resources/service/x64/logs-server"
            directory.mkdir(parents=True)
            (directory / "app_2026-08-26.log").write_text(
                "ordinary line\nFan RPM 1400\nSensor socket connected\n",
                encoding="utf-8",
            )
            rendered = collect_sensorbridge_log_tail([root])

        self.assertNotIn("ordinary line", rendered)
        self.assertIn("Fan RPM 1400", rendered)
        self.assertIn("Sensor socket connected", rendered)


if __name__ == "__main__":
    unittest.main()
