import unittest
from copy import deepcopy

from core.rwa_v2 import build_rwa_v2, validate_rwa_v2


class TestRwaV2RootSectionsContract(unittest.TestCase):

    def valid_record(self):
        return build_rwa_v2()

    def test_valid_legacy_compatible_values(self):
        record = build_rwa_v2(
            meta={
                "created_at": "2026-12-16T10:00:00Z",
                "source": "live_scan",
                "app_version": "1.1.10",
            },
            device={
                "path": "/dev/sda",
                "model": "Test SSD",
                "serial": None,
                "drive_type": "ssd",
                "connection": "sata",
                "profile": "NVMe",
            },
            scan={
                "mode": "random",
                "block_size_bytes": 4096,
                "device_bytes": 1000000,
                "samples_total": 0,
                "scanned_bytes": 0,
                "duration_seconds": 0.0,
                "counts": {},
                "throughput_mbs": {},
                "latency_ms": {},
            },
        )
        self.assertEqual(validate_rwa_v2(record), [])

    def test_optional_known_fields_accept_none(self):
        record = build_rwa_v2(
            meta={
                "created_at": None,
                "source": None,
                "app_version": None,
            },
            device={
                "path": None,
                "model": None,
                "serial": None,
                "drive_type": None,
                "connection": None,
                "profile": None,
            },
            scan={
                "mode": None,
                "block_size_bytes": None,
                "device_bytes": None,
                "samples_total": None,
                "scanned_bytes": None,
                "duration_seconds": None,
                "counts": None,
                "throughput_mbs": None,
                "latency_ms": None,
            },
        )
        self.assertEqual(validate_rwa_v2(record), [])

    def test_invalid_text_fields(self):
        cases = (
            ("meta", "source", 123),
            ("device", "path", 123),
            ("device", "model", False),
            ("scan", "mode", []),
        )
        for section, field, value in cases:
            with self.subTest(section=section, field=field):
                record = self.valid_record()
                record[section][field] = value
                self.assertNotEqual(validate_rwa_v2(record), [])

    def test_invalid_integer_scan_fields(self):
        fields = (
            "block_size_bytes",
            "device_bytes",
            "samples_total",
            "scanned_bytes",
        )
        invalid_values = (-1, 1.5, "100", True)
        for field in fields:
            for value in invalid_values:
                with self.subTest(field=field, value=value):
                    record = self.valid_record()
                    record["scan"][field] = value
                    self.assertNotEqual(validate_rwa_v2(record), [])

    def test_invalid_duration_values(self):
        for value in (-1, "1.5", True, float("nan"), float("inf")):
            with self.subTest(value=value):
                record = self.valid_record()
                record["scan"]["duration_seconds"] = value
                self.assertNotEqual(validate_rwa_v2(record), [])

    def test_invalid_scan_mapping_fields(self):
        for field in ("counts", "throughput_mbs", "latency_ms"):
            with self.subTest(field=field):
                record = self.valid_record()
                record["scan"][field] = []
                self.assertNotEqual(validate_rwa_v2(record), [])

    def test_unknown_fields_are_preserved_and_accepted(self):
        record = build_rwa_v2(
            meta={"custom": {"nested": True}},
            device={"vendor_payload": [1, 2, 3]},
            scan={"custom_statistic": "legacy"},
        )
        self.assertEqual(record["meta"]["custom"], {"nested": True})
        self.assertEqual(record["device"]["vendor_payload"], [1, 2, 3])
        self.assertEqual(record["scan"]["custom_statistic"], "legacy")
        self.assertEqual(validate_rwa_v2(record), [])

    def test_validation_does_not_mutate_record(self):
        record = self.valid_record()
        record["device"]["path"] = "/dev/sda"
        record["scan"]["samples_total"] = 10
        before = deepcopy(record)

        validate_rwa_v2(record)

        self.assertEqual(record, before)


if __name__ == "__main__":
    unittest.main()
