from __future__ import annotations

from datetime import datetime, timezone
from typing import Any


RWA_SCHEMA_VERSION = 1


def _num(val: Any) -> float | None:
    if isinstance(val, bool) or val is None:
        return None
    if isinstance(val, (int, float)):
        return float(val)
    return None


def _int(val: Any, default: int = 0) -> int:
    n = _num(val)
    return int(n) if n is not None else default


def compute_metrics(measurements: dict[str, Any], scan_meta: dict[str, Any] | None = None) -> dict[str, Any]:
    """Liczy pochodne metryki raz na podstawie pomiarów i parametrów skanu."""
    scan = scan_meta if isinstance(scan_meta, dict) else {}
    samples = measurements.get("samples") if isinstance(measurements.get("samples"), list) else []
    errors = measurements.get("errors") if isinstance(measurements.get("errors"), list) else []

    speeds: list[float] = []
    lats: list[float] = []
    ok_n = 0
    slow_n = 0
    unc_n = 0

    for item in samples:
        if not isinstance(item, dict):
            continue
        spd = _num(item.get("speed_mbs"))
        if spd is None:
            spd = _num(item.get("mb_s"))
        if spd is not None:
            speeds.append(spd)

        lat = _num(item.get("latency_ms"))
        if lat is not None:
            lats.append(lat)

        status = str(item.get("status") or item.get("state") or "").upper()
        if status == "UNC":
            unc_n += 1
        elif status == "SLOW":
            slow_n += 1
        elif status == "OK":
            ok_n += 1

    counts_in = scan.get("counts") if isinstance(scan.get("counts"), dict) else {}
    if not samples and counts_in:
        ok_n = _int(counts_in.get("OK"), 0)
        slow_n = _int(counts_in.get("SLOW"), 0)
        unc_n = _int(counts_in.get("UNC"), 0)

    samples_total = _int(scan.get("samples_total"), len(samples) if samples else ok_n + slow_n + unc_n)
    block_size = max(0, _int(scan.get("block_size_bytes"), 0))
    scanned_bytes = _int(scan.get("scanned_bytes"), samples_total * block_size)
    device_bytes = _int(scan.get("device_bytes"), 0)

    tp_in = scan.get("throughput_mbs") if isinstance(scan.get("throughput_mbs"), dict) else {}
    lt_in = scan.get("latency_ms") if isinstance(scan.get("latency_ms"), dict) else {}

    spd_min = _num(tp_in.get("min")) if _num(tp_in.get("min")) is not None else (min(speeds) if speeds else 0.0)
    spd_avg = (
        _num(tp_in.get("avg"))
        if _num(tp_in.get("avg")) is not None
        else (sum(speeds) / len(speeds) if speeds else 0.0)
    )
    spd_max = _num(tp_in.get("max")) if _num(tp_in.get("max")) is not None else (max(speeds) if speeds else 0.0)

    lat_min = _num(lt_in.get("min")) if _num(lt_in.get("min")) is not None else (min(lats) if lats else 0.0)
    lat_avg = (
        _num(lt_in.get("avg"))
        if _num(lt_in.get("avg")) is not None
        else (sum(lats) / len(lats) if lats else 0.0)
    )
    lat_max = _num(lt_in.get("max")) if _num(lt_in.get("max")) is not None else (max(lats) if lats else 0.0)

    coverage_ratio = round(scanned_bytes / device_bytes, 6) if device_bytes > 0 else None

    return {
        "throughput": {
            "min_mbs": round(float(spd_min or 0.0), 3),
            "avg_mbs": round(float(spd_avg or 0.0), 3),
            "max_mbs": round(float(spd_max or 0.0), 3),
        },
        "latency": {
            "min_ms": round(float(lat_min or 0.0), 3),
            "avg_ms": round(float(lat_avg or 0.0), 3),
            "max_ms": round(float(lat_max or 0.0), 3),
        },
        "coverage": {
            "samples_total": samples_total,
            "counts": {"OK": ok_n, "SLOW": slow_n, "UNC": unc_n},
            "errors_total": len(errors),
            "scanned_bytes": scanned_bytes,
            "scanned_mib": round(scanned_bytes / (1024 * 1024), 3),
            "sectors_512": scanned_bytes // 512,
            "sectors_4096": scanned_bytes // 4096,
            "device_bytes": device_bytes if device_bytes > 0 else None,
            "coverage_ratio": coverage_ratio,
        },
    }


