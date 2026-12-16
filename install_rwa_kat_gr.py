from __future__ import annotations

from pathlib import Path


FILES: dict[str, str] = {
    "core/__init__.py": '''from .kat_analyzer import KAT_MODULE_NAME, KAT_VERSION, analyze_kat
from .report_generator import ReportGenerator
from .rwa_adapter import snap_to_rwa
from .rwa_record import RWA_SCHEMA_VERSION, build_rwa, compute_metrics, set_analysis_result

__all__ = [
    "RWA_SCHEMA_VERSION",
    "KAT_MODULE_NAME",
    "KAT_VERSION",
    "build_rwa",
    "compute_metrics",
    "set_analysis_result",
    "analyze_kat",
    "ReportGenerator",
    "snap_to_rwa",
]
''',
    "core/rwa_record.py": '''from __future__ import annotations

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

    norm_measurements = {
        "samples": list(meas_in.get("samples") or []),
        "smart": dict(meas_in.get("smart") or {}),
        "errors": list(meas_in.get("errors") or []),
    }

    norm_scan = {
        "mode": scan_in.get("mode") or "unknown",
        "block_size_bytes": max(0, _int(scan_in.get("block_size_bytes"), 0)),
        "duration_seconds": _num(scan_in.get("duration_seconds")) or 0.0,
        "device_bytes": max(0, _int(scan_in.get("device_bytes"), 0)),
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

    return {
        "schema_version": RWA_SCHEMA_VERSION,
        "meta": norm_meta,
        "device": norm_device,
        "scan": norm_scan,
        "measurements": norm_measurements,
        "metrics": compute_metrics(norm_measurements, scan_in),
        "analyses": dict(analyses) if isinstance(analyses, dict) else {},
    }


def set_analysis_result(rwa: dict[str, Any], name: str, result: dict[str, Any]) -> dict[str, Any]:
    """Zapisuje wynik modułu analitycznego w rwa['analyses'][name] bez zmiany pomiarów."""
    if not isinstance(rwa.get("analyses"), dict):
        rwa["analyses"] = {}
    rwa["analyses"][name] = dict(result)
    return rwa
''',
    "core/kat_analyzer.py": '''from __future__ import annotations

from typing import Any


KAT_MODULE_NAME = "KAT"
KAT_VERSION = 1


def _num(val: Any) -> float | None:
    if isinstance(val, bool) or val is None:
        return None
    if isinstance(val, (int, float)):
        return float(val)
    return None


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

    sample_speeds = [
        _num(s.get("speed_mbs") if "speed_mbs" in s else s.get("mb_s"))
        for s in samples
        if isinstance(s, dict)
    ]
    clean_speeds = [v for v in sample_speeds if v is not None]
    initial_avg = sum(clean_speeds[:5]) / len(clean_speeds[:5]) if clean_speeds[:5] else spd_max
    stable_avg = sum(clean_speeds[5:]) / len(clean_speeds[5:]) if clean_speeds[5:] else spd_avg

    has_buffer_drop = (
        unc_n == 0
        and len(clean_speeds) >= 8
        and initial_avg > 0
        and stable_avg > 0
        and (stable_avg / initial_avg) <= 0.45
    )

    limitations = ["sampled_or_bounded_scan", "no_live_maintenance"]
    if str(device.get("connection") or "").lower() == "usb" or len(errors) > 0:
        limitations.append("external_path_variance")

    if unc_n > 0 or len(errors) > 0:
        classification = "media_errors"
        confidence = "high"
        severity = "critical"
        evidence = {
            "unc_count": unc_n,
            "errors_count": len(errors),
            "slow_count": slow_n,
            "ok_count": ok_n,
            "max_latency_ms": round(lat_max, 2),
        }
    elif has_buffer_drop:
        classification = "buffer_drop"
        confidence = "medium"
        severity = "info"
        evidence = {
            "initial_avg_mbs": round(initial_avg, 2),
            "stable_avg_mbs": round(stable_avg, 2),
            "drop_ratio": round(stable_avg / initial_avg, 3) if initial_avg else 0.0,
        }
    elif slow_n > 0 or lat_max >= 50.0 or lat_avg >= 15.0:
        classification = "elevated_latency"
        confidence = "medium" if (slow_n > 0 or lat_max >= 50.0) else "low"
        severity = "warning"
        evidence = {
            "slow_count": slow_n,
            "avg_latency_ms": round(lat_avg, 2),
            "max_latency_ms": round(lat_max, 2),
            "avg_throughput_mbs": round(spd_avg, 2),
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
''',
    "core/report_generator.py": '''from __future__ import annotations

from typing import Any


_KAT_LABELS: dict[str, dict[str, str]] = {
    "pl": {
        "normal": "Brak wyraźnej anomalii transferu",
        "buffer_drop": "Spadek po buforze / pamięci podręcznej",
        "elevated_latency": "Podwyższone opóźnienia odczytu",
        "media_errors": "Błędy nośnika / odczytu (UNC)",
        "unknown": "Brak klasyfikacji lub niepełne dane",
    },
    "en": {
        "normal": "No clear transfer anomaly",
        "buffer_drop": "Post-buffer / cache throughput drop",
        "elevated_latency": "Elevated read latency",
        "media_errors": "Media / read errors (UNC)",
        "unknown": "Unclassified or incomplete data",
    },
}

_LIMITATION_LABELS: dict[str, dict[str, str]] = {
    "pl": {
        "sampled_or_bounded_scan": "Wynik dotyczy zbadanego zakresu/próbek i nie zastępuje pełnego skanu każdego sektora.",
        "no_live_maintenance": "Analiza nie wykonuje operacji naprawczych ani poleceń na żywo zmieniających stan nośnika.",
        "external_path_variance": "Na przepustowość i opóźnienia mogą wpływać przewody, porty, kontrolery USB oraz zasilanie.",
    },
    "en": {
        "sampled_or_bounded_scan": "Covers scanned blocks/samples only; does not replace a full surface scan of every sector.",
        "no_live_maintenance": "Does not run live repair routines or state-changing maintenance commands.",
        "external_path_variance": "Cables, ports, USB bridges, and power stability can affect throughput and latency.",
    },
}


def _fmt_num(val: Any, decimals: int = 1, default: str = "0.0") -> str:
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        return default
    return f"{float(val):.{decimals}f}"


def _fmt_duration(seconds: Any) -> str:
    if isinstance(seconds, bool) or not isinstance(seconds, (int, float)):
        return "-"
    sec = float(seconds)
    return f"{sec:.1f} s" if sec < 60 else f"{sec / 60:.1f} min"


class ReportGenerator:
    """Formatuje rekord RWA do raportu bez przeliczania metryk bazowych."""

    def generate(
        self,
        rwa: dict[str, Any],
        language: str = "pl",
        mode: str = "basic",
    ) -> dict[str, Any]:
        is_pl = str(language or "pl").lower().startswith("pl")
        lang_key = "pl" if is_pl else "en"
        report_mode = mode if mode in ("basic", "advanced") else "basic"

        device = rwa.get("device") if isinstance(rwa.get("device"), dict) else {}
        scan = rwa.get("scan") if isinstance(rwa.get("scan"), dict) else {}
        metrics = rwa.get("metrics") if isinstance(rwa.get("metrics"), dict) else {}
        smart = (
            (rwa.get("measurements") or {}).get("smart")
            if isinstance((rwa.get("measurements") or {}).get("smart"), dict)
            else {}
        )
        analyses = rwa.get("analyses") if isinstance(rwa.get("analyses"), dict) else {}
        kat = analyses.get("kat") if isinstance(analyses.get("kat"), dict) else {}

        tp = metrics.get("throughput") if isinstance(metrics.get("throughput"), dict) else {}
        lat = metrics.get("latency") if isinstance(metrics.get("latency"), dict) else {}
        cov = metrics.get("coverage") if isinstance(metrics.get("coverage"), dict) else {}
        counts = cov.get("counts") if isinstance(cov.get("counts"), dict) else {}

        dev_label = str(device.get("model") or device.get("path") or ("urządzenie" if is_pl else "device"))
        conn_label = str(device.get("connection") or "-")
        type_label = str(device.get("drive_type") or "-")
        dur_str = _fmt_duration(scan.get("duration_seconds"))

        spd_str = (
            f"{_fmt_num(tp.get('min_mbs'))} / {_fmt_num(tp.get('avg_mbs'))} / {_fmt_num(tp.get('max_mbs'))} MB/s"
        )
        lat_str = (
            f"{_fmt_num(lat.get('min_ms'))} / {_fmt_num(lat.get('avg_ms'))} / {_fmt_num(lat.get('max_ms'))} ms"
        )
        vol_str = f"{_fmt_num(cov.get('scanned_mib'))} MiB"
        sectors_str = f"{cov.get('sectors_512', 0)} (512 B) / {cov.get('sectors_4096', 0)} (4096 B)"
        counts_str = f"OK={counts.get('OK', 0)}, SLOW={counts.get('SLOW', 0)}, UNC={counts.get('UNC', 0)}"

        kat_cls_code = str(kat.get("classification") or "unknown")
        kat_cls_text = _KAT_LABELS[lang_key].get(kat_cls_code, _KAT_LABELS[lang_key]["unknown"])
        kat_conf = kat.get("confidence") if kat.get("confidence") is not None else "-"
        kat_sev = kat.get("severity") or "-"
        kat_ver = kat.get("version") if kat.get("version") is not None else "-"

        raw_lims = kat.get("limitations") if isinstance(kat.get("limitations"), list) else []
        lim_lines = [f"- {_LIMITATION_LABELS[lang_key].get(str(code), str(code))}" for code in raw_lims]
        if not lim_lines:
            lim_lines = [f"- {_LIMITATION_LABELS[lang_key]['sampled_or_bounded_scan']}"]

        if is_pl:
            header = f"# Raport diagnostyczny — {dev_label}"
            summary_rows = [
                f"| **Urządzenie** | {dev_label} (`{device.get('path') or '-'}`) |",
                f"| **Typ / połączenie** | {type_label} / {conn_label} |",
                f"| **Czas skanu** | {dur_str} |",
                f"| **Prędkość (min / śr / max)** | {spd_str} |",
                f"| **Opóźnienie (min / śr / max)** | {lat_str} |",
                f"| **Przebadana objętość** | {vol_str} |",
                f"| **Sektory szacowane** | {sectors_str} |",
                f"| **Próbki** | {counts_str} |",
                f"| **Stan S.M.A.R.T.** | {smart.get('health_status') or '-'} |",
            ]
            kat_block = "\n".join(
                [
                    "## Analiza KAT",
                    f"- **Klasyfikacja:** {kat_cls_text} (`{kat_cls_code}`)",
                    f"- **Pewność / istotność / wersja:** {kat_conf} / {kat_sev} / v{kat_ver}",
                    "### Ograniczenia interpretacji",
                    *lim_lines,
                ]
            )
            adv_block = ""
            if report_mode == "advanced":
                evidence = kat.get("evidence") if isinstance(kat.get("evidence"), dict) else {}
                ev_lines = [f"- `{k}`: `{v}`" for k, v in evidence.items()] or ["- brak dodatkowych dowodów"]
                adv_block = "\n\n## Szczegóły techniczne (tryb zaawansowany)\n" + "\n".join(ev_lines)
        else:
            header = f"# Diagnostic Report — {dev_label}"
            summary_rows = [
                f"| **Device** | {dev_label} (`{device.get('path') or '-'}`) |",
                f"| **Type / connection** | {type_label} / {conn_label} |",
                f"| **Scan duration** | {dur_str} |",
                f"| **Throughput (min / avg / max)** | {spd_str} |",
                f"| **Latency (min / avg / max)** | {lat_str} |",
                f"| **Scanned volume** | {vol_str} |",
                f"| **Estimated sectors** | {sectors_str} |",
                f"| **Samples** | {counts_str} |",
                f"| **S.M.A.R.T. status** | {smart.get('health_status') or '-'} |",
            ]
            kat_block = "\n".join(
                [
                    "## KAT Analysis",
                    f"- **Classification:** {kat_cls_text} (`{kat_cls_code}`)",
                    f"- **Confidence / severity / version:** {kat_conf} / {kat_sev} / v{kat_ver}",
                    "### Interpretation limitations",
                    *lim_lines,
                ]
            )
            adv_block = ""
            if report_mode == "advanced":
                evidence = kat.get("evidence") if isinstance(kat.get("evidence"), dict) else {}
                ev_lines = [f"- `{k}`: `{v}`" for k, v in evidence.items()] or ["- no additional evidence"]
                adv_block = "\n\n## Technical details (advanced mode)\n" + "\n".join(ev_lines)

        sep = "|---|---|\n"
        table = (
            "| Parametr | Wartość |\n" + sep + "\n".join(summary_rows)
            if is_pl
            else "| Parameter | Value |\n" + sep + "\n".join(summary_rows)
        )
        markdown = f"{header}\n\n{table}\n\n{kat_block}{adv_block}\n"

        return {
            "language": lang_key,
            "mode": report_mode,
            "title": header.lstrip("# ").strip(),
            "markdown": markdown,
        }
''',
    "core/rwa_adapter.py": '''from __future__ import annotations

from typing import Any

from .kat_analyzer import analyze_kat
from .rwa_record import build_rwa, set_analysis_result


def snap_to_rwa(snap: dict[str, Any] | None, *, run_kat: bool = True) -> dict[str, Any]:
    """Buduje rekord RWA z bieżącego słownika snap oraz opcjonalnie uruchamia KAT."""
    s = snap if isinstance(snap, dict) else {}

    if s.get("schema_version") == 1 and isinstance(s.get("measurements"), dict) and isinstance(s.get("metrics"), dict):
        rwa = dict(s)
        rwa["measurements"] = {
            "samples": list((s.get("measurements") or {}).get("samples") or []),
            "smart": dict((s.get("measurements") or {}).get("smart") or {}),
            "errors": list((s.get("measurements") or {}).get("errors") or []),
        }
        rwa["analyses"] = dict(s.get("analyses") or {})
        if run_kat and "kat" not in rwa["analyses"]:
            set_analysis_result(rwa, "kat", analyze_kat(rwa))
        return rwa

    dev_path = str(s.get("device") or s.get("device_path") or "")
    model = str(s.get("model") or "")
    profile = str(s.get("profile") or s.get("protocol") or "")

    samples = s.get("samples") if isinstance(s.get("samples"), list) else []
    errors = s.get("errors") if isinstance(s.get("errors"), list) else []
    smart = (
        s.get("smart_highlights")
        if isinstance(s.get("smart_highlights"), dict)
        else (s.get("smart") if isinstance(s.get("smart"), dict) else {})
    )

    device = {
        "path": dev_path,
        "model": model,
        "serial": s.get("serial"),
        "drive_type": s.get("drive_type") or "unknown",
        "connection": s.get("connection") or ("usb" if "USB" in profile.upper() else "unknown"),
        "profile": profile,
    }

    scan = {
        "mode": s.get("scan_mode") or ("random" if int(s.get("random_sample_count") or 0) > 0 else "sequential"),
        "block_size_bytes": int(s.get("block_size") or s.get("block_size_bytes") or 0),
        "duration_seconds": float(s.get("duration_seconds") or s.get("elapsed_s") or 0.0),
        "device_bytes": int(s.get("device_bytes") or s.get("size_bytes") or 0),
        "samples_total": int(s.get("samples_total") or len(samples)),
        "scanned_bytes": int(s.get("scanned_bytes") or 0),
        "counts": dict(s.get("counts") or {}),
        "throughput_mbs": dict(s.get("throughput_mbs") or {}),
        "latency_ms": dict(s.get("latency_ms") or {}),
    }

    measurements = {
        "samples": samples,
        "smart": smart,
        "errors": errors,
    }

    meta = {
        "created_at": s.get("generated_at") or s.get("created_at"),
        "source": s.get("source") or "snapshot",
        "app_version": s.get("version") or s.get("app_version"),
    }

    rwa = build_rwa(
        device=device,
        scan=scan,
        measurements=measurements,
        analyses=dict(s.get("analyses") or {}),
        meta=meta,
    )

    if run_kat:
        set_analysis_result(rwa, "kat", analyze_kat(rwa))

    return rwa
''',
    "tests/test_rwa_pipeline.py": '''from __future__ import annotations

import unittest

from core.kat_analyzer import KAT_MODULE_NAME, KAT_VERSION, analyze_kat
from core.report_generator import ReportGenerator
from core.rwa_adapter import snap_to_rwa
from core.rwa_record import RWA_SCHEMA_VERSION, build_rwa, compute_metrics, set_analysis_result


class TestRwaKatGrPipeline(unittest.TestCase):
    def setUp(self) -> None:
        self.samples = [
            {"speed_mbs": 460.0, "latency_ms": 0.6, "status": "OK"},
            {"speed_mbs": 450.0, "latency_ms": 0.7, "status": "OK"},
            {"speed_mbs": 440.0, "latency_ms": 0.8, "status": "OK"},
            {"speed_mbs": 430.0, "latency_ms": 0.9, "status": "OK"},
            {"speed_mbs": 420.0, "latency_ms": 1.0, "status": "OK"},
            {"speed_mbs": 110.0, "latency_ms": 4.2, "status": "OK"},
            {"speed_mbs": 112.0, "latency_ms": 4.0, "status": "OK"},
            {"speed_mbs": 108.0, "latency_ms": 4.5, "status": "OK"},
            {"speed_mbs": 110.0, "latency_ms": 4.1, "status": "OK"},
        ]
        self.rwa = build_rwa(
            device={
                "path": "/dev/sda",
                "model": "WDC WDS240G2G0A-00JH30",
                "drive_type": "ssd",
                "connection": "sata",
                "profile": "SATA 3.2",
            },
            scan={
                "mode": "sequential",
                "block_size_bytes": 1048576,
                "duration_seconds": 9.0,
                "device_bytes": 240_057_409_536,
            },
            measurements={
                "samples": self.samples,
                "smart": {"health_status": "HEALTHY"},
                "errors": [],
            },
        )

    def test_rwa_separates_measurements_and_metrics(self) -> None:
        self.assertEqual(self.rwa["schema_version"], RWA_SCHEMA_VERSION)
        cov = self.rwa["metrics"]["coverage"]
        self.assertEqual(cov["samples_total"], 9)
        self.assertEqual(cov["counts"], {"OK": 9, "SLOW": 0, "UNC": 0})
        self.assertEqual(cov["scanned_bytes"], 9 * 1048576)
        self.assertEqual(cov["sectors_512"], (9 * 1048576) // 512)
        self.assertEqual(cov["sectors_4096"], (9 * 1048576) // 4096)

    def test_kat_output_is_language_neutral_and_versioned(self) -> None:
        res = analyze_kat(self.rwa)
        self.assertEqual(res["module"], KAT_MODULE_NAME)
        self.assertEqual(res["version"], KAT_VERSION)
        self.assertEqual(res["classification"], "buffer_drop")
        for forbidden_key in ("text_pl", "text_en", "report_lines", "message"):
            self.assertNotIn(forbidden_key, res)

    def test_report_generator_pl_en_and_modes(self) -> None:
        set_analysis_result(self.rwa, "kat", analyze_kat(self.rwa))
        gen = ReportGenerator()

        rep_pl = gen.generate(self.rwa, language="pl", mode="basic")
        self.assertIn("# Raport diagnostyczny", rep_pl["markdown"])
        self.assertIn("Spadek po buforze / pamięci podręcznej", rep_pl["markdown"])

        rep_en = gen.generate(self.rwa, language="en", mode="advanced")
        self.assertIn("# Diagnostic Report", rep_en["markdown"])
        self.assertIn("Post-buffer / cache throughput drop", rep_en["markdown"])
        self.assertIn("Technical details (advanced mode)", rep_en["markdown"])

    def test_snap_adapter_and_unc_classification(self) -> None:
        snap = {
            "device": "/dev/sdb",
            "model": "WD_BLACK SN770 1TB",
            "profile": "NVMe",
            "block_size": 4096,
            "duration_seconds": 3.5,
            "samples": [
                {"speed_mbs": 500.0, "latency_ms": 1.0, "status": "OK"},
                {"speed_mbs": 0.0, "latency_ms": 120.0, "status": "UNC"},
            ],
            "smart_highlights": {"health_status": "WARNING"},
        }
        rwa = snap_to_rwa(snap, run_kat=True)
        self.assertEqual(rwa["metrics"]["coverage"]["counts"]["UNC"], 1)
        self.assertEqual(rwa["analyses"]["kat"]["classification"], "media_errors")
        self.assertEqual(rwa["analyses"]["kat"]["severity"], "critical")

    def test_compute_metrics_without_samples_uses_scan_counts(self) -> None:
        m = compute_metrics(
            {"samples": [], "smart": {}, "errors": []},
            {"block_size_bytes": 1024, "samples_total": 4, "counts": {"OK": 3, "SLOW": 1, "UNC": 0}},
        )
        self.assertEqual(m["coverage"]["scanned_bytes"], 4096)


if __name__ == "__main__":
    unittest.main()
''',
}


def main() -> None:
    root = Path.cwd()
    for rel_path, content in FILES.items():
        target = root / rel_path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        print(f"Zapisano: {target}")
    print("\nUruchom testy poleceniem:")
    print("  python3 -m unittest discover -s tests -p 'test_*.py' -v")


if __name__ == "__main__":
    main()
