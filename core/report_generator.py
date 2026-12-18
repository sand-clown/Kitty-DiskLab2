from __future__ import annotations

from typing import Any

from .rwa_v2 import validate_rwa_v2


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



_BRIDGE_LOOKUP_LABELS = {
    "MATCHED": {
        "pl": "Dopasowano kontroler i kombinację mostek–nośnik",
        "en": "Controller and bridge–device combination matched",
    },
    "CONTROLLER_IDENTITY_INCOMPLETE": {
        "pl": "Niekompletna tożsamość kontrolera",
        "en": "Incomplete controller identity",
    },
    "CONTROLLER_IDENTITY_INVALID": {
        "pl": "Nieprawidłowa tożsamość kontrolera",
        "en": "Invalid controller identity",
    },
    "CONTROLLER_PROFILE_NOT_FOUND": {
        "pl": "Brak profilu kontrolera",
        "en": "Controller profile not found",
    },
    "AMBIGUOUS_CONTROLLER_PROFILE": {
        "pl": "Niejednoznaczny profil kontrolera",
        "en": "Ambiguous controller profile",
    },
    "DEVICE_IDENTITY_INCOMPLETE": {
        "pl": "Kontroler rozpoznano, ale tożsamość nośnika jest niekompletna",
        "en": "Controller matched, but device identity is incomplete",
    },
    "DEVICE_COMBINATION_NOT_FOUND": {
        "pl": "Brak profilu tej kombinacji mostek–nośnik",
        "en": "Bridge–device combination profile not found",
    },
    "AMBIGUOUS_DEVICE_COMBINATION": {
        "pl": "Niejednoznaczna kombinacja mostek–nośnik",
        "en": "Ambiguous bridge–device combination",
    },
}

_BRIDGE_STATUS_LABELS = {
    "pl": {
        "ACCEPTED": "ACCEPTED — komenda przyjęta przez testowaną ścieżkę",
        "SUPPORTED": "SUPPORTED — obsługa potwierdzona",
        "UNSUPPORTED": "UNSUPPORTED — brak obsługi potwierdzony",
        "NOT_DECLARED": "NOT_DECLARED — funkcja nie została zadeklarowana",
        "NOT_TESTED": "NOT_TESTED — nie testowano",
        "NOT_ATTEMPTED": "NOT_ATTEMPTED — nie podjęto próby",
        "INCOMPLETE": "INCOMPLETE — niekompletne dane",
        "INCONCLUSIVE": "INCONCLUSIVE — wynik nierozstrzygający",
        "INCONSISTENT": "INCONSISTENT — niespójne wyniki",
        "SEMANTICS_UNVERIFIED": "SEMANTICS_UNVERIFIED — niezweryfikowana semantyka",
        "MIXED_EVIDENCE": "MIXED_EVIDENCE — mieszane dowody",
        "UNKNOWN": "UNKNOWN — nieznany",
    },
    "en": {
        "ACCEPTED": "ACCEPTED — command accepted by the tested path",
        "SUPPORTED": "SUPPORTED — support confirmed",
        "UNSUPPORTED": "UNSUPPORTED — lack of support confirmed",
        "NOT_DECLARED": "NOT_DECLARED — capability not declared",
        "NOT_TESTED": "NOT_TESTED — not tested",
        "NOT_ATTEMPTED": "NOT_ATTEMPTED — not attempted",
        "INCOMPLETE": "INCOMPLETE — incomplete data",
        "INCONCLUSIVE": "INCONCLUSIVE — inconclusive result",
        "INCONSISTENT": "INCONSISTENT — inconsistent results",
        "SEMANTICS_UNVERIFIED": "SEMANTICS_UNVERIFIED — semantics unverified",
        "MIXED_EVIDENCE": "MIXED_EVIDENCE — mixed evidence",
        "UNKNOWN": "UNKNOWN — unknown",
    },
}

_BRIDGE_CAPABILITY_LABELS = {
    "smart": "S.M.A.R.T.",
    "trim": "ATA DSM TRIM",
    "ata_dsm_trim": "ATA DSM TRIM",
    "unmap": "SCSI UNMAP",
    "scsi_unmap": "SCSI UNMAP",
    "geometry": "Geometria / geometry",
    "device_geometry": "Geometria / geometry",
    "functional_write_read": "Zapis i odczyt / functional write-read",
    "write_read": "Zapis i odczyt / write-read",
}


