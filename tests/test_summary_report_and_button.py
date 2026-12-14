from __future__ import annotations

import json
import os
import sys
from typing import Any

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QDialog

from data_layer.models import ScanSample
from data_layer.store import DataStore
from i18n import Translator
from ui.main_window import MainWindow
from ui.summary_dialog import ScanSummaryDialog


@pytest.fixture(scope="module")
def qapp() -> QApplication:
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


def _save_report_for_device(reports_dir, device_path: str, report_data: dict[str, Any]) -> str:
    reports_dir.mkdir(parents=True, exist_ok=True)
    safe_name = device_path.strip("/").replace("/", "_") or "device"
    out_file = reports_dir / f"{safe_name}_20261213_030000.json"
    out_file.write_text(
        json.dumps(report_data, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return str(out_file)


def test_report_saved_with_five_sections_and_sectors(qapp, tmp_path) -> None:
    snap = _sample_snapshot("/dev/nvme0n1", samples_count=4, block_size=1024 * 1024)
    dlg = ScanSummaryDialog(snap, lang="pl")
    report = dlg.report_data

    saved_path = _save_report_for_device(tmp_path / "reports", "/dev/nvme0n1", report)
    loaded = json.loads(open(saved_path, encoding="utf-8").read())

    assert loaded["device"] == "/dev/nvme0n1"
    assert loaded["scanned_bytes"] == 4 * 1024 * 1024
    assert loaded["sectors_estimate"]["sector_512"] == (4 * 1024 * 1024) // 512
    assert loaded["sectors_estimate"]["sector_4096"] == (4 * 1024 * 1024) // 4096
    assert "overview" in loaded["sections"]
    assert len(loaded["sections"]["recommendations"]) >= 1
    assert "label" in loaded["sections"]["uptime_estimate"]
    assert "detail" in loaded["sections"]["uptime_estimate"]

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
        assert marker in txt


def test_report_survives_closing_dialog(qapp, monkeypatch) -> None:
    store = DataStore()
    tr = Translator("pl")
    win = MainWindow(store, tr)

    reports_by_device: dict[str, dict[str, Any]] = {}
    opened_count = 0

    def open_summary_for(dev_path: str) -> None:
        nonlocal opened_count
        rep = reports_by_device.get(dev_path)
        assert rep is not None
        dlg = ScanSummaryDialog(
            _sample_snapshot(dev_path, samples_count=2),
            lang="pl",
            parent=win,
        )
        dlg.report_data = rep
        dlg.txt_report.setPlainText(dlg._format_readable_report())
        monkeypatch.setattr(dlg, "exec", lambda: QDialog.DialogCode.Rejected)
        dlg.exec()
        opened_count += 1

    win.on_open_summary = open_summary_for

    snap = _sample_snapshot("/dev/sdb", samples_count=2)
    initial_dlg = ScanSummaryDialog(snap, lang="pl", parent=win)
    reports_by_device["/dev/sdb"] = dict(initial_dlg.report_data)
    win.set_summary_available("/dev/sdb", True, initial_dlg.report_data["generated_at"])

    win.btn_summary.click()
    assert opened_count == 1
    assert "/dev/sdb" in reports_by_device
    assert win.btn_summary.isEnabled() is True

    win.btn_summary.click()
    assert opened_count == 2
    assert reports_by_device["/dev/sdb"]["samples_total"] == 2


def test_summary_button_state_per_selected_device(qapp) -> None:
    store = DataStore()
    tr = Translator("pl")
    win = MainWindow(store, tr)

    reports_by_device = {
        "/dev/sda": {"generated_at": "2026-12-13T03:00:00", "samples_total": 10},
    }

    def sync_for_device(dev_path: str | None) -> None:
        if dev_path and dev_path in reports_by_device:
            win.set_summary_available(dev_path, True, reports_by_device[dev_path]["generated_at"])
        else:
            win.set_summary_available(dev_path, False, "")

    sync_for_device("/dev/sdb")
    assert win.btn_summary.isEnabled() is False

    sync_for_device("/dev/sda")
    assert win.btn_summary.isEnabled() is True
    assert "/dev/sda" in win.btn_summary.toolTip()

    sync_for_device("/dev/sdb")
    assert win.btn_summary.isEnabled() is False


def test_save_txt_writes_report_to_selected_path(qapp, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QFileDialog, QMessageBox
    from ui.summary_dialog import ScanSummaryDialog

    dlg = ScanSummaryDialog({"device": "/dev/sdb", "model": "Hitachi"}, lang="pl")
    expected_text = "PODSUMOWANIE SKANU\nUNC=0, SLOW=0"
    dlg.txt_report.setPlainText(expected_text)

    target_file = tmp_path / "custom_scan_report.txt"
    monkeypatch.setattr(
        QFileDialog,
        "getSaveFileName",
        staticmethod(lambda *args, **kwargs: (str(target_file), "Text (*.txt)")),
    )
    monkeypatch.setattr(
        QMessageBox,
        "information",
        staticmethod(lambda *args, **kwargs: QMessageBox.StandardButton.Ok),
    )

    dlg._save_txt()

    assert target_file.exists()
    assert target_file.read_text(encoding="utf-8") == expected_text


def test_highlighting_skips_zero_counters_and_colors_nonzero(qapp):
    from ui.summary_dialog import ScanSummaryDialog

    dlg = ScanSummaryDialog({"device": "/dev/sdb", "model": "Hitachi"}, lang="pl")
    lines = [
        "Wyniki próbek: OK=250, SLOW=0, UNC=0, łącznie=250",
        "Wyniki próbek: OK=247, SLOW=3, UNC=0, łącznie=250",
        "UNC: 1 sektor uszkodzony",
    ]
    dlg.txt_report.setPlainText("\n".join(lines))
    dlg._apply_report_highlighting()

    doc = dlg.txt_report.document()
    colors_by_line = []
    block = doc.begin()
    while block.isValid():
        it = block.begin()
        line_colors = []
        while not it.atEnd():
            frag = it.fragment()
            if frag.text().strip():
                line_colors.append(frag.charFormat().foreground().color().name())
            it += 1
        if line_colors:
            colors_by_line.append(line_colors)
        block = block.next()

    assert "#b45309" not in colors_by_line[0]
    assert "#c92a2a" not in colors_by_line[0]
    assert "#b45309" in colors_by_line[1]
    assert "#c92a2a" in colors_by_line[2]
    dlg.close()
