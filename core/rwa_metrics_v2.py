"""Jawne obliczanie metryk dla RWA v2."""

from __future__ import annotations

from typing import Any
import math


METRICS_SCHEMA_VERSION = 2
METRICS_CALCULATOR = "rwa_metrics_v2"
METRICS_CALCULATOR_VERSION = "1.0"


def _number(value: Any) -> float | None:
    """Zwraca wyłącznie skończoną, nieujemną wartość liczbową."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    result = float(value)
    if not math.isfinite(result) or result < 0:
        return None
    return result


def _integer(value: Any) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        return None
    return value


def _statistics(values: list[float], suffix: str) -> dict[str, Any]:
    if not values:
        return {
            f"min_{suffix}": None,
            f"avg_{suffix}": None,
            f"max_{suffix}": None,
            "sample_count": 0,
        }

    return {
        f"min_{suffix}": round(min(values), 3),
        f"avg_{suffix}": round(sum(values) / len(values), 3),
        f"max_{suffix}": round(max(values), 3),
        "sample_count": len(values),
    }


def compute_metrics_v2(rwa: dict[str, Any]) -> dict[str, Any]:
    """
    Oblicza metryki z faktów zapisanych w RWA v2.

    Nie rekonstruuje brakujących bajtów, zakresów LBA ani geometrii.
    Gdy dostępne są wyłącznie wcześniejsze agregaty skanu, oznacza
    wynik jako reported, a nie computed.
    """
    if not isinstance(rwa, dict) or rwa.get("schema_version") != 2:
        raise ValueError("compute_metrics_v2 wymaga rekordu RWA v2")

    measurements = rwa.get("measurements")
    if not isinstance(measurements, dict):
        raise ValueError("Brak poprawnej sekcji measurements")

    scan = rwa.get("scan")
    if not isinstance(scan, dict):
        scan = {}

    samples = measurements.get("samples")
    if not isinstance(samples, list):
        samples = []

    errors = measurements.get("errors")
    if not isinstance(errors, list):
        errors = []

    speeds: list[float] = []
    latencies: list[float] = []
    counts = {"OK": 0, "SLOW": 0, "UNC": 0, "UNKNOWN": 0}

    for sample in samples:
        if not isinstance(sample, dict):
            continue

        speed = _number(sample.get("throughput_mbs"))
        latency = _number(sample.get("latency_ms"))

        if speed is not None:
            # Zero pozostaje wartością pomiarową, np. przy błędzie odczytu.
            speeds.append(speed)

        if latency is not None:
            latencies.append(latency)

        status = str(sample.get("status") or "UNKNOWN").upper()
        if status not in counts:
            status = "UNKNOWN"
        counts[status] += 1

    source_counts = scan.get("counts")
    if not samples and isinstance(source_counts, dict):
        reported_counts = {}
        for name in ("OK", "SLOW", "UNC", "UNKNOWN"):
            value = _integer(source_counts.get(name))
            if value is not None:
                reported_counts[name] = value
        if reported_counts:
            counts = reported_counts

    throughput = _statistics(speeds, "mbs")
    latency = _statistics(latencies, "ms")

    samples_total = len(samples) if samples else _integer(
        scan.get("samples_total")
    )

    scanned_bytes = _integer(scan.get("scanned_bytes"))

    geometry = rwa.get("spatial")
    geometry = geometry if isinstance(geometry, dict) else {}
    geometry = geometry.get("device_geometry")
    geometry = geometry if isinstance(geometry, dict) else {}

    device_bytes = _integer(scan.get("device_bytes"))
    if device_bytes is None:
        device_bytes = _integer(geometry.get("capacity_bytes"))

    if scanned_bytes is not None:
        scanned_mib = round(scanned_bytes / (1024 * 1024), 3)
        sectors_512 = scanned_bytes // 512
        sectors_4096 = scanned_bytes // 4096
    else:
        scanned_mib = None
        sectors_512 = None
        sectors_4096 = None

    coverage_ratio = None
    if (
        scanned_bytes is not None
        and device_bytes is not None
        and device_bytes > 0
    ):
        coverage_ratio = round(scanned_bytes / device_bytes, 6)

    has_sample_data = bool(speeds or latencies or samples)
    has_reported_data = any(
        scan.get(key) is not None
        for key in ("samples_total", "scanned_bytes", "counts")
    )

    if has_sample_data:
        status = "computed"
    elif has_reported_data:
        status = "reported"
    else:
        status = "not_computed"

    return {
        "version": METRICS_SCHEMA_VERSION,
        "calculator": METRICS_CALCULATOR,
        "calculator_version": METRICS_CALCULATOR_VERSION,
        "status": status,
        "throughput": throughput,
        "latency": latency,
        "coverage": {
            "samples_total": samples_total,
            "counts": counts,
            "errors_total": len(errors),
            "scanned_bytes": scanned_bytes,
            "scanned_mib": scanned_mib,
            "sectors_512": sectors_512,
            "sectors_4096": sectors_4096,
            "device_bytes": device_bytes,
            "coverage_ratio": coverage_ratio,
            "coverage_basis": (
                "reported_scanned_bytes_over_device_bytes"
                if coverage_ratio is not None
                else None
            ),
        },
    }
