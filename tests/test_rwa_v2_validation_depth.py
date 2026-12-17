import unittest
from copy import deepcopy

from core.rwa_v2 import (
    build_rwa_v2,
    validate_rwa_v2,
)


class TestRwaV2ValidationDepth(unittest.TestCase):

    def setUp(self):
        self.valid = build_rwa_v2()

    def test_missing_geometry_fields_are_detected(self):
        record = deepcopy(self.valid)
        record["spatial"]["device_geometry"].pop("logical_sector_size")

        errors = validate_rwa_v2(record)

        self.assertTrue(errors)

    def test_geometry_must_be_a_dictionary(self):
        record = deepcopy(self.valid)
        record["spatial"]["device_geometry"] = []

        errors = validate_rwa_v2(record)

        self.assertTrue(errors)


    def test_geometry_rejects_invalid_integer_values(self):
        invalid_values = [True, False, -1, 1.5, "4096"]

        for field in ("capacity_bytes", "total_lba_count"):
            for value in invalid_values:
                with self.subTest(field=field, value=value):
                    record = deepcopy(self.valid)
                    record["spatial"]["device_geometry"][field] = value
                    errors = validate_rwa_v2(record)
                    self.assertTrue(errors, (field, value))

    def test_sector_sizes_must_be_positive_integers_or_none(self):
        invalid_values = [True, False, 0, -1, 1.5, "512"]

        for field in ("logical_sector_size", "physical_sector_size"):
            for value in invalid_values:
                with self.subTest(field=field, value=value):
                    record = deepcopy(self.valid)
                    record["spatial"]["device_geometry"][field] = value
                    errors = validate_rwa_v2(record)
                    self.assertTrue(errors, (field, value))

    def test_geometry_accepts_none_for_unknown_values(self):
        record = deepcopy(self.valid)

        record["spatial"]["device_geometry"] = {
            "capacity_bytes": None,
            "logical_sector_size": None,
            "physical_sector_size": None,
            "total_lba_count": None,
        }

        self.assertEqual(validate_rwa_v2(record), [])

    def test_geometry_accepts_zero_capacity_and_lba_count(self):
        record = deepcopy(self.valid)
        geometry = record["spatial"]["device_geometry"]

        geometry["capacity_bytes"] = 0
        geometry["logical_sector_size"] = 512
        geometry["physical_sector_size"] = 512
        geometry["total_lba_count"] = 0

        self.assertEqual(validate_rwa_v2(record), [])

    def test_geometry_detects_inconsistent_capacity(self):
        record = deepcopy(self.valid)
        geometry = record["spatial"]["device_geometry"]

        geometry.update({
            "capacity_bytes": 1024 * 1024,
            "logical_sector_size": 512,
            "physical_sector_size": 4096,
            "total_lba_count": 100,
        })

        errors = validate_rwa_v2(record)

        self.assertTrue(any("capacity_bytes" in error for error in errors))

    def test_geometry_does_not_check_consistency_when_value_is_unknown(self):
        record = deepcopy(self.valid)
        geometry = record["spatial"]["device_geometry"]

        geometry.update({
            "capacity_bytes": 1024,
            "logical_sector_size": 512,
            "physical_sector_size": None,
            "total_lba_count": None,
        })

        self.assertEqual(validate_rwa_v2(record), [])

    def test_samples_must_contain_dictionaries(self):
        record = deepcopy(self.valid)
        record["measurements"]["samples"] = ["damaged"]

        errors = validate_rwa_v2(record)

        self.assertTrue(errors)

    def test_smart_required_fields_are_detected(self):
        record = deepcopy(self.valid)
        record["measurements"]["smart"] = {"status": "parsed_only"}

        errors = validate_rwa_v2(record)

        self.assertTrue(errors)

    def test_visual_required_fields_are_detected(self):
        record = deepcopy(self.valid)
        record["measurements"]["visual"] = {"status": "collected"}

        errors = validate_rwa_v2(record)

        self.assertTrue(errors)

    def test_invalid_localization_is_detected(self):
        record = deepcopy(self.valid)
        record["spatial"]["localization"] = "precise_guess"

        errors = validate_rwa_v2(record)

        self.assertTrue(errors)

    def test_regions_must_be_a_list(self):
        record = deepcopy(self.valid)
        record["spatial"]["regions"] = {}

        errors = validate_rwa_v2(record)

        self.assertTrue(errors)


if __name__ == "__main__":
    unittest.main()
