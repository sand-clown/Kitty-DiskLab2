from __future__ import annotations

from typing import Any


_KAT_LABELS: dict[str, dict[str, str]] = {
    "pl": {
        "normal": "Brak wyraźnej anomalii transferu",
        "buffer_drop": "Spadek po buforze / pamięci podręcznej",
        "elevated_latency": "Podwyższone opóźnienia odczytu",
        "media_errors": "Błędy nośnika / odczytu (UNC)",
        "unstable_throughput": "Niestabilny transfer / wahania wydajności",
        "smart_warning": "Ostrzeżenie z liczników S.M.A.R.T.",
        "unknown": "Brak klasyfikacji lub niepełne dane",
    },
    "en": {
        "normal": "No clear transfer anomaly",
        "buffer_drop": "Post-buffer / cache throughput drop",
        "elevated_latency": "Elevated read latency",
        "media_errors": "Media / read errors (UNC)",
        "unstable_throughput": "Unstable throughput / performance variance",
        "smart_warning": "S.M.A.R.T. counter warning",
        "unknown": "Unclassified or incomplete data",
    },
}

_LIMITATION_LABELS: dict[str, dict[str, str]] = {
    "pl": {
        "sampled_or_bounded_scan": "Wynik dotyczy zbadanego zakresu/próbek i nie zastępuje pełnego skanu każdego sektora.",
        "no_live_maintenance": "Analiza nie wykonuje operacji naprawczych ani poleceń na żywo zmieniających stan nośnika.",
        "external_path_variance": "Na przepustowość i opóźnienia mogą wpływać przewody, porty, kontrolery USB oraz zasilanie.",
        "smart_data_missing": "Brak pełnych danych S.M.A.R.T. w bieżącym pomiarze.",
    },
    "en": {
        "sampled_or_bounded_scan": "Covers scanned blocks/samples only; does not replace a full surface scan of every sector.",
        "no_live_maintenance": "Does not run live repair routines or state-changing maintenance commands.",
        "external_path_variance": "Cables, ports, USB bridges, and power stability can affect throughput and latency.",
        "smart_data_missing": "Complete S.M.A.R.T. attributes were not present in this measurement.",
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

        kat_cls_code = str(kat.get("primary_classification") or kat.get("classification") or "unknown")
        kat_cls_text = _KAT_LABELS[lang_key].get(kat_cls_code, _KAT_LABELS[lang_key]["unknown"])
        kat_conf = kat.get("confidence") if kat.get("confidence") is not None else "-"
        kat_sev = kat.get("severity") or "-"
        kat_ver = kat.get("version") if kat.get("version") is not None else "-"

        raw_lims = kat.get("limitations") if isinstance(kat.get("limitations"), list) else []
        lim_lines = ["- " + _LIMITATION_LABELS[lang_key].get(str(code), str(code)) for code in raw_lims]
        if not lim_lines:
            lim_lines = ["- " + _LIMITATION_LABELS[lang_key]["sampled_or_bounded_scan"]]

        sep = "|---|---|\n"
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
            kat_lines = [
                "## Analiza KAT",
                f"- **Klasyfikacja:** {kat_cls_text} (`{kat_cls_code}`)",
                f"- **Pewność / istotność / wersja:** {kat_conf} / {kat_sev} / v{kat_ver}",
                "### Ograniczenia interpretacji",
                *lim_lines,
            ]
            kat_block = "\n".join(kat_lines)
            adv_block = ""
            if report_mode == "advanced":
                evidence = kat.get("evidence") if isinstance(kat.get("evidence"), dict) else {}
                ev_lines = [f"- `{k}`: `{v}`" for k, v in evidence.items()] or ["- brak dodatkowych dowodów"]
                adv_block = "\n\n## Szczegóły techniczne (tryb zaawansowany)\n" + "\n".join(ev_lines)
            table = "| Parametr | Wartość |\n" + sep + "\n".join(summary_rows)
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
            kat_lines = [
                "## KAT Analysis",
                f"- **Classification:** {kat_cls_text} (`{kat_cls_code}`)",
                f"- **Confidence / severity / version:** {kat_conf} / {kat_sev} / v{kat_ver}",
                "### Interpretation limitations",
                *lim_lines,
            ]
            kat_block = "\n".join(kat_lines)
            adv_block = ""
            if report_mode == "advanced":
                evidence = kat.get("evidence") if isinstance(kat.get("evidence"), dict) else {}
                ev_lines = [f"- `{k}`: `{v}`" for k, v in evidence.items()] or ["- no additional evidence"]
                adv_block = "\n\n## Technical details (advanced mode)\n" + "\n".join(ev_lines)
            table = "| Parameter | Value |\n" + sep + "\n".join(summary_rows)

        markdown = f"{header}\n\n{table}\n\n{kat_block}{adv_block}\n"

        return {
            "language": lang_key,
            "mode": report_mode,
            "title": header.lstrip("# ").strip(),
            "markdown": markdown,
        }
