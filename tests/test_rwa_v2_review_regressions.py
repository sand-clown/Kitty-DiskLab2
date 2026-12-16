import unittest

from core.rwa_v2 import (
    build_rwa_v2,
    normalize_sample_v2,
    validate_rwa_v2,
)


class TestRwaV2ReviewRegressions(unittest.TestCase):

    def test_empty_sample_status_is_preserved(self):
        sample = normalize_sample_v2({
            "index": 1,
            "lba": 100,
            "status": "",
        })

        self.assertEqual(sample["status"], "")

    def test_missing_sample_status_gets_default(self):
        sample = normalize_sample_v2({
            "index": 1,
            "lba": 100,
        })

        self.assertEqual(sample["status"], "UNKNOWN")

    def test_unhashable_localization_returns_validation_error(self):
        for value in ([], {}, [1, 2], {"value": "direct"}):
            with self.subTest(value=value):
                record = build_rwa_v2()
                record["spatial"]["localization"] = value

                errors = validate_rwa_v2(record)

                self.assertIsInstance(errors, list)
                self.assertTrue(errors)


if __name__ == "__main__":
    unittest.main()


class TestRwaV2MalformedSectionPreservation(unittest.TestCase):

    def test_invalid_root_sections_are_preserved(self):
        cases = {
            "device": ["legacy-device"],
            "scan": 123,
            "analyses": ["legacy-analysis"],
            "metrics": ["legacy-metrics"],
            "measurements": ["legacy-measurements"],
            "spatial": ["legacy-spatial"],
        }

        for field, value in cases.items():
            with self.subTest(field=field):
                record = build_rwa_v2(**{field: value})
                self.assertEqual(
                    record["meta"]["legacy_unparsed"][field],
                    value,
                )

    def test_invalid_visual_is_preserved(self):
        record = build_rwa_v2(
            measurements={"visual": "legacy-visual"}
        )

        self.assertEqual(
            record["measurements"]["legacy_unparsed"]["visual"],
            "legacy-visual",
        )

    def test_invalid_geometry_is_preserved(self):
        record = build_rwa_v2(
            spatial={"device_geometry": ["legacy-geometry"]}
        )

        self.assertEqual(
            record["spatial"]["legacy_unparsed"]["device_geometry"],
            ["legacy-geometry"],
        )

    def test_existing_legacy_unparsed_is_not_overwritten(self):
        record = build_rwa_v2(
            meta={"legacy_unparsed": {"previous": "kept"}},
            device="invalid-device",
            measurements={
                "legacy_unparsed": {"old_sample_data": "kept"}
            },
        )

        self.assertEqual(
            record["meta"]["legacy_unparsed"]["previous"],
            "kept",
        )
        self.assertEqual(
            record["meta"]["legacy_unparsed"]["device"],
            "invalid-device",
        )
        self.assertEqual(
            record["measurements"]["legacy_unparsed"]["old_sample_data"],
            "kept",
        )

    def test_invalid_section_input_is_not_mutated(self):
        source = {
            "meta": ["bad-meta"],
            "measurements": ["bad-measurements"],
            "spatial": ["bad-spatial"],
        }

        from copy import deepcopy
        original = deepcopy(source)

        build_rwa_v2(**source)

        self.assertEqual(source, original)
