import unittest
from dataclasses import dataclass

from data_layer.kat_classifier import klasyfikator_anomali_transferu, run_kat_analysis


@dataclass
class _Sample:
    index: int
    lba: int | None
    latency_ms: float
    throughput_mbs: float
    status: str = "OK"


class KATThreeLayerTests(unittest.TestCase):
    def test_insufficient_data_is_valid_result(self) -> None:
        samples = [_Sample(0, 100, 1.0, 200.0), _Sample(1, 200, 1.1, 195.0)]
        rep = klasyfikator_anomali_transferu().analyze(samples, snap={})
        self.assertEqual(rep.primary_classification, "insufficient_data")
        self.assertEqual(rep.layer3_diagnostics[0].category, "undetermined")

    def test_buffer_drop_with_sequential_context_and_no_destructive_advice(self) -> None:
        speeds = [450.0] * 4 + [110.0] * 26
        samples = [_Sample(i, i * 256, 1.2, v) for i, v in enumerate(speeds)]
        out = run_kat_analysis(
            samples,
            snap={"start_lba": 0, "end_lba": 26 * 256},
            macacz_info={"access_mode": "sequential", "io_op": "write", "drive_type": "ssd"},
        )
        self.assertEqual(out["primary_classification"], "buffer_drop")
        self.assertEqual(out["layer3_diagnostics"][0]["category"], "characteristic")
        joined = " ".join(
            f["rationale_pl"] + " " + f["next_step_pl"] for f in out["layer3_diagnostics"]
        ).lower()
        self.assertNotIn("wyzerow", joined)
        self.assertNotIn("trim", joined)

    def test_lba_localization_and_random_scan_limitation(self) -> None:
        samples = [
            _Sample(0, 500_000, 2.0, 300.0),
            _Sample(1, 900_000, 85.0, 40.0),
            _Sample(2, 900_256, 90.0, 38.0),
            _Sample(3, 1_200_000, 2.1, 305.0),
            _Sample(4, 1_500_000, 2.0, 298.0),
            _Sample(5, 1_800_000, 2.2, 302.0),
        ]
        rep = klasyfikator_anomali_transferu().analyze(
            samples,
            snap={"start_lba": 0, "end_lba": 2_000_000},
            macacz_info={"access_mode": "random", "io_op": "read", "drive_type": "ssd"},
        )
        self.assertTrue(any("losowy" in lim.lower() for lim in rep.limitations))
        dip_findings = [f for f in rep.layer3_diagnostics if f.classification == "local_dips"]
        self.assertTrue(dip_findings)
        self.assertEqual(dip_findings[0].location.lba_start, 900_000)
        self.assertFalse(dip_findings[0].location.is_exact_surface_order)

    def test_macacz_low_confidence_and_usb_ssd_rotational_limitation(self) -> None:
        samples = [_Sample(i, i * 512, 1.5, 180.0) for i in range(10)]
        rep = klasyfikator_anomali_transferu().analyze(
            samples,
            snap={"start_lba": 0, "end_lba": 10_000},
            macacz_info={
                "access_mode": "sequential",
                "io_op": "read",
                "drive_type": "ssd",
                "connection": "usb",
                "is_usb": True,
                "rotational": 1,
                "confidence": "low",
            },
        )
        joined = " ".join(rep.limitations).lower()
        self.assertIn("rotational=1", joined)
        self.assertIn("niska pewność", joined)
