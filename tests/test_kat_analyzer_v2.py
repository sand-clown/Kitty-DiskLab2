from copy import deepcopy

import pytest

from core.kat_analyzer_v2 import analyze_kat_v2
from core.rwa_metrics_v2 import compute_metrics_v2
from core.rwa_v2 import build_rwa_v2


def make_rwa(samples=None, errors=None, smart=None, device=None):
    rwa = build_rwa_v2(
        device=device or {"path": "/dev/sda", "connection": "sata"},
        scan={"mode": "sequential"},
        measurements={
            "samples": samples or [],
            "errors": errors or [],
            "smart": smart or {},
        },
    )
    rwa["metrics"] = compute_metrics_v2(rwa)
    return rwa


def captured_smart(raw, parsed_status="HEALTHY"):
    return {
        "status": "captured",
        "captured_at": "2026-12-18T10:00:00Z",
        "source": "smartctl",
        "raw": raw,
        "parsed": {"status": parsed_status},
        "parser_version": "test",
    }


def test_empty_rwa_is_unknown_not_normal():
    result = analyze_kat_v2(make_rwa())

    assert result["classification"] == "unknown"
    assert result["severity"] == "warning"
    assert result["input_schema_version"] == 2


def test_sample_unc_is_read_error_not_proven_media_error():
    rwa = make_rwa(samples=[
        {
            "index": 0,
            "throughput_mbs": 0.0,
            "latency_ms": 500.0,
            "status": "UNC",
        }
    ])

    result = analyze_kat_v2(rwa)

    assert result["classification"] == "read_errors"
    assert result["evidence"]["sample_unc_count"] == 1
    assert result["evidence"]["errors"]["explicit_media_errors"] == 0


def test_explicit_unc_error_category_is_media_error():
    rwa = make_rwa(errors=[
        {"category": "unc", "source": "scanner", "lba": 100}
    ])

    result = analyze_kat_v2(rwa)

    assert result["classification"] == "media_errors"
    assert result["severity"] == "critical"


def test_explicit_media_error_category_is_media_error():
    rwa = make_rwa(errors=[
        {"category": "media_error", "source": "scanner", "message": "media"}
    ])

    result = analyze_kat_v2(rwa)

    assert result["classification"] == "media_errors"


def test_read_error_category_is_not_media_error():
    rwa = make_rwa(errors=[
        {"category": "read_error", "source": "scanner"}
    ])

    result = analyze_kat_v2(rwa)

    assert result["classification"] == "read_errors"
    assert result["evidence"]["errors"]["explicit_media_errors"] == 0


def test_interface_error_is_not_classified_as_media_error():
    rwa = make_rwa(errors=[
        {"category": "interface_error", "source": "bridge"}
    ])

    result = analyze_kat_v2(rwa)

    assert result["classification"] == "interface_errors"
    assert result["severity"] == "warning"


def test_application_error_is_not_classified_as_media_error():
    rwa = make_rwa(errors=[
        {"category": "application_error", "source": "application"}
    ])

    result = analyze_kat_v2(rwa)

    assert result["classification"] == "application_errors"


def test_unknown_error_category_is_not_assumed_to_be_media_error():
    rwa = make_rwa(errors=[
        {"category": "unknown", "source": "legacy"}
    ])

    result = analyze_kat_v2(rwa)

    assert result["classification"] == "unclassified_errors"


def test_nvme_media_errors_are_explicit_media_evidence():
    rwa = make_rwa(smart=captured_smart({
        "nvme_smart_health_information_log": {
            "media_errors": 2,
            "critical_warning": 0,
        }
    }))

    result = analyze_kat_v2(rwa)

    assert result["classification"] == "media_errors"
    assert result["evidence"]["smart"]["nvme_media_errors"] == 2


def test_nvme_critical_warning_is_smart_critical_not_media_error():
    rwa = make_rwa(smart=captured_smart({
        "nvme_smart_health_information_log": {
            "media_errors": 0,
            "critical_warning": 1,
        }
    }))

    result = analyze_kat_v2(rwa)

    assert result["classification"] == "smart_critical"


def test_smartctl_failed_health_test_is_critical():
    rwa = make_rwa(smart=captured_smart({
        "smart_status": {"passed": False}
    }))

    result = analyze_kat_v2(rwa)

    assert result["classification"] == "smart_critical"
    assert result["evidence"]["smart"]["health_passed"] is False


