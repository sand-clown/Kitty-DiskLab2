from __future__ import annotations

from datetime import datetime
import json
from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QTextEdit,
    QVBoxLayout,
)

from ui.about_dialog import load_app_icon

# Orientacyjne, uśrednione punkty odniesienia dla klas nośników (do szybkiego porównania)
CLASS_BENCHMARKS: dict[str, dict[str, Any]] = {
    "nvme": {
        "label_pl": "NVMe SSD (typowe wartości referencyjne)",
        "label_en": "NVMe SSD (typical reference range)",
        "speed_mbs": "1200 – 5000+ MB/s",
        "latency_ms": "0.05 – 2.5 ms",
        "endurance_note_pl": "Trwałość zależy głównie od TBW, temperatury i zapasu bloków (Available Spare).",
        "endurance_note_en": "Endurance depends mainly on TBW rating, temperature, and Available Spare.",
    },
    "ssd": {
        "label_pl": "SSD SATA / mSATA (typowe wartości referencyjne)",
        "label_en": "SATA / mSATA SSD (typical reference range)",
        "speed_mbs": "250 – 560 MB/s",
        "latency_ms": "0.1 – 5.0 ms",
        "endurance_note_pl": "Trwałość zależy od zużycia komórek (Wear / Percentage Used) oraz relokowanych sektorów.",
        "endurance_note_en": "Endurance depends on cell wear indicators and retired/reallocated block counts.",
    },
    "hdd": {
        "label_pl": "HDD talerzowy (typowe wartości referencyjne)",
        "label_en": "Mechanical HDD (typical reference range)",
        "speed_mbs": "60 – 220 MB/s (wyżej na zewnętrznych ścieżkach, niżej wewnątrz)",
        "latency_ms": "4 – 25 ms",
        "endurance_note_pl": "Trwałość zależy od mechaniki (Reallocated Sectors, Current Pending, godziny pracy, wstrząsy).",
        "endurance_note_en": "Endurance depends on mechanics (reallocated/pending sectors, power-on hours, shock).",
    },
    "usb": {
        "label_pl": "Nośnik USB / zewnętrzny (typowe wartości referencyjne)",
        "label_en": "USB / External drive (typical reference range)",
        "speed_mbs": "25 – 1000+ MB/s (zależnie od mostka i generacji USB)",
        "latency_ms": "0.5 – 35 ms",
        "endurance_note_pl": "Na wynik wpływa kontroler mostka USB/UASP oraz ewentualny throttling termiczny.",
        "endurance_note_en": "Results reflect USB/UASP bridge controller behavior and possible thermal throttling.",
    },
}


def _detect_class_key(profile_label: str, device_path: str) -> str:
    txt = f"{profile_label} {device_path}".lower()
    if "nvme" in txt:
        return "nvme"
    if "usb" in txt:
        return "usb"
    if "hdd" in txt or "rpm" in txt:
        return "hdd"
    return "ssd"


def _extract_smart_highlights(snap: dict[str, Any]) -> dict[str, Any]:
    smart = snap.get("smart") or snap.get("smart_data") or {}
    if not isinstance(smart, dict):
        return {}
    interesting_keys = (
        "model",
        "model_name",
        "serial",
        "serial_number",
        "temperature_c",
        "temp_c",
        "power_on_hours",
        "percentage_used",
        "wear_leveling",
        "reallocated_sector_ct",
        "current_pending_sector",
        "media_errors",
        "health",
    )
    out: dict[str, Any] = {}
    for k in interesting_keys:
        if k in smart and smart[k] not in (None, ""):
            out[k] = smart[k]
    return out


