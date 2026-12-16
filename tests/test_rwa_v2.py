import copy
import json
import unittest

from core.rwa_v2 import (
    RWA_V2_SCHEMA_VERSION,
    build_rwa_v2,
    migrate_rwa_v1_to_v2,
    normalize_sample_v2,
    validate_rwa_v2,
    rwa_v2_to_json,
)


class TestRwaV2(unittest.TestCase):

    def test_build_valid_record(self):
        rwa = build_rwa_v2()
        self.assertEqual(rwa["schema_version"], 2)
        self.assertEqual(validate_rwa_v2(rwa), [])

    def test_validate_missing_sections(self):
        errors = validate_rwa_v2({"schema_version": 2})
        self.assertTrue(any("meta" in e for e in errors))
        self.assertTrue(any("measurements" in e for e in errors))

    def test_null_is_not_zero(self):
        rwa = build_rwa_v2(
            spatial={"device_geometry": {"capacity_bytes": None}},
            metrics={"custom_zero": 0},
        )
        self.assertIsNone(rwa["spatial"]["device_geometry"]["capacity_bytes"])
        self.assertEqual(rwa["metrics"]["custom_zero"], 0)

    def test_extra_source_fields_preserved(self):
        sample = {"lba": 10, "vendor_field": "kept"}
        normalized = normalize_sample_v2(sample)
        self.assertEqual(normalized["vendor_field"], "kept")

    def test_old_and_new_sample_aliases(self):
        old = normalize_sample_v2({"index": 1, "lba": 20, "speed_mbs": 5})
        new = normalize_sample_v2({
            "index": 2, "lba_start": 30, "lba_count": 8,
            "throughput_mbs": 10,
        })
        self.assertEqual(old["lba_start"], 20)
        self.assertEqual(old["throughput_mbs"], 5)
        self.assertEqual(new["lba_count"], 8)
        self.assertEqual(new["throughput_mbs"], 10)

    def test_no_invented_historical_sample_length(self):
        sample = normalize_sample_v2({"index": 0, "lba": 100})
        self.assertIsNone(sample["lba_count"])
        self.assertIsNone(sample["length_bytes"])
        self.assertIsNone(sample["offset_bytes"])

    def test_migrate_complete_v1(self):
        old = {
            "schema_version": 1,
            "meta": {"run_id": "abc"},
            "device": {"path": "/dev/sda", "model": "Disk"},
            "scan": {"mode": "read", "block_size_bytes": 4096},
            "measurements": {
                "samples": [{"index": 0, "lba": 12, "speed_mbs": 20}],
                "smart": {"temperature": 35},
                "errors": [],
            },
            "metrics": {"legacy_metric": 10},
            "analyses": {"kat": {"classification": "normal"}},
        }
        new = migrate_rwa_v1_to_v2(old)
        self.assertEqual(new["schema_version"], 2)
        self.assertEqual(new["device"]["model"], "Disk")
        self.assertEqual(new["measurements"]["samples"][0]["lba_start"], 12)
        self.assertEqual(validate_rwa_v2(new), [])

    def test_migrate_incomplete_v1(self):
        new = migrate_rwa_v1_to_v2({"schema_version": 1})
        self.assertEqual(validate_rwa_v2(new), [])
        self.assertIsNone(new["spatial"]["device_geometry"]["capacity_bytes"])

    def test_analyses_preserved(self):
        analysis = {"kat": {"classification": "historical", "score": 17}}
        new = migrate_rwa_v1_to_v2({
            "schema_version": 1, "analyses": analysis,
        })
        self.assertEqual(new["analyses"], analysis)

    def test_smart_legacy_has_no_raw(self):
        new = migrate_rwa_v1_to_v2({
            "schema_version": 1,
            "measurements": {"smart": {"temperature": 40}},
        })
        smart = new["measurements"]["smart"]
        self.assertIsNone(smart["raw"])
        self.assertEqual(smart["status"], "parsed_only")
        self.assertEqual(smart["parsed"]["temperature"], 40)

    def test_historical_error_not_guessed(self):
        new = migrate_rwa_v1_to_v2({
            "schema_version": 1,
            "measurements": {"errors": [{"lba": 5, "msg": "UNC"}]},
        })
        error = new["measurements"]["errors"][0]
        self.assertEqual(error["category"], "unknown")
        self.assertEqual(error["message"], "UNC")
        self.assertEqual(error["lba_start"], 5)

    def test_second_migration_rejected(self):
        new = migrate_rwa_v1_to_v2({"schema_version": 1})
        with self.assertRaises(ValueError):
            migrate_rwa_v1_to_v2(new)

    def test_input_not_mutated(self):
        old = {
            "schema_version": 1,
            "measurements": {"samples": [{"lba": 7}]},
        }
        before = copy.deepcopy(old)
        migrate_rwa_v1_to_v2(old)
        self.assertEqual(old, before)

    def test_json_serialization(self):
        rwa = build_rwa_v2(metrics={"zero": 0, "unknown": None})
        serialized = rwa_v2_to_json(rwa)
        restored = json.loads(serialized)
        self.assertEqual(restored["metrics"]["zero"], 0)
        self.assertIsNone(restored["metrics"]["unknown"])

    def test_visual_map_not_fabricated(self):
        rwa = migrate_rwa_v1_to_v2({"schema_version": 1})
        visual = rwa["measurements"]["visual"]
        self.assertEqual(visual["status"], "not_collected")
        self.assertEqual(visual["buckets_expected"], 4096)
        self.assertIsNone(visual["buckets"])


if __name__ == "__main__":
    unittest.main()
