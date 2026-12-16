import unittest

from core.rwa_v2 import migrate_rwa_v1_to_v2


class TestRwaV2RootPreservation(unittest.TestCase):

    def test_unknown_root_fields_survive(self):
        old = {
            "schema_version": 1,
            "custom_source": {"vendor": "example", "revision": 7},
            "measurements": {},
        }
        new = migrate_rwa_v1_to_v2(old)
        self.assertEqual(
            new["meta"]["legacy_extra_fields"]["custom_source"],
            {"vendor": "example", "revision": 7},
        )

    def test_existing_meta_migration_information_is_preserved(self):
        old = {
            "schema_version": 1,
            "meta": {
                "created_at": "2026-01-01T10:00:00Z",
                "migration": {"source": "older_import"},
            },
        }
        new = migrate_rwa_v1_to_v2(old)
        self.assertEqual(
            new["meta"]["migration"]["source_schema_version"], 1
        )
        self.assertEqual(
            new["meta"]["migration"]["method"],
            "migrate_rwa_v1_to_v2",
        )
        self.assertEqual(
            new["meta"]["legacy_migration"],
            {"source": "older_import"},
        )

    def test_original_metadata_survives(self):
        old = {
            "schema_version": 1,
            "meta": {
                "created_at": "2026-01-01T10:00:00Z",
                "source": "archived_scan",
                "app_version": "1.0.0",
                "custom": "keep",
            },
        }
        new = migrate_rwa_v1_to_v2(old)
        self.assertEqual(new["meta"]["created_at"], "2026-01-01T10:00:00Z")
        self.assertEqual(new["meta"]["source"], "archived_scan")
        self.assertEqual(new["meta"]["app_version"], "1.0.0")
        self.assertEqual(new["meta"]["custom"], "keep")


if __name__ == "__main__":
    unittest.main()