class ScanSummaryDialog(QDialog):
    def __init__(self, snap: dict[str, Any], lang: str = "pl", parent=None) -> None:
        super().__init__(parent)
        self.lang = (lang or "pl").lower()
        is_pl = self.lang == "pl"
        self.snap = snap or {}

        self.setWindowTitle(
            "Podsumowanie skanu i raport — Kitty-DiskLab2"
            if is_pl
            else "Scan Summary & Report — Kitty-DiskLab2"
        )
        self.setMinimumSize(620, 480)
        icon = load_app_icon()
        if not icon.isNull():
            self.setWindowIcon(icon)

        self.report_data = self._build_report_dict()
        summary_txt = self._format_readable_report()

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(10)

        lbl_head = QLabel(
            "<b>Podsumowanie stanu nośnika i porównanie do klasy dysku</b>"
            if is_pl
            else "<b>Drive Health Summary & Class Benchmark Comparison</b>"
        )
        lbl_head.setTextFormat(Qt.TextFormat.RichText)
        layout.addWidget(lbl_head)

        self.txt_report = QTextEdit()
        self.txt_report.setReadOnly(True)
        self.txt_report.setPlainText(summary_txt)
        layout.addWidget(self.txt_report, stretch=1)

        btn_row = QHBoxLayout()
        btn_save_json = QPushButton("Zapisz JSON" if is_pl else "Save JSON")
        btn_save_json.clicked.connect(self._save_json)

        btn_save_txt = QPushButton("Zapisz raport TXT" if is_pl else "Save TXT Report")
        btn_save_txt.clicked.connect(self._save_txt)

        btn_row.addWidget(btn_save_json)
        btn_row.addWidget(btn_save_txt)
        btn_row.addStretch()

        btn_close = QPushButton("Zamknij" if is_pl else "Close")
        btn_close.clicked.connect(self.accept)
        btn_row.addWidget(btn_close)
        layout.addLayout(btn_row)

    def _build_report_dict(self) -> dict[str, Any]:
        snap = self.snap
        samples = snap.get("samples") or []
        unc_count = sum(1 for s in samples if getattr(s, "status", None) == "UNC")
        slow_count = sum(1 for s in samples if getattr(s, "status", None) == "SLOW")
        ok_count = sum(1 for s in samples if getattr(s, "status", None) == "OK")

        speeds = [float(getattr(s, "throughput_mbs", 0.0)) for s in samples if float(getattr(s, "throughput_mbs", 0.0)) > 0]
        lats = [float(getattr(s, "latency_ms", 0.0)) for s in samples]

        dev_path = str(snap.get("selected_device") or "")
        prof_lbl = str(snap.get("profile_label") or "")
        cls_key = _detect_class_key(prof_lbl, dev_path)
        bench = CLASS_BENCHMARKS.get(cls_key, CLASS_BENCHMARKS["ssd"])

        started_ts = snap.get("scan_started_epoch")
        duration_s = round(max(0.0, datetime.now().timestamp() - float(started_ts)), 1) if started_ts else None

        smart_info = snap.get("smart_summary") or snap.get("smart") or {}
        model = (
            snap.get("device_model")
            or (smart_info.get("model") if isinstance(smart_info, dict) else None)
            or dev_path
            or "-"
        )
        serial = (
            snap.get("device_serial")
            or (smart_info.get("serial") if isinstance(smart_info, dict) else None)
            or "-"
        )

        if unc_count > 0:
            verdict_pl = "Wykryto błędy odczytu UNC — zalecana kopia zapasowa i dokładna weryfikacja nośnika."
            verdict_en = "UNC read errors detected — backup and thorough drive verification recommended."
            endurance_pl = "Szacowana trwałość: obniżona / niepewna (obecne błędy UNC)."
            endurance_en = "Estimated endurance: degraded / uncertain (UNC errors present)."
        elif slow_count > max(1, len(samples) // 10):
            verdict_pl = "Sporo spowolnionych bloków (SLOW) — warto sprawdzić chłodzenie, kabel/port oraz S.M.A.R.T."
            verdict_en = "Elevated SLOW block count — check cabling/port, thermals, and S.M.A.R.T."
            endurance_pl = "Szacowana trwałość: umiarkowana — monitoruj przyrost opóźnień i parametrów S.M.A.R.T."
            endurance_en = "Estimated endurance: moderate — monitor latency trends and S.M.A.R.T. attributes."
        else:
            verdict_pl = "Powierzchnia w dobrej kondycji w badanym zakresie — brak błędów UNC."
            verdict_en = "Surface looks healthy across scanned blocks — no UNC errors."
            endurance_pl = "Szacowana trwałość: prawidłowa na podstawie próby skanu (orientacyjnie)."
            endurance_en = "Estimated endurance: healthy based on scan sample (indicative)."

        return {
            "app": "Kitty-DiskLab2",
            "version": "1.0.0",
            "generated_at": datetime.now().isoformat(timespec="seconds"),
            "device": dev_path,
            "model": model,
            "serial": serial,
            "profile": prof_lbl,
            "class_key": cls_key,
            "block_size_bytes": int(snap.get("block_size") or 0),
            "duration_seconds": duration_s,
            "samples_total": len(samples),
            "counts": {"OK": ok_count, "SLOW": slow_count, "UNC": unc_count},
            "throughput_mbs": {
                "min": round(min(speeds), 2) if speeds else 0.0,
                "avg": round(sum(speeds) / len(speeds), 2) if speeds else 0.0,
                "max": round(max(speeds), 2) if speeds else 0.0,
            },
            "latency_ms": {
                "min": round(min(lats), 2) if lats else 0.0,
                "avg": round(sum(lats) / len(lats), 2) if lats else 0.0,
                "max": round(max(lats), 2) if lats else 0.0,
            },
            "benchmark": bench,
            "smart_highlights": _extract_smart_highlights(snap),
            "verdict": verdict_pl if self.lang == "pl" else verdict_en,
            "endurance_estimate": endurance_pl if self.lang == "pl" else endurance_en,
        }

    def _format_readable_report(self) -> str:
        r = self.report_data
        b = r["benchmark"]
        is_pl = self.lang == "pl"
        dur_str = f"{r['duration_seconds']} s" if r["duration_seconds"] is not None else "-"
        spd = r["throughput_mbs"]
        lat = r["latency_ms"]
        cnt = r["counts"]
        smart_txt = (
            json.dumps(r["smart_highlights"], ensure_ascii=False, indent=2)
            if r["smart_highlights"]
            else ("Brak dodatkowych pól S.M.A.R.T. w migawce." if is_pl else "No extra S.M.A.R.T. fields in snapshot.")
        )

        if is_pl:
            return (
                f"Program: {r['app']} v{r['version']} | Data: {r['generated_at']}\n"
                f"Urządzenie: {r['device']} | Model: {r['model']} | S/N: {r['serial']}\n"
                f"Profil: {r['profile'] or '-'} | Czas trwania: {dur_str} | Próbki: {r['samples_total']}\n\n"
                f"Wynik bloków: OK={cnt['OK']}, SLOW={cnt['SLOW']}, UNC={cnt['UNC']}\n"
                f"Przepustowość: min={spd['min']} MB/s, śr={spd['avg']} MB/s, max={spd['max']} MB/s\n"
                f"Opóźnienie: min={lat['min']} ms, śr={lat['avg']} ms, max={lat['max']} ms\n\n"
                f"Ocena: {r['verdict']}\n"
                f"{r['endurance_estimate']}\n\n"
                f"Punkt odniesienia ({b['label_pl']}):\n"
                f"  - Typowa przepustowość: {b['speed_mbs']}\n"
                f"  - Typowe opóźnienie: {b['latency_ms']}\n"
                f"  - Uwaga o trwałości: {b['endurance_note_pl']}\n\n"
                f"Dane S.M.A.R.T.:\n{smart_txt}"
            )

        return (
            f"App: {r['app']} v{r['version']} | Date: {r['generated_at']}\n"
            f"Device: {r['device']} | Model: {r['model']} | S/N: {r['serial']}\n"
            f"Profile: {r['profile'] or '-'} | Duration: {dur_str} | Samples: {r['samples_total']}\n\n"
            f"Block counts: OK={cnt['OK']}, SLOW={cnt['SLOW']}, UNC={cnt['UNC']}\n"
            f"Throughput: min={spd['min']} MB/s, avg={spd['avg']} MB/s, max={spd['max']} MB/s\n"
            f"Latency: min={lat['min']} ms, avg={lat['avg']} ms, max={lat['max']} ms\n\n"
            f"Assessment: {r['verdict']}\n"
            f"{r['endurance_estimate']}\n\n"
            f"Reference ({b['label_en']}):\n"
            f"  - Typical throughput: {b['speed_mbs']}\n"
            f"  - Typical latency: {b['latency_ms']}\n"
            f"  - Endurance note: {b['endurance_note_en']}\n\n"
            f"S.M.A.R.T. highlights:\n{smart_txt}"
        )

    def _default_base_name(self) -> str:
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        dev = Path(str(self.report_data.get("device") or "disk")).name or "disk"
        return f"kitty_disklab_{dev}_{stamp}"

    def _save_json(self) -> None:
        default_path = str(Path.home() / f"{self._default_base_name()}.json")
        out_path, _ = QFileDialog.getSaveFileName(
            self,
            "Zapisz raport JSON" if self.lang == "pl" else "Save JSON Report",
            default_path,
            "JSON (*.json)",
        )
        if not out_path:
            return
        Path(out_path).write_text(json.dumps(self.report_data, ensure_ascii=False, indent=2), encoding="utf-8")
        QMessageBox.information(
            self,
            "Zapisano" if self.lang == "pl" else "Saved",
            f"{out_path}",
        )

    def _save_txt(self) -> None:
        default_path = str(Path.home() / f"{self._default_base_name()}.txt")
        out_path, _ = QFileDialog.getSaveFileName(
            self,
            "Zapisz raport TXT" if self.lang == "pl" else "Save TXT Report",
            default_path,
            "Text (*.txt)",
        )
        if not out_path:
            return
        Path(out_path).write_text(self.txt_report.toPlainText(), encoding="utf-8")
        QMessageBox.information(
            self,
            "Zapisano" if self.lang == "pl" else "Saved",
            f"{out_path}",
        )
