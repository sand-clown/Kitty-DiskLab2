import unittest

from core.rwa_v2 import build_rwa_v2, migrate_rwa_v1_to_v2, validate_rwa_v2


class TestRwaV2Preservation(unittest.TestCase):

    def test_unknown_measurement_fields_survive_migration(self):
        old = {
            "schema_version": 1,
            "measurements": {
                "samples": [],
                "smart": {},
                "errors": [],
                "vendor_payload": {"source": "device", "value": 123},
            },
        }
        new = migrate_rwa_v1_to_v2(old)
        self.assertEqual(
            new["measurements"]["vendor_payload"],
            {"source": "device", "value": 123},
        )

    def test_error_details_are_not_discarded(self):
        details = ["raw", "diagnostic", {"vendor": 7}]
        new = migrate_rwa_v1_to_v2({
            "schema_version": 1,
            "measurements": {"errors": [{"details": details}]},
        })
        self.assertEqual(new["measurements"]["errors"][0]["details"], details)

    def test_unknown_error_category_is_preserved_but_not_trusted(self):
        new = migrate_rwa_v1_to_v2({
            "schema_version": 1,
            "measurements": {
                "errors": [{"category": "vendor_specific", "message": "x"}]
            },
        })
        error = new["measurements"]["errors"][0]
        self.assertEqual(error["category"], "unknown")
        self.assertEqual(error["original_category"], "vendor_specific")

    def test_partial_geometry_keeps_other_geometry_fields(self):
        new = build_rwa_v2(
            spatial={
                "device_geometry": {"logical_sector_size": 4096},
                "localization": "direct",
            }
        )
        geometry = new["spatial"]["device_geometry"]
        self.assertEqual(geometry["logical_sector_size"], 4096)
        self.assertIsNone(geometry["capacity_bytes"])
        self.assertIsNone(geometry["physical_sector_size"])
        self.assertIsNone(geometry["total_lba_count"])
        self.assertEqual(new["spatial"]["localization"], "direct")
        self.assertEqual(validate_rwa_v2(new), [])

    def test_measurement_extra_fields_are_not_mutated(self):
        extra = {"nested": [1, 2, 3]}
        rwa = build_rwa_v2(measurements={"vendor": extra})
        extra["nested"].append(4)
        self.assertEqual(rwa["measurements"]["vendor"], {"nested": [1, 2, 3]})


if __name__ == "__main__":
    unittest.main()