def _bridge_clean(value: Any, default: str = "-") -> str:
    if value is None:
        return default
    text = " ".join(str(value).replace("|", r"\|").split())
    return text if text else default


def _bridge_status_text(status: Any, lang_key: str) -> str:
    key = str(status or "UNKNOWN").upper()
    return _BRIDGE_STATUS_LABELS[lang_key].get(
        key, key.replace("_", " ")
    )


def _bridge_profile_section(
    bridge: Any,
    *,
    is_pl: bool,
    report_mode: str,
    device_model: Any = None,
) -> str:
    """Renderuje zapisany kontekst mostka USB–SATA bez ponownej analizy."""
    if not isinstance(bridge, dict) or not bridge:
        return ""

    lang = "pl" if is_pl else "en"
    title = "## Kontroler USB–SATA" if is_pl else "## USB–SATA Controller"

    observed = bridge.get("controller_identity_observed")
    observed = observed if isinstance(observed, dict) else {}

    controller_profile = bridge.get("controller_profile")
    controller_profile = (
        controller_profile if isinstance(controller_profile, dict) else {}
    )

    profile_identity = controller_profile.get("controller_identity")
    profile_identity = (
        profile_identity if isinstance(profile_identity, dict) else {}
    )

    device_identity = bridge.get("attached_device_identity_observed")
    device_identity = (
        device_identity if isinstance(device_identity, dict) else {}
    )

    lines = [title]

    lookup_status = str(bridge.get("lookup_status") or "UNKNOWN").upper()
    lookup_label = _BRIDGE_LOOKUP_LABELS.get(lookup_status, {}).get(
        lang, lookup_status.replace("_", " ")
    )
    lines.append(
        f"- **{'Dopasowanie' if is_pl else 'Profile match'}:** "
        f"{lookup_label} (`{lookup_status}`)"
    )

    manufacturer = observed.get("manufacturer") or profile_identity.get("manufacturer")
    product = observed.get("product") or profile_identity.get("product")
    controller_name = " ".join(
        str(value).strip()
        for value in (manufacturer, product)
        if value is not None and str(value).strip()
    )

    if controller_name:
        label = "Kontroler" if is_pl else "Controller"
        lines.append(f"- **{label}:** {_bridge_clean(controller_name)}")

    vid = observed.get("vid") or profile_identity.get("vid")
    pid = observed.get("pid") or profile_identity.get("pid")
    if vid or pid:
        label = "USB VID:PID" if is_pl else "USB VID:PID"
        lines.append(
            f"- **{label}:** "
            f"`{_bridge_clean(vid, '?')}:{_bridge_clean(pid, '?')}`"
        )

    bcd = observed.get("bcd_device") or profile_identity.get("bcd_device")
    if bcd:
        label = "Rewizja BCD" if is_pl else "BCD revision"
        lines.append(f"- **{label}:** `{_bridge_clean(bcd)}`")

    speed = observed.get("speed_mbps")
    if speed is not None:
        label = "Szybkość łącza USB" if is_pl else "USB link speed"
        lines.append(
            f"- **{label}:** {_bridge_clean(speed)} Mbps"
        )

    driver = observed.get("driver")
    if driver:
        label = "Sterownik USB" if is_pl else "USB driver"
        lines.append(f"- **{label}:** `{_bridge_clean(driver)}`")

    match = bridge.get("match")
    match = match if isinstance(match, dict) else {}
    match_quality = match.get("match_quality")
    if match_quality:
        label = "Jakość dopasowania" if is_pl else "Match quality"
        lines.append(f"- **{label}:** `{_bridge_clean(match_quality)}`")

    profile_key = controller_profile.get("profile_key")
    if profile_key and report_mode == "advanced":
        label = "Klucz profilu" if is_pl else "Profile key"
        lines.append(f"- **{label}:** `{_bridge_clean(profile_key)}`")

    model = device_identity.get("model") or device_model
    media_type = None
    combination = bridge.get("device_combination")
    if isinstance(combination, dict):
        media_type = combination.get("media_type")
        combo_identity = combination.get("device_identity")
        if not model and isinstance(combo_identity, dict):
            model = combo_identity.get("model")

    if model:
        label = "Badany nośnik" if is_pl else "Attached device"
        value = _bridge_clean(model)
        if media_type:
            value += f" ({_bridge_clean(media_type)})"
        lines.append(f"- **{label}:** {value}")

    capabilities = bridge.get("capabilities")
    capabilities = capabilities if isinstance(capabilities, dict) else {}

    if capabilities:
        heading = (
            "### Ocena możliwości testowanej kombinacji"
            if is_pl
            else "### Tested bridge–device capabilities"
        )
        lines.extend([
            "",
            heading,
            "| Funkcja / Capability | Status |",
            "|---|---|",
        ])

        for name, result in sorted(capabilities.items(), key=lambda item: str(item[0])):
            if not isinstance(result, dict):
                continue

            key = str(name).lower()
            capability_label = _BRIDGE_CAPABILITY_LABELS.get(
                key, str(name).replace("_", " ")
            )
            status_text = _bridge_status_text(result.get("status"), lang)
            lines.append(
                f"| {_bridge_clean(capability_label)} | "
                f"{_bridge_clean(status_text)} |"
            )

            note = result.get("note")
            if note:
                note_label = "Uwagi" if is_pl else "Note"
                lines.append(
                    f"\n  - **{note_label} ({_bridge_clean(capability_label)}):** "
                    f"{_bridge_clean(note)}"
                )

            if report_mode == "advanced":
                scope = result.get("scope")
                basis = result.get("basis")
                refs = result.get("evidence_refs")
                details = []
                if scope:
                    details.append(f"scope={_bridge_clean(scope)}")
                if basis:
                    details.append(f"basis={_bridge_clean(basis)}")
                if refs:
                    details.append(
                        "evidence_refs=" + _bridge_clean(", ".join(map(str, refs)))
                    )
                if details:
                    lines.append("  - " + "; ".join(details))

    else:
        message = (
            "Nie oceniono możliwości tej kombinacji mostek–nośnik. "
            "Brak dopasowania nie oznacza braku obsługi funkcji."
            if is_pl
            else
            "Capabilities of this bridge–device combination were not assessed. "
            "A missing profile does not mean that a capability is unsupported."
        )
        lines.extend(["", f"> {message}"])

    limitations = bridge.get("limitations")
    if isinstance(limitations, list) and limitations:
        heading = "### Ograniczenia profilu" if is_pl else "### Profile limitations"
        lines.extend(["", heading])
        for item in limitations:
            if isinstance(item, dict):
                message = item.get("message") or item.get("code")
                status = item.get("status")
                if status:
                    message = f"{message} [{status}]"
            else:
                message = item
            if message:
                lines.append(f"- {_bridge_clean(message)}")

    warnings = bridge.get("warnings")
    if isinstance(warnings, list) and warnings:
        heading = "### Uwagi" if is_pl else "### Warnings"
        lines.extend(["", heading])
        for warning in warnings:
            if warning:
                lines.append(f"- {_bridge_clean(warning)}")

    recommendations = bridge.get("recommendations")
    if isinstance(recommendations, list) and recommendations:
        heading = (
            "### Zalecane dalsze testy"
            if is_pl
            else "### Recommended next tests"
        )
        lines.extend(["", heading])
        for recommendation in recommendations:
            if isinstance(recommendation, dict):
                recommendation = (
                    recommendation.get("message")
                    or recommendation.get("title")
                    or recommendation.get("description")
                )
            if recommendation:
                lines.append(f"- {_bridge_clean(recommendation)}")

    if report_mode == "advanced":
        bundle = bridge.get("bundle")
        if isinstance(bundle, dict):
            bundle_version = bundle.get("format_version")
            if bundle_version:
                label = "Wersja pakietu profili" if is_pl else "Profile bundle version"
                lines.extend(["", f"- **{label}:** `{_bridge_clean(bundle_version)}`"])

    return "\n".join(lines)


