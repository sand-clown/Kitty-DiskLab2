from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QDialog, QFileDialog, QMessageBox

from data_layer.models import ScanSample
from data_layer.store import DataStore
from i18n import Translator
from ui.main_window import MainWindow
from ui.summary_dialog import ScanSummaryDialog, _build_json_export_payload


def _get_qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication(sys.argv)
    return app


def _sample_snapshot(
    device_path: str,
    *,
    samples_count: int = 4,
    block_size: int = 1024 * 1024,
    random_sample_count: int | None = 250,
    profile_label: str = "NVMe PCIe SSD",
    smart_data: dict[str, Any] | None = None,
) -> dict[str, Any]:
    samples = [
        ScanSample(
            index=i,
            lba=i * 2048,
            latency_ms=0.8 + (0.2 * i),
            throughput_mbs=1800.0 - (50.0 * i),
            status="OK",
        )
        for i in range(samples_count)
    ]
    return {
        "selected_device": device_path,
        "device_model": "Test NVMe Drive",
        "device_serial": "SN-123456",
        "profile_label": profile_label,
        "block_size": block_size,
        "random_sample_count": random_sample_count,
        "scan_started_epoch": 1700000000.0,
        "samples": samples,
        "smart": smart_data
        or {
            "model": "Test NVMe Drive",
            "serial": "SN-123456",
            "power_on_hours": 1000,
            "percentage_used": 10,
        },
    }


