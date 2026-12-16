import unittest
import json

from core.rwa_v2 import (
    migrate_rwa_v1_to_v2,
    validate_rwa_v2,
    rwa_v2_to_json,
)


class TestRwaV2MalformedLegacy(unittest.TestCase):

    def test_malformed_sample_is_preserved(self):
        old = {
            "schema_version": 1,
            "measurements": {
                "samples": [
                    {"index": 0, "lba": 100, "status": "OK"},
                    "damaged-sample",
                    123,
                ],
                "smart": {},
                "errors": [],
            },
        }

        migrated = migrate_rwa_v1_to_v2(old)
        samples = migrated["measurements"]["samples"]

        self.assertEqual(len(samples), 3)
        self.assertEqual(samples[1]["legacy_original_value"],
                         "damaged-sample")
        self.assertEqual(samples[2]["legacy_original_value"], 123)

    def test_malformed_smart_is_preserved_without_fake_raw(self):
        old = {
            "schema_version": 1,
            "measurements": {
                "samples": [],
                "smart": ["invalid", "smart", "payload"],
                "errors": [],
            },
        }

        migrated = migrate_rwa_v1_to_v2(old)
        smart = migrated["measurements"]["smart"]

        self.assertEqual(smart["status"], "invalid_data")
        self.assertIsNone(smart["raw"])
        self.assertEqual(
            smart["legacy_original_value"],
            ["invalid", "smart", "payload"],
        )

    def test_malformed_samples_container_is_preserved(self):
        old = {
            "schema_version": 1,
            "measurements": {
                "samples": {"unexpected": "mapping"},
                "smart": {},
                "errors": [],
            },
        }

        migrated = migrate_rwa_v1_to_v2(old)

        self.assertEqual(
            migrated["measurements"]["legacy_unparsed"]["samples"],
            {"unexpected": "mapping"},
        )

    def test_malformed_errors_container_is_preserved(self):
        old = {
            "schema_version": 1,
            "measurements": {
                "samples": [],
                "smart": {},
                "errors": "damaged-errors",
            },
        }

        migrated = migrate_rwa_v1_to_v2(old)

        self.assertEqual(
            migrated["measurements"]["legacy_unparsed"]["errors"],
            "damaged-errors",
        )

    def test_preserved_malformed_data_remains_json_serializable(self):
        old = {
            "schema_version": 1,
            "measurements": {
                "samples": [None, {"lba": 10}],
                "smart": ["invalid"],
                "errors": [],
            },
        }

        migrated = migrate_rwa_v1_to_v2(old)

        self.assertEqual(validate_rwa_v2(migrated), [])
        serialized = rwa_v2_to_json(migrated)
        self.assertIsInstance(json.loads(serialized), dict)


if __name__ == "__main__":
    unittest.main()
