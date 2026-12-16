import unittest
from types import SimpleNamespace

import main
from ui.summary_dialog import ScanSummaryDialog


def _make_sample(lba: int, throughput_mbs: float, latency_ms: float, status: str = "OK") -> SimpleNamespace:
    return SimpleNamespace(
        lba=lba,
        throughput_mbs=throughput_mbs,
        latency_ms=latency_ms,
        status=status,
    )


class TestKatReportSection(unittest.TestCase):
    def test_build_disk_report_includes_kat_payload(self) -> None:
        samples = [
            _make_sample(0, 480.0, 0.4),
            _make_sample(100_000, 475.0, 0.5),
            _make_sample(200_000, 140.0, 3.2),
            _make_sample(300_000, 138.0, 3.4),
        ]
        snap = {
            "selected_device": "/dev/sda",
            "progress_pct": 100.0,
            "block_size": 4096,
            "profile_label": "Sequential Read",
            "samples": samples,
        }

        report = main.build_disk_report("/dev/sda", snap=snap)

        self.assertIn("kat", report)
        self.assertIsInstance(report["kat"], dict)
        self.assertIn("primary_classification", report["kat"])

    def _build_dialog_with_kat(self, lang: str) -> ScanSummaryDialog:
        kat_payload = {
            "primary_classification": "buffer_drop",
            "confidence": 0.91,
            "lba_range": "LBA 200000 - 300000",
            "is_exact_surface_order": True,
            "layer3_diagnostics": [
                {
                    "classification": "buffer_drop",
                    "category": "construction",
                    "severity": "info",
                    "confidence": 0.91,
                    "location": {
                        "lba_start": 200000,
                        "lba_end": 300000,
                        "label": "LBA 200000 - 300000",
                        "is_exact_surface_order": True,
                    },
                    "rationale_pl": "Spadek transferu po wyczerpaniu bufora SLC.",
                    "rationale_en": "Transfer drop after SLC cache exhaustion.",
                    "next_step_pl": "Nie wymagany TRIM ani zerowanie.",
                    "next_step_en": "No TRIM or zero-fill required.",
                }
            ],
            "limitations": [
                "Analiza oparta na próbkach odczytu z bieżącego przebiegu.",
            ],
        }
        snap = {
            "selected_device": "/dev/sda",
            "samples": [
                _make_sample(0, 480.0, 0.4),
                _make_sample(200_000, 140.0, 3.2),
            ],
            "kat": kat_payload,
        }
        report_data = {
            "device": "/dev/sda",
            "model": "WDC Test SSD",
            "scan_mode": "SEQ",
            "block_size_bytes": 4096,
            "kat": kat_payload,
        }

        dlg = ScanSummaryDialog.__new__(ScanSummaryDialog)
        dlg.snap = snap
        dlg.lang = lang
        dlg.report_data = report_data
        return dlg

    def test_readable_report_contains_kat_section_pl(self) -> None:
        dlg = self._build_dialog_with_kat("pl")
        text = dlg._format_readable_report()

        self.assertIn("KAT", text)
        self.assertIn("buffer_drop", text)
        self.assertIn("0.91", text)
        self.assertIn("200000", text)
        self.assertIn("300000", text)
        self.assertIn("Warstwa 3", text)
        self.assertIn("Ograniczenia", text)

    def test_readable_report_contains_kat_section_en(self) -> None:
        dlg = self._build_dialog_with_kat("en")
        text = dlg._format_readable_report()

        self.assertIn("KAT", text)
        self.assertIn("buffer_drop", text)
        self.assertIn("0.91", text)
        self.assertIn("200000", text)
        self.assertIn("300000", text)
        self.assertIn("Layer 3", text)
        self.assertIn("limitations", text.lower())


if __name__ == "__main__":
    unittest.main()
