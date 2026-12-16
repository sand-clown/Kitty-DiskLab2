from __future__ import annotations

import unittest

from core.kat_analyzer import KAT_MODULE_NAME, KAT_VERSION, analyze_kat
from core.report_generator import ReportGenerator
from core.rwa_adapter import snap_to_rwa
from core.rwa_record import RWA_SCHEMA_VERSION, build_rwa, compute_metrics, set_analysis_result


class TestRwaKatGrPipeline(unittest.TestCase):
    def setUp(self) -> None:
        self.samples = [
            {"speed_mbs": 460.0, "latency_ms": 0.6, "status": "OK"},
            {"speed_mbs": 450.0, "latency_ms": 0.7, "status": "OK"},
            {"speed_mbs": 440.0, "latency_ms": 0.8, "status": "OK"},
            {"speed_mbs": 430.0, "latency_ms": 0.9, "status": "OK"},
            {"speed_mbs": 420.0, "latency_ms": 1.0, "status": "OK"},
            {"speed_mbs": 110.0, "latency_ms": 4.2, "status": "OK"},
            {"speed_mbs": 112.0, "latency_ms": 4.0, "status": "OK"},
            {"speed_mbs": 108.0, "latency_ms": 4.5, "status": "OK"},
            {"speed_mbs": 110.0, "latency_ms": 4.1, "status": "OK"},
        ]
        self.rwa = build_rwa(
            device={
                "path": "/dev/sda",
                "model": "WDC WDS240G2G0A-00JH30",
                "drive_type": "ssd",
                "connection": "sata",
                "profile": "SATA 3.2",
            },
            scan={
                "mode": "sequential",
                "block_size_bytes": 1048576,
                "duration_seconds": 9.0,
                "device_bytes": 240_057_409_536,
            },
            measurements={
                "samples": self.samples,
                "smart": {"health_status": "HEALTHY"},
                "errors": [],
            },
        )

    def test_rwa_separates_measurements_and_metrics(self) -> None:
        self.assertEqual(self.rwa["schema_version"], RWA_SCHEMA_VERSION)
        cov = self.rwa["metrics"]["coverage"]
        self.assertEqual(cov["samples_total"], 9)
        self.assertEqual(cov["counts"], {"OK": 9, "SLOW": 0, "UNC": 0})
        self.assertEqual(cov["scanned_bytes"], 9 * 1048576)
        self.assertEqual(cov["sectors_512"], (9 * 1048576) // 512)
        self.assertEqual(cov["sectors_4096"], (9 * 1048576) // 4096)

    def test_kat_output_is_language_neutral_and_versioned(self) -> None:
        res = analyze_kat(self.rwa)
        self.assertEqual(res["module"], KAT_MODULE_NAME)
        self.assertEqual(res["version"], KAT_VERSION)
        self.assertEqual(res["classification"], "buffer_drop")
        for forbidden_key in ("text_pl", "text_en", "report_lines", "message"):
            self.assertNotIn(forbidden_key, res)

    def test_report_generator_pl_en_and_modes(self) -> None:
        set_analysis_result(self.rwa, "kat", analyze_kat(self.rwa))
        gen = ReportGenerator()

        rep_pl = gen.generate(self.rwa, language="pl", mode="basic")
        self.assertIn("# Raport diagnostyczny", rep_pl["markdown"])
        self.assertIn("Spadek po buforze / pamięci podręcznej", rep_pl["markdown"])

        rep_en = gen.generate(self.rwa, language="en", mode="advanced")
        self.assertIn("# Diagnostic Report", rep_en["markdown"])
        self.assertIn("Post-buffer / cache throughput drop", rep_en["markdown"])
        self.assertIn("Technical details (advanced mode)", rep_en["markdown"])

    def test_snap_adapter_and_unc_classification(self) -> None:
        snap = {
            "device": "/dev/sdb",
            "model": "WD_BLACK SN770 1TB",
            "profile": "NVMe",
            "block_size": 4096,
            "duration_seconds": 3.5,
            "samples": [
                {"speed_mbs": 500.0, "latency_ms": 1.0, "status": "OK"},
                {"speed_mbs": 0.0, "latency_ms": 120.0, "status": "UNC"},
            ],
            "smart_highlights": {"health_status": "WARNING"},
        }
        rwa = snap_to_rwa(snap, run_kat=True)
        self.assertEqual(rwa["metrics"]["coverage"]["counts"]["UNC"], 1)
        self.assertEqual(rwa["analyses"]["kat"]["classification"], "media_errors")
        self.assertEqual(rwa["analyses"]["kat"]["severity"], "critical")

    def test_compute_metrics_without_samples_uses_scan_counts(self) -> None:
        m = compute_metrics(
            {"samples": [], "smart": {}, "errors": []},
            {"block_size_bytes": 1024, "samples_total": 4, "counts": {"OK": 3, "SLOW": 1, "UNC": 0}},
        )
        self.assertEqual(m["coverage"]["scanned_bytes"], 4096)



    def test_kat_detects_unstable_throughput_in_evidence(self) -> None:
        unstable_samples = [
            {"speed_mbs": 420.0, "latency_ms": 1.0, "status": "OK"},
            {"speed_mbs": 130.0, "latency_ms": 1.2, "status": "OK"},
            {"speed_mbs": 390.0, "latency_ms": 1.1, "status": "OK"},
            {"speed_mbs": 140.0, "latency_ms": 1.3, "status": "OK"},
            {"speed_mbs": 380.0, "latency_ms": 1.0, "status": "OK"},
            {"speed_mbs": 150.0, "latency_ms": 1.2, "status": "OK"},
        ]
        rwa = build_rwa(
            device={"path": "/dev/sda", "model": "WDC WDS240G2G0A-00JH30", "drive_type": "ssd", "connection": "sata"},
            scan={"mode": "sequential", "block_size_bytes": 1048576, "duration_seconds": 6.0},
            measurements={"samples": unstable_samples, "smart": {"health_status": "HEALTHY"}, "errors": []},
        )
        res = analyze_kat(rwa)
        self.assertEqual(res["classification"], "unstable_throughput")
        self.assertTrue(res["evidence"]["stability"]["is_unstable"])
        self.assertIn("speed_cv", res["evidence"]["stability"])

    def test_kat_detects_smart_warning_and_critical_signals(self) -> None:
        warn_rwa = build_rwa(
            device={"path": "/dev/sda", "model": "WDC WDS240G2G0A-00JH30", "drive_type": "ssd", "connection": "sata"},
            scan={"mode": "sequential", "block_size_bytes": 1048576, "duration_seconds": 2.0},
            measurements={
                "samples": [
                    {"speed_mbs": 450.0, "latency_ms": 0.8, "status": "OK"},
                    {"speed_mbs": 445.0, "latency_ms": 0.9, "status": "OK"},
                    {"speed_mbs": 448.0, "latency_ms": 0.8, "status": "OK"},
                    {"speed_mbs": 446.0, "latency_ms": 0.9, "status": "OK"},
                ],
                "smart": {"health_status": "OK", "reallocated_sectors": 3},
                "errors": [],
            },
        )
        warn_res = analyze_kat(warn_rwa)
        self.assertEqual(warn_res["classification"], "smart_warning")
        self.assertEqual(warn_res["evidence"]["smart"]["reallocated_sectors"], 3)

        crit_rwa = build_rwa(
            device={"path": "/dev/sda", "model": "WDC WDS240G2G0A-00JH30", "drive_type": "ssd", "connection": "sata"},
            scan={"mode": "sequential", "block_size_bytes": 1048576, "duration_seconds": 2.0},
            measurements={
                "samples": [{"speed_mbs": 450.0, "latency_ms": 0.8, "status": "OK"}],
                "smart": {"health_status": "OK", "offline_uncorrectable": 2},
                "errors": [],
            },
        )
        crit_res = analyze_kat(crit_rwa)
        self.assertEqual(crit_res["classification"], "media_errors")
        self.assertEqual(crit_res["severity"], "critical")
        self.assertEqual(crit_res["evidence"]["smart"]["offline_uncorrectable"], 2)


if __name__ == "__main__":
    unittest.main()
