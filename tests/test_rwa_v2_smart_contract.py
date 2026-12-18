import unittest
from copy import deepcopy

from core.rwa_v2 import build_rwa_v2, validate_rwa_v2


class TestRwaV2SmartContract(unittest.TestCase):

    def valid_record(self):
        return build_rwa_v2(
            measurements={
                "smart": {
                    "status": "captured",
                    "captured_at": "2026-12-16T10:00:00Z",
                    "source": "smartctl",
                    "raw": {"smartctl": {"version": [7, 4]}},
                    "parsed": {"temperature": 35},
                    "parser_version": "1.0",
                }
            }
        )

    def test_valid_smart_data(self):
        self.assertEqual(validate_rwa_v2(self.valid_record()), [])

    def test_optional_fields_accept_none(self):
        record = self.valid_record()
        smart = record["measurements"]["smart"]

        for field in ("captured_at", "raw", "parser_version"):
            smart[field] = None

        self.assertEqual(validate_rwa_v2(record), [])

    def test_text_fields_reject_invalid_types(self):
        cases = (
            ("status", 123),
            ("status", ""),
            ("source", False),
            ("source", ""),
            ("captured_at", []),
            ("parser_version", {}),
        )

        for field, value in cases:
            with self.subTest(field=field, value=value):
                record = self.valid_record()
                record["measurements"]["smart"][field] = value
                self.assertTrue(validate_rwa_v2(record))

    def test_raw_must_be_dict_or_none(self):
        for value in ([], "raw", 123, False):
            with self.subTest(value=value):
                record = self.valid_record()
                record["measurements"]["smart"]["raw"] = value
                self.assertTrue(validate_rwa_v2(record))

    def test_parsed_must_be_dict(self):
        for value in (None, [], "parsed", 123, False):
            with self.subTest(value=value):
                record = self.valid_record()
                record["measurements"]["smart"]["parsed"] = value
                self.assertTrue(validate_rwa_v2(record))

    def test_unknown_status_is_preserved_and_accepted(self):
        record = self.valid_record()
        record["measurements"]["smart"]["status"] = "vendor_specific"
        self.assertEqual(validate_rwa_v2(record), [])

    def test_validation_does_not_mutate_smart(self):
        record = self.valid_record()
        before = deepcopy(record)

        validate_rwa_v2(record)

        self.assertEqual(record, before)


class TestRwaV2DataQualityContract(unittest.TestCase):

    def valid_record(self):
        return build_rwa_v2()

    def test_all_allowed_origins_are_accepted(self):
        origins = (
            "measured",
            "reported",
            "derived",
            "estimated",
            "legacy_unverified",
            "unknown",
        )

        for origin in origins:
            with self.subTest(origin=origin):
                record = self.valid_record()
                for dimension in record["measurements"]["data_quality"].values():
                    if isinstance(dimension, dict) and "origin" in dimension:
                        dimension["origin"] = origin

                self.assertEqual(validate_rwa_v2(record), [])

    def test_all_allowed_availability_values_are_accepted(self):
        values = (
            "available",
            "not_available",
            "not_collected",
            "unknown",
            "invalid_data",
        )

        for availability in values:
            with self.subTest(availability=availability):
                record = self.valid_record()
                for dimension in record["measurements"]["data_quality"].values():
                    if isinstance(dimension, dict) and "availability" in dimension:
                        dimension["availability"] = availability

                self.assertEqual(validate_rwa_v2(record), [])

    def test_invalid_origins_are_rejected(self):
        for value in ("garbage", "", 123, None, [], False):
            with self.subTest(value=value):
                record = self.valid_record()
                record["measurements"]["data_quality"]["samples"]["origin"] = value
                self.assertTrue(validate_rwa_v2(record))

    def test_invalid_availability_values_are_rejected(self):
        for value in ("missing", "", 123, None, [], False):
            with self.subTest(value=value):
                record = self.valid_record()
                record["measurements"]["data_quality"]["smart"]["availability"] = value
                self.assertTrue(validate_rwa_v2(record))

    def test_source_and_method_accept_text_or_none(self):
        for value in ("smartctl", "direct_read", None):
            with self.subTest(value=value):
                record = self.valid_record()
                quality = record["measurements"]["data_quality"]["smart"]
                quality["source"] = value
                quality["method"] = value
                self.assertEqual(validate_rwa_v2(record), [])

    def test_source_and_method_reject_invalid_values(self):
        for field in ("source", "method"):
            for value in ("", "   ", 123, [], {}, False):
                with self.subTest(field=field, value=value):
                    record = self.valid_record()
                    record["measurements"]["data_quality"]["smart"][field] = value
                    self.assertTrue(validate_rwa_v2(record))

    def test_missing_dimensions_are_rejected(self):
        for dimension in ("samples", "smart", "errors", "visual"):
            with self.subTest(dimension=dimension):
                record = self.valid_record()
                del record["measurements"]["data_quality"][dimension]
                self.assertTrue(validate_rwa_v2(record))

    def test_dimension_must_be_dict(self):
        for value in (None, [], "unknown", 123, False):
            with self.subTest(value=value):
                record = self.valid_record()
                record["measurements"]["data_quality"]["samples"] = value
                self.assertTrue(validate_rwa_v2(record))

    def test_data_quality_must_be_dict(self):
        for value in (None, [], "quality", 123, False):
            with self.subTest(value=value):
                record = self.valid_record()
                record["measurements"]["data_quality"] = value
                self.assertTrue(validate_rwa_v2(record))

    def test_extension_fields_are_preserved_and_accepted(self):
        record = self.valid_record()
        quality = record["measurements"]["data_quality"]
        quality["vendor_extension"] = {"revision": 2}
        quality["samples"]["vendor_note"] = "additional metadata"

        self.assertEqual(validate_rwa_v2(record), [])

    def test_validation_does_not_mutate_data_quality(self):
        record = self.valid_record()
        before = deepcopy(record)

        validate_rwa_v2(record)

        self.assertEqual(record, before)


if __name__ == "__main__":
    unittest.main()
