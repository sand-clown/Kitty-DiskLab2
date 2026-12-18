from copy import deepcopy

import pytest

from core.rwa_v2 import build_rwa_v2
from core.rwa_metrics_v2 import compute_metrics_v2


def make_rwa(samples=None, scan=None, errors=None, geometry=None):
    spatial = {
        "device_geometry": geometry or {},
    }
    return build_rwa_v2(
        scan=scan or {},
        measurements={
            "samples": samples or [],
            "errors": errors or [],
        },
        spatial=spatial,
    )


def test_computes_throughput_and_latency_from_v2_sample_fields():
    rwa = make_rwa(samples=[
        {
            "index": 0,
            "throughput_mbs": 100.0,
            "latency_ms": 2.0,
            "status": "OK",
        },
        {
            "index": 1,
            "throughput_mbs": 0.0,
            "latency_ms": 20.0,
            "status": "SLOW",
        },
        {
            "index": 2,
            "throughput_mbs": 50.0,
            "latency_ms": 8.0,
            "status": "UNC",
        },
    ])

    metrics = compute_metrics_v2(rwa)

    assert metrics["status"] == "computed"
    assert metrics["throughput"]["min_mbs"] == 0.0
    assert metrics["throughput"]["avg_mbs"] == 50.0
    assert metrics["throughput"]["max_mbs"] == 100.0
    assert metrics["throughput"]["sample_count"] == 3
    assert metrics["latency"]["min_ms"] == 2.0
    assert metrics["latency"]["avg_ms"] == 10.0
    assert metrics["latency"]["max_ms"] == 20.0
    assert metrics["coverage"]["counts"] == {
        "OK": 1, "SLOW": 1, "UNC": 1, "UNKNOWN": 0
    }


def test_does_not_infer_scanned_bytes_from_sample_count_and_block_size():
    rwa = make_rwa(
        samples=[
            {
                "index": 0,
                "throughput_mbs": 10.0,
                "latency_ms": 1.0,
                "status": "OK",
            }
        ],
        scan={
            "block_size_bytes": 1048576,
            "samples_total": 1,
        },
    )

    metrics = compute_metrics_v2(rwa)

    assert metrics["coverage"]["samples_total"] == 1
    assert metrics["coverage"]["scanned_bytes"] is None
    assert metrics["coverage"]["scanned_mib"] is None
    assert metrics["coverage"]["coverage_ratio"] is None


def test_uses_only_explicit_scanned_bytes_for_coverage():
    rwa = make_rwa(
        scan={
            "scanned_bytes": 1048576,
            "device_bytes": 4194304,
        }
    )

    metrics = compute_metrics_v2(rwa)

    assert metrics["coverage"]["scanned_bytes"] == 1048576
    assert metrics["coverage"]["scanned_mib"] == 1.0
    assert metrics["coverage"]["sectors_512"] == 2048
    assert metrics["coverage"]["sectors_4096"] == 256
    assert metrics["coverage"]["coverage_ratio"] == 0.25


def test_can_use_explicit_geometry_capacity_as_denominator():
    rwa = make_rwa(
        scan={"scanned_bytes": 1024},
        geometry={
            "capacity_bytes": 4096,
            "logical_sector_size": 512,
            "physical_sector_size": 4096,
            "total_lba_count": 8,
        },
    )

    metrics = compute_metrics_v2(rwa)

    assert metrics["coverage"]["device_bytes"] == 4096
    assert metrics["coverage"]["coverage_ratio"] == 0.25


def test_empty_measurements_do_not_create_zero_performance_values():
    metrics = compute_metrics_v2(make_rwa())

    assert metrics["status"] == "not_computed"
    assert metrics["throughput"]["avg_mbs"] is None
    assert metrics["latency"]["avg_ms"] is None
    assert metrics["coverage"]["samples_total"] is None
    assert metrics["coverage"]["scanned_bytes"] is None


def test_reported_scan_counts_are_not_claimed_as_sample_measurements():
    rwa = make_rwa(
        scan={
            "samples_total": 12,
            "counts": {"OK": 10, "SLOW": 2, "UNC": 0},
        }
    )

    metrics = compute_metrics_v2(rwa)

    assert metrics["status"] == "reported"
    assert metrics["coverage"]["samples_total"] == 12
    assert metrics["coverage"]["counts"]["OK"] == 10
    assert metrics["throughput"]["avg_mbs"] is None


def test_unknown_sample_status_is_not_reclassified():
    rwa = make_rwa(samples=[
        {
            "index": 0,
            "throughput_mbs": 5.0,
            "latency_ms": 2.0,
            "status": "VENDOR_RETRY",
        }
    ])

    metrics = compute_metrics_v2(rwa)

    assert metrics["coverage"]["counts"]["UNKNOWN"] == 1
    assert metrics["coverage"]["counts"]["UNC"] == 0


def test_rejects_non_v2_input():
    with pytest.raises(ValueError):
        compute_metrics_v2({"schema_version": 1})


def test_calculation_does_not_mutate_rwa():
    rwa = make_rwa(samples=[
        {
            "index": 0,
            "throughput_mbs": 42.0,
            "latency_ms": 2.0,
            "status": "OK",
        }
    ])
    before = deepcopy(rwa)

    compute_metrics_v2(rwa)

    assert rwa == before


def test_invalid_numeric_sample_values_are_ignored():
    rwa = make_rwa(samples=[
        {
            "index": 0,
            "throughput_mbs": float("nan"),
            "latency_ms": True,
            "status": "OK",
        },
        {
            "index": 1,
            "throughput_mbs": -1.0,
            "latency_ms": float("inf"),
            "status": "SLOW",
        },
    ])

    metrics = compute_metrics_v2(rwa)

    assert metrics["status"] == "computed"
    assert metrics["throughput"]["sample_count"] == 0
    assert metrics["throughput"]["avg_mbs"] is None
    assert metrics["latency"]["sample_count"] == 0
    assert metrics["latency"]["avg_ms"] is None
