from copy import deepcopy

from core.kat_analyzer_v2 import analyze_kat_v2
from core.report_generator import ReportGenerator
from core.rwa_metrics_v2 import compute_metrics_v2
from core.rwa_v2 import build_rwa_v2


def make_v2(samples=None, smart=None):
    rwa = build_rwa_v2(
        device={
            "path": "/dev/sda",
            "model": "Test Disk",
            "drive_type": "ssd",
            "connection": "sata",
        },
        scan={"mode": "sequential"},
        measurements={
            "samples": samples or [],
            "smart": smart or {},
            "errors": [],
        },
    )
    rwa["metrics"] = compute_metrics_v2(rwa)
    rwa["analyses"]["kat"] = analyze_kat_v2(rwa)
    return rwa


def test_v2_report_displays_unknown_metrics_as_dash_not_zero():
    result = ReportGenerator().generate(make_v2())

    assert "- / - / - MB/s" in result["markdown"]
    assert "- / - / - ms" in result["markdown"]
    assert "- MiB" in result["markdown"]
    assert "Status metryk" in result["markdown"]
    assert "not_computed" in result["markdown"]


def test_v2_report_formats_computed_sample_metrics():
    rwa = make_v2(samples=[
        {"index": 0, "throughput_mbs": 100.0, "latency_ms": 2.0, "status": "OK"},
        {"index": 1, "throughput_mbs": 0.0, "latency_ms": 10.0, "status": "SLOW"},
    ])

    result = ReportGenerator().generate(rwa)

    assert "0.0 / 50.0 / 100.0 MB/s" in result["markdown"]
    assert "2.0 / 6.0 / 10.0 ms" in result["markdown"]
    assert "computed" in result["markdown"]


def test_v2_report_reads_smart_health_from_raw_and_parsed():
    rwa = make_v2(smart={
        "status": "captured",
        "captured_at": "2026-12-18T10:00:00Z",
        "source": "smartctl",
        "raw": {"smart_status": {"passed": False}},
        "parsed": {"status": "CRITICAL"},
        "parser_version": "test",
    })

    result = ReportGenerator().generate(rwa)

    assert "FAILED" in result["markdown"]


def test_v2_report_supports_new_kat_classifications():
    rwa = make_v2()
    rwa["analyses"]["kat"]["classification"] = "interface_errors"

    result = ReportGenerator().generate(rwa)

    assert "Błędy interfejsu / połączenia" in result["markdown"]


def test_v2_advanced_report_contains_technical_provenance():
    rwa = make_v2(samples=[
        {"index": 0, "throughput_mbs": 25.0, "latency_ms": 4.0, "status": "OK"},
    ])

    result = ReportGenerator().generate(rwa, mode="advanced")

    assert "rwa_metrics_v2" in result["markdown"]
    assert "kat_analyzer_v2" in result["markdown"]


def test_report_generation_does_not_mutate_rwa():
    rwa = make_v2(samples=[
        {"index": 0, "throughput_mbs": 25.0, "latency_ms": 4.0, "status": "OK"},
    ])
    before = deepcopy(rwa)

    ReportGenerator().generate(rwa)
    ReportGenerator().generate(rwa, language="en", mode="advanced")

    assert rwa == before


def test_generator_rejects_invalid_v2_record():
    rwa = make_v2()
    del rwa["measurements"]["smart"]["raw"]

    try:
        ReportGenerator().generate(rwa)
    except ValueError as exc:
        assert "niepoprawne RWA v2" in str(exc)
    else:
        raise AssertionError("Oczekiwano odrzucenia wadliwego RWA v2")
