import unittest
from copy import deepcopy

from core.rwa_v2 import build_rwa_v2, validate_rwa_v2


class TestRwaV2SampleContract(unittest.TestCase):

    def setUp(self):
        self.valid = build_rwa_v2()

    def record_with_sample(self, sample):
        record = deepcopy(self.valid)
        record["measurements"]["samples"] = [sample]
        return record

    def test_valid_sample_fields_are_accepted(self):
        sample = {
            "index": 0,
            "lba_start": 100,
            "lba_count": 8,
            "offset_bytes": 51200,
            "length_bytes": 4096,
            "latency_ms": 2.5,
            "throughput_mbs": 12.5,
            "status": "OK",
        }

        self.assertEqual(validate_rwa_v2(self.record_with_sample(sample)), [])

    def test_optional_sample_values_can_be_none(self):
        sample = {
            "index": None,
            "lba_start": None,
            "lba_count": None,
            "offset_bytes": None,
            "length_bytes": None,
            "latency_ms": None,
            "throughput_mbs": None,
            "status": "UNKNOWN",
        }

        self.assertEqual(validate_rwa_v2(self.record_with_sample(sample)), [])

    def test_unknown_nonempty_status_is_preserved_as_valid_text(self):
        sample = {"status": "CUSTOM_STATUS"}

        self.assertEqual(validate_rwa_v2(self.record_with_sample(sample)), [])

    def test_empty_status_is_invalid(self):
        sample = {"status": ""}

        self.assertTrue(validate_rwa_v2(self.record_with_sample(sample)))

    def test_integer_fields_reject_negative_values(self):
        fields = (
            "index",
            "lba_start",
            "lba_count",
            "offset_bytes",
            "length_bytes",
        )

        for field in fields:
            with self.subTest(field=field):
                record = self.record_with_sample({field: -1})
                self.assertTrue(validate_rwa_v2(record))

    def test_integer_fields_reject_strings_and_booleans(self):
        fields = (
            "index",
            "lba_start",
            "lba_count",
            "offset_bytes",
            "length_bytes",
        )

        for field in fields:
            for value in ("100", True, False, 1.5):
                with self.subTest(field=field, value=value):
                    record = self.record_with_sample({field: value})
                    self.assertTrue(validate_rwa_v2(record))

    def test_measurement_fields_reject_negative_values(self):
        for field in ("latency_ms", "throughput_mbs"):
            with self.subTest(field=field):
                record = self.record_with_sample({field: -0.1})
                self.assertTrue(validate_rwa_v2(record))

    def test_measurement_fields_reject_non_numeric_values(self):
        for field in ("latency_ms", "throughput_mbs"):
            for value in ("1.5", True, False):
                with self.subTest(field=field, value=value):
                    record = self.record_with_sample({field: value})
                    self.assertTrue(validate_rwa_v2(record))

    def test_measurement_fields_reject_nan_and_infinity(self):
        for field in ("latency_ms", "throughput_mbs"):
            for value in (float("nan"), float("inf"), float("-inf")):
                with self.subTest(field=field, value=value):
                    record = self.record_with_sample({field: value})
                    self.assertTrue(validate_rwa_v2(record))

    def test_validation_does_not_modify_sample(self):
        sample = {
            "index": 0,
            "lba_start": -1,
            "latency_ms": float("nan"),
            "status": "",
        }
        record = self.record_with_sample(sample)
        before = deepcopy(record)

        validate_rwa_v2(record)

        self.assertEqual(record, before)


if __name__ == "__main__":
    unittest.main()