def build_rwa(
    *,
    device: dict[str, Any] | None = None,
    scan: dict[str, Any] | None = None,
    measurements: dict[str, Any] | None = None,
    analyses: dict[str, Any] | None = None,
    meta: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Tworzy ustandaryzowany rekord RWA z podziałem na fakty, metryki i analizy."""
    dev_in = device if isinstance(device, dict) else {}
    scan_in = scan if isinstance(scan, dict) else {}
    meas_in = measurements if isinstance(measurements, dict) else {}
    meta_in = meta if isinstance(meta, dict) else {}

    _raw_samples = meas_in.get("samples")
    _raw_smart = meas_in.get("smart")
    _raw_errors = meas_in.get("errors")

    norm_measurements = {
        "samples": _raw_samples.copy() if isinstance(_raw_samples, list) else [],
        "smart": _raw_smart.copy() if isinstance(_raw_smart, dict) else {},
        "errors": _raw_errors.copy() if isinstance(_raw_errors, list) else [],
    }

    norm_scan = {
        "mode": scan_in.get("mode") or "unknown",
        "block_size_bytes": max(0, _int(scan_in.get("block_size_bytes"), 0)),
        "duration_seconds": _num(scan_in.get("duration_seconds")) or 0.0,
        "device_bytes": max(0, _int(scan_in.get("device_bytes"), 0)),
        "samples_total": _int(scan_in.get("samples_total"), 0),
        "scanned_bytes": _int(scan_in.get("scanned_bytes"), 0),
        "counts": dict(scan_in.get("counts") or {}),
        "throughput_mbs": dict(scan_in.get("throughput_mbs") or {}),
        "latency_ms": dict(scan_in.get("latency_ms") or {}),
    }

    norm_device = {
        "path": dev_in.get("path") or "",
        "model": dev_in.get("model") or "",
        "serial": dev_in.get("serial"),
        "drive_type": dev_in.get("drive_type") or "unknown",
        "connection": dev_in.get("connection") or "unknown",
        "profile": dev_in.get("profile") or "",
    }

    norm_meta = {
        "created_at": meta_in.get("created_at") or datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "source": meta_in.get("source") or "live_scan",
        "app_version": meta_in.get("app_version"),
    }

    metrics = compute_metrics(norm_measurements, scan_in)

    # --- synchronizacja scan z metrykami ---
    cov = metrics.get("coverage", {})
    tp = metrics.get("throughput", {})
    lt = metrics.get("latency", {})

    norm_scan["samples_total"] = cov.get("samples_total", norm_scan["samples_total"])
    norm_scan["scanned_bytes"] = cov.get("scanned_bytes", norm_scan["scanned_bytes"])
    norm_scan["counts"] = cov.get("counts", norm_scan["counts"])

    norm_scan["throughput_mbs"] = {
        "min": tp.get("min_mbs", 0.0),
        "avg": tp.get("avg_mbs", 0.0),
        "max": tp.get("max_mbs", 0.0),
    }
    norm_scan["latency_ms"] = {
        "min": lt.get("min_ms", 0.0),
        "avg": lt.get("avg_ms", 0.0),
        "max": lt.get("max_ms", 0.0),
    }
    # --- koniec synchronizacji ---

    return {
        "schema_version": RWA_SCHEMA_VERSION,
        "meta": norm_meta,
        "device": norm_device,
        "scan": norm_scan,
        "measurements": norm_measurements,
        "metrics": metrics,
        "analyses": dict(analyses) if isinstance(analyses, dict) else {},
    }


def set_analysis_result(rwa: dict[str, Any], name: str, result: dict[str, Any]) -> dict[str, Any]:
    """Zapisuje wynik modułu analitycznego w rwa['analyses'][name] bez zmiany pomiarów."""
    if not isinstance(rwa.get("analyses"), dict):
        rwa["analyses"] = {}
    rwa["analyses"][name] = dict(result)
    return rwa
