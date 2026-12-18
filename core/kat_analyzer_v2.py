"""Analizator KAT dla rekordów RWA v2."""

from __future__ import annotations

from typing import Any
import math

from .rwa_v2 import validate_rwa_v2


KAT_MODULE_NAME = "KAT"
KAT_VERSION = 1
KAT_ANALYZER = "kat_analyzer_v2"


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    result = float(value)
    if not math.isfinite(result) or result < 0:
        return None
    return result


def _mapping(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _sample_counts(samples: list[Any]) -> dict[str, int]:
    counts = {"OK": 0, "SLOW": 0, "UNC": 0, "UNKNOWN": 0}

    for sample in samples:
        if not isinstance(sample, dict):
            continue
        status = str(sample.get("status") or "UNKNOWN").upper()
        if status not in counts:
            status = "UNKNOWN"
        counts[status] += 1

    return counts


def _compute_stability(samples: list[Any]) -> dict[str, Any]:
    # Nie używamy nieudanego odczytu UNC do oceny stabilności transferu.
    speeds: list[float] = []
    latencies: list[float] = []

    for sample in samples:
        if not isinstance(sample, dict):
            continue
        if str(sample.get("status") or "").upper() == "UNC":
            continue

        speed = _number(sample.get("throughput_mbs"))
        latency = _number(sample.get("latency_ms"))

        if speed is not None:
            speeds.append(speed)
        if latency is not None:
            latencies.append(latency)

    if not speeds:
        return {
            "sample_count": 0,
            "speed_spread_ratio": None,
            "speed_cv": None,
            "latency_jitter_ms": None,
            "is_unstable": False,
        }

    minimum = min(speeds)
    maximum = max(speeds)
    average = sum(speeds) / len(speeds)
    spread = round(minimum / maximum, 3) if maximum > 0 else 0.0

    if len(speeds) >= 2 and average > 0:
        variance = sum((x - average) ** 2 for x in speeds) / len(speeds)
        coefficient = round(math.sqrt(variance) / average, 3)
    else:
        coefficient = 0.0

    if len(latencies) >= 2:
        differences = [
            abs(latencies[index] - latencies[index - 1])
            for index in range(1, len(latencies))
        ]
        jitter = round(sum(differences) / len(differences), 2)
    elif len(latencies) == 1:
        jitter = 0.0
    else:
        jitter = None

    unstable = len(speeds) >= 4 and (
        spread < 0.55
        or coefficient >= 0.35
        or (jitter is not None and jitter >= 25.0)
    )

    return {
        "sample_count": len(speeds),
        "speed_spread_ratio": spread,
        "speed_cv": coefficient,
        "latency_jitter_ms": jitter,
        "is_unstable": unstable,
    }


def _smart_signals(smart: dict[str, Any]) -> dict[str, Any]:
    raw = _mapping(smart.get("raw"))
    parsed = _mapping(smart.get("parsed"))

    smart_status = _mapping(raw.get("smart_status"))
    passed = smart_status.get("passed")
    parsed_health = str(parsed.get("status") or "").upper()

    nvme = _mapping(raw.get("nvme_smart_health_information_log"))
    nvme_critical_warning = _number(nvme.get("critical_warning"))
    nvme_media_errors = _number(nvme.get("media_errors"))
    nvme_wear = _number(nvme.get("percentage_used"))
    nvme_spare = _number(nvme.get("available_spare"))
    nvme_spare_threshold = _number(nvme.get("available_spare_threshold"))

    temperature_obj = _mapping(raw.get("temperature"))
    temperature = _number(temperature_obj.get("current"))
    if temperature is None:
        temperature = _number(nvme.get("temperature"))

    ata_table_obj = _mapping(raw.get("ata_smart_attributes"))
    ata_table = ata_table_obj.get("table")
    if not isinstance(ata_table, list):
        ata_table = []

    ata_values: dict[int, float] = {}
    for row in ata_table:
        if not isinstance(row, dict):
            continue
        attr_id = row.get("id")
        if isinstance(attr_id, bool) or not isinstance(attr_id, int):
            continue
        raw_value = _mapping(row.get("raw")).get("value")
        number = _number(raw_value)
        if number is not None:
            ata_values[attr_id] = number

    # Identyfikatory ATA są stałymi identyfikatorami atrybutów,
    # a nie tłumaczonymi nazwami wyświetlanymi w interfejsie.
    ata_media_signals = {
        str(attr_id): ata_values[attr_id]
        for attr_id in (5, 187, 197, 198)
        if ata_values.get(attr_id, 0) > 0
    }

    ata_reallocation_events = ata_values.get(196)
    ata_crc_errors = ata_values.get(199)

    smart_present = bool(raw) or parsed_health in {
        "HEALTHY", "WARNING", "CRITICAL"
    }

    health_failed = passed is False or parsed_health == "CRITICAL"
    health_warning = parsed_health == "WARNING"

    media_error = (
        (nvme_media_errors is not None and nvme_media_errors > 0)
        or bool(ata_media_signals)
    )

    critical_reasons: list[str] = []
    warning_reasons: list[str] = []

    if passed is False:
        critical_reasons.append("smart_health_test_failed")
    if parsed_health == "CRITICAL":
        critical_reasons.append("parsed_smart_health_critical")
    if nvme_critical_warning is not None and nvme_critical_warning > 0:
        critical_reasons.append("nvme_critical_warning")
    if nvme_wear is not None and nvme_wear >= 90:
        critical_reasons.append("nvme_wear_at_least_90_percent")
    if temperature is not None and temperature >= 75:
        critical_reasons.append("temperature_at_least_75_celsius")
    if (
        nvme_spare is not None
        and nvme_spare_threshold is not None
        and nvme_spare <= nvme_spare_threshold
    ):
        critical_reasons.append("nvme_available_spare_at_or_below_threshold")

    if parsed_health == "WARNING":
        warning_reasons.append("parsed_smart_health_warning")
    if nvme_wear is not None and 70 <= nvme_wear < 90:
        warning_reasons.append("nvme_wear_at_least_70_percent")
    if temperature is not None and 65 <= temperature < 75:
        warning_reasons.append("temperature_at_least_65_celsius")
    if (
        nvme_spare is not None
        and nvme_spare_threshold is not None
        and nvme_spare > nvme_spare_threshold
        and nvme_spare <= 15
    ):
        warning_reasons.append("nvme_available_spare_low")
    if ata_reallocation_events is not None and ata_reallocation_events > 0:
        warning_reasons.append("ata_reallocation_events")
    if ata_crc_errors is not None and ata_crc_errors > 0:
        warning_reasons.append("ata_interface_crc_errors")

    if health_warning:
        warning_reasons.append("parsed_health_warning")

    return {
        "present": smart_present,
        "source_status": smart.get("status"),
        "health_passed": passed if isinstance(passed, bool) else None,
        "parsed_health_status": parsed_health or None,
        "health_failed": health_failed,
        "health_warning": health_warning,
        "media_error": media_error,
        "nvme_critical_warning": nvme_critical_warning,
        "nvme_media_errors": nvme_media_errors,
        "nvme_percentage_used": nvme_wear,
        "nvme_available_spare": nvme_spare,
        "temperature_c": temperature,
        "ata_media_signals": ata_media_signals,
        "ata_reallocation_events": ata_reallocation_events,
        "ata_interface_crc_errors": ata_crc_errors,
        "critical_reasons": sorted(set(critical_reasons)),
        "warning_reasons": sorted(set(warning_reasons)),
    }


def analyze_kat_v2(rwa: dict[str, Any]) -> dict[str, Any]:
    """Analizuje RWA v2 bez zmiany rekordu i bez ponownego skanowania."""
    validation_errors = validate_rwa_v2(rwa)
    if validation_errors:
        raise ValueError(
            "KAT v2 otrzymał niepoprawny RWA v2: "
            + "; ".join(validation_errors)
        )

    device = _mapping(rwa.get("device"))
    scan = _mapping(rwa.get("scan"))
    metrics = _mapping(rwa.get("metrics"))
    measurements = _mapping(rwa.get("measurements"))
    spatial = _mapping(rwa.get("spatial"))

    samples = measurements.get("samples")
    if not isinstance(samples, list):
        samples = []

    errors = measurements.get("errors")
    if not isinstance(errors, list):
        errors = []

    metrics_status = str(metrics.get("status") or "not_computed")
    coverage = _mapping(metrics.get("coverage"))
    throughput = _mapping(metrics.get("throughput"))
    latency = _mapping(metrics.get("latency"))

    counts = _sample_counts(samples)
    counts_origin = "sample_records"

    if not samples and metrics_status in {"computed", "reported"}:
        reported_counts = _mapping(coverage.get("counts"))
        for name in ("OK", "SLOW", "UNC", "UNKNOWN"):
            value = reported_counts.get(name)
            if (
                isinstance(value, int)
                and not isinstance(value, bool)
                and value >= 0
            ):
                counts[name] = value
        counts_origin = (
            "computed_metrics" if metrics_status == "computed"
            else "reported_metrics"
        )

    # Nie używamy metryk oznaczonych legacy_unverified.
    metrics_trusted = metrics_status == "computed"
    average_speed = (
        _number(throughput.get("avg_mbs")) if metrics_trusted else None
    )
    maximum_speed = (
        _number(throughput.get("max_mbs")) if metrics_trusted else None
    )
    average_latency = (
        _number(latency.get("avg_ms")) if metrics_trusted else None
    )
    maximum_latency = (
        _number(latency.get("max_ms")) if metrics_trusted else None
    )

    categories = {
        "unc": 0,
        "media_error": 0,
        "read_error": 0,
        "interface_error": 0,
        "device_log": 0,
        "application_error": 0,
        "unknown": 0,
    }
    for error in errors:
        if not isinstance(error, dict):
            categories["unknown"] += 1
            continue
        category = str(error.get("category") or "unknown").lower()
        if category not in categories:
            category = "unknown"
        categories[category] += 1

    explicit_media_errors = categories["unc"] + categories["media_error"]
    sample_unc = counts.get("UNC", 0)
    read_errors = categories["read_error"]
    interface_errors = categories["interface_error"]
    application_errors = categories["application_error"]
    device_log_events = categories["device_log"]
    unknown_errors = categories["unknown"]

    smart = _smart_signals(_mapping(measurements.get("smart")))
    stability = _compute_stability(samples)

    successful_speeds = [
        _number(sample.get("throughput_mbs"))
        for sample in samples
        if isinstance(sample, dict)
        and str(sample.get("status") or "").upper() != "UNC"
    ]
    successful_speeds = [
        value for value in successful_speeds if value is not None
    ]

    initial_speeds = successful_speeds[:5]
    stable_speeds = successful_speeds[5:]
    initial_average = (
        sum(initial_speeds) / len(initial_speeds) if initial_speeds else None
    )
    stable_average = (
        sum(stable_speeds) / len(stable_speeds) if stable_speeds else None
    )

    has_buffer_drop = (
        sample_unc == 0
        and len(successful_speeds) >= 8
        and initial_average is not None
        and stable_average is not None
        and initial_average > 0
        and stable_average > 0
        and stable_average / initial_average <= 0.45
    )

    smart_media_error = smart["media_error"]
    media_error_observed = explicit_media_errors > 0 or smart_media_error
    smart_critical = bool(smart["critical_reasons"])
    smart_warning = bool(smart["warning_reasons"])

    limitations = ["no_live_maintenance"]

    if str(device.get("connection") or "").lower() == "usb":
        limitations.append("external_path_variance")
    if not smart["present"]:
        limitations.append("smart_data_missing")
    if metrics_status != "computed":
        limitations.append("computed_metrics_unavailable")
    if coverage.get("coverage_ratio") is None:
        limitations.append("device_scan_coverage_unknown")
    if spatial.get("localization") == "unknown":
        limitations.append("scan_location_unknown")
    if any(
        isinstance(sample, dict)
        and sample.get("length_bytes") is None
        for sample in samples
    ):
        limitations.append("sample_extent_unknown")

    # Kolejność priorytetów: potwierdzone media, błędy odczytu,
    # interfejs, SMART, a następnie charakterystyka pracy.
    if media_error_observed:
        classification = "media_errors"
        confidence = "high"
        severity = "critical"
    elif sample_unc > 0 or read_errors > 0:
        classification = "read_errors"
        confidence = "medium"
        severity = "critical"
    elif interface_errors > 0:
        classification = "interface_errors"
        confidence = "medium"
        severity = "warning"
    elif smart_critical:
        classification = "smart_critical"
        confidence = "high"
        severity = "critical"
    elif smart_warning:
        classification = "smart_warning"
        confidence = "medium"
        severity = "warning"
    elif has_buffer_drop:
        classification = "buffer_drop"
        confidence = "medium"
        severity = "info"
    elif (
        counts.get("SLOW", 0) > 0
        or (
            maximum_latency is not None
            and maximum_latency >= 50.0
        )
        or (
            average_latency is not None
            and average_latency >= 15.0
        )
    ):
        classification = "elevated_latency"
        confidence = "medium"
        severity = "warning"
    elif stability["is_unstable"]:
        classification = "unstable_throughput"
        confidence = "medium"
        severity = "warning"
    elif application_errors > 0:
        classification = "application_errors"
        confidence = "medium"
        severity = "warning"
    elif unknown_errors > 0:
        classification = "unclassified_errors"
        confidence = "low"
        severity = "warning"
    elif device_log_events > 0:
        classification = "device_log_events"
        confidence = "low"
        severity = "info"
    else:
        has_any_data = (
            bool(samples)
            or bool(errors)
            or smart["present"]
            or metrics_status in {"computed", "reported"}
        )
        classification = "normal" if has_any_data else "unknown"
        confidence = "medium" if has_any_data else "low"
        severity = "info" if has_any_data else "warning"

    evidence = {
        "metrics_status": metrics_status,
        "metrics_trusted": metrics_trusted,
        "counts": counts,
        "counts_origin": counts_origin,
        "throughput": {
            "average_mbs": average_speed,
            "maximum_mbs": maximum_speed,
        },
        "latency": {
            "average_ms": average_latency,
            "maximum_ms": maximum_latency,
        },
        "sample_unc_count": sample_unc,
        "errors": {
            "total": len(errors),
            "by_category": categories,
            "explicit_media_errors": explicit_media_errors,
            "read_errors": read_errors,
            "interface_errors": interface_errors,
            "application_errors": application_errors,
            "device_log_events": device_log_events,
            "unknown_errors": unknown_errors,
        },
        "smart": smart,
        "stability": stability,
        "buffer_drop": {
            "detected": has_buffer_drop,
            "initial_average_mbs": (
                round(initial_average, 3) if initial_average is not None else None
            ),
            "stable_average_mbs": (
                round(stable_average, 3) if stable_average is not None else None
            ),
            "ratio": (
                round(stable_average / initial_average, 3)
                if (
                    initial_average is not None
                    and stable_average is not None
                    and initial_average > 0
                )
                else None
            ),
        },
        "scan_mode": scan.get("mode") or "unknown",
    }

    return {
        "module": KAT_MODULE_NAME,
        "version": KAT_VERSION,
        "analyzer": KAT_ANALYZER,
        "input_schema_version": 2,
        "status": "completed",
        "classification": classification,
        "confidence": confidence,
        "severity": severity,
        "evidence": evidence,
        "limitations": sorted(set(limitations)),
    }
