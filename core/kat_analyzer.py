from __future__ import annotations

from typing import Any


KAT_MODULE_NAME = "KAT"
KAT_VERSION = 2


def _num(val: Any) -> float | None:
    if isinstance(val, bool) or val is None:
        return None
    if isinstance(val, (int, float)):
        return float(val)
    if isinstance(val, str):
        s = val.strip().replace(",", ".")
        try:
            return float(s)
        except ValueError:
            return None
    return None


def _norm_smart_keys(smart: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k, v in smart.items():
        key = str(k).strip().lower().replace(" ", "_").replace("-", "_")
        out[key] = v
    return out


def _pick_smart_num(norm: dict[str, Any], candidates: tuple[str, ...]) -> float | None:
    for c in candidates:
        if c in norm:
            val = _num(norm[c])
            if val is not None:
                return val
    return None


def _extract_smart_signals(smart: dict[str, Any]) -> dict[str, Any]:
    norm = _norm_smart_keys(smart)
    reallocated = _pick_smart_num(
        norm,
        ("reallocated_sectors", "reallocated_sector_ct", "reallocated_event_count", "grown_defect_list"),
    )
    pending = _pick_smart_num(
        norm,
        ("pending_sectors", "current_pending_sector", "current_pending_sector_count"),
    )
    uncorrectable = _pick_smart_num(
        norm,
        ("offline_uncorrectable", "uncorrectable_sector_ct", "offline_unc"),
    )
    media_errors = _pick_smart_num(
        norm,
        ("media_errors", "media_and_data_integrity_errors", "nvme_media_errors"),
    )
    wear_used = _pick_smart_num(
        norm,
        ("percentage_used", "wear_leveling_count", "wear_out_indicator", "ssd_wear_percent"),
    )
    temp_c = _pick_smart_num(
        norm,
        ("temp_c", "temperature_c", "temperature", "airflow_temperature_cel"),
    )

    health_raw = norm.get("health_status") or norm.get("health") or norm.get("smart_status")
    health_str = str(health_raw).strip().upper() if health_raw is not None else ""
    health_critical = health_str in {"FAIL", "FAILED", "CRITICAL", "BAD", "ERROR"}
    health_warning = health_str in {"WARN", "WARNING", "DEGRADED", "PREFAIL"}

    realloc_v = int(reallocated or 0)
    pending_v = int(pending or 0)
    uncorr_v = int(uncorrectable or 0)
    media_v = int(media_errors or 0)

    has_critical_smart = health_critical or (media_v > 0) or (uncorr_v > 0)
    has_warning_smart = health_warning or (realloc_v > 0) or (pending_v > 0)

    return {
        "present": bool(norm),
        "health_status": health_str or None,
        "has_critical_smart": has_critical_smart,
        "has_warning_smart": has_warning_smart,
        "reallocated_sectors": realloc_v if reallocated is not None else None,
        "pending_sectors": pending_v if pending is not None else None,
        "offline_uncorrectable": uncorr_v if uncorrectable is not None else None,
        "media_errors": media_v if media_errors is not None else None,
        "wear_percentage_used": wear_used,
        "temp_c": temp_c,
    }


def _compute_stability(speeds: list[float], lats: list[float]) -> dict[str, Any]:
    if not speeds:
        return {
            "sample_count": 0,
            "speed_spread_ratio": None,
            "speed_cv": None,
            "latency_jitter_ms": None,
            "is_unstable": False,
        }

    s_min = min(speeds)
    s_max = max(speeds)
    s_avg = sum(speeds) / len(speeds)
    spread_ratio = round(s_min / s_max, 3) if s_max > 0 else 0.0

    if len(speeds) >= 2 and s_avg > 0:
        var = sum((x - s_avg) ** 2 for x in speeds) / len(speeds)
        cv = round((var ** 0.5) / s_avg, 3)
    else:
        cv = 0.0

    if len(lats) >= 2:
        diffs = [abs(lats[i] - lats[i - 1]) for i in range(1, len(lats))]
        jitter_ms: float | None = round(sum(diffs) / len(diffs), 2)
    elif len(lats) == 1:
        jitter_ms = 0.0
    else:
        jitter_ms = None

    is_unstable = len(speeds) >= 4 and (
        spread_ratio < 0.55 or cv >= 0.35 or (jitter_ms is not None and jitter_ms >= 25.0)
    )

    return {
        "sample_count": len(speeds),
        "speed_spread_ratio": spread_ratio,
        "speed_cv": cv,
        "latency_jitter_ms": jitter_ms,
        "is_unstable": is_unstable,
    }


def analyze_kat(rwa: dict[str, Any]) -> dict[str, Any]:
    """Analizuje rekord RWA i zwraca ustrukturyzowany wynik niezależny od języka."""
    device = rwa.get("device") if isinstance(rwa.get("device"), dict) else {}
    scan = rwa.get("scan") if isinstance(rwa.get("scan"), dict) else {}
    metrics = rwa.get("metrics") if isinstance(rwa.get("metrics"), dict) else {}
    measurements = rwa.get("measurements") if isinstance(rwa.get("measurements"), dict) else {}

    smart = measurements.get("smart") if isinstance(measurements.get("smart"), dict) else {}
    samples = measurements.get("samples") if isinstance(measurements.get("samples"), list) else []
    errors = measurements.get("errors") if isinstance(measurements.get("errors"), list) else []

    tp = metrics.get("throughput") if isinstance(metrics.get("throughput"), dict) else {}
    lat = metrics.get("latency") if isinstance(metrics.get("latency"), dict) else {}
    cov = metrics.get("coverage") if isinstance(metrics.get("coverage"), dict) else {}
    counts = cov.get("counts") if isinstance(cov.get("counts"), dict) else {}

    unc_n = int(counts.get("UNC") or 0)
    slow_n = int(counts.get("SLOW") or 0)
    ok_n = int(counts.get("OK") or 0)

    spd_avg = _num(tp.get("avg_mbs")) or 0.0
    spd_max = _num(tp.get("max_mbs")) or 0.0
    lat_avg = _num(lat.get("avg_ms")) or 0.0
    lat_max = _num(lat.get("max_ms")) or 0.0

    clean_speeds: list[float] = []
    clean_lats: list[float] = []
    for s in samples:
        if not isinstance(s, dict):
            continue
        spd = _num(s.get("speed_mbs") if "speed_mbs" in s else s.get("mb_s"))
        if spd is not None:
            clean_speeds.append(spd)
        lt = _num(s.get("latency_ms"))
        if lt is not None:
            clean_lats.append(lt)

    initial_avg = sum(clean_speeds[:5]) / len(clean_speeds[:5]) if clean_speeds[:5] else spd_max
    stable_avg = sum(clean_speeds[5:]) / len(clean_speeds[5:]) if clean_speeds[5:] else spd_avg

    has_buffer_drop = (
        unc_n == 0
        and len(clean_speeds) >= 8
        and initial_avg > 0
        and stable_avg > 0
        and (stable_avg / initial_avg) <= 0.45
    )

    stability = _compute_stability(clean_speeds, clean_lats)
    smart_sig = _extract_smart_signals(smart)

    limitations = ["sampled_or_bounded_scan", "no_live_maintenance"]
    if str(device.get("connection") or "").lower() == "usb" or len(errors) > 0:
        limitations.append("external_path_variance")
    if not smart_sig["present"]:
        limitations.append("smart_data_missing")

    smart_summary = {k: v for k, v in smart_sig.items() if k != "present" and v is not None}

    if unc_n > 0 or len(errors) > 0 or smart_sig["has_critical_smart"]:
        classification = "media_errors"
        confidence = "high"
        severity = "critical"
        evidence = {
            "unc_count": unc_n,
            "errors_count": len(errors),
            "slow_count": slow_n,
            "ok_count": ok_n,
            "max_latency_ms": round(lat_max, 2),
            "smart": smart_summary,
            "stability": stability,
        }
    elif has_buffer_drop:
        classification = "buffer_drop"
        confidence = "medium"
        severity = "warning" if smart_sig["has_warning_smart"] else "info"
        evidence = {
            "initial_avg_mbs": round(initial_avg, 2),
            "stable_avg_mbs": round(stable_avg, 2),
            "drop_ratio": round(stable_avg / initial_avg, 3) if initial_avg else 0.0,
            "smart": smart_summary,
            "stability": stability,
        }
    elif slow_n > 0 or lat_max >= 50.0 or lat_avg >= 15.0:
        classification = "elevated_latency"
        confidence = "medium" if (slow_n > 0 or lat_max >= 50.0) else "low"
        severity = "critical" if smart_sig["has_warning_smart"] and slow_n >= 3 else "warning"
        evidence = {
            "slow_count": slow_n,
            "avg_latency_ms": round(lat_avg, 2),
            "max_latency_ms": round(lat_max, 2),
            "avg_throughput_mbs": round(spd_avg, 2),
            "smart": smart_summary,
            "stability": stability,
        }
    elif stability["is_unstable"] or smart_sig["has_warning_smart"]:
        classification = "unstable_throughput" if stability["is_unstable"] else "smart_warning"
        confidence = "medium"
        severity = "warning"
        evidence = {
            "avg_throughput_mbs": round(spd_avg, 2),
            "avg_latency_ms": round(lat_avg, 2),
            "smart": smart_summary,
            "stability": stability,
        }
    else:
        has_any_data = (ok_n + slow_n + unc_n) > 0 or bool(smart) or spd_avg > 0.0
        classification = "normal" if has_any_data else "unknown"
        confidence = "high" if has_any_data else "low"
        severity = "info" if has_any_data else "warning"
        evidence = {
            "ok_count": ok_n,
            "slow_count": slow_n,
            "avg_throughput_mbs": round(spd_avg, 2),
            "avg_latency_ms": round(lat_avg, 2),
            "scan_mode": scan.get("mode") or "unknown",
            "smart": smart_summary,
            "stability": stability,
        }

    return {
        "module": KAT_MODULE_NAME,
        "version": KAT_VERSION,
        "status": "completed",
        "classification": classification,
        "confidence": confidence,
        "severity": severity,
        "evidence": evidence,
        "limitations": limitations,
    }
