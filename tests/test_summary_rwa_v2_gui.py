from copy import deepcopy

from core.kat_analyzer_v2 import analyze_kat_v2
from core.rwa_metrics_v2 import compute_metrics_v2
from core.rwa_v2 import build_rwa_v2, validate_rwa_v2
from ui.summary_dialog import _build_json_export_payload


def make_v2():
    rwa = build_rwa_v2(
        device={
            "path": "/dev/sda",
            "model": "GUI Test Disk",
            "drive_type": "ssd",
            "connection": "sata",
        },
        scan={"mode": "sequential"},
        measurements={
            "samples": [
                {
                    "index": 0,
                    "throughput_mbs": 50.0,
                    "latency_ms": 3.0,
                    "status": "OK",
                }
            ],
            "smart": {},
            "errors": [],
        },
    )
    rwa["metrics"] = compute_metrics_v2(rwa)
    rwa.setdefault("analyses", {})
    rwa["analyses"]["kat"] = analyze_kat_v2(rwa)
    assert validate_rwa_v2(rwa) == []
    return rwa


def test_export_accepts_nested_rwa_v2():
    rwa = make_v2()
    report = {
        "rwa": rwa,
        "recommendations": ["Testowa rekomendacja"],
        "kat": {"classification": "normal"},
    }

    payload = _build_json_export_payload(report)

    assert payload["schema_version"] == 2
    assert payload["device"]["model"] == "GUI Test Disk"
    assert payload["presentation"]["recommendations"] == [
        "Testowa rekomendacja"
    ]
    assert "rwa" not in payload["presentation"]
    assert validate_rwa_v2({
        key: value for key, value in payload.items()
        if key != "presentation"
    }) == []


def test_export_accepts_root_rwa_v2():
    report = make_v2()
    report["presentation"] = {
        "recommendations": ["Zachować kopię zapasową"]
    }
    original = deepcopy(report)

    payload = _build_json_export_payload(report)

    assert payload["schema_version"] == 2
    assert payload["presentation"]["recommendations"] == [
        "Zachować kopię zapasową"
    ]
    assert payload["measurements"] == original["measurements"]
    assert report == original


def test_invalid_nested_rwa_v2_keeps_legacy_export():
    report = {
        "device": "/dev/sdb",
        "rwa": {"schema_version": 2},
        "recommendations": ["Legacy"],
    }

    payload = _build_json_export_payload(report)

    assert payload["device"] == "/dev/sdb"
    assert payload["recommendations"] == ["Legacy"]
    assert "presentation" not in payload


def test_nested_rwa_v1_export_remains_supported():
    rwa = {
        "schema_version": 1,
        "meta": {},
        "device": {"path": "/dev/sda"},
        "scan": {"mode": "random"},
        "measurements": {
            "samples": [],
            "smart": {},
            "errors": [],
        },
        "metrics": {},
        "analyses": {},
    }

    payload = _build_json_export_payload({"rwa": rwa})

    assert payload["schema_version"] == 1
    assert payload["device"]["path"] == "/dev/sda"
    assert payload["presentation"] == {}


def make_dialog_for_preview(report_data, lang="pl"):
    from ui.summary_dialog import ScanSummaryDialog

    dialog = ScanSummaryDialog.__new__(ScanSummaryDialog)
    dialog.snap = {}
    dialog.lang = lang
    dialog.report_data = report_data
    dialog._get_report_mode = lambda: "basic"
    return dialog


def test_v2_preview_returns_report_generator_markdown():
    rwa = make_v2()
    rwa["scan"]["block_size"] = 4096

    dialog = make_dialog_for_preview({
        "rwa": rwa,
        "recommendations": ["Wykonać kopię zapasową."],
    })

    rendered = dialog._format_readable_report()

    assert rendered.startswith("# Raport diagnostyczny — GUI Test Disk")
    assert "Status metryk" in rendered
    assert "not_computed" not in rendered or "computed" in rendered
    assert "Wykonać kopię zapasową." in rendered
    assert "USER SUMMARY" not in rendered
    assert "[3. SAMPLES]" not in rendered
    assert "0.0 MiB" not in rendered


def test_v2_root_preview_uses_presentation_and_generator():
    rwa = make_v2()
    rwa["scan"]["block_size"] = 4096

    report = dict(rwa)
    report["presentation"] = {
        "recommendations": ["Zachować kopię zapasową."],
    }

    dialog = make_dialog_for_preview(report, lang="pl")
    rendered = dialog._format_readable_report()

    assert rendered.startswith("# Raport diagnostyczny — GUI Test Disk")
    assert "Zachować kopię zapasową." in rendered
    assert "USER SUMMARY" not in rendered
    assert "0.0 MiB" not in rendered


def test_v2_preview_english_uses_generator():
    rwa = make_v2()
    dialog = make_dialog_for_preview({"rwa": rwa}, lang="en")

    rendered = dialog._format_readable_report()

    assert rendered.startswith("# Diagnostic Report — GUI Test Disk")
    assert "KAT Analysis" in rendered
    assert "USER SUMMARY" not in rendered



def test_dialog_uses_supplied_v2_without_calling_v1_adapter(monkeypatch):
    from types import SimpleNamespace
    import ui.summary_dialog as summary_module
    from ui.summary_dialog import ScanSummaryDialog

    rwa = make_v2()
    snap = {
        "selected_device": "",
        "block_size": 4096,
        "samples": [
            SimpleNamespace(
                index=0,
                lba=0,
                throughput_mbs=50.0,
                latency_ms=3.0,
                status="OK",
            )
        ],
    }

    def forbidden_v1_adapter(*args, **kwargs):
        raise AssertionError("Nie wolno tworzyć dodatkowego RWA v1.")

    monkeypatch.setattr(summary_module, "snap_to_rwa", forbidden_v1_adapter)

    dialog = ScanSummaryDialog.__new__(ScanSummaryDialog)
    dialog.snap = snap
    dialog.lang = "pl"
    dialog.bridge_profile_service = None
    dialog.rwa = rwa

    presentation = dialog._build_report_dict()

    assert presentation["rwa"]["schema_version"] == 2
    assert presentation["rwa"] == rwa
    assert presentation["scanned_bytes"] is None
    assert presentation["sectors_estimate"] is None


def test_v2_presentation_uses_only_explicit_scanned_bytes():
    from types import SimpleNamespace
    from ui.summary_dialog import ScanSummaryDialog

    rwa = make_v2()
    rwa["scan"]["scanned_bytes"] = 8192
    rwa["metrics"] = compute_metrics_v2(rwa)

    dialog = ScanSummaryDialog.__new__(ScanSummaryDialog)
    dialog.snap = {
        "selected_device": "",
        "block_size": 4096,
        "samples": [
            SimpleNamespace(
                index=0,
                lba=0,
                throughput_mbs=50.0,
                latency_ms=3.0,
                status="OK",
            ),
            SimpleNamespace(
                index=1,
                lba=8,
                throughput_mbs=50.0,
                latency_ms=3.0,
                status="OK",
            ),
        ],
    }
    dialog.lang = "pl"
    dialog.bridge_profile_service = None
    dialog.rwa = rwa

    presentation = dialog._build_report_dict()

    assert presentation["scanned_bytes"] == 8192
    assert presentation["sectors_estimate"]["sector_512"] == 16
    assert presentation["sectors_estimate"]["sector_4096"] == 2