def test_ata_media_attributes_are_read_from_numeric_ids():
    rwa = make_rwa(smart=captured_smart({
        "ata_smart_attributes": {
            "table": [
                {"id": 5, "raw": {"value": 2}},
                {"id": 199, "raw": {"value": 7}},
            ]
        }
    }))

    result = analyze_kat_v2(rwa)

    assert result["classification"] == "media_errors"
    assert result["evidence"]["smart"]["ata_media_signals"] == {"5": 2.0}
    assert result["evidence"]["smart"]["ata_interface_crc_errors"] == 7.0


def test_ata_crc_error_is_not_media_error():
    rwa = make_rwa(smart=captured_smart({
        "ata_smart_attributes": {
            "table": [
                {"id": 199, "raw": {"value": 7}},
            ]
        }
    }))

    result = analyze_kat_v2(rwa)

    assert result["classification"] == "smart_warning"
    assert result["evidence"]["smart"]["media_error"] is False


def test_parsed_smart_warning_is_used_when_raw_not_available():
    smart = {
        "status": "parsed_only",
        "source": "datastore_report",
        "raw": None,
        "parsed": {"status": "WARNING"},
    }
    rwa = make_rwa(smart=smart)

    result = analyze_kat_v2(rwa)

    assert result["classification"] == "smart_warning"


def test_legacy_unverified_metrics_are_not_used_as_trusted_values():
    rwa = make_rwa(samples=[
        {
            "index": 0,
            "throughput_mbs": 100.0,
            "latency_ms": 2.0,
            "status": "OK",
        }
    ])
    rwa["metrics"]["status"] = "legacy_unverified"
    rwa["metrics"]["throughput"] = {
        "avg_mbs": 999999.0,
        "max_mbs": 999999.0,
    }

    result = analyze_kat_v2(rwa)

    assert result["evidence"]["metrics_trusted"] is False
    assert result["evidence"]["throughput"]["average_mbs"] is None
    assert "computed_metrics_unavailable" in result["limitations"]


def test_buffer_drop_uses_successful_sample_records():
    speeds = [460, 450, 440, 430, 420, 110, 112, 108, 110]
    samples = [
        {
            "index": index,
            "throughput_mbs": speed,
            "latency_ms": 1.0,
            "status": "OK",
        }
        for index, speed in enumerate(speeds)
    ]

    result = analyze_kat_v2(make_rwa(samples=samples))

    assert result["classification"] == "buffer_drop"
    assert result["evidence"]["buffer_drop"]["detected"] is True


def test_buffer_drop_is_not_inferred_when_unc_is_present():
    speeds = [460, 450, 440, 430, 420, 110, 112, 108, 110]
    samples = [
        {
            "index": index,
            "throughput_mbs": speed,
            "latency_ms": 1.0,
            "status": "OK",
        }
        for index, speed in enumerate(speeds)
    ]
    samples[-1]["status"] = "UNC"

    result = analyze_kat_v2(make_rwa(samples=samples))

    assert result["evidence"]["buffer_drop"]["detected"] is False


def test_analyzer_does_not_mutate_rwa():
    rwa = make_rwa(samples=[
        {
            "index": 0,
            "throughput_mbs": 50.0,
            "latency_ms": 1.0,
            "status": "OK",
        }
    ])
    before = deepcopy(rwa)

    analyze_kat_v2(rwa)

    assert rwa == before


def test_analyzer_rejects_rwa_v1():
    with pytest.raises(ValueError):
        analyze_kat_v2({"schema_version": 1})


def test_stability_excludes_unc_sample_from_transfer_calculation():
    samples = [
        {"index": 0, "throughput_mbs": 100.0, "latency_ms": 1.0, "status": "OK"},
        {"index": 1, "throughput_mbs": 105.0, "latency_ms": 1.0, "status": "OK"},
        {"index": 2, "throughput_mbs": 0.0, "latency_ms": 500.0, "status": "UNC"},
        {"index": 3, "throughput_mbs": 102.0, "latency_ms": 1.0, "status": "OK"},
        {"index": 4, "throughput_mbs": 98.0, "latency_ms": 1.0, "status": "OK"},
    ]

    result = analyze_kat_v2(make_rwa(samples=samples))

    assert result["evidence"]["stability"]["sample_count"] == 4


def test_device_log_events_are_not_media_errors():
    rwa = make_rwa(errors=[
        {"category": "device_log", "source": "smartctl"}
    ])

    result = analyze_kat_v2(rwa)

    assert result["classification"] == "device_log_events"
    assert result["severity"] == "info"
