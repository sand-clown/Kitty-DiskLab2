import unittest
from copy import deepcopy

from core.rwa_v2 import migrate_rwa_v1_to_v2


class TestRwaV2MigrationMalformedSections(unittest.TestCase):

    def test_invalid_known_sections_are_preserved(self):
        cases = {
            "meta": ["BAD_META"],
            "device": ["BAD_DEVICE"],
            "scan": ["BAD_SCAN"],
            "measurements": ["BAD_MEASUREMENTS"],
            "spatial": ["BAD_SPATIAL"],
            "metrics": ["BAD_METRICS"],
            "analyses": ["BAD_ANALYSES"],
        }

        for section, original in cases.items():
            with self.subTest(section=section):
                source = {
                    "schema_version": 1,
                    section: deepcopy(original),
                }

                migrated = migrate_rwa_v1_to_v2(source)

                self.assertEqual(
                    migrated["meta"]["legacy_unparsed"][section],
                    original,
                )

    def test_invalid_meta_does_not_remove_migration_metadata(self):
        migrated = migrate_rwa_v1_to_v2({
            "schema_version": 1,
            "meta": ["BAD_META"],
        })

        self.assertEqual(
            migrated["meta"]["legacy_unparsed"]["meta"],
            ["BAD_META"],
        )
        self.assertEqual(
            migrated["meta"]["migration"]["source_schema_version"],
            1,
        )
        self.assertEqual(
            migrated["meta"]["migration"]["target_schema_version"],
            2,
        )

    def test_invalid_metrics_are_preserved_without_fake_legacy_metrics(self):
        migrated = migrate_rwa_v1_to_v2({
            "schema_version": 1,
            "metrics": ["BAD_METRICS"],
        })

        self.assertEqual(
            migrated["meta"]["legacy_unparsed"]["metrics"],
            ["BAD_METRICS"],
        )
        self.assertEqual(
            migrated["metrics"]["status"],
            "legacy_unverified",
        )
        self.assertEqual(
            migrated["metrics"]["legacy_metrics"],
            {},
        )

    def test_invalid_measurements_are_preserved(self):
        original = ["BAD_MEASUREMENTS"]

        migrated = migrate_rwa_v1_to_v2({
            "schema_version": 1,
            "measurements": deepcopy(original),
        })

        self.assertEqual(
            migrated["meta"]["legacy_unparsed"]["measurements"],
            original,
        )

    def test_migration_does_not_mutate_source(self):
        source = {
            "schema_version": 1,
            "meta": ["BAD_META"],
            "device": ["BAD_DEVICE"],
            "scan": ["BAD_SCAN"],
            "measurements": ["BAD_MEASUREMENTS"],
            "spatial": ["BAD_SPATIAL"],
            "metrics": ["BAD_METRICS"],
            "analyses": ["BAD_ANALYSES"],
        }
        original = deepcopy(source)

        migrate_rwa_v1_to_v2(source)

        self.assertEqual(source, original)


if __name__ == "__main__":
    unittest.main()


class TestRwaV2MigrationMixedData(unittest.TestCase):

    def test_malformed_section_and_valid_sections_coexist(self):
        source = {
            "schema_version": 1,
            "meta": ["BAD_META"],
            "device": {
                "path": "/dev/sda",
                "model": "TEST DISK",
            },
            "scan": {
                "mode": "random",
                "block_size": 1048576,
            },
            "measurements": {
                "samples": [
                    {"index": 0, "lba": 100, "status": "OK"}
                ],
                "smart": {"temperature": 35},
                "errors": [],
            },
            "analyses": {"legacy_analysis": {"result": "unknown"}},
        }

        migrated = migrate_rwa_v1_to_v2(source)

        self.assertEqual(
            migrated["meta"]["legacy_unparsed"]["meta"],
            ["BAD_META"],
        )
        self.assertEqual(migrated["device"]["path"], "/dev/sda")
        self.assertEqual(migrated["device"]["model"], "TEST DISK")
        self.assertEqual(migrated["scan"]["mode"], "random")
        self.assertEqual(len(migrated["measurements"]["samples"]), 1)
        self.assertEqual(
            migrated["measurements"]["smart"]["parsed"]["temperature"],
            35,
        )
        self.assertIn("legacy_analysis", migrated["analyses"])

    def test_existing_legacy_unparsed_is_preserved(self):
        source = {
            "schema_version": 1,
            "meta": {
                "legacy_unparsed": {
                    "older_data": ["OLD"],
                    "another_field": {"value": 123},
                },
            },
            "device": ["BAD_DEVICE"],
        }

        migrated = migrate_rwa_v1_to_v2(source)
        preserved = migrated["meta"]["legacy_unparsed"]

        self.assertEqual(preserved["older_data"], ["OLD"])
        self.assertEqual(
            preserved["another_field"],
            {"value": 123},
        )
        self.assertEqual(preserved["device"], ["BAD_DEVICE"])

    def test_previous_migration_metadata_is_preserved(self):
        source = {
            "schema_version": 1,
            "meta": {
                "migration": {
                    "method": "previous_migration",
                    "custom": "keep_me",
                },
                "legacy_unparsed": {"old": "data"},
            },
        }

        migrated = migrate_rwa_v1_to_v2(source)

        self.assertEqual(
            migrated["meta"]["legacy_migration"]["method"],
            "previous_migration",
        )
        self.assertEqual(
            migrated["meta"]["legacy_migration"]["custom"],
            "keep_me",
        )
        self.assertEqual(
            migrated["meta"]["migration"]["target_schema_version"],
            2,
        )
        self.assertEqual(
            migrated["meta"]["legacy_unparsed"]["old"],
            "data",
        )

    def test_malformed_metrics_and_valid_metrics_are_not_confused(self):
        source = {
            "schema_version": 1,
            "metrics": ["BAD_METRICS"],
            "device": {"path": "/dev/sdb"},
        }

        migrated = migrate_rwa_v1_to_v2(source)

        self.assertEqual(
            migrated["meta"]["legacy_unparsed"]["metrics"],
            ["BAD_METRICS"],
        )
        self.assertEqual(
            migrated["metrics"]["legacy_metrics"],
            {},
        )
        self.assertEqual(migrated["device"]["path"], "/dev/sdb")
