import json
import unittest

from core.rwa_v2 import (
    build_rwa_v2,
    validate_rwa_v2,
    rwa_v2_to_json,
)


class TestRwaV2RoundTrip(unittest.TestCase):

    def test_empty_record_round_trip(self):
        record = build_rwa_v2()

        serialized = rwa_v2_to_json(record)
        restored = json.loads(serialized)

        self.assertEqual(restored, record)
        self.assertEqual(validate_rwa_v2(restored), [])

    def test_complete_record_round_trip(self):
        record = build_rwa_v2(
            meta={
                "source": "Kitty-DiskLab2",
                "description": "Diagnostyka dysku — test żółć",
                "confirmed": False,
                "zero_value": 0,
                "empty_text": "",
                "empty_list": [],
                "empty_object": {},
                "unknown_value": None,
            },
            device={
                "path": "/dev/sda",
                "model": "Test SSD",
                "capacity_bytes": 0,
                "serial": None,
            },
            scan={
                "mode": "random",
                "samples_total": 0,
                "duration_seconds": 0.0,
                "complete": False,
            },
            measurements={
                "samples": [
                    {
                        "index": 0,
                        "lba_start": 0,
                        "lba_count": 0,
                        "offset_bytes": 0,
                        "length_bytes": 0,
                        "latency_ms": 0.0,
                        "throughput_mbs": 0.0,
                        "status": "OK",
                    }
                ],
                "smart": {
                    "status": "parsed_only",
                    "captured_at": None,
                    "source": "legacy",
                    "raw": None,
                    "parsed": {
                        "temperature": 0,
                        "healthy": False,
                        "note": "Dane testowe — polskie znaki",
                    },
                    "parser_version": None,
                },
                "errors": [
                    {
                        "id": "test-error-1",
                        "category": "unknown",
                        "message": "",
                        "details": {
                            "zero": 0,
                            "false": False,
                            "null": None,
                            "empty": [],
                        },
                    }
                ],
                "visual": {
                    "status": "collected",
                    "buckets_expected": 4096,
                    "buckets": [0, 1, None],
                },
            },
            spatial={
                "device_geometry": {
                    "capacity_bytes": 0,
                    "logical_sector_size": None,
                    "physical_sector_size": 4096,
                    "total_lba_count": 0,
                },
                "scan_coverage": {
                    "percentage": 0.0,
                    "complete": False,
                },
                "regions": [],
                "localization": "unknown",
            },
            metrics={
                "version": 1,
                "status": "computed",
                "throughput": {"average": 0.0},
                "latency": {"average": None},
                "coverage": {"percentage": 0},
            },
            analyses={
                "kat": {
                    "classification": "unknown",
                    "confirmed": False,
                    "notes": ["Test", "Zażółć gęślą jaźń"],
                }
            },
        )

        serialized = rwa_v2_to_json(record)
        restored = json.loads(serialized)

        self.assertEqual(restored, record)
        self.assertEqual(validate_rwa_v2(restored), [])

    def test_json_preserves_zero_false_null_and_empty_values(self):
        record = build_rwa_v2(
            meta={
                "zero": 0,
                "false": False,
                "null": None,
                "empty_string": "",
                "empty_list": [],
                "empty_dict": {},
            }
        )

        restored = json.loads(rwa_v2_to_json(record))

        self.assertIs(restored["meta"]["zero"], 0)
        self.assertIs(restored["meta"]["false"], False)
        self.assertIsNone(restored["meta"]["null"])
        self.assertEqual(restored["meta"]["empty_string"], "")
        self.assertEqual(restored["meta"]["empty_list"], [])
        self.assertEqual(restored["meta"]["empty_dict"], {})

    def test_unicode_is_not_escaped(self):
        record = build_rwa_v2(
            meta={"description": "Zażółć gęślą jaźń — Łódź"}
        )

        serialized = rwa_v2_to_json(record)

        self.assertIn("Zażółć gęślą jaźń — Łódź", serialized)
        self.assertNotIn("\\\\u", serialized)

    def test_nan_and_infinity_are_rejected(self):
        for value in (float("nan"), float("inf"), float("-inf")):
            with self.subTest(value=value):
                record = build_rwa_v2(
                    meta={"invalid_number": value}
                )

                with self.assertRaises(ValueError):
                    rwa_v2_to_json(record)

    def test_round_trip_does_not_mutate_record(self):
        record = build_rwa_v2(
            meta={"nested": {"values": [1, 2, 3]}},
            analyses={"custom": {"active": True}},
        )

        original = json.loads(json.dumps(record))

        rwa_v2_to_json(record)

        self.assertEqual(record, original)


if __name__ == "__main__":
    unittest.main()
