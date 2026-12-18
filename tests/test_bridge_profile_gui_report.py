import copy
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtWidgets import QApplication

import ui.summary_dialog as summary_dialog
from ui.summary_dialog import ScanSummaryDialog


def _sample_rwa():
    return {
        "schema_version": 1,
        "meta": {"source": "gui-test"},
        "device": {
            "path": "/dev/nonexistent-kdl-test",
            "model": "TEAM T253LE240G",
            "serial": "TPBF2006290020300431",
            "drive_type": "ssd",
            "connection": "usb",
            "profile": "USB UAS",
            "bridge_profile": {
                "lookup_status": "MATCHED",
                "match": {"match_quality": "EXACT_USB_IDENTITY"},
                "controller_identity_observed": {
                    "vid": "174c",
                    "pid": "55aa",
                    "bcd_device": "0100",
                    "manufacturer": "ASMedia",
                    "product": "ASMT1153e",
                    "speed_mbps": "5000",
                    "driver": "uas",
                },
                "attached_device_identity_observed": {
                    "model": "TEAM T253LE240G",
                    "serial": "TPBF2006290020300431",
                    "firmware": "SBFM61.3",
                },
                "controller_profile": {
                    "profile_key": "174c-55aa-test",
                    "controller_identity": {
                        "vid": "174c",
                        "pid": "55aa",
                    },
                },
                "device_combination": {
                    "media_type": "SSD",
                    "device_identity": {"model": "TEAM T253LE240G"},
                },
                "capabilities": {
                    "ata_dsm_trim": {
                        "status": "ACCEPTED",
                        "scope": "ATTACHED_DEVICE_AS_REPORTED_THROUGH_SAT",
                        "basis": "functional_test",
                        "evidence_refs": ["gui-test-trim"],
                        "note": "Komenda przyjęta przez testowaną ścieżkę.",
                    },
                    "scsi_unmap": {
                        "status": "ACCEPTED",
                        "scope": "BRIDGE_AND_ATTACHED_DEVICE",
                        "basis": "functional_test",
                        "evidence_refs": ["gui-test-unmap"],
                    },
                },
                "limitations": [],
                "warnings": ["Wynik dotyczy badanej kombinacji."],
                "recommendations": [],
                "bundle": {"format_version": "1.0.0"},
            },
        },
        "scan": {
            "mode": "sequential",
            "duration_seconds": 1,
            "device_bytes": 1000000,
            "samples_total": 0,
            "scanned_bytes": 0,
        },
        "measurements": {
            "samples": [],
            "smart": {"model": "TEAM T253LE240G"},
            "errors": [],
        },
        "metrics": {
            "throughput": {
                "min_mbs": 0,
                "avg_mbs": 0,
                "max_mbs": 0,
            },
            "latency": {
                "min_ms": 0,
                "avg_ms": 0,
                "max_ms": 0,
            },
            "coverage": {
                "scanned_mib": 0,
                "sectors_512": 0,
                "sectors_4096": 0,
                "counts": {"OK": 0, "SLOW": 0, "UNC": 0},
            },
        },
        "analyses": {},
    }


@pytest.mark.parametrize(
    ("language", "heading"),
    [
        ("pl", "## Kontroler USB–SATA"),
        ("en", "## USB–SATA Controller"),
    ],
)
def test_bridge_profile_is_visible_in_final_gui_report(
    language, heading, monkeypatch
):
    app = QApplication.instance() or QApplication([])

    rwa = _sample_rwa()

    def fake_snap_to_rwa(snap, run_kat=True, **kwargs):
        return copy.deepcopy(rwa)

    monkeypatch.setattr(
        summary_dialog, "snap_to_rwa", fake_snap_to_rwa
    )

    snap = {
        "selected_device": "/dev/nonexistent-kdl-test",
        "device_model": "TEAM T253LE240G",
        "device_serial": "TPBF2006290020300431",
        "profile_label": "USB UAS",
        "samples": [],
        "smart": {"model": "TEAM T253LE240G"},
    }

    dialog = ScanSummaryDialog(snap, lang=language)
    try:
        visible_text = dialog.txt_report.toPlainText()

        assert heading in visible_text
        assert "ASMedia ASMT1153e" in visible_text
        assert "174c:55aa" in visible_text
        assert "5000 Mbps" in visible_text
        assert "ACCEPTED" in visible_text
        assert "TEAM T253LE240G" in visible_text

        # Raport i jego źródłowy RWA muszą zachować ten sam profil.
        assert (
            dialog.report_data["rwa"]["device"]["bridge_profile"]
            ["lookup_status"]
            == "MATCHED"
        )
    finally:
        dialog.close()