class ReportGenerator:
    """Formatuje rekord RWA do raportu bez przeliczania metryk bazowych."""

    def generate(
        self,
        rwa: dict[str, Any],
        language: str = "pl",
        mode: str = "basic",
    ) -> dict[str, Any]:
        if not isinstance(rwa, dict):
            raise TypeError("RWA musi być słownikiem")

        schema_version = rwa.get("schema_version")
        is_v2 = schema_version == 2

        if is_v2:
            validation_errors = validate_rwa_v2(rwa)
            if validation_errors:
                raise ValueError(
                    "Generator Raportów otrzymał niepoprawne RWA v2: "
                    + "; ".join(validation_errors)
                )
        elif schema_version != 1:
            raise ValueError(f"Nieobsługiwana wersja RWA: {schema_version}")

        is_pl = str(language or "pl").lower().startswith("pl")
        lang_key = "pl" if is_pl else "en"
        report_mode = mode if mode in ("basic", "advanced") else "basic"

        device = rwa.get("device") if isinstance(rwa.get("device"), dict) else {}
        scan = rwa.get("scan") if isinstance(rwa.get("scan"), dict) else {}
        metrics = rwa.get("metrics") if isinstance(rwa.get("metrics"), dict) else {}
        measurements = (
            rwa.get("measurements")
            if isinstance(rwa.get("measurements"), dict)
            else {}
        )
        smart = (
            measurements.get("smart")
            if isinstance(measurements.get("smart"), dict)
            else {}
        )
        analyses = rwa.get("analyses") if isinstance(rwa.get("analyses"), dict) else {}
        kat = analyses.get("kat") if isinstance(analyses.get("kat"), dict) else {}

        tp = metrics.get("throughput") if isinstance(metrics.get("throughput"), dict) else {}
        lat = metrics.get("latency") if isinstance(metrics.get("latency"), dict) else {}
        cov = metrics.get("coverage") if isinstance(metrics.get("coverage"), dict) else {}
        counts = cov.get("counts") if isinstance(cov.get("counts"), dict) else {}

        metrics_status = str(metrics.get("status") or "unknown")
        metrics_trusted = not is_v2 or metrics_status == "computed"

        smart_source = "legacy"
        if is_v2:
            parsed_smart = (
                smart.get("parsed")
                if isinstance(smart.get("parsed"), dict)
                else {}
            )
            raw_smart = (
                smart.get("raw")
                if isinstance(smart.get("raw"), dict)
                else {}
            )
            raw_health = (
                raw_smart.get("smart_status")
                if isinstance(raw_smart.get("smart_status"), dict)
                else {}
            )

            if isinstance(raw_health.get("passed"), bool):
                smart_health = "PASSED" if raw_health["passed"] else "FAILED"
            else:
                smart_health = (
                    parsed_smart.get("status")
                    or smart.get("status")
                    or "-"
                )
            smart_source = smart.get("source") or "-"
        else:
            smart_health = smart.get("health_status") or "-"

        dev_label = str(
            device.get("model")
            or device.get("path")
            or ("urządzenie" if is_pl else "device")
        )
        conn_label = str(device.get("connection") or "-")
        type_label = str(device.get("drive_type") or "-")
        dur_str = _fmt_duration(scan.get("duration_seconds"))

        def optional_num(value):
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                return "-"
            return f"{float(value):.1f}"

        def optional_int(value):
            if isinstance(value, bool) or not isinstance(value, int):
                return "-"
            return str(value)

        if is_v2:
            if metrics_trusted:
                spd_str = (
                    f"{optional_num(tp.get('min_mbs'))} / "
                    f"{optional_num(tp.get('avg_mbs'))} / "
                    f"{optional_num(tp.get('max_mbs'))} MB/s"
                )
                lat_str = (
                    f"{optional_num(lat.get('min_ms'))} / "
                    f"{optional_num(lat.get('avg_ms'))} / "
                    f"{optional_num(lat.get('max_ms'))} ms"
                )
            else:
                spd_str = "- / - / - MB/s"
                lat_str = "- / - / - ms"

            vol_str = f"{optional_num(cov.get('scanned_mib'))} MiB"
            sectors_str = (
                f"{optional_int(cov.get('sectors_512'))} (512 B) / "
                f"{optional_int(cov.get('sectors_4096'))} (4096 B)"
            )

            if metrics_status == "not_computed" and cov.get("samples_total") is None:
                counts_str = "OK=-, SLOW=-, UNC=-"
            else:
                counts_str = (
                    f"OK={optional_int(counts.get('OK'))}, "
                    f"SLOW={optional_int(counts.get('SLOW'))}, "
                    f"UNC={optional_int(counts.get('UNC'))}"
                )
        else:
            spd_str = (
                f"{_fmt_num(tp.get('min_mbs'))} / "
                f"{_fmt_num(tp.get('avg_mbs'))} / "
                f"{_fmt_num(tp.get('max_mbs'))} MB/s"
            )
            lat_str = (
                f"{_fmt_num(lat.get('min_ms'))} / "
                f"{_fmt_num(lat.get('avg_ms'))} / "
                f"{_fmt_num(lat.get('max_ms'))} ms"
            )
            vol_str = f"{_fmt_num(cov.get('scanned_mib'))} MiB"
            sectors_str = (
                f"{cov.get('sectors_512', 0)} (512 B) / "
                f"{cov.get('sectors_4096', 0)} (4096 B)"
            )
            counts_str = (
                f"OK={counts.get('OK', 0)}, "
                f"SLOW={counts.get('SLOW', 0)}, "
                f"UNC={counts.get('UNC', 0)}"
            )

        kat_cls_code = str(
            kat.get("primary_classification")
            or kat.get("classification")
            or "unknown"
        )

        kat_labels = dict(_KAT_LABELS[lang_key])
        if is_pl:
            kat_labels.update({
                "read_errors": "Błędy odczytu — przyczyna niepotwierdzona",
                "interface_errors": "Błędy interfejsu / połączenia",
                "smart_critical": "Krytyczny stan S.M.A.R.T.",
                "application_errors": "Błędy aplikacji",
                "unclassified_errors": "Niesklasyfikowane błędy",
                "device_log_events": "Zdarzenia w dzienniku urządzenia",
            })
        else:
            kat_labels.update({
                "read_errors": "Read errors — cause unconfirmed",
                "interface_errors": "Interface / connection errors",
                "smart_critical": "Critical S.M.A.R.T. condition",
                "application_errors": "Application errors",
                "unclassified_errors": "Unclassified errors",
                "device_log_events": "Device log events",
            })

        kat_cls_text = kat_labels.get(
            kat_cls_code,
            kat_labels["unknown"],
        )
        kat_conf = kat.get("confidence") if kat.get("confidence") is not None else "-"
        kat_sev = kat.get("severity") or "-"
        kat_ver = kat.get("version") if kat.get("version") is not None else "-"

        limitation_labels = dict(_LIMITATION_LABELS[lang_key])
        if is_pl:
            limitation_labels.update({
                "computed_metrics_unavailable": "Brak zweryfikowanych metryk obliczonych z próbek.",
                "device_scan_coverage_unknown": "Nieznany udział pojemności dysku objęty skanowaniem.",
                "scan_location_unknown": "Nieznane położenie przestrzenne próbek.",
                "sample_extent_unknown": "Nie zapisano dokładnego zakresu bajtów odczytanych dla każdej próbki.",
            })
        else:
            limitation_labels.update({
                "computed_metrics_unavailable": "No verified metrics computed from samples are available.",
                "device_scan_coverage_unknown": "The proportion of device capacity covered by the scan is unknown.",
                "scan_location_unknown": "The spatial location of samples is unknown.",
                "sample_extent_unknown": "The exact byte range read for each sample was not recorded.",
            })

        raw_lims = (
            kat.get("limitations")
            if isinstance(kat.get("limitations"), list)
            else []
        )
        lim_lines = [
            "- " + limitation_labels.get(str(code), str(code))
            for code in raw_lims
        ]
        if not lim_lines:
            lim_lines = [
                "- " + limitation_labels["sampled_or_bounded_scan"]
            ]

        if is_pl:
            header = f"# Raport diagnostyczny — {dev_label}"
            summary_rows = [
                f"| **Urządzenie** | {dev_label} (`{device.get('path') or '-'}`) |",
                f"| **Typ / połączenie** | {type_label} / {conn_label} |",
                f"| **Czas skanu** | {dur_str} |",
                f"| **Prędkość (min / śr / max)** | {spd_str} |",
                f"| **Opóźnienie (min / śr / max)** | {lat_str} |",
                f"| **Przebadana objętość** | {vol_str} |",
                f"| **Sektory** | {sectors_str} |",
                f"| **Próbki** | {counts_str} |",
                f"| **Stan S.M.A.R.T.** | {smart_health} |",
            ]
            if is_v2:
                summary_rows.append(
                    f"| **Status metryk** | {metrics_status} |"
                )

            kat_lines = [
                "## Analiza KAT",
                f"- **Klasyfikacja:** {kat_cls_text} (`{kat_cls_code}`)",
                f"- **Pewność / istotność / wersja:** {kat_conf} / {kat_sev} / v{kat_ver}",
                "### Ograniczenia interpretacji",
                *lim_lines,
            ]
            kat_block = "\n".join(kat_lines)
            table = (
                "| Parametr | Wartość |\n|---|---|\n"
                + "\n".join(summary_rows)
            )
        else:
            header = f"# Diagnostic Report — {dev_label}"
            summary_rows = [
                f"| **Device** | {dev_label} (`{device.get('path') or '-'}`) |",
                f"| **Type / connection** | {type_label} / {conn_label} |",
                f"| **Scan duration** | {dur_str} |",
                f"| **Throughput (min / avg / max)** | {spd_str} |",
                f"| **Latency (min / avg / max)** | {lat_str} |",
                f"| **Scanned volume** | {vol_str} |",
                f"| **Sectors** | {sectors_str} |",
                f"| **Samples** | {counts_str} |",
                f"| **S.M.A.R.T. status** | {smart_health} |",
            ]
            if is_v2:
                summary_rows.append(
                    f"| **Metrics status** | {metrics_status} |"
                )

            kat_lines = [
                "## KAT Analysis",
                f"- **Classification:** {kat_cls_text} (`{kat_cls_code}`)",
                f"- **Confidence / severity / version:** {kat_conf} / {kat_sev} / v{kat_ver}",
                "### Interpretation limitations",
                *lim_lines,
            ]
            kat_block = "\n".join(kat_lines)
            table = (
                "| Parameter | Value |\n|---|---|\n"
                + "\n".join(summary_rows)
            )

        adv_block = ""
        if report_mode == "advanced":
            evidence = (
                kat.get("evidence")
                if isinstance(kat.get("evidence"), dict)
                else {}
            )
            ev_lines = [
                f"- `{key}`: `{value}`"
                for key, value in evidence.items()
            ]
            if not ev_lines:
                ev_lines = [
                    "- brak dodatkowych dowodów" if is_pl
                    else "- no additional evidence"
                ]

            if is_v2:
                ev_lines.extend([
                    f"- `rwa_schema_version`: `{schema_version}`",
                    f"- `metrics_calculator`: `{metrics.get('calculator') or '-'}`",
                    f"- `metrics_calculator_version`: `{metrics.get('calculator_version') or '-'}`",
                    f"- `kat_analyzer`: `{kat.get('analyzer') or '-'}`",
                    f"- `smart_source`: `{smart_source}`",
                    f"- `smart_capture_status`: `{smart.get('status') or '-'}`",
                ])

            if is_pl:
                adv_block = (
                    "\n\n## Szczegóły techniczne (tryb zaawansowany)\n"
                    + "\n".join(ev_lines)
                )
            else:
                adv_block = (
                    "\n\n## Technical details (advanced mode)\n"
                    + "\n".join(ev_lines)
                )

        markdown = f"{header}\n\n{table}\n\n{kat_block}{adv_block}\n"

        bridge_profile = device.get("bridge_profile")
        bridge_block = _bridge_profile_section(
            bridge_profile,
            is_pl=is_pl,
            report_mode=report_mode,
            device_model=device.get("model"),
        )
        if bridge_block:
            markdown = markdown.rstrip() + "\n\n" + bridge_block + "\n"

        return {
            "language": lang_key,
            "mode": report_mode,
            "title": header.lstrip("# ").strip(),
            "markdown": markdown,
        }