def _save_report_for_device(reports_dir: Path, device_path: str, report_data: dict[str, Any]) -> str:
    reports_dir.mkdir(parents=True, exist_ok=True)
    safe_name = device_path.strip("/").replace("/", "_") or "device"
    out_file = reports_dir / f"{safe_name}_20261213_030000.json"
    out_file.write_text(
        json.dumps(report_data, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return str(out_file)


class TestSummaryReportAndButton(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = _get_qapp()

    def test_report_saved_with_five_sections_and_sectors(self) -> None:
        snap = _sample_snapshot("/dev/nvme0n1", samples_count=4, block_size=1024 * 1024)
        dlg = ScanSummaryDialog(snap, lang="pl")
        try:
            report = dlg.report_data

            with tempfile.TemporaryDirectory() as tmpdir:
                saved_path = _save_report_for_device(
                    Path(tmpdir) / "reports", "/dev/nvme0n1", report
                )
                loaded = json.loads(Path(saved_path).read_text(encoding="utf-8"))

            self.assertEqual(loaded["device"], "/dev/nvme0n1")
            self.assertEqual(loaded["scanned_bytes"], 4 * 1024 * 1024)
            self.assertEqual(
                loaded["sectors_estimate"]["sector_512"], (4 * 1024 * 1024) // 512
            )
            self.assertEqual(
                loaded["sectors_estimate"]["sector_4096"], (4 * 1024 * 1024) // 4096
            )
            self.assertIn("overview", loaded["sections"])
            self.assertGreaterEqual(len(loaded["sections"]["recommendations"]), 1)
            self.assertIn("label", loaded["sections"]["uptime_estimate"])
            self.assertIn("detail", loaded["sections"]["uptime_estimate"])

            txt = dlg.txt_report.toPlainText()
            for marker in (
                "[1. OPIS KOŃCOWY]",
                "[2. DANE Z CZASU SKANOWANIA]",
                "[3. ILOŚĆ SEKTORÓW I BLOKÓW]",
                "[4. ZALECENIA CO DO DYSKU]",
                "[5. PRZEWIDYWANY CZAS BEZAWARYJNEJ PRACY",
                "512 B",
                "4096 B",
            ):
                self.assertIn(marker, txt)
        finally:
            dlg.close()

    def test_report_survives_closing_dialog(self) -> None:
        store = DataStore()
        tr = Translator("pl")
        win = MainWindow(store, tr)
        try:
            reports_by_device: dict[str, dict[str, Any]] = {}
            opened_count = 0
            dialogs_created: list[ScanSummaryDialog] = []

            def open_summary_for(dev_path: str) -> None:
                nonlocal opened_count
                rep = reports_by_device.get(dev_path)
                self.assertIsNotNone(rep)
                dlg = ScanSummaryDialog(
                    _sample_snapshot(dev_path, samples_count=2),
                    lang="pl",
                    parent=win,
                )
                dialogs_created.append(dlg)
                dlg.report_data = rep
                dlg.txt_report.setPlainText(dlg._format_readable_report())
                with patch.object(dlg, "exec", return_value=QDialog.DialogCode.Rejected):
                    dlg.exec()
                opened_count += 1

            win.on_open_summary = open_summary_for

            snap = _sample_snapshot("/dev/sdb", samples_count=2)
            initial_dlg = ScanSummaryDialog(snap, lang="pl", parent=win)
            dialogs_created.append(initial_dlg)
            reports_by_device["/dev/sdb"] = dict(initial_dlg.report_data)
            win.set_summary_available("/dev/sdb", True, initial_dlg.report_data["generated_at"])

            win.btn_summary.click()
            self.assertEqual(opened_count, 1)
            self.assertIn("/dev/sdb", reports_by_device)
            self.assertTrue(win.btn_summary.isEnabled())

            win.btn_summary.click()
            self.assertEqual(opened_count, 2)
            self.assertEqual(reports_by_device["/dev/sdb"]["samples_total"], 2)

            for d in dialogs_created:
                d.close()
        finally:
            win.close()

    def test_summary_button_state_per_selected_device(self) -> None:
        store = DataStore()
        tr = Translator("pl")
        win = MainWindow(store, tr)
        try:
            reports_by_device = {
                "/dev/sda": {"generated_at": "2026-12-13T03:00:00", "samples_total": 10},
            }

            def sync_for_device(dev_path: str | None) -> None:
                if dev_path and dev_path in reports_by_device:
                    win.set_summary_available(
                        dev_path, True, reports_by_device[dev_path]["generated_at"]
                    )
                else:
                    win.set_summary_available(dev_path, False, "")

            sync_for_device("/dev/sdb")
            self.assertFalse(win.btn_summary.isEnabled())

            sync_for_device("/dev/sda")
            self.assertTrue(win.btn_summary.isEnabled())
            self.assertIn("/dev/sda", win.btn_summary.toolTip())

            sync_for_device("/dev/sdb")
            self.assertFalse(win.btn_summary.isEnabled())
        finally:
            win.close()

    def test_save_txt_writes_report_to_selected_path(self) -> None:
        dlg = ScanSummaryDialog({"device": "/dev/sdb", "model": "Hitachi"}, lang="pl")
        try:
            expected_text = "PODSUMOWANIE SKANU\nUNC=0, SLOW=0"
            dlg.txt_report.setPlainText(expected_text)

            with tempfile.TemporaryDirectory() as tmpdir:
                target_file = Path(tmpdir) / "custom_scan_report.txt"
                with (
                    patch.object(
                        QFileDialog,
                        "getSaveFileName",
                        staticmethod(lambda *args, **kwargs: (str(target_file), "Text (*.txt)")),
                    ),
                    patch.object(
                        QMessageBox,
                        "information",
                        staticmethod(lambda *args, **kwargs: QMessageBox.StandardButton.Ok),
                    ),
                ):
                    dlg._save_txt()

                self.assertTrue(target_file.exists())
                self.assertEqual(target_file.read_text(encoding="utf-8"), expected_text)
        finally:
            dlg.close()

    def test_highlighting_skips_zero_counters_and_colors_nonzero(self) -> None:
        dlg = ScanSummaryDialog({"device": "/dev/sdb", "model": "Hitachi"}, lang="pl")
        try:
            lines = [
                "Wyniki próbek: OK=250, SLOW=0, UNC=0, łącznie=250",
                "Wyniki próbek: OK=247, SLOW=3, UNC=0, łącznie=250",
                "UNC: 1 sektor uszkodzony",
            ]
            dlg.txt_report.setPlainText("\n".join(lines))
            dlg._apply_report_highlighting()

            doc = dlg.txt_report.document()
            colors_by_line: list[list[str]] = []
            block = doc.begin()
            while block.isValid():
                it = block.begin()
                line_colors: list[str] = []
                while not it.atEnd():
                    frag = it.fragment()
                    if frag.text().strip():
                        line_colors.append(frag.charFormat().foreground().color().name())
                    it += 1
                if line_colors:
                    colors_by_line.append(line_colors)
                block = block.next()

            self.assertNotIn("#b45309", colors_by_line[0])
            self.assertNotIn("#c92a2a", colors_by_line[0])
            self.assertIn("#b45309", colors_by_line[1])
            self.assertIn("#c92a2a", colors_by_line[2])
        finally:
            dlg.close()


    def _assert_scan_classification(self, snap, expected_code, expected_counts):
        dlg = ScanSummaryDialog(snap, lang="pl")
        try:
            report = dlg.report_data
            counts = report.get("sections", {}).get("counts", {})

            self.assertEqual(counts, expected_counts)

            result = ScanSummaryDialog._classify_report_signals(
                report,
                report.get("smart_full_dump", {}),
                unc_n=int(counts.get("UNC", 0)),
                slow_n=int(counts.get("SLOW", 0)),
                is_pl=True,
            )
            self.assertEqual(result["code"], expected_code)

            text = dlg.txt_report.toPlainText()
            if expected_code == "UNKNOWN":
                self.assertIn("NIEOCENIONY — BRAK DANYCH SKANU", text)
                self.assertNotIn("Dysk DOBRY", text)
            elif expected_code == "HEALTHY":
                self.assertIn("Dysk DOBRY", text)
            elif expected_code == "WARNING":
                self.assertIn("Dysk WYMAGA UWAGI", text)
                self.assertIn("Wynik: WYMAGA UWAGI", text)
                self.assertNotIn("KRYTYCZNY / BŁĘDY", text)
            elif expected_code == "CRITICAL":
                self.assertIn("KRYTYCZNY / BŁĘDY", text)
                self.assertNotIn("Dysk DOBRY", text)
        finally:
            dlg.close()

    def test_empty_scan_is_not_assessed(self) -> None:
        snap = _sample_snapshot("/dev/sda", samples_count=0)
        self._assert_scan_classification(
            snap, "UNKNOWN", {"OK": 0, "SLOW": 0, "UNC": 0}
        )

    def test_ok_samples_are_classified_healthy(self) -> None:
        snap = _sample_snapshot("/dev/sda", samples_count=4)
        self._assert_scan_classification(
            snap, "HEALTHY", {"OK": 4, "SLOW": 0, "UNC": 0}
        )

    def test_slow_sample_without_unc_is_warning(self) -> None:
        snap = _sample_snapshot("/dev/sda", samples_count=0)
        snap["samples"] = [
            ScanSample(
                index=0,
                lba=0,
                latency_ms=120.0,
                throughput_mbs=10.0,
                status="SLOW",
            )
        ]
        self._assert_scan_classification(
            snap, "WARNING", {"OK": 0, "SLOW": 1, "UNC": 0}
        )

    def test_unc_sample_is_classified_critical(self) -> None:
        snap = _sample_snapshot("/dev/sda", samples_count=0)
        snap["samples"] = [
            ScanSample(
                index=0,
                lba=0,
                latency_ms=500.0,
                throughput_mbs=0.0,
                status="UNC",
            )
        ]
        self._assert_scan_classification(
            snap, "CRITICAL", {"OK": 0, "SLOW": 0, "UNC": 1}
        )


if __name__ == "__main__":
    unittest.main()


class TestRwaJsonExportPayload(unittest.TestCase):
    def _rwa(self) -> dict[str, Any]:
        return {
            "schema_version": 1,
            "meta": {"source": "test", "app_version": "1.1.6"},
            "device": {"path": "/dev/sda", "model": "Test SSD"},
            "scan": {"mode": "random", "samples_total": 1},
            "measurements": {
                "samples": [{"speed_mbs": 100.0, "status": "OK"}],
                "smart": {"health_status": "HEALTHY"},
                "errors": [],
            },
            "metrics": {
                "throughput": {"avg_mbs": 100.0},
                "latency": {"avg_ms": 1.0},
                "coverage": {"samples_total": 1},
            },
            "analyses": {"kat": {"classification": "buffer_drop"}},
        }

    def test_canonical_rwa_and_presentation_are_exported_separately(self) -> None:
        report = {
            "device": "/dev/sda",
            "kat": {"classification": "buffer_drop"},
            "smart_highlights": {"health_status": "WARNING"},
            "recommendations": ["Wykonać kopię zapasową"],
            "macacz": {"status": "WARNING"},
            "sections": {"overview": "Test"},
            "rwa": self._rwa(),
        }
        original = __import__("copy").deepcopy(report)

        payload = _build_json_export_payload(report)

        self.assertEqual(payload["schema_version"], 1)
        self.assertIn("device", payload)
        self.assertIn("scan", payload)
        self.assertIn("measurements", payload)
        self.assertIn("metrics", payload)
        self.assertEqual(
            payload["analyses"]["kat"]["classification"], "buffer_drop"
        )
        self.assertNotIn("rwa", payload["presentation"])
        self.assertEqual(
            payload["presentation"]["kat"]["classification"], "buffer_drop"
        )
        self.assertIn("smart_highlights", payload["presentation"])
        self.assertIn("recommendations", payload["presentation"])
        self.assertIn("macacz", payload["presentation"])
        self.assertEqual(report, original)
        import json
        json.dumps(payload, ensure_ascii=False)

    def test_missing_nested_rwa_uses_snapshot_fallback(self) -> None:
        snap = self._rwa()
        report = {
            "device": "/dev/sda",
            "recommendations": ["Test fallback"],
        }

        payload = _build_json_export_payload(report, snap)

        self.assertEqual(payload["schema_version"], 1)
        self.assertEqual(payload["device"]["path"], "/dev/sda")
        self.assertEqual(
            payload["presentation"]["recommendations"], ["Test fallback"]
        )
        import json
        json.dumps(payload, ensure_ascii=False)

    def test_invalid_rwa_without_snapshot_preserves_legacy_format(self) -> None:
        report = {
            "device": "/dev/sdb",
            "rwa": {"schema_version": 1},
            "recommendations": ["Legacy"],
        }

        payload = _build_json_export_payload(report)

        self.assertEqual(payload["device"], "/dev/sdb")
        self.assertEqual(payload["recommendations"], ["Legacy"])
        self.assertNotIn("presentation", payload)
