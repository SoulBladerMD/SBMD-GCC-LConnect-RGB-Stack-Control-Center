import unittest

from gcc_lconnect_bridge.mystique_usb import (
    INIT_COMMANDS,
    MYSTIQUE_WINUSB_INTERFACE_GUID,
    _extract_guid_strings,
    build_config_payload,
    build_display_packet,
    build_packet,
    decode_machine_info_status,
    _fan_pump_field_map_pattern,
)


class MystiqueProtocolTests(unittest.TestCase):
    def test_packet_layout_and_checksum(self):
        packet = build_packet(0x0A, bytes.fromhex("ea070202022721"))

        self.assertEqual(len(packet), 48)
        self.assertEqual(packet[:10], bytes.fromhex("aa2e0aea070202022721"))
        self.assertEqual(packet[42:46], b"HIDC")
        self.assertEqual(int.from_bytes(packet[46:48], "little"), sum(packet[:46]) & 0xFFFF)

    def test_status_packet_matches_documented_checksum(self):
        packet = build_packet(0x10)

        self.assertEqual(packet[46:48], bytes.fromhex("0002"))

    def test_rotation_config_payloads(self):
        self.assertEqual(build_config_payload(0), bytes.fromhex("0100000124"))
        self.assertEqual(build_config_payload(180), bytes.fromhex("0100020124"))
        self.assertEqual(build_config_payload(270), bytes.fromhex("0100030124"))

        with self.assertRaises(ValueError):
            build_config_payload(45)

    def test_documented_status_decoding(self):
        decoded = decode_machine_info_status(bytes.fromhex("552e100002ff"))

        self.assertTrue(decoded.valid)
        self.assertEqual(decoded.rotation_degrees, 180)
        self.assertEqual(decoded.mode, 0xFF)

    def test_undocumented_zero_ack_is_not_misreported(self):
        decoded = decode_machine_info_status(bytes.fromhex("552e00000000"))

        self.assertFalse(decoded.valid)
        self.assertIsNone(decoded.rotation_degrees)
        self.assertIsNone(decoded.mode)

    def test_init_sequence_contains_cold_boot_mode_switch(self):
        self.assertEqual(INIT_COMMANDS[0], (0x12, b""))
        self.assertEqual(INIT_COMMANDS[-1], (0x0A, bytes.fromhex("ea070202022721")))
        self.assertEqual(len(INIT_COMMANDS), 13)

    def test_known_winusb_interface_guid_is_normalized(self):
        self.assertEqual(
            _extract_guid_strings(MYSTIQUE_WINUSB_INTERFACE_GUID.lower()),
            [MYSTIQUE_WINUSB_INTERFACE_GUID],
        )

    def test_display_packet_field_map(self):
        packet = build_display_packet(
            cpu_temp=44,
            cpu_usage=11,
            gpu_temp=33,
            ram_usage=38,
            cpu_mhz=5400,
        )

        self.assertEqual(len(packet), 48)
        self.assertEqual(packet[0:3], bytes.fromhex("aa2e01"))
        self.assertEqual(packet[3], 44)
        self.assertEqual(packet[6], 11)
        self.assertEqual(packet[9], 38)
        self.assertEqual(packet[14], 33)
        self.assertEqual(packet[21], 5)
        self.assertEqual(packet[23], 40)
        self.assertEqual(packet[42:46], b"HIDC")
        self.assertEqual(int.from_bytes(packet[46:48], "little"), sum(packet[:46]) & 0xFFFF)

    def test_voltage_mode_fields_use_integer_and_hundredths_bytes(self):
        packet = build_display_packet(
            cpu_temp=43,
            cpu_usage=10,
            gpu_temp=33,
            ram_usage=44,
            cpu_mhz=5400,
            fan_rpm=1403,
            pump_rpm=3341,
            voltage_3v3=3.324384,
            voltage_5v=5.07,
            voltage_12v=11.952,
        )

        self.assertEqual((packet[12], packet[11]), (3, 32))
        self.assertEqual((packet[15], packet[17]), (5, 7))
        self.assertEqual((packet[18], packet[20]), (11, 95))

    def test_explicit_fan_and_pump_candidates_are_little_endian(self):
        packet = build_display_packet(
            cpu_temp=42,
            cpu_usage=17,
            gpu_temp=33,
            ram_usage=44,
            cpu_mhz=5400,
            fan_rpm=1234,
            pump_rpm=3456,
        )

        self.assertEqual(int.from_bytes(packet[24:26], "little"), 1234)
        self.assertEqual(int.from_bytes(packet[27:29], "little"), 3456)
        self.assertEqual(int.from_bytes(packet[46:48], "little"), sum(packet[:46]) & 0xFFFF)

    def test_fan_pump_map_pattern_varies_fields_independently(self):
        first, first_description = _fan_pump_field_map_pattern(0)
        second_phase, second_description = _fan_pump_field_map_pattern(10)

        self.assertEqual(int.from_bytes(first[24:26], "little"), 1100)
        self.assertEqual(int.from_bytes(first[27:29], "little"), 3333)
        self.assertIn("A varies / B fixed", first_description)
        self.assertEqual(int.from_bytes(second_phase[24:26], "little"), 1444)
        self.assertEqual(int.from_bytes(second_phase[27:29], "little"), 3000)
        self.assertIn("A fixed / B varies", second_description)


if __name__ == "__main__":
    unittest.main()
