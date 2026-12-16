import unittest
from copy import deepcopy

from core.rwa_adapter import snap_to_rwa
from core.rwa_record import build_rwa
from core.rwa_v2 import migrate_rwa_v1_to_v2, validate_rwa_v2


class TestRwaV2RealLegacyData(unittest.TestCase):

    def test_migrate_record_created_by_v1_builder(self):
        samples = [
            {"index": 0, "lba": 0, "speed_mbs": 460.0,
             "latency_ms": 0.6, "status": "OK"},
            {"index": 1, "lba": 2048, "speed_mbs": 110.0,
             "latency_ms": 4.2, "status": "OK"},
            {"index": 2, "lba": 4096, "speed_mbs": 0.0,
             "latency_ms": 500.0, "status": "UNC"},
        ]

        old = build_rwa(
            device={
                "path": "/dev/sda",
                "model": "WDC WDS240G2G0A-00JH30",
                "drive_type": "ssd",
                "connection": "sata",
            },
            scan={
                "mode": "sequential",
                "block_size_bytes": 1048576,
                "duration_seconds": 9.0,
                "device_bytes": 240057409536,
            },
            measurements={
                "samples": samples,
                "smart": {"health_status": "HEALTHY"},
                "errors": [{"lba": 4096, "msg": "UNC"}],
            },
            analyses={
                "kat": {
                    "classification": "media_errors",
                    "severity": "critical",
                }
            },
        )

        migrated = migrate_rwa_v1_to_v2(old)

        self.assertEqual(validate_rwa_v2(migrated), [])
        self.assertEqual(migrated["device"]["path"], "/dev/sda")
        self.assertEqual(migrated["device"]["model"],
                         "WDC WDS240G2G0A-00JH30")
        self.assertEqual(len(migrated["measurements"]["samples"]), 3)

        first = migrated["measurements"]["samples"][0]
        self.assertEqual(first["lba_start"], 0)
        self.assertIsNone(first["lba_count"])
        self.assertIsNone(first["length_bytes"])
        self.assertIsNone(first["offset_bytes"])

        smart = migrated["measurements"]["smart"]
        self.assertEqual(smart["status"], "parsed_only")
        self.assertIsNone(smart["raw"])
        self.assertEqual(smart["parsed"]["health_status"], "HEALTHY")

        error = migrated["measurements"]["errors"][0]
        self.assertEqual(error["lba_start"], 4096)
        self.assertEqual(error["message"], "UNC")
        self.assertEqual(error["category"], "unknown")

        self.assertEqual(
            migrated["analyses"]["kat"]["classification"],
            "media_errors",
        )
        self.assertEqual(migrated["metrics"]["status"], "legacy_unverified")

    def test_migrate_snapshot_from_v1_adapter(self):
        snapshot = {
            "device": "/dev/sdb",
            "model": "WD_BLACK SN770 1TB",
            "profile": "NVMe",
            "block_size": 4096,
            "duration_seconds": 3.5,
            "samples": [
                {"index": 0, "lba": 100, "speed_mbs": 500.0,
                 "latency_ms": 1.0, "status": "OK"},
                {"index": 1, "lba": 200, "speed_mbs": 0.0,
                 "latency_ms": 120.0, "status": "UNC"},
            ],
            "smart_highlights": {"health_status": "WARNING"},
            "errors": [{"lba": 200, "msg": "UNC"}],
        }

        old = snap_to_rwa(snapshot, run_kat=False)
        migrated = migrate_rwa_v1_to_v2(old)

        self.assertEqual(validate_rwa_v2(migrated), [])
        self.assertEqual(migrated["device"]["path"], "/dev/sdb")
        self.assertEqual(migrated["device"]["model"],
                         "WD_BLACK SN770 1TB")
        self.assertEqual(migrated["scan"]["mode"], "sequential")
        self.assertEqual(len(migrated["measurements"]["samples"]), 2)
        self.assertEqual(
            migrated["measurements"]["samples"][1]["lba_start"], 200
        )
        self.assertEqual(
            migrated["measurements"]["smart"]["parsed"]["health_status"],
            "WARNING",
        )

    def test_unc_is_not_inferred_from_legacy_error_message(self):
        old = {
            "schema_version": 1,
            "measurements": {
                "samples": [],
                "smart": {},
                "errors": [{"lba": 500, "msg": "UNC"}],
            },
        }

        migrated = migrate_rwa_v1_to_v2(old)
        error = migrated["measurements"]["errors"][0]

        self.assertEqual(error["message"], "UNC")
        self.assertEqual(error["category"], "unknown")
        self.assertEqual(error["lba_start"], 500)

    def test_missing_geometry_and_visual_data_remain_unknown(self):
        old = {
            "schema_version": 1,
            "device": {"path": "/dev/sdc"},
            "measurements": {
                "samples": [],
                "smart": {},
                "errors": [],
            },
        }

        migrated = migrate_rwa_v1_to_v2(old)

        geometry = migrated["spatial"]["device_geometry"]
        self.assertIsNone(geometry["capacity_bytes"])
        self.assertIsNone(geometry["logical_sector_size"])
        self.assertIsNone(geometry["physical_sector_size"])
        self.assertIsNone(geometry["total_lba_count"])

        visual = migrated["measurements"]["visual"]
        self.assertEqual(visual["status"], "not_collected")
        self.assertIsNone(visual["buckets"])

    def test_migration_does_not_mutate_realistic_source_record(self):
        old = {
            "schema_version": 1,
            "device": {"path": "/dev/sda"},
            "measurements": {
                "samples": [{"index": 0, "lba": 10, "status": "OK"}],
                "smart": {"temperature": 35},
                "errors": [{"lba": 20, "msg": "retry"}],
            },
            "analyses": {"custom": {"note": "preserve"}},
        }
        original = deepcopy(old)

        migrate_rwa_v1_to_v2(old)

        self.assertEqual(old, original)


if __name__ == "__main__":
    unittest.main()
