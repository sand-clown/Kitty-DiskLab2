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
