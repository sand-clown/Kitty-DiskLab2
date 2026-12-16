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


if __name__ == "__main__":
    unittest.main()
