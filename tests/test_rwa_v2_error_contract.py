import unittest
from copy import deepcopy

from core.rwa_v2 import (
    build_rwa_v2,
    migrate_rwa_v1_to_v2,
    validate_rwa_v2,
)


class TestRwaV2ErrorContract(unittest.TestCase):

    def setUp(self):
        self.valid = build_rwa_v2()

    def record_with_error(self, error):
        record = deepcopy(self.valid)
        base_error = {
            "id": "error-1",
            "source": "scanner",
            "category": "unknown",
        }
        base_error.update(error)
        record["measurements"]["errors"] = [base_error]
        return record

    def test_valid_error_is_accepted(self):
        error = {
            "id": "error-1",
            "timestamp": "2026-12-16T10:00:00Z",
            "source": "scanner",
            "category": "read_error",
            "code": "EIO",
            "message": "Read failed",
            "lba_start": 100,
            "lba_count": 8,
            "related_sample": 3,
            "details": {"errno": 5},
        }

        self.assertEqual(validate_rwa_v2(self.record_with_error(error)), [])

    def test_legacy_error_without_optional_fields_is_accepted(self):
        migrated = migrate_rwa_v1_to_v2({
            "schema_version": 1,
            "measurements": {
                "errors": [{"lba": 500, "msg": "UNC"}],
            },
        })

        error = migrated["measurements"]["errors"][0]

        self.assertEqual(error["category"], "unknown")
        self.assertEqual(error["message"], "UNC")
        self.assertEqual(validate_rwa_v2(migrated), [])

    def test_unknown_original_category_does_not_invalidate_migrated_error(self):
        migrated = migrate_rwa_v1_to_v2({
            "schema_version": 1,
            "measurements": {
                "errors": [{"category": "vendor_specific", "message": "x"}],
            },
        })

        error = migrated["measurements"]["errors"][0]

        self.assertEqual(error["category"], "unknown")
        self.assertEqual(error["original_category"], "vendor_specific")
        self.assertEqual(validate_rwa_v2(migrated), [])

    def test_error_details_accept_json_structures(self):
        for details in (
            None,
            [],
            ["raw", {"vendor": 7}],
            {"errno": 5},
            "legacy details",
        ):
            with self.subTest(details=details):
                record = self.record_with_error({"details": details})
                self.assertEqual(validate_rwa_v2(record), [])

    def test_error_lba_fields_reject_negative_values(self):
        for field in ("lba_start", "lba_count"):
            with self.subTest(field=field):
                record = self.record_with_error({field: -1})
                self.assertTrue(validate_rwa_v2(record))

    def test_error_lba_fields_reject_invalid_types(self):
        for field in ("lba_start", "lba_count"):
            for value in ("100", True, False, 1.5):
                with self.subTest(field=field, value=value):
                    record = self.record_with_error({field: value})
                    self.assertTrue(validate_rwa_v2(record))

    def test_error_text_fields_reject_empty_or_non_text_values(self):
        for field in ("id", "source", "category"):
            for value in ("", "   ", 123, False):
                with self.subTest(field=field, value=value):
                    record = self.record_with_error({field: value})
                    self.assertTrue(validate_rwa_v2(record))

    def test_error_category_must_be_known(self):
        record = self.record_with_error({"category": "vendor_specific"})

        self.assertTrue(validate_rwa_v2(record))

    def test_error_optional_text_fields_accept_none(self):
        error = {
            "id": "error-1",
            "source": "scanner",
            "category": "unknown",
            "code": None,
            "message": None,
            "timestamp": None,
            "lba_start": None,
            "lba_count": None,
            "related_sample": None,
            "details": {},
        }

        self.assertEqual(validate_rwa_v2(self.record_with_error(error)), [])

    def test_validation_does_not_modify_error(self):
        error = {
            "id": "",
            "category": "invalid",
            "lba_start": -1,
            "details": ["original"],
        }
        record = self.record_with_error(error)
        before = deepcopy(record)

        validate_rwa_v2(record)

        self.assertEqual(record, before)


if __name__ == "__main__":
    unittest.main()
