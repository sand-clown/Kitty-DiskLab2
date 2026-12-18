from __future__ import annotations
import re

from version import APP_VERSION
from dataclasses import dataclass, field

from datetime import datetime
import json
from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QTextCharFormat, QTextCursor
from PySide6.QtWidgets import (
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QTextEdit,
    QVBoxLayout,
)

from ui.about_dialog import load_app_icon
try:
    from core.rwa_adapter import snap_to_rwa, _to_json_value
except Exception:
    def snap_to_rwa(snap, run_kat=True, **kwargs):
        return {}

try:
    from core.report_generator import ReportGenerator
except Exception:
    ReportGenerator = None  # type: ignore[assignment]

try:
    from core.rwa_v2 import validate_rwa_v2
except Exception:
    validate_rwa_v2 = None


def _is_valid_canonical_rwa(value: Any) -> bool:
    """Rozpoznaje kanoniczne RWA v1 i v2."""
    if not isinstance(value, dict):
        return False

    required = ("device", "scan", "measurements", "metrics")
    if not all(isinstance(value.get(key), dict) for key in required):
        return False

    version = value.get("schema_version")

    if version == 1:
        return True

    if version == 2 and callable(validate_rwa_v2):
        try:
            return not validate_rwa_v2(value)
        except Exception:
            return False

    return False


def _build_json_export_payload(
    report_data: Any,
    snap: Any = None,
    *,
    bridge_profile_service: Any | None = None,
) -> dict[str, Any]:
    """Buduje eksport: kanoniczny RWA v1 na root, raport UI w presentation."""
    report = report_data if isinstance(report_data, dict) else {}

    # RWA może być zapisane bezpośrednio na root albo w report["rwa"].
    canonical_root = _is_valid_canonical_rwa(report)
    rwa = report if canonical_root else report.get("rwa")
    is_valid_rwa = _is_valid_canonical_rwa(rwa)

    if not is_valid_rwa and isinstance(snap, dict) and snap:
        try:
            candidate = snap_to_rwa(
                snap,
                run_kat=True,
                bridge_profile_service=bridge_profile_service,
            )
        except Exception:
            candidate = {}
        if _is_valid_canonical_rwa(candidate):
            rwa = candidate
            is_valid_rwa = True

    if not is_valid_rwa:
        # Brak wiarygodnego RWA: zachowujemy dotychczasowy format legacy.
        converted = _to_json_value(report)
        return converted if isinstance(converted, dict) else {}

    root = _to_json_value(rwa)
    if canonical_root:
        presentation_source = (
            report.get("presentation")
            if isinstance(report.get("presentation"), dict)
            else {}
        )
    else:
        presentation_source = {
            key: value for key, value in report.items() if key != "rwa"
        }
    presentation = _to_json_value(presentation_source)

    if not isinstance(root, dict):
        return _to_json_value(report)

    root["presentation"] = (
        presentation if isinstance(presentation, dict) else {}
    )
    return root


CLASS_BENCHMARKS: dict[str, dict[str, Any]] = {
    "nvme": {
        "label_pl": "NVMe SSD (typowe wartości referencyjne)",
        "label_en": "NVMe SSD (typical reference range)",
        "speed_mbs": "1200 – 5000+ MB/s",
        "latency_ms": "0.05 – 2.5 ms",
        "endurance_note_pl": "Trwałość zależy głównie od TBW, temperatury i zapasu bloków (Available Spare).",
        "endurance_note_en": "Endurance depends mainly on TBW rating, temperature, and Available Spare.",
    },
    "ssd": {
        "label_pl": "SSD SATA / mSATA (typowe wartości referencyjne)",
        "label_en": "SATA / mSATA SSD (typical reference range)",
        "speed_mbs": "250 – 560 MB/s",
        "latency_ms": "0.1 – 5.0 ms",
        "endurance_note_pl": "Trwałość zależy od zużycia komórek (Wear / Percentage Used) oraz relokowanych sektorów.",
        "endurance_note_en": "Endurance depends on cell wear indicators and retired/reallocated block counts.",
    },
    "hdd": {
        "label_pl": "HDD talerzowy (typowe wartości referencyjne)",
        "label_en": "Mechanical HDD (typical reference range)",
        "speed_mbs": "60 – 220 MB/s (wyżej na zewnętrznych ścieżkach, niżej wewnątrz)",
        "latency_ms": "4 – 25 ms",
        "endurance_note_pl": "Trwałość zależy od mechaniki (Reallocated Sectors, Current Pending, godziny pracy, wstrząsy).",
        "endurance_note_en": "Endurance depends on mechanics (reallocated/pending sectors, power-on hours, shock).",
    },
    "usb": {
        "label_pl": "Nośnik USB / zewnętrzny (typowe wartości referencyjne)",
        "label_en": "USB / External drive (typical reference range)",
        "speed_mbs": "25 – 1000+ MB/s (zależnie od mostka i generacji USB)",
        "latency_ms": "0.5 – 35 ms",
        "endurance_note_pl": "Na wynik wpływa kontroler mostka USB/UASP oraz ewentualny throttling termiczny.",
        "endurance_note_en": "Results reflect USB/UASP bridge controller behavior and possible thermal throttling.",
    },
}


def _detect_class_key(profile_label: str, device_path: str) -> str:
    txt = f"{profile_label} {device_path}".lower()
    if "nvme" in txt:
        return "nvme"
    if "usb" in txt:
        return "usb"
    if "hdd" in txt or "rpm" in txt:
        return "hdd"
    return "ssd"


def _to_mapping(obj: Any) -> dict[str, Any]:
    if obj is None:
        return {}
    if isinstance(obj, dict):
        return dict(obj)
    if hasattr(obj, "__dataclass_fields__"):
        return {k: getattr(obj, k) for k in obj.__dataclass_fields__}
    if hasattr(obj, "__dict__"):
        return {k: v for k, v in vars(obj).items() if not k.startswith("_")}
    return {}


def _find_disk_entry(snap: dict[str, Any], dev_path: str) -> dict[str, Any]:
    if not dev_path:
        return {}
    for item in snap.get("disks") or []:
        m = _to_mapping(item)
        cand = str(m.get("path") or m.get("device_path") or m.get("device") or "")
        if cand == dev_path:
            return m
    return {}


def _summarize_smart_attributes(attrs: Any, limit: int = 12) -> list[dict[str, Any]]:
    if not isinstance(attrs, (list, tuple)):
        return []
    out: list[dict[str, Any]] = []
    for row in attrs[:limit]:
        rm = _to_mapping(row)
        if not rm:
            continue
        item = {
            k: v
            for k, v in (
                ("key", rm.get("key")),
                ("name", rm.get("name")),
                ("value", rm.get("value")),
                ("flag", rm.get("flag")),
            )
            if v not in (None, "")
        }
        if item:
            out.append(item)
    attr_rows = _summarize_smart_attributes(smart_map.get("attributes"))
    if attr_rows:
        out["attributes"] = attr_rows
    return out


@dataclass
class SsdWearEstimate:
    estimated_wear_pct: float
    remaining_life_pct: float
    estimated_tbw_budget: float
    written_tb: float | None
    tbw_is_assumed: bool
    avg_tb_per_day: float | None
    estimated_remaining_years: float | None
    host_cmd_noise_entries: int
    confidence: str
    notes: list[str]


def _safe_float(val: Any) -> float | None:
    if val is None or isinstance(val, bool):
        return None
    if isinstance(val, (int, float)):
        return float(val)
    try:
        s = str(val).strip().replace(",", ".").split()[0]
        return float(s)
    except (ValueError, IndexError):
        return None


def estimate_ssd_wear(
    *,
    percentage_used: float | int | None = None,
    available_spare_pct: float | int | None = None,
    spare_threshold_pct: float | int | None = 5,
    media_errors: int | None = 0,
    num_err_log_entries: int | None = None,
    error_log_entries: list[str] | None = None,
    written_tb: float | None = None,
    power_on_hours: float | int | None = None,
    temp_c: float | int | None = None,
    capacity_gb: float | None = None,
    assumed_tbw_per_tb: float = 450.0,
    total_samples: int = 0,
    slow_samples: int = 0,
    unc_samples: int = 0,
) -> dict[str, Any]:
    notes: list[str] = []
    entries = error_log_entries or []

    host_noise = sum(
        1
        for line in entries
        if any(tok in str(line).lower() for tok in ("invalid field", "invalid opcode", "admin", "host"))
    )
    if (num_err_log_entries or 0) > 0 and (media_errors or 0) == 0:
        notes.append(
            "Wpisy w logu błędów NVMe bez błędów nośnika (media_errors=0) zwykle oznaczają "
            "nieobsługiwane komendy hosta/admina lub sterownika, a nie degradację NAND."
        )

    cap_tb = max(0.128, (capacity_gb or 1000.0) / 1000.0)
    tbw_budget = round(cap_tb * assumed_tbw_per_tb, 1)
    notes.append(
        f"Przyjęto orientacyjny budżet zapisu ~{tbw_budget} TB (założenie {assumed_tbw_per_tb:.0f} TBW / 1 TB)."
    )

    if percentage_used is not None:
        wear = float(percentage_used)
        confidence = "medium"
    elif written_tb is not None and tbw_budget > 0:
        wear = (float(written_tb) / tbw_budget) * 100.0
        confidence = "low"
        notes.append("Brak bezpośredniego percentage_used — zużycie wyliczono z relacji zapisu do TBW.")
    else:
        wear = 0.0
        confidence = "low"
        notes.append("Brak percentage_used oraz wolumenu zapisu — ocena czysto orientacyjna.")

    if available_spare_pct is not None and spare_threshold_pct is not None:
        if float(available_spare_pct) <= float(spare_threshold_pct):
            wear += 25.0
            confidence = "high"
            notes.append("Zapas bloków (Available Spare) spadł do lub poniżej progu.")
        elif float(available_spare_pct) < 50.0:
            wear += (50.0 - float(available_spare_pct)) * 0.2

    if (media_errors or 0) > 0:
        wear += min(40.0, float(media_errors) * 5.0)
        confidence = "high"
        notes.append(f"Wykryto błędy nośnika/integralności (media_errors={media_errors}).")

    if total_samples > 0:
        unc_ratio = (unc_samples or 0) / total_samples
        slow_ratio = (slow_samples or 0) / total_samples
        if unc_ratio > 0:
            wear += min(30.0, unc_ratio * 100.0)
            notes.append("Wykryto bloki UNC podczas skanu powierzchni.")
        elif slow_ratio > 0.10 and (temp_c is None or temp_c < 65):
            wear += min(5.0, slow_ratio * 15.0)
            notes.append("Podwyższony udział bloków SLOW bez wysokich temperatur.")

    wear = round(max(0.0, min(100.0, wear)), 1)
    remaining = round(max(0.0, 100.0 - wear), 1)

    avg_tb_per_day: float | None = None
    est_years: float | None = None
    if written_tb is not None and power_on_hours and float(power_on_hours) > 0:
        days_active = float(power_on_hours) / 24.0
        avg_tb_per_day = round(float(written_tb) / days_active, 4)
        rem_tb = max(0.0, tbw_budget - float(written_tb))
        if avg_tb_per_day > 0:
            est_years = round((rem_tb / avg_tb_per_day) / 365.25, 1)

    notes.append(
        "Każdy szacunek zużycia i trwałości SSD ma charakter orientacyjny — "
        "100% zużycia oznacza limit znamionowy zapisu, a nagła awaria może wystąpić niezależnie."
    )

    est = SsdWearEstimate(
        estimated_wear_pct=wear,
        remaining_life_pct=remaining,
        estimated_tbw_budget=tbw_budget,
        written_tb=written_tb,
        tbw_is_assumed=True,
        avg_tb_per_day=avg_tb_per_day,
        estimated_remaining_years=est_years,
        host_cmd_noise_entries=host_noise,
        confidence=confidence,
        notes=notes,
    )
    return {
        "estimated_wear_pct": est.estimated_wear_pct,
        "remaining_life_pct": est.remaining_life_pct,
        "estimated_tbw_budget": est.estimated_tbw_budget,
        "written_tb": est.written_tb,
        "tbw_is_assumed": est.tbw_is_assumed,
        "avg_tb_per_day": est.avg_tb_per_day,
        "estimated_remaining_years": est.estimated_remaining_years,
        "host_cmd_noise_entries": est.host_cmd_noise_entries,
        "confidence": est.confidence,
        "notes": est.notes,
    }


def _extract_smart_highlights(snap: dict[str, Any]) -> dict[str, Any]:
    dev_path = str(snap.get("selected_device") or "")
    disk_map = _find_disk_entry(snap, dev_path)
    smart_map = _to_mapping(snap.get("smart") or snap.get("smart_data"))

    # Jeśli w smart_map zagnieżdżono attributes/metrics/values, spłaszczamy je pomocniczo
    merged: dict[str, Any] = {}
    for sub_key in ("metrics", "values", "summary"):
        sub_m = _to_mapping(smart_map.get(sub_key))
        for sk, sv in sub_m.items():
            if sk not in merged and sv not in (None, ""):
                merged[sk] = sv
    for k, v in smart_map.items():
        if v not in (None, ""):
            merged[k] = v
    for k, v in disk_map.items():
        if k not in merged and v not in (None, ""):
            merged[k] = v

    interesting_keys = (
        "model",
        "firmware",
        "protocol",
        "temp_c",
        "temperature_c",
        "health_status",
        "health_score",
        "status",
        "score",
        "model_name",
        "serial",
        "serial_number",
        "temperature_c",
        "temp_c",
        "temperature",
        "power_on_hours",
        "power_cycles",
        "power_cycle_count",
        "percentage_used",
        "wear_percent",
        "wear_leveling",
        "reallocated_sector_ct",
        "reallocated_sectors",
        "udma_crc_error_count",
        "num_err_log_entries",
        "error_log_entries",
        "reasons",
        "rotation_rate",
        "current_pending_sector",
        "pending_sectors",
        "media_errors",
        "offline_uncorrectable",
        "udma_crc_error_count",
        "num_err_log_entries",
        "error_log_entries",
        "reasons",
        "health",
        "health_status",
        "status",
        "score",
        "health_score",
    )
    out: dict[str, Any] = {}
    for k in interesting_keys:
        val = merged.get(k)
        if val not in (None, "", []):
            if isinstance(val, (str, int, float, bool)):
                out[k] = val
            elif isinstance(val, dict) and len(val) <= 12:
                out[k] = val
            elif isinstance(val, (list, tuple)) and len(val) <= 12:
                out[k] = list(val)
    disk_map = _find_disk_entry(snap, str(snap.get("selected_device") or ""))
    smart_map = _to_mapping(snap.get("smart") or snap.get("smart_data"))
    metrics_map = _to_mapping(smart_map.get("metrics"))
    samples_list = snap.get("samples") or []
    wear_est = estimate_ssd_wear(
        percentage_used=_safe_float(
            merged.get("percentage_used") or merged.get("wear_percent") or metrics_map.get("percentage_used")
        ),
        available_spare_pct=_safe_float(
            merged.get("available_spare") or metrics_map.get("available_spare")
        ),
        spare_threshold_pct=_safe_float(
            merged.get("available_spare_threshold") or metrics_map.get("available_spare_threshold") or 5
        ),
        media_errors=int(_safe_float(merged.get("media_errors") or metrics_map.get("media_errors")) or 0),
        num_err_log_entries=int(
            _safe_float(merged.get("num_err_log_entries") or metrics_map.get("num_err_log_entries")) or 0
        ),
        error_log_entries=[str(x) for x in (smart_map.get("error_log_entries") or [])],
        written_tb=_safe_float(merged.get("written_tb") or metrics_map.get("written_tb")),
        power_on_hours=_safe_float(merged.get("power_on_hours") or metrics_map.get("power_on_hours")),
        temp_c=_safe_float(
            merged.get("temp_c") or merged.get("temperature_c") or merged.get("temperature")
        ),
        capacity_gb=_safe_float(disk_map.get("size_gb") or snap.get("capacity_gb")),
        total_samples=len(samples_list),
        slow_samples=sum(1 for s in samples_list if getattr(s, "status", None) == "SLOW"),
        unc_samples=sum(1 for s in samples_list if getattr(s, "status", None) == "UNC"),
    )
    out["ssd_wear_estimate"] = wear_est
    return out


KEY_ATA_SPECS: dict[int, tuple[str, str]] = {
    5: ("Reallocated_Sector_Ct", "Realokowane sektory (trwale przeniesione wadliwe sektory)."),
    194: ("Temperature_Celsius", "Temperatura nośnika podczas pracy."),
    196: ("Reallocated_Event_Count", "Zdarzenia realokacji (liczba prób/zdarzeń przeniesienia bloków)."),
    197: ("Current_Pending_Sector", "Sektory oczekujące (niestabilne przy odczycie, czekające na weryfikację)."),
    198: ("Offline_Uncorrectable", "Błędy nieodczytywalne wykryte podczas testów/operacji w tle."),
    199: ("UDMA_CRC_Error_Count", "Błędy CRC transmisji (często kabel SATA, port lub mostek USB)."),
}


def assess_key_smart_items(
    *,
    attributes: list[Any] | None = None,
    metrics: dict[str, Any] | None = None,
    media_errors: int | None = None,
    percentage_used: float | int | None = None,
    available_spare: float | int | None = None,
    spare_threshold: float | int | None = None,
) -> list[dict[str, str]]:
    items: list[dict[str, str]] = []

    for attr in attributes or []:
        if isinstance(attr, dict):
            attr_id = attr.get("id")
            name = str(attr.get("name") or "")
            val = attr.get("value")
            worst = attr.get("worst")
            thresh = attr.get("thresh")
            raw_val = attr.get("raw_value", attr.get("raw"))
        else:
            attr_id = getattr(attr, "id", None)
            name = str(getattr(attr, "name", "") or "")
            val = getattr(attr, "value", None)
            worst = getattr(attr, "worst", None)
            thresh = getattr(attr, "thresh", None)
            raw_val = getattr(attr, "raw_value", None)

        try:
            aid = int(attr_id) if attr_id is not None else -1
        except (TypeError, ValueError):
            aid = -1

        if aid not in KEY_ATA_SPECS:
            continue

        canonical_name, desc = KEY_ATA_SPECS[aid]
        label = name or canonical_name
        raw_num = _safe_float(raw_val) or 0.0

        severity = "OK"
        note = desc

        if aid in (5, 197, 198):
            if raw_num > 0:
                severity = "KRYTYCZNE" if aid in (5, 198) else "UWAGA"
                note = f"{desc} Wykryto niezerową wartość surową ({raw_val}) — wymaga monitorowania lub kopii zapasowej."
            else:
                note = f"{desc} Brak nieprawidłowości (raw={raw_val})."
        elif aid == 196:
            if raw_num > 0:
                severity = "UWAGA"
                note = f"{desc} Odnotowano {raw_val} zdarzeń — sprawdź łącznie z ID 5 i ID 197."
            else:
                note = (
                    f"{desc} Licznik zdarzeń wynosi 0 (raw={raw_val}; value={val}, thresh={thresh}) — "
                    "sama wartość znormalizowana równa progowi przy zerze zdarzeń nie oznacza uszkodzenia."
                )
        elif aid == 199:
            if raw_num > 0:
                severity = "UWAGA"
                note = f"{desc} Licznik błędów CRC: {raw_val} — warto sprawdzić przewód/port/adapter USB."
            else:
                note = f"{desc} Brak błędów transmisji (raw={raw_val})."
        elif aid == 194:
            if raw_num >= 55:
                severity = "KRYTYCZNE"
                note = f"{desc} Wysoka temperatura ({raw_num:.0f}°C) — ryzyko throttlingu lub przegrzewania."
            elif raw_num >= 46:
                severity = "UWAGA"
                note = f"{desc} Podwyższona temperatura ({raw_num:.0f}°C)."
            else:
                note = f"{desc} Temperatura w normie ({raw_num:.0f}°C)."

        items.append({
            "id": str(aid) if aid >= 0 else "-",
            "name": label,
            "severity": severity,
            "value": str(val if val is not None else "-"),
            "thresh": str(thresh if thresh is not None else "-"),
            "raw": str(raw_val if raw_val is not None else "-"),
            "worst": str(worst if worst is not None else "-"),
            "explanation": note,
        })

    if media_errors is not None:
        m_num = float(media_errors)
        items.append({
            "id": "NVMe",
            "name": "media_errors",
            "severity": "KRYTYCZNE" if m_num > 0 else "OK",
            "value": str(media_errors),
            "thresh": "0",
            "raw": str(media_errors),
            "worst": "-",
            "explanation": (
                "Wykryto błędy integralności nośnika NVMe — zalecana kopia zapasowa."
                if m_num > 0
                else "Brak błędów nośnika NVMe (media_errors=0)."
            ),
        })

    if available_spare is not None:
        sp_num = float(available_spare)
        th_num = float(spare_threshold) if spare_threshold is not None else 5.0
        sev = "KRYTYCZNE" if sp_num <= th_num else ("UWAGA" if sp_num < 25 else "OK")
        items.append({
            "id": "NVMe",
            "name": "available_spare",
            "severity": sev,
            "value": f"{available_spare}%",
            "thresh": f"{th_num:.0f}%",
            "raw": f"{available_spare}%",
            "worst": "-",
            "explanation": f"Zapas bloków NVMe: {available_spare}% (próg ostrzegawczy: {th_num:.0f}%).",
        })

    if percentage_used is not None:
        u_num = float(percentage_used)
        sev = "KRYTYCZNE" if u_num >= 90 else ("UWAGA" if u_num >= 70 else "OK")
        items.append({
            "id": "NVMe",
            "name": "percentage_used",
            "severity": sev,
            "value": f"{percentage_used}%",
            "thresh": "100%",
            "raw": f"{percentage_used}%",
            "worst": "-",
            "explanation": f"Orientacyjne zużycie komórek pamięci NAND wg kontrolera: {percentage_used}%.",
        })

    return items


def _serialize_attr_row(a: Any) -> dict[str, Any]:
    if isinstance(a, dict):
        return dict(a)
    out: dict[str, Any] = {}
    for k in ("id", "name", "value", "worst", "thresh", "raw_value", "flag", "when_failed"):
        if hasattr(a, k):
            out[k] = getattr(a, k)
    return out


def _build_smart_full_dump(snap: dict[str, Any], smart_highlights: dict[str, Any]) -> dict[str, Any]:
    smart_map = _to_mapping(snap.get("smart_summary") or snap.get("smart") or snap.get("smart_data"))
    raw_attrs = smart_map.get("attributes")
    if not isinstance(raw_attrs, list):
        raw_attrs = smart_highlights.get("attributes") if isinstance(smart_highlights.get("attributes"), list) else []
    attrs_serialized = [_serialize_attr_row(x) for x in raw_attrs]

    metrics_obj = smart_map.get("metrics")
    if not isinstance(metrics_obj, dict):
        metrics_obj = smart_highlights.get("metrics") if isinstance(smart_highlights.get("metrics"), dict) else {}

    err_log = smart_map.get("error_log_entries")
    if not isinstance(err_log, list):
        err_log = smart_highlights.get("error_log_entries") if isinstance(smart_highlights.get("error_log_entries"), list) else []

    return {
        "highlights": {k: v for k, v in smart_highlights.items() if k != "attributes"},
        "metrics": metrics_obj,
        "error_log_entries": list(err_log),
        "attributes": attrs_serialized,
    }


def _to_jsonable(obj: Any) -> Any:
    if obj is None or isinstance(obj, (bool, int, float, str)):
        return obj
    if isinstance(obj, dict):
        return {str(k): _to_jsonable(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_to_jsonable(x) for x in obj]
    if hasattr(obj, "__dict__"):
        return {str(k): _to_jsonable(v) for k, v in vars(obj).items() if not str(k).startswith("_")}
    return str(obj)


def _enrich_report_from_snap(
    r: dict[str, Any],
    snap: dict[str, Any],
    bridge_profile_service: Any | None = None,
) -> dict[str, Any]:
    if not isinstance(r, dict) or not isinstance(snap, dict):
        return r

    sec = dict(r.get("sections") or {})
    spd = dict(sec.get("speed_mbs") or {})
    lat = dict(sec.get("latency_ms") or {})
    cnt = dict(sec.get("counts") or {})
    _rwa_obj = (
        r.get("rwa")
        if isinstance(r.get("rwa"), dict)
        else snap_to_rwa(
            snap,
            run_kat=True,
            bridge_profile_service=bridge_profile_service,
        )
    )
    if isinstance(_rwa_obj, dict):
        r.setdefault("rwa", _rwa_obj)
        if "kat" not in r and isinstance(_rwa_obj.get("analyses"), dict):
            r["kat"] = _rwa_obj["analyses"].get("kat")
    _m = _rwa_obj.get("metrics") if isinstance(_rwa_obj, dict) and isinstance(_rwa_obj.get("metrics"), dict) else {}
    _coverage = _m.get("coverage") if isinstance(_m.get("coverage"), dict) else {}
    _mc = _coverage.get("counts") if isinstance(_coverage.get("counts"), dict) else {}
    _tp = _m.get("throughput") if isinstance(_m.get("throughput"), dict) else {}
    _lt = _m.get("latency") if isinstance(_m.get("latency"), dict) else {}
    _ms = {
        "min": _tp.get("min_mbs"),
        "avg": _tp.get("avg_mbs"),
        "max": _tp.get("max_mbs"),
    }
    _ml = {
        "min": _lt.get("min_ms"),
        "avg": _lt.get("avg_ms"),
        "max": _lt.get("max_ms"),
    }

    if _mc:
        cnt = {
            "OK": int(_mc.get("OK", _mc.get("ok", cnt.get("OK", 0))) or 0),
            "SLOW": int(_mc.get("SLOW", _mc.get("slow", cnt.get("SLOW", 0))) or 0),
            "UNC": int(_mc.get("UNC", _mc.get("unc", cnt.get("UNC", 0))) or 0),
        }
        r["samples_total"] = int(_mc.get("total", sum(cnt.values())) or sum(cnt.values()))

    if _ms and float(spd.get("avg") or 0.0) == 0.0:
        spd = {k: _ms[k] for k in ("min", "avg", "max") if _ms.get(k) is not None} or spd

    if _ml and float(lat.get("avg") or 0.0) == 0.0:
        lat = {k: _ml[k] for k in ("min", "avg", "max") if _ml.get(k) is not None} or lat

    cap_gb = _safe_float(r.get("capacity_gb"))
    if not cap_gb or cap_gb <= 0:
        dev = str(r.get("device") or snap.get("selected_device") or "")
        for item in (snap.get("disks") or []):
            m = _to_mapping(item)
            d_path = str(m.get("path") or m.get("device") or m.get("dev_path") or "")
            if dev and d_path == dev:
                for k in ("size_gb", "capacity_gb", "size_bytes", "capacity_bytes", "total_bytes"):
                    fval = _safe_float(m.get(k))
                    if fval and fval > 0:
                        cap_gb = round(fval / 1e9, 1) if "bytes" in k else round(fval, 1)
                        break
                break
        if not cap_gb or cap_gb <= 0:
            for k in ("capacity_gb", "size_gb", "capacity_bytes", "size_bytes", "total_bytes"):
                fval = _safe_float(snap.get(k))
                if fval and fval > 0:
                    cap_gb = round(fval / 1e9, 1) if "bytes" in k else round(fval, 1)
                    break
        if cap_gb and cap_gb > 0:
            r["capacity_gb"] = cap_gb

    if r.get("duration_sec") is None:
        for k in ("duration_sec", "elapsed_sec", "scan_duration_sec"):
            fval = _safe_float(snap.get(k))
            if fval and fval > 0:
                r["duration_sec"] = fval
                break

    sec["speed_mbs"] = spd
    sec["latency_ms"] = lat
    sec["counts"] = cnt
    r["sections"] = sec
    sh = r.get("smart_highlights") if isinstance(r.get("smart_highlights"), dict) else {}
    s_map = _to_mapping(snap.get("smart_summary") or snap.get("smart") or snap.get("smart_data"))
    attrs_src = s_map.get("attributes") if isinstance(s_map.get("attributes"), list) else sh.get("attributes")
    metrics_src = s_map.get("metrics") if isinstance(s_map.get("metrics"), dict) else sh.get("metrics")
    wear_d = sh.get("ssd_wear_estimate") if isinstance(sh.get("ssd_wear_estimate"), dict) else {}

    r["key_smart_assessment"] = assess_key_smart_items(
        attributes=attrs_src if isinstance(attrs_src, list) else [],
        metrics=metrics_src if isinstance(metrics_src, dict) else {},
        media_errors=_safe_float(sh.get("media_errors") or wear_d.get("media_errors")),
        percentage_used=_safe_float(sh.get("percentage_used") or wear_d.get("estimated_wear_pct")),
        available_spare=_safe_float(sh.get("available_spare")),
        spare_threshold=_safe_float(sh.get("available_spare_threshold")),
    )
    r["smart_full_dump"] = _build_smart_full_dump(snap, sh)
    if not r.get("device"):
        r["device"] = str(snap.get("device") or snap.get("selected_device") or "")
    if not r.get("generated_at"):
        r["generated_at"] = str(snap.get("generated_at") or snap.get("timestamp") or datetime.now().isoformat())
    is_rwa_v2 = (
        isinstance(_rwa_obj, dict)
        and _rwa_obj.get("schema_version") == 2
    )
    if r.get("scanned_bytes") is None:
        if is_rwa_v2:
            # Nie rekonstruujemy liczby bajtów z liczby próbek.
            sb = _safe_float(_coverage.get("scanned_bytes"))
            if sb is not None and sb >= 0:
                r["scanned_bytes"] = int(sb)
        else:
            sb = _safe_float(snap.get("scanned_bytes"))
            if sb is None:
                samples = snap.get("samples") or []
                bs = _safe_float(snap.get("block_size")) or 0.0
                sb = len(samples) * bs if bs > 0 else 0.0
            r["scanned_bytes"] = int(sb)

    if is_rwa_v2:
        if r.get("scanned_bytes") is not None:
            sb_int = int(r["scanned_bytes"])
            r["sectors_estimate"] = {
                "sector_512": sb_int // 512,
                "sector_4096": sb_int // 4096,
            }
        else:
            r["sectors_estimate"] = None
    elif not isinstance(r.get("sectors_estimate"), dict):
        sb_int = int(r.get("scanned_bytes") or 0)
        r["sectors_estimate"] = {
            "sector_512": sb_int // 512,
            "sector_4096": sb_int // 4096,
        }
    sec_out = dict(r.get("sections") or {})
    if not isinstance(sec_out.get("uptime_estimate"), dict):
        is_pl_l = str(r.get("lang") or snap.get("lang") or "pl").lower().startswith("pl")
        sec_out["uptime_estimate"] = {
            "label": "Szacunek orientacyjny" if is_pl_l else "Indicative estimate",
            "detail": "Brak twardych oznak degradacji." if is_pl_l else "No hard degradation signs.",
        }
        r["sections"] = sec_out
    _rwa_tot = _mc.get("total") if isinstance(_mc, dict) else None
    _cnt_tot = sum(int(cnt.get(k, 0) or 0) for k in ("OK", "SLOW", "UNC")) if isinstance(cnt, dict) else 0
    _snap_samples = snap.get("samples") if isinstance(snap.get("samples"), (list, tuple)) else ()
    _resolved_tot = _rwa_tot if _rwa_tot is not None else (_cnt_tot or len(_snap_samples))
    if int(_resolved_tot or 0) > 0 or "samples_total" not in r:
        r["samples_total"] = int(_resolved_tot or 0)
    if "rwa" in r and isinstance(r["rwa"], dict):
        r["rwa"] = _to_jsonable(r["rwa"])
    return r


class ScanSummaryDialog(QDialog):
    def __init__(
        self,
        snap: dict[str, Any],
        lang: str = "pl",
        parent=None,
        bridge_profile_service: Any | None = None,
        rwa: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(parent)
        self.lang = (lang or "pl").lower()
        is_pl = self.lang == "pl"
        self.snap = snap or {}
        self.bridge_profile_service = bridge_profile_service
        self.rwa = rwa if isinstance(rwa, dict) else None

        self.setWindowTitle(
            "Podsumowanie skanu i raport — Kitty-DiskLab2"
            if is_pl
            else "Scan Summary & Report — Kitty-DiskLab2"
        )
        self.setMinimumSize(620, 480)
        icon = load_app_icon()
        if not icon.isNull():
            self.setWindowIcon(icon)

        self.report_data = self._build_report_dict()
        summary_txt = self._format_readable_report()

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(10)

        lbl_head = QLabel(
            "<b>Podsumowanie stanu nośnika i porównanie do klasy dysku</b>"
            if is_pl
            else "<b>Drive Health Summary & Class Benchmark Comparison</b>"
        )
        lbl_head.setTextFormat(Qt.TextFormat.RichText)
        layout.addWidget(lbl_head)

        self.txt_report = QTextEdit()
        self.txt_report.setReadOnly(True)
        self.txt_report.textChanged.connect(self._apply_report_highlighting)
        self.txt_report.setPlainText(summary_txt)
        layout.addWidget(self.txt_report, stretch=1)

        btn_row = QHBoxLayout()
        btn_save_json = QPushButton("Zapisz JSON" if is_pl else "Save JSON")
        btn_save_json.clicked.connect(self._save_json)

        btn_save_txt = QPushButton("Zapisz raport TXT" if is_pl else "Save TXT Report")
        btn_save_txt.clicked.connect(self._save_txt)

        btn_row.addWidget(btn_save_json)
        btn_row.addWidget(btn_save_txt)
        btn_row.addStretch()

        btn_close = QPushButton("Zamknij" if is_pl else "Close")
        btn_close.clicked.connect(self.accept)
        btn_row.addWidget(btn_close)
        layout.addLayout(btn_row)

    def _build_report_dict(self) -> dict[str, Any]:
        snap = self.snap or {}
        samples = snap.get("samples") or []
        is_pl = self.lang == "pl"

        unc_count = sum(1 for s in samples if getattr(s, "status", None) == "UNC")
        slow_count = sum(1 for s in samples if getattr(s, "status", None) == "SLOW")
        ok_count = sum(1 for s in samples if getattr(s, "status", None) == "OK")

        speeds = [
            float(getattr(s, "throughput_mbs", 0.0))
            for s in samples
            if float(getattr(s, "throughput_mbs", 0.0)) > 0
        ]
        lats = [float(getattr(s, "latency_ms", 0.0)) for s in samples]

        dev_path = str(snap.get("selected_device") or "")
        prof_lbl = str(snap.get("profile_label") or "")
        cls_key = _detect_class_key(prof_lbl, dev_path)
        bench = CLASS_BENCHMARKS.get(cls_key, CLASS_BENCHMARKS["ssd"])

        duration_value = snap.get("scan_duration_sec")
        try:
            duration_s: float | None = (
                round(max(0.0, float(duration_value)), 1)
                if snap.get("scan_completed")
                and duration_value is not None
                else None
            )
        except (TypeError, ValueError):
            duration_s = None

        smart_raw = snap.get("smart_summary") or snap.get("smart") or snap.get("smart_data") or {}
        smart_info = _to_mapping(smart_raw)
        disk_info = _find_disk_entry(snap, dev_path)
        smart_highlights = _extract_smart_highlights(snap)

        model = (
            snap.get("device_model")
            or smart_highlights.get("model")
            or smart_highlights.get("model_name")
            or smart_info.get("model")
            or disk_info.get("model")
            or dev_path
            or "-"
        )
        serial = (
            snap.get("device_serial")
            or smart_highlights.get("serial")
            or smart_highlights.get("serial_number")
            or smart_info.get("serial")
            or smart_info.get("serial_number")
            or disk_info.get("serial")
            or disk_info.get("serial_number")
            or "-"
        )

        samples_total = len(samples)
        block_size = max(0, int(snap.get("block_size") or 0))

        provided_rwa = getattr(self, "rwa", None)
        is_v2_source = (
            isinstance(provided_rwa, dict)
            and provided_rwa.get("schema_version") == 2
        )

        if is_v2_source:
            scan_facts = (
                provided_rwa.get("scan")
                if isinstance(provided_rwa.get("scan"), dict)
                else {}
            )
            metrics_data = (
                provided_rwa.get("metrics")
                if isinstance(provided_rwa.get("metrics"), dict)
                else {}
            )
            coverage_data = (
                metrics_data.get("coverage")
                if isinstance(metrics_data.get("coverage"), dict)
                else {}
            )
            scanned_value = scan_facts.get("scanned_bytes")
            if scanned_value is None:
                scanned_value = coverage_data.get("scanned_bytes")

            if (
                isinstance(scanned_value, (int, float))
                and not isinstance(scanned_value, bool)
                and scanned_value >= 0
            ):
                scanned_bytes = int(scanned_value)
                sectors_512 = scanned_bytes // 512
                sectors_4096 = scanned_bytes // 4096
            else:
                scanned_bytes = None
                sectors_512 = None
                sectors_4096 = None
        else:
            scanned_bytes = samples_total * block_size
            sectors_512 = scanned_bytes // 512
            sectors_4096 = scanned_bytes // 4096

        random_count = int(snap.get("random_sample_count") or 0)
        is_random = random_count > 0

        mode_desc_pl = (
            f"próbkowanie losowe ({samples_total} próbek po pojemności)"
            if is_random
            else f"skan sekwencyjny / limitowany ({samples_total} bloków)"
        )
        mode_desc_en = (
            f"random sampling ({samples_total} samples across capacity)"
            if is_random
            else f"sequential / bounded scan ({samples_total} blocks)"
        )

        if unc_count > 0:
            overview_pl = (
                f"Wykryto błędy odczytu UNC ({unc_count}) podczas operacji: {mode_desc_pl}. "
                "Nośnik wymaga pilnej uwagi i weryfikacji."
            )
            overview_en = (
                f"UNC read errors ({unc_count}) detected during {mode_desc_en}. "
                "The drive requires prompt attention and verification."
            )
        elif slow_count > max(1, samples_total // 10):
            overview_pl = (
                f"Wykryto podwyższoną liczbę wolnych bloków SLOW ({slow_count}/{samples_total}) "
                f"podczas operacji: {mode_desc_pl}. Brak twardych błędów UNC."
            )
            overview_en = (
                f"Elevated SLOW block count ({slow_count}/{samples_total}) observed during "
                f"{mode_desc_en}. No hard UNC errors reported."
            )
        else:
            overview_pl = (
                f"Brak błędów UNC w badanym zakresie ({mode_desc_pl}). "
                "Kondycja badanych sektorów wypada prawidłowo."
            )
            overview_en = (
                f"No UNC errors found in scanned range ({mode_desc_en}). "
                "Tested sectors look healthy."
            )

        recommendations: list[str] = []
        if unc_count > 0:
            recommendations.append(
                "Wykonaj natychmiastową kopię zapasową najważniejszych danych przed dalszymi testami."
                if is_pl
                else "Back up critical data immediately before running further intensive tests."
            )
            recommendations.append(
                "Przeprowadź pełny skan sekwencyjny oraz sprawdź atrybuty błędów S.M.A.R.T."
                if is_pl
                else "Run a full sequential surface scan and review S.M.A.R.T. error counters."
            )
        if slow_count > 0:
            if cls_key == "usb":
                recommendations.append(
                    "Sprawdź inny port/kabel USB, kontroler UASP oraz ewentualny throttling termiczny."
                    if is_pl
                    else "Test another USB cable/port, UASP bridge behavior, and thermal throttling."
                )
            elif cls_key == "hdd":
                recommendations.append(
                    "Sprawdź temperaturę napędu, okablowanie SATA/zasilanie oraz brak obciążenia w tle."
                    if is_pl
                    else "Check drive temperature, SATA/power cabling, and background I/O load."
                )
            else:
                recommendations.append(
                    "Zweryfikuj temperaturę kontrolera/pamięci oraz ponów próbę przy mniejszym obciążeniu systemu."
                    if is_pl
                    else "Check controller/NAND temperatures and re-test under lower system load."
                )
        if is_random and samples_total > 0:
            recommendations.append(
                "Skan losowy bada próbki — aby ocenić 100% powierzchni, wykonaj skan pełny."
                if is_pl
                else "Random sampling inspects subsets — run a full scan to cover 100% of the surface."
            )
        if not recommendations:
            recommendations.append(
                "Brak szczególnych zaleceń naprawczych; utrzymuj regularne kopie zapasowe i okresowy podgląd S.M.A.R.T."
                if is_pl
                else "No corrective actions indicated; keep regular backups and periodic S.M.A.R.T. checks."
            )

        pending = smart_highlights.get("current_pending_sector")
        reallocated = smart_highlights.get("reallocated_sector_ct")
        media_errs = smart_highlights.get("media_errors")
        pct_used = smart_highlights.get("percentage_used")
        poh = smart_highlights.get("power_on_hours")

        has_critical_smart = any(
            isinstance(v, (int, float)) and v > 0
            for v in (pending, reallocated, media_errs)
        )

        if unc_count > 0 or has_critical_smart:
            est_label = (
                "Podwyższone ryzyko / obniżona szacowana żywotność"
                if is_pl
                else "Elevated risk / reduced estimated lifespan"
            )
            est_detail = (
                "Wykryto błędy odczytu UNC lub niezerowe liczniki uszkodzeń/oczekujących sektorów. "
                "Szacunek jest orientacyjny i nie pozwala przyjąć długiego okresu bezawaryjnej pracy."
                if is_pl
                else "UNC errors or non-zero retired/pending/media error counters were observed. "
                "Estimate is indicative and cannot assume extended trouble-free operation."
            )
        elif (
            isinstance(pct_used, (int, float))
            and 0 < float(pct_used) < 100.0
            and isinstance(poh, (int, float))
            and float(poh) > 0
        ):
            rem_hours = float(poh) * (100.0 - float(pct_used)) / float(pct_used)
            rem_days = rem_hours / 24.0
            est_label = (
                f"Orientacyjnie ~{rem_hours:,.0f} godz. (~{rem_days:,.0f} dni) do progu zużycia S.M.A.R.T."
                if is_pl
                else f"Indicatively ~{rem_hours:,.0f} hrs (~{rem_days:,.0f} days) to S.M.A.R.T. wear threshold"
            )
            est_detail = (
                f"Wyliczono z bieżącego zużycia ({pct_used}%) i {poh} godz. pracy. "
                "To wyłącznie szacunek statystyczny zużycia komórek — nie chroni przed nagłą awarią elektroniki lub zasilania."
                if is_pl
                else f"Derived from reported wear ({pct_used}%) over {poh} power-on hours. "
                "This is strictly a statistical wear estimate and does not guard against sudden electronics or power failure."
            )
        else:
            est_label = (
                "Brak twardych oznak degradacji w odczytanych danych (szacunek orientacyjny)"
                if is_pl
                else "No clear degradation signs in read data (indicative estimate)"
            )
            est_detail = (
                f"{bench['endurance_note_pl' if is_pl else 'endurance_note_en']} "
                "Każdy szacunek bezawaryjności ma charakter orientacyjny — nagła awaria sprzętowa może wystąpić niezależnie od testów."
                if is_pl
                else f"{bench['endurance_note_en']} "
                "Any trouble-free uptime estimate is indicative — sudden hardware failure can occur regardless of test results."
            )

        import macacz as _macacz_report_mod

        _macacz_smart_hint = dict(smart_highlights) if isinstance(smart_highlights, dict) else {}
        if model and not _macacz_smart_hint.get("model"):
            _macacz_smart_hint["model"] = model
        if prof_lbl and not _macacz_smart_hint.get("protocol"):
            _macacz_smart_hint["protocol"] = prof_lbl
        _macacz_report_info = _macacz_report_mod.inspect_device(
            str(dev_path or "unknown"),
            smart_data=_macacz_smart_hint,
            use_lsblk=bool(dev_path),
        ).to_dict()

        _raw_report = {
            "drive_type": _macacz_report_info.get("drive_type", "unknown"),
            "connection": _macacz_report_info.get("connection", "unknown"),
            "macacz": _macacz_report_info,
            "app": "Kitty-DiskLab2",
            "version": APP_VERSION,
            "generated_at": datetime.now().isoformat(timespec="seconds"),
            "device": dev_path,
            "model": model,
            "serial": serial,
            "profile": prof_lbl,
            "class_key": cls_key,
            "scan_mode": "random" if is_random else "sequential",
            "block_size_bytes": block_size,
            "duration_seconds": duration_s,
            "samples_total": samples_total,
            "scanned_bytes": scanned_bytes,
            "sectors_estimate": (
                {
                    "sector_512": sectors_512,
                    "sector_4096": sectors_4096,
                }
                if scanned_bytes is not None
                else None
            ),
            "counts": {"OK": ok_count, "SLOW": slow_count, "UNC": unc_count},
            "throughput_mbs": {
                "min": round(min(speeds), 2) if speeds else 0.0,
                "avg": round(sum(speeds) / len(speeds), 2) if speeds else 0.0,
                "max": round(max(speeds), 2) if speeds else 0.0,
            },
            "latency_ms": {
                "min": round(min(lats), 2) if lats else 0.0,
                "avg": round(sum(lats) / len(lats), 2) if lats else 0.0,
                "max": round(max(lats), 2) if lats else 0.0,
            },
            "benchmark": bench,
            "smart_highlights": smart_highlights,
            "sections": {
                "overview": overview_pl if is_pl else overview_en,
                "recommendations": recommendations,
                "uptime_estimate": {
                    "label": est_label,
                    "detail": est_detail,
                },
            },
            "verdict": overview_pl if is_pl else overview_en,
            "endurance_estimate": f"{est_label} — {est_detail}",
        }
        if isinstance(provided_rwa, dict):
            _raw_report["rwa"] = _to_jsonable(provided_rwa)

        return _enrich_report_from_snap(
            _raw_report,
            snap,
            getattr(self, "bridge_profile_service", None),
        )
    @staticmethod
    def _classify_report_signals(*args, **kwargs):
        d = kwargs.get("data") or kwargs.get("report") or kwargs.get("snapshot") or (args[0] if args else {})
        if not isinstance(d, dict): d = {}
        hi = d.get("smart_highlights") if isinstance(d.get("smart_highlights"), dict) else {}
        sm = d.get("smart") if isinstance(d.get("smart"), dict) else {}
        cnt = (d.get("sections") or {}).get("counts") if isinstance((d.get("sections") or {}).get("counts"), dict) else {}
        prof = str(d.get("profile") or d.get("connection") or d.get("interface") or "").strip()
        lang = str(d.get("lang") or d.get("language") or "en").lower()
        def _key(t):
            low = " ".join((t or "").lower().split())
            return "udma_crc_199" if ("udma crc" in low or "id 199" in low) else low
        def _push(out, seen, msg):
            txt = (msg or "").strip()
            if txt and _key(txt) not in seen:
                seen.add(_key(txt)); out.append(txt)
        surf, ata, smart_deg, conn = [], [], [], []
        s_surf, s_ata, s_smart, s_conn = set(), set(), set(), set()
        if int(cnt.get("UNC") or 0) > 0: _push(surf, s_surf, f"UNC: {int(cnt['UNC'])}")
        if int(cnt.get("SLOW") or 0) > 0: _push(surf, s_surf, f"SLOW: {int(cnt['SLOW'])}")
        n_err = hi.get("num_err_log_entries") if hi.get("num_err_log_entries") is not None else sm.get("num_err_log_entries")
        e_list = hi.get("error_log_entries") or sm.get("error_log_entries") or []
        if n_err: _push(ata, s_ata, f"Licznik błędów w dzienniku S.M.A.R.T.: {n_err}" if lang.startswith("pl") else f"S.M.A.R.T. error log counter: {n_err}")
        if isinstance(e_list, (list, tuple)) and e_list:
            u_cnt = sum(1 for x in e_list if "unc" in str(x).lower())
            msg_e = (f"Wpisy błędów w dzienniku S.M.A.R.T.: {len(e_list)} (w tym UNC: {u_cnt})" if u_cnt else f"Wpisy błędów w dzienniku S.M.A.R.T.: {len(e_list)}") if lang.startswith("pl") else (f"S.M.A.R.T. error log entries: {len(e_list)} (including UNC: {u_cnt})" if u_cnt else f"S.M.A.R.T. error log entries: {len(e_list)}")
            _push(ata, s_ata, msg_e)
        st = hi.get("health_status") or sm.get("health_status")
        sc = hi.get("health_score") if hi.get("health_score") is not None else sm.get("health_score")
        rl = hi.get("reallocated_sector_ct") if hi.get("reallocated_sector_ct") is not None else sm.get("reallocated_sector_ct")
        cr = hi.get("udma_crc_error_count") if hi.get("udma_crc_error_count") is not None else sm.get("udma_crc_error_count")
        if st and str(st).upper() not in ("HEALTHY", "GOOD", "OK", "PASSED"): _push(smart_deg, s_smart, f"Status S.M.A.R.T.: {st}" if lang.startswith("pl") else f"S.M.A.R.T. status: {st}")
        if sc is not None and int(sc) < 90: _push(smart_deg, s_smart, f"Obniżony wynik S.M.A.R.T.: {int(sc)}/100" if lang.startswith("pl") else f"Reduced S.M.A.R.T. score: {int(sc)}/100")
        if rl and int(rl) > 0: _push(smart_deg, s_smart, f"Realokowane sektory (ID 5): {int(rl)}" if lang.startswith("pl") else f"Reallocated sectors (ID 5): {int(rl)}")
        if cr and int(cr) > 0: _push(conn, s_conn, f"Błędy UDMA CRC (ID 199): {int(cr)}" if lang.startswith("pl") else f"UDMA CRC errors (ID 199): {int(cr)}")
        for r in (hi.get("reasons") or sm.get("reasons") or []):
            rt = str(r or "").strip()
            if not rt: continue
            rl_low = rt.lower()
            if any(m in rl_low for m in ("ata error log", "dzienniku błędów ata", "wpisy w dzienniku błędów ata")): _push(ata, s_ata, rt)
            elif any(m in rl_low for m in ("udma crc", "id 199")): _push(conn, s_conn, rt)
            else: _push(smart_deg, s_smart, rt)
        if "usb" in prof.lower() and conn: _push(conn, s_conn, "Połączenie przez USB / adapter zewnętrzny (możliwy wpływ przewodu, portu lub mostka)" if lang.startswith("pl") else "USB / external bridge connection (cable, port, or bridge may affect transfers)")
        crit = bool(surf or smart_deg or any("unc" in x.lower() for x in ata))
        warn = bool(ata or conn)
        verd = "CRITICAL" if crit else ("WARNING" if warn else "HEALTHY")
        return {"verdict": verd, "surface_issues": surf, "ata_log_issues": ata, "smart_degradation_issues": smart_deg, "connection_issues": conn}


    def _classify_report_signals(r, smart, unc_n, slow_n, is_pl=True):
        surface, ata_log, smart_deg, connection = [], [], [], []
        s_surf, s_ata, s_smart, s_conn = set(), set(), set(), set()
        def _norm(txt):
            low = " ".join(str(txt or "").lower().split())
            if "udma crc" in low or "id 199" in low or "crc" in low:
                return "crc_199"
            if "reallocated" in low or "realokowane" in low or "id 5" in low:
                return "realloc_5"
            if ("error log" in low or "dzienniku" in low or "wpisy" in low) and "ata_err_log_done" not in low:
                return "ata_err_log"
            if "błędy w dzienniku ata" in low or "dzienniku błędów ata" in low or "ata error log" in low or "dzienniku s.m.a.r.t." in low:
                return "ata_err_log"
            return low
        def _push(bucket, seen, txt):
            s = str(txt or "").strip()
            if not s: return
            k = _norm(s)
            if k not in seen:
                seen.add(k); bucket.append(s)
        if unc_n > 0:
            _push(surface, s_surf, f"Błędy odczytu UNC podczas skanu powierzchni: {unc_n}" if is_pl else f"Surface scan UNC read errors: {unc_n}")
        if slow_n > 0:
            _push(surface, s_surf, f"Wolniejsze odczyty w próbkach skanu: {slow_n}" if is_pl else f"Slower read samples during scan: {slow_n}")
        err_entries = smart.get("error_log_entries")
        err_list = [str(x) for x in err_entries] if isinstance(err_entries, list) else []
        num_err = smart.get("num_err_log_entries")
        if isinstance(num_err, (int, float)) and int(num_err) > 0:
            _push(ata_log, s_ata, f"Licznik błędów w dzienniku S.M.A.R.T.: {int(num_err)}" if is_pl else f"S.M.A.R.T. error log counter: {int(num_err)}")
        if err_list:
            unc_in_log = sum(1 for item in err_list if "UNC" in item.upper())
            msg = f"Wpisy błędów w dzienniku S.M.A.R.T.: {len(err_list)}" if is_pl else f"S.M.A.R.T. error log entries: {len(err_list)}"
            if unc_in_log:
                msg += f" (w tym UNC: {unc_in_log})" if is_pl else f" (including UNC: {unc_in_log})"
            _push(ata_log, s_ata, msg)
        status_raw = str(smart.get("health_status") or smart.get("status") or "").upper()
        score_val = smart.get("health_score") if smart.get("health_score") is not None else smart.get("score")
        if status_raw in ("FAILED", "CRITICAL", "WARNING"):
            _push(smart_deg, s_smart, f"Status S.M.A.R.T.: {status_raw}" if is_pl else f"S.M.A.R.T. status: {status_raw}")
        if isinstance(score_val, (int, float)) and score_val < 80:
            _push(smart_deg, s_smart, f"Obniżony wynik S.M.A.R.T.: {score_val}/100" if is_pl else f"Reduced S.M.A.R.T. score: {score_val}/100")
        for k, lpl, len_ in (("reallocated_sector_ct", "Realokowane sektory (ID 5)", "Reallocated sectors (ID 5)"), ("reallocated_sectors", "Realokowane sektory", "Reallocated sectors"), ("current_pending_sector", "Sektory oczekujące (ID 197)", "Pending sectors (ID 197)"), ("pending_sectors", "Sektory oczekujące", "Pending sectors"), ("offline_uncorrectable", "Błędy niepoprawialne Offline (ID 198)", "Offline uncorrectable (ID 198)"), ("media_errors", "Błędy nośnika (Media Errors)", "Media errors")):
            val = smart.get(k)
            if isinstance(val, (int, float)) and val > 0:
                _push(smart_deg, s_smart, f"{lpl if is_pl else len_}: {int(val)}")
        reasons = smart.get("reasons")
        if isinstance(reasons, list):
            for item in reasons:
                txt = str(item).strip()
                if not txt: continue
                low = txt.lower()
                if any(tok in low for tok in ("ata error log", "dzienniku błędów ata", "wpisy w dzienniku błędów ata", "error log")): _push(ata_log, s_ata, txt)
                elif any(tok in low for tok in ("crc", "udma", "usb", "interfejs", "bridge", "link")): _push(connection, s_conn, txt)
                elif "wszystkie parametry" not in low and "all ok" not in low: _push(smart_deg, s_smart, txt)
        profile_txt = str(r.get("profile") or "")
        for ck, lpl, len_ in (("udma_crc_error_count", "Błędy UDMA CRC (ID 199)", "UDMA CRC errors (ID 199)"), ("multi_zone_error_rate", "Błędy wielostrefowe (ID 200)", "Multi-zone error rate (ID 200)")):
            cval = smart.get(ck)
            if isinstance(cval, (int, float)) and cval > 0:
                _push(connection, s_conn, f"{lpl if is_pl else len_}: {int(cval)}")
        if "USB" in profile_txt.upper() and (connection or slow_n > 0 or ata_log):
            _push(connection, s_conn, "Połączenie przez USB / adapter zewnętrzny (możliwy wpływ przewodu, portu lub mostka)" if is_pl else "USB / external bridge connection (cable, port, or bridge may affect transfers)")
        counts = r.get("sections", {}).get("counts", {})
        counts_total = (
            sum(int(counts.get(k, 0) or 0) for k in ("OK", "SLOW", "UNC"))
            if isinstance(counts, dict) else 0
        )
        try:
            samples_total = max(int(r.get("samples_total") or 0), counts_total)
        except (TypeError, ValueError):
            samples_total = counts_total

        is_critical = unc_n > 0 or status_raw in ("CRITICAL", "FAILED") or (isinstance(score_val, (int, float)) and score_val < 45) or (bool(smart_deg) and bool(ata_log))
        has_any_issue = bool(surface or ata_log or smart_deg or connection)
        if is_critical:
            code = "CRITICAL"
        elif has_any_issue:
            code = "WARNING"
        elif samples_total <= 0:
            code = "UNKNOWN"
        else:
            code = "HEALTHY"
        return {"code": code, "verdict": code, "surface": surface, "ata_log": ata_log, "smart_deg": smart_deg, "connection": connection}



    def _apply_report_highlighting(self) -> None:
        doc = getattr(self, "txt_report", None)
        if doc is None:
            return
        doc.blockSignals(True)
        try:
            tdoc = doc.document()
            cursor = QTextCursor(tdoc)
            cursor.select(QTextCursor.SelectionType.Document)
            cursor.setCharFormat(QTextCharFormat())

            crit_fmt = QTextCharFormat()
            crit_fmt.setForeground(QColor("#c92a2a"))
            crit_fmt.setFontWeight(700)

            warn_fmt = QTextCharFormat()
            warn_fmt.setForeground(QColor("#b45309"))
            warn_fmt.setFontWeight(600)

            ok_fmt = QTextCharFormat()
            ok_fmt.setForeground(QColor("#15803d"))

            crit_words = ("krytyczny", "critical", "wymiana nośnika", "zalecana archiwizacja")
            warn_words = ("wymaga uwagi", "warning", "wolniejszych odczyt", "wolniejszy odczyt", "ostrzeż", "kopia zapasowa")
            ok_words = ("dobry", "healthy", "może być nadal użytkowany", "prawidłowym czasie odczytu")

            pos = 0
            for line in tdoc.toPlainText().splitlines():
                low = line.lower()
                has_nonzero_unc = bool(re.search(r"\bunc\s*[:=(]\s*[1-9][0-9]*\b", low))
                has_zero_unc = bool(re.search(r"\bunc\s*[:=(]\s*0\b", low))
                has_nonzero_slow = bool(re.search(r"\bslow\s*[:=(]\s*[1-9][0-9]*\b", low))
                has_zero_slow = bool(re.search(r"\bslow\s*[:=(]\s*0\b", low))
                zero_samples_line = has_zero_slow and has_zero_unc and "wyniki próbek:" in low

                fmt = None
                if has_nonzero_unc or any(k in low for k in crit_words):
                    fmt = crit_fmt
                elif has_nonzero_slow or (not zero_samples_line and any(k in low for k in warn_words) and "nie odnotowano wolniejszych" not in low):
                    fmt = warn_fmt
                elif any(k in low for k in ok_words) and "brak" not in low:
                    fmt = ok_fmt

                if fmt is not None and len(line) > 0:
                    c = QTextCursor(tdoc)
                    c.setPosition(pos)
                    c.setPosition(pos + len(line), QTextCursor.MoveMode.KeepAnchor)
                    c.setCharFormat(fmt)
                pos += len(line) + 1
        finally:
            doc.blockSignals(False)

    def _get_report_mode(self) -> str:
        for attr in ("report_mode", "_report_mode", "detail_mode", "_detail_mode", "view_mode", "_view_mode"):
            val = getattr(self, attr, None)
            if callable(val):
                try:
                    val = val()
                except Exception:
                    val = None
            if isinstance(val, str) and val.strip():
                low = val.strip().lower()
                if low in ("adv", "advanced", "full", "detailed", "szczegolowy", "szczegółowy"):
                    return "advanced"
                if low in ("basic", "podstawowy", "simple"):
                    return "basic"
        for cb_name in ("advanced_chk", "chk_advanced", "adv_mode_chk", "mode_toggle"):
            cb = getattr(self, cb_name, None)
            if cb is not None and hasattr(cb, "isChecked"):
                try:
                    return "advanced" if cb.isChecked() else "basic"
                except Exception:
                    pass
        return "basic"

    def _refresh_report_views(self) -> None:
        if not isinstance(getattr(self, "report_data", None), dict):
            return
        rendered = self._format_readable_report(self.report_data)
        self.report_data["readable_text"] = rendered
        for attr in ("summary_edit", "report_edit", "txt_report", "text_edit", "details_edit", "preview_edit"):
            w = getattr(self, attr, None)
            if w is not None and hasattr(w, "setPlainText"):
                try:
                    w.setPlainText(rendered)
                except Exception:
                    pass

    def _format_readable_report(self, r: dict[str, Any] | None = None) -> str:
        r = r if isinstance(r, dict) else (getattr(self, "report_data", None) or {})
        tr_obj = getattr(self, "tr", None)
        tr_lang = getattr(tr_obj, "lang", None) if (tr_obj is not None and not callable(tr_obj)) else None
        raw_lang = getattr(self, "lang", None) or getattr(self, "_lang", None) or tr_lang or r.get("lang") or "pl"
        lang_key = "en" if str(raw_lang).strip().lower().startswith("en") else "pl"
        mode_key = self._get_report_mode()

        # Nowy format: kanoniczne RWA na root, prezentacja osobno.
        if _is_valid_canonical_rwa(r):
            root_rwa = r
            presentation = r.get("presentation")
            if isinstance(presentation, dict):
                r = dict(presentation)
                r["rwa"] = root_rwa
            else:
                r = {"rwa": root_rwa}

        rwa_obj = r.get("rwa") if isinstance(r.get("rwa"), dict) else None
        if not isinstance(rwa_obj, dict):
            snap_src = getattr(self, "snap", None) if isinstance(getattr(self, "snap", None), dict) else None
            if snap_src is None and isinstance(r.get("snap"), dict):
                snap_src = r["snap"]
            if isinstance(snap_src, dict):
                rwa_obj = snap_to_rwa(
                    snap_src,
                    run_kat=True,
                    bridge_profile_service=getattr(
                        self, "bridge_profile_service", None
                    ),
                )

        bridge_section_text = ""

        if ReportGenerator is not None and isinstance(rwa_obj, dict) and rwa_obj:
            payload = dict(rwa_obj)
            if isinstance(r.get("kat"), dict):
                analyses = dict(payload.get("analyses") or {})
                analyses["kat"] = r["kat"]
                payload["analyses"] = analyses
            generated = ReportGenerator().generate(payload, language=lang_key, mode=mode_key)
            if isinstance(generated, dict) and isinstance(generated.get("markdown"), str) and generated["markdown"].strip():
                md = generated["markdown"]

                bridge_heading = (
                    "## Kontroler USB–SATA"
                    if lang_key == "pl"
                    else "## USB–SATA Controller"
                )
                bridge_start = md.find(bridge_heading)
                if bridge_start >= 0:
                    bridge_section_text = md[bridge_start:].strip()

                extra_sections: list[str] = []
                recs = r.get("recommendations") or []
                if recs and ("Rekomendacje" not in md and "Recommendations" not in md):
                    rec_title = "## Rekomendacje" if lang_key == "pl" else "## Recommendations"
                    extra_sections.append(rec_title + "\n" + "\n".join(f"- {item}" for item in recs))
                # Layer 3 diagnostics extra section
                _l3 = (r.get("kat") or {}).get("layer3_diagnostics") or []
                if _l3:
                    _hdr = "Warstwa 3" if lang_key == "pl" else "Layer 3"
                    _lines = [f"### {_hdr}"]
                    for _d in _l3:
                        _loc = (_d.get("location") or {}).get("label", "-")
                        _cls = _d.get("classification", "-")
                        _lines.append(f"- {_cls}: {_loc}")
                        _rat = _d.get("rationale_pl") if lang_key == "pl" else _d.get("rationale_en")
                        if _rat:
                            _lines.append(f"  > {_rat}")
                    extra_sections.append(chr(10).join(_lines))
                if extra_sections:
                    md = md.rstrip() + "\n\n" + "\n\n".join(extra_sections) + "\n"
                rg_md = md

                # RWA v2: GR jest autorytatywnym generatorem raportu.
                # Nie przechodzimy do starej prezentacji, która może
                # wyliczać scanned_bytes z liczby próbek i block_size.
                if payload.get("schema_version") == 2:
                    return rg_md


        is_pl = str(raw_lang).lower().startswith("pl")
        sec = r.get("sections") or {}
        spd = sec.get("speed_mbs") or {"min": 0.0, "avg": 0.0, "max": 0.0}
        lat = sec.get("latency_ms") or {"min": 0.0, "avg": 0.0, "max": 0.0}
        cnt = sec.get("counts") or {"OK": 0, "SLOW": 0, "UNC": 0}
        dur = r.get("duration_sec")
        dur_str = f"{dur:.2f} s" if isinstance(dur, (int, float)) else "-"
        scanned_mib = (r.get("scanned_bytes") or 0) / (1024 * 1024)
        s512 = int((r.get("scanned_bytes") or 0) // 512)
        s4096 = int((r.get("scanned_bytes") or 0) // 4096)

        smart = r.get("smart_highlights") or {}
        profile_txt = str(r.get("profile") or "")
        mac_dict = r.get("macacz") if isinstance(r.get("macacz"), dict) else None
        if mac_dict is None:
            import macacz as _macacz_mod

            _dev_for_mac = str(r.get("device") or r.get("device_path") or "").strip()
            _smart_for_mac = dict(smart)
            if r.get("model") and not _smart_for_mac.get("model"):
                _smart_for_mac["model"] = r.get("model")
            if profile_txt and not _smart_for_mac.get("protocol"):
                _smart_for_mac["protocol"] = profile_txt
            mac_dict = _macacz_mod.inspect_device(
                _dev_for_mac or "unknown",
                smart_data=_smart_for_mac,
                use_lsblk=bool(_dev_for_mac),
            ).to_dict()

        _mac_dtype = str(mac_dict.get("drive_type") or "unknown").lower()
        _mac_conn = str(mac_dict.get("connection") or "unknown").lower()
        proto_up = str(smart.get("protocol") or mac_dict.get("protocol") or "").upper()
        model_up = f"{mac_dict.get('model') or ''} {r.get('model') or ''} {smart.get('model') or ''}".upper()
        _rpm = smart.get("rotation_rate")
        _wear_d = smart.get("ssd_wear_estimate") if isinstance(smart.get("ssd_wear_estimate"), dict) else {}
        _has_wear_sig = (smart.get("percentage_used") is not None) or (smart.get("wear_percent") is not None) or (_wear_d.get("written_tb") is not None)
        if _mac_dtype in ("nvme", "ssd"):
            is_ssd = True
        elif _mac_dtype == "hdd":
            is_ssd = False
        else:
            _ssd_tok = any(tok in f"{proto_up} {model_up}" for tok in ("NVME", "SSD", "SN770", "WDS", "M.2")) or _has_wear_sig
            _hdd_tok = (isinstance(_rpm, (int, float)) and _rpm > 0) or ("HDD" in model_up)
            is_ssd = bool(_ssd_tok and not (_hdd_tok and "NVME" not in proto_up))

        slow_n = int(cnt.get("SLOW", 0))
        unc_n = int(cnt.get("UNC", 0))
        ok_n = int(cnt.get("OK", 0))
        tot_n = int(r.get("samples_total", ok_n + slow_n + unc_n))

        def _format_kat_section(is_polish: bool) -> str:
            snap_data = getattr(self, "snap", None)
            if not isinstance(snap_data, dict):
                snap_data = {}

            kat = _extract_kat_section(snap_data, r, is_polish)
            if not kat["available"]:
                return ""

            if is_polish:
                lines = [
                    "## Diagnostyka KAT",
                    f"- Klasyfikacja: {kat['primary_classification']}",
                    f"- Pewność: {kat['confidence_str']}",
                    f"- Zakres LBA: {kat['lba_range']}",
                ]
                if kat["layer3_diagnostics"]:
                    lines.append("\n### Warstwa 3")
                    for item in kat["layer3_diagnostics"]:
                        lines.append(
                            f"- {item['classification']} "
                            f"({item['category']}, {item['severity']}): "
                            f"{item['location_label']}"
                        )
                        if item["confidence"] is not None:
                            lines.append(f"  - Pewność: {item['confidence']:.2f}")
                        if item["rationale"]:
                            lines.append(f"  - Uzasadnienie: {item['rationale']}")
                        if item["next_step"]:
                            lines.append(f"  - Następny krok: {item['next_step']}")
                if kat["limitations"]:
                    lines.append("\n### Ograniczenia")
                    lines.extend(f"- {item}" for item in kat["limitations"])
            else:
                lines = [
                    "## KAT diagnostics",
                    f"- Classification: {kat['primary_classification']}",
                    f"- Confidence: {kat['confidence_str']}",
                    f"- LBA range: {kat['lba_range']}",
                ]
                if kat["layer3_diagnostics"]:
                    lines.append("\n### Layer 3")
                    for item in kat["layer3_diagnostics"]:
                        lines.append(
                            f"- {item['classification']} "
                            f"({item['category']}, {item['severity']}): "
                            f"{item['location_label']}"
                        )
                        if item["confidence"] is not None:
                            lines.append(f"  - Confidence: {item['confidence']:.2f}")
                        if item["rationale"]:
                            lines.append(f"  - Rationale: {item['rationale']}")
                        if item["next_step"]:
                            lines.append(f"  - Next step: {item['next_step']}")
                if kat["limitations"]:
                    lines.append("\n### Limitations")
                    lines.extend(f"- {item}" for item in kat["limitations"])

            return "\n\n" + "\n".join(lines) + "\n"

        if is_pl:
            status_raw = str(smart.get("health_status") or smart.get("status") or "").upper()
            verdict_pl = (
                "DOBRY"
                if status_raw in ("HEALTHY", "OK", "GOOD", "") and cnt.get("UNC", 0) == 0
                else ("WYMAGA UWAGI" if cnt.get("UNC", 0) == 0 else "KRYTYCZNY / BŁĘDY")
            )
            score_val = smart.get("health_score") if smart.get("health_score") is not None else smart.get("score")
            score_str = f"{score_val}/100" if score_val is not None else "brak"
            temp_val = smart.get("temp_c")
            temp_str = f"{temp_val}°C" if temp_val is not None else "brak danych"
            if _mac_dtype == "nvme":
                kind_str = "Dysk NVMe"
            elif _mac_dtype == "ssd" or is_ssd:
                kind_str = "Dysk SSD"
            elif _mac_dtype == "hdd":
                kind_str = "Dysk HDD (mechaniczny)"
            else:
                kind_str = "Dysk SSD / NVMe" if is_ssd else "Dysk HDD (mechaniczny)"
            if _mac_conn == "usb" or "USB" in profile_txt.upper():
                conn_str = "USB"
            elif _mac_conn != "unknown":
                conn_str = _mac_conn.upper()
            else:
                conn_str = proto_up or "Bezpośrednie"

            cap_gb = _safe_float(r.get("capacity_gb"))
            if cap_gb is None and s512 > 0:
                cap_gb = round((s512 * 512) / 1e9, 1)
            cap_str = f"{cap_gb:.0f} GB" if isinstance(cap_gb, (int, float)) and cap_gb > 0 else "brak danych"

            gen_date = str(r.get("generated_at") or "").split("T")[0]
            slow_n = int(cnt.get("SLOW", 0))
            unc_n = int(cnt.get("UNC", 0))
            if tot_n <= 0:
                unc_bullet = "- Brak danych skanu — nie można ocenić błędów odczytu."
            elif unc_n > 0:
                unc_bullet = f"- Wykryto błędy odczytu danych (UNC: {unc_n})."
            else:
                unc_bullet = "- Nie wykryto błędów odczytu danych w zbadanych próbkach (UNC: 0)."
            ok_n = int(cnt.get("OK", 0))
            tot_n = int(r.get("samples_total", ok_n + slow_n + unc_n))

            if tot_n <= 0:
                slow_bullet = "- Brak danych skanu — nie można ocenić czasów odczytu."
                slow_note_3 = "Nie wykonano pomiarów odczytu — brak podstaw do oceny czasu dostępu i prędkości."
            elif slow_n == 1:
                slow_bullet = "- Wystąpił jeden wolniejszy odczyt, który nie przesądza o uszkodzeniu dysku."
                slow_note_3 = (
                    "Jedna próbka wykazała wolniejszy odczyt. "
                    "Pojedynczy taki wynik nie oznacza jeszcze uszkodzenia powierzchni."
                )
            elif slow_n > 1:
                slow_bullet = f"- Wystąpiło {slow_n} wolniejszych odczytów w badanych próbkach."
                slow_note_3 = (
                    f"Odnotowano {slow_n} wolniejszych odczytów w badanych próbkach; "
                    "warto obserwować je podczas pełnego skanu."
                )
            else:
                slow_bullet = "- Nie odnotowano wolniejszych odczytów w badanych próbkach."
                slow_note_3 = "Wszystkie badane próbki mieściły się w prawidłowym czasie odczytu."

            recs = r.get("recommendations") or []
            if recs:
                recs_numbered = "\n".join(f"{i + 1}. {item}" for i, item in enumerate(recs))
            else:
                default_recs = [
                    "1. Wykonaj pełne skanowanie powierzchni dysku, aby objąć również obszary poza próbkami.",
                    "2. W przypadku połączenia USB sprawdź inny przewód, port oraz jakość adaptera.",
                    "3. Regularnie kontroluj parametry S.M.A.R.T., temperaturę oraz ewentualne błędy.",
                    "4. Przechowuj ważne dane na co najmniej jeszcze jednym nośniku kopii zapasowej.",
                ]
                recs_numbered = "\n".join(default_recs)

            _has_m_pl = any(smart.get(k) is not None for k in ("health_score", "score", "power_on_hours", "percentage_used", "wear_percent", "temp_c", "temperature"))

            _st_pl = str(smart.get("health_status") or smart.get("status") or "OK").upper()
            _sc_pl = smart.get("health_score") if smart.get("health_score") is not None else smart.get("score")
            _sc_txt_pl = f"{_sc_pl}/100" if isinstance(_sc_pl, (int, float)) else str(r.get("smart_score_str") or "-")
            _sig_pl = ScanSummaryDialog._classify_report_signals(r, smart, unc_n=unc_n, slow_n=slow_n, is_pl=True)
            _is_u_pl = "USB" in profile_txt.upper() or "USB" in proto_up
            _est_pl, _act_pl = _build_action_and_estimate(True, _sig_pl["code"], is_ssd, _is_u_pl, unc_n, slow_n, _has_m_pl, _sig_pl)
            wear_extra = f"\n- Zużycie i czas pracy: {_est_pl}"
            if _sig_pl["code"] == "CRITICAL":
                verdict_pl = "KRYTYCZNY / BŁĘDY"
                rekomendacja_txt = "ZALECANA ARCHIWIZACJA DANYCH I WYMIANA NOŚNIKA"
            elif _sig_pl["code"] == "WARNING":
                verdict_pl = "WYMAGA UWAGI"
                rekomendacja_txt = "KONTROLA, KOPIA ZAPASOWA I EWENTUALNA WYMIANA"
            elif _sig_pl["code"] == "UNKNOWN":
                verdict_pl = "NIEOCENIONY — BRAK DANYCH SKANU"
                rekomendacja_txt = "WYKONAJ SKAN POWIERZCHNI PRZED OCENĄ DYSKU"
            else:
                verdict_pl = "DOBRY"
                rekomendacja_txt = "DYSK MOŻE BYĆ NADAL UŻYTKOWANY"
            _cat_pl = "\n".join([
                f"- Powierzchnia (skan): {", ".join(_sig_pl["surface"]) if _sig_pl["surface"] else ("brak danych skanu" if _sig_pl["code"] == "UNKNOWN" else "brak błędów/spowolnień")}",
                f"- Dziennik ATA: {", ".join(_sig_pl["ata_log"]) if _sig_pl["ata_log"] else "brak zarejestrowanych błędów"}",
                f"- Degradacja S.M.A.R.T.: {", ".join(_sig_pl["smart_deg"]) if _sig_pl["smart_deg"] else "brak oznak degradacji"}",
                f"- Komunikacja i połączenie: {", ".join(_sig_pl["connection"]) if _sig_pl["connection"] else "brak sygnałów problemów z łączem"}",
            ])

            status_icon = "🟢" if _sig_pl["code"] == "HEALTHY" else ("🟡" if _sig_pl["code"] == "WARNING" else ("⚪" if _sig_pl["code"] == "UNKNOWN" else "🔴"))
            surface_cell = ", ".join(_sig_pl["surface"]) if _sig_pl["surface"] else ("Brak danych skanu powierzchni" if _sig_pl["code"] == "UNKNOWN" else "Brak błędów / brak spowolnień")
            ata_cell = ", ".join(_sig_pl["ata_log"]) if _sig_pl["ata_log"] else "Brak zarejestrowanych błędów"
            smart_deg_cell = ", ".join(_sig_pl["smart_deg"]) if _sig_pl["smart_deg"] else "Brak oznak degradacji"
            conn_cell = ", ".join(_sig_pl["connection"]) if _sig_pl["connection"] else "Brak problemów z łączem"
            block_bytes = r.get("block_size_bytes") or r.get("block_size") or 0
            mode_str = r.get("scan_mode") or r.get("mode") or "Sekwencyjny"
            dev_label = r.get("model") or r.get("device") or "Nieznany dysk"
            smart_summary = f"Status: {_st_pl}" + (f" ({_sc_txt_pl})" if _sc_txt_pl and _sc_txt_pl != "-" else " — brak pełnych danych")

            return (
                f"# {status_icon} Dysk {verdict_pl} — Wynik: {verdict_pl}\n\n"
                f"## 📋 Podsumowanie w skrócie\n\n"
                f"Dysk **{dev_label}** ({kind_str}, {conn_str.lower()}). {sec.get('overview', '')}\n"
                f"{unc_bullet}\n{slow_bullet}\n{_act_pl}\n\n"
                f"---\n\n"
                f"## 🔍 Kluczowe wyniki\n\n"
                f"| Kategoria | Status |\n"
                f"|---|---|\n"
                f"| Powierzchnia dysku (skan próbek) | {surface_cell} |\n"
                f"| Dziennik ATA | {ata_cell} |\n"
                f"| Degradacja S.M.A.R.T. | {smart_deg_cell} |\n"
                f"| Komunikacja i połączenie | {conn_cell} |\n\n"
                f"---\n\n"
                f"## 📊 [2. DANE Z CZASU SKANOWANIA] i [3. ILOŚĆ SEKTORÓW I BLOKÓW]\n\n"
                f"| Parametr | Wartość |\n"
                f"|---|---|\n"
                f"| **Data badania** | {gen_date or '-'} |\n"
                f"| **Model dysku** | {dev_label} |\n"
                f"| **Typ nośnika** | {kind_str} |\n"
                f"| **Sposób podłączenia** | {conn_str} |\n"
                f"| **Tryb skanowania** | {mode_str} |\n"
                f"| **Czas skanowania** | {dur_str} |\n"
                f"| **Prędkość (min / śr / max)** | {spd['min']} / {spd['avg']} / {spd['max']} MB/s |\n"
                f"| **Czas dostępu (min / śr / max)** | {lat['min']} / {lat['avg']} / {lat['max']} ms |\n"
                f"| **Rozmiar bloku testowego** | {block_bytes} B |\n"
                f"| **Liczba badanych bloków** | {tot_n} (~{s512:,} sektorów 512 B / ~{s4096:,} sektorów 4096 B) |\n"
                f"| **Przebadana objętość** | {scanned_mib:.1f} MiB |\n"
                f"| **Wyniki próbek** | OK={ok_n}, SLOW={slow_n}, UNC={unc_n}, łącznie={tot_n} |\n"
                f"| **Temperatura** | {temp_str} |\n"
                f"| **S.M.A.R.T.** | {smart_summary} |\n\n"
                f"> ⚠️ **Uwaga:** {slow_note_3} Wynik dotyczy wyłącznie zbadanego zakresu i próbek (**nie zastępuje pełnego skanu powierzchni** każdego sektora). Na wyniki odczytu i opóźnień mogą wpływać przewody, porty, adaptery USB oraz stabilność zasilania.\n\n"
                f"---\n\n"
                f"## 🩺 Ocena S.M.A.R.T. i [5. PRZEWIDYWANY CZAS BEZAWARYJNEJ PRACY]\n\n"
                f"| Atrybut | Wynik |\n"
                f"|---|---|\n"
                f"| Ogólny status | {_st_pl} ({_sc_txt_pl}) |\n"
                f"| Temperatura | {temp_str} |\n"
                f"| Zużycie i czas pracy | {_est_pl} |\n"
                f"| Szacunek bezawaryjnej pracy | {sec.get('uptime_estimate', {}).get('label', '-')} — {sec.get('uptime_estimate', {}).get('detail', '-')} |\n\n"
                f"---\n\n"
                f"## 💡 [4. ZALECENIA CO DO DYSKU]\n\n"
                f"{recs_numbered}\n\n"
                f"---\n\n"
                f"## 🏁 [1. OPIS KOŃCOWY] — Rekomendacja końcowa\n\n"
                f"> **{rekomendacja_txt}**\n>\n"
                f"> Raport przedstawia wyniki diagnostyki wykonanej w dniu **{gen_date or '-'}**. Ocena dotyczy wyłącznie danych zebranych podczas badania i **nie stanowi gwarancji** dalszej bezawaryjnej pracy urządzenia. Nagła awaria sprzętowa może wystąpić niezależnie od wyników testów.\n\n"
                f"## 🔧 [DANE TECHNICZNE DLA ZAAWANSOWANYCH]\n\n"
                f"- Urządzenie: {r.get('device') or r.get('selected_device') or '-'} | Model: {dev_label}\n"
                f"- Interfejs / połączenie: {conn_str} | Tryb: {mode_str} | Blok: {block_bytes} B\n"
                f"- Próbki: OK={ok_n}, SLOW={slow_n}, UNC={unc_n}, łącznie={tot_n}\n"
                f"- S.M.A.R.T.: status={_st_pl}, wynik={_sc_txt_pl}, temp={temp_str}"
            ) + _format_kat_section(True) + (
                "\n\n" + bridge_section_text if bridge_section_text else ""
            )

        _st_en = str(smart.get("health_status") or smart.get("status") or "OK").upper()
        _sc_en = smart.get("health_score") if smart.get("health_score") is not None else smart.get("score")
        _sc_txt_en = f"{_sc_en}/100" if isinstance(_sc_en, (int, float)) else "n/a"
        _unc_en = int(cnt.get("UNC", 0) or 0)
        _slow_en = int(cnt.get("SLOW", 0) or 0)
        _sig_en = ScanSummaryDialog._classify_report_signals(r, smart, unc_n=_unc_en, slow_n=_slow_en, is_pl=False)
        _verdict_en = str(_sig_en.get("verdict") or _sig_en.get("code") or "UNKNOWN")
        if _sig_en["code"] == "UNKNOWN":
            _verdict_en = "NOT ASSESSED — NO SCAN DATA"
        _has_m_en = any(smart.get(k) is not None for k in ("health_score", "score", "power_on_hours", "percentage_used", "wear_percent", "temp_c", "temperature"))
        _is_u_en = "USB" in profile_txt.upper() or "USB" in proto_up
        _est_en, _act_en = _build_action_and_estimate(False, _sig_en["code"], is_ssd, _is_u_en, _unc_en, _slow_en, _has_m_en, _sig_en)
        _cat_en = "\n".join([
            f"- Surface scan: {", ".join(_sig_en["surface"]) if _sig_en["surface"] else ("no surface scan data" if _sig_en["code"] == "UNKNOWN" else "no errors or slowdowns")}",
            f"- ATA error log: {", ".join(_sig_en["ata_log"]) if _sig_en["ata_log"] else "no logged errors"}",
            f"- S.M.A.R.T. degradation: {", ".join(_sig_en["smart_deg"]) if _sig_en["smart_deg"] else "no degradation signs"}",
            f"- Communication & link: {", ".join(_sig_en["connection"]) if _sig_en["connection"] else "no link issues"}",
        ])

        return (
            f"USER SUMMARY\n"
            f"Verdict: {_verdict_en} | S.M.A.R.T.: {_sc_txt_en} ({_st_en})\n"
            f"Drive: {r.get('model') or r.get('device')} | Mode: {r.get('scan_mode')} | Block: {r.get('block_size_bytes')} B | Duration: {dur_str}\n"
            f"Next step: {_act_en}\n"
            f"Wear & runtime: {_est_en}\n"
            f"Diagnostic categories:\n{_cat_en}\n\n"
            f"============================================================\n"
            f"TECHNICAL DETAILS\n"
            f"============================================================\n"
            f"Program: {r.get('app', 'Kitty-DiskLab2')} v{r.get('version', '-')} | Date: {r.get('generated_at', '-')}\n"
            f"Device: {r.get('device', '-')} | Model: {r.get('model', '-')} | S/N: {r.get('serial', '-')}\n"
            f"Mode: {r.get('scan_mode', '-')} | Block: {r.get('block_size_bytes', 0)} B | Duration: {dur_str}\n\n"
            f"[1. OVERVIEW]\n{sec.get('overview', '')}\n\n"
            f"[2. PERFORMANCE]\n"
            f"Speed min/avg/max: {spd['min']} / {spd['avg']} / {spd['max']} MB/s\n"
            f"Latency min/avg/max: {lat['min']} / {lat['avg']} / {lat['max']} ms\n\n"
            f"[3. SAMPLES]\n"
            f"Total={r.get('samples_total', tot_n)} (OK={cnt.get('OK', 0)}, SLOW={cnt.get('SLOW', 0)}, UNC={cnt.get('UNC', 0)}), "
            f"Scanned={scanned_mib:.1f} MiB\n\n"
            f"[4. RECOMMENDATIONS]\n" + "\n".join(f"- {x}" for x in (r.get("recommendations") or [])) + "\n\n"
            f"[5. RELIABILITY ESTIMATE]\n"
            f"{sec.get('uptime_estimate', {}).get('label', '')} — {sec.get('uptime_estimate', {}).get('detail', '')}\n\n"
        ) + _format_kat_section(False) + (
            "\n\n" + bridge_section_text if bridge_section_text else ""
        )

    def _default_base_name(self) -> str:
        r = getattr(self, "report_data", None) or {}
        dev = str(r.get("device") or self.snap.get("selected_device") or "scan").strip("/")
        safe_dev = re.sub(r"[^A-Za-z0-9_-]+", "_", dev) or "scan"
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        return f"kitty_disklab_{safe_dev}_{stamp}"

    def _save_json(self) -> None:
        default_path = str(Path.home() / f"{self._default_base_name()}.json")
        out_path, _ = QFileDialog.getSaveFileName(
            self,
            "Zapisz JSON" if self.lang == "pl" else "Save JSON",
            default_path,
            "JSON (*.json)",
        )
        if not out_path:
            return
        target = Path(out_path)
        if not target.suffix:
            target = target.with_suffix(".json")
        try:
            report_data = getattr(self, "report_data", None)
            if not isinstance(report_data, dict):
                report_data = (
                    self._build_report_dict()
                    if hasattr(self, "_build_report_dict")
                    else getattr(self, "report", {})
                )
            payload = _build_json_export_payload(
                report_data,
                getattr(self, "snap", None),
                bridge_profile_service=getattr(
                    self, "bridge_profile_service", None
                ),
            )
            target.write_text(
                json.dumps(payload, indent=2, ensure_ascii=False, default=str),
                encoding="utf-8",
            )
        except (OSError, TypeError, ValueError) as exc:
            QMessageBox.warning(self, "Błąd zapisu" if self.lang == "pl" else "Save Error", str(exc))
            return
        QMessageBox.information(self, "Zapisano" if self.lang == "pl" else "Saved", str(target))

    def _save_txt(self) -> None:
        default_path = str(Path.home() / f"{self._default_base_name()}.txt")
        out_path, _ = QFileDialog.getSaveFileName(
            self,
            "Zapisz raport TXT" if self.lang == "pl" else "Save TXT Report",
            default_path,
            "Text (*.txt)",
        )
        if not out_path:
            return
        target = Path(out_path)
        if not target.suffix:
            target = target.with_suffix(".txt")
        try:
            target.write_text(self.txt_report.toPlainText(), encoding="utf-8")
        except OSError as exc:
            QMessageBox.warning(self, "Błąd zapisu" if self.lang == "pl" else "Save Error", str(exc))
            return
        QMessageBox.information(self, "Zapisano" if self.lang == "pl" else "Saved", str(target))

def _extract_kat_section(snap: dict[str, Any], report_dict: dict[str, Any], is_pl: bool) -> dict[str, Any]:
    raw_kat = None
    if isinstance(report_dict, dict) and report_dict.get("kat"):
        raw_kat = report_dict.get("kat")
    elif isinstance(snap, dict) and snap.get("kat"):
        raw_kat = snap.get("kat")

    kat_map = _to_mapping(raw_kat)
    samples = (snap.get("samples") or []) if isinstance(snap, dict) else []

    lba_start = None
    lba_end = None
    surface_pct = None
    exact_order = False
    loc_label = "LBA nieustalone" if is_pl else "LBA undetermined"

    l3_raw = kat_map.get("layer3_diagnostics") or kat_map.get("diagnostics") or kat_map.get("findings") or []
    l3_items: list[dict[str, Any]] = []
    if isinstance(l3_raw, (list, tuple)):
        for entry in l3_raw:
            em = _to_mapping(entry)
            if not em:
                continue
            loc_m = _to_mapping(em.get("location"))
            ls = _safe_float(loc_m.get("lba_start"))
            le = _safe_float(loc_m.get("lba_end"))
            sp = _safe_float(loc_m.get("surface_pct"))
            eo = bool(loc_m.get("is_exact_surface_order", False))
            if lba_start is None and ls is not None:
                lba_start = int(ls)
            if le is not None:
                lba_end = int(le) if lba_end is None else max(lba_end, int(le))
            if sp is not None:
                surface_pct = sp if surface_pct is None else max(surface_pct, sp)
            exact_order = exact_order or eo
            if loc_m.get("label"):
                loc_label = str(loc_m.get("label"))

            rationale = str(em.get("rationale_pl" if is_pl else "rationale_en") or em.get("rationale_pl") or em.get("rationale_en") or em.get("summary") or "").strip()
            next_step = str(em.get("next_step_pl" if is_pl else "next_step_en") or em.get("next_step_pl") or em.get("next_step_en") or "").strip()
            l3_items.append({
                "classification": str(em.get("classification") or "unknown"),
                "category": str(em.get("category") or "undetermined"),
                "severity": str(em.get("severity") or "info"),
                "confidence": _safe_float(em.get("confidence")),
                "location_label": str(loc_m.get("label") or loc_label),
                "rationale": rationale,
                "next_step": next_step,
            })

    explicit_lba = str(kat_map.get("lba_range") or kat_map.get("lba_label") or "").strip()
    if explicit_lba:
        loc_label = explicit_lba

    if lba_start is None and samples:
        offsets: list[int] = []
        for s in samples:
            for attr in ("lba", "offset_lba", "offset_bytes", "offset"):
                v = _safe_float(getattr(s, attr, None) if not isinstance(s, dict) else s.get(attr))
                if v is not None and v >= 0:
                    offsets.append(int(v))
                    break
        if offsets:
            lba_start = min(offsets)
            lba_end = max(offsets)
            loc_label = f"{lba_start} – {lba_end}" if is_pl else f"{lba_start} – {lba_end}"

    primary = str(kat_map.get("primary_classification") or kat_map.get("classification") or ("brak danych KAT" if is_pl else "no KAT data"))
    conf_val = _safe_float(kat_map.get("confidence"))
    conf_str = f"{conf_val:.2f} ({conf_val * 100:.0f}%)" if conf_val is not None else ("brak" if is_pl else "n/a")

    lims: list[str] = []
    for lim in (kat_map.get("limitations") or []):
        s = str(lim or "").strip()
        if s and s not in lims:
            lims.append(s)

    mac = report_dict.get("macacz") if isinstance(report_dict, dict) and isinstance(report_dict.get("macacz"), dict) else {}
    mac_conf = str(mac.get("confidence") or "").lower()
    if mac_conf in ("low", "niska", "unknown") and not any("macacz" in x.lower() for x in lims):
        lims.append(
            "Niska lub niepewna pewność identyfikacji nośnika (macacz) — ostrożna interpretacja typu i magistrali."
            if is_pl
            else "Low or uncertain device classification confidence (macacz) — treat drive/bus inferences with caution."
        )
    if str(mac.get("connection") or "").lower() == "usb" and int(mac.get("rotational") or 0) == 1:
        if not any("rotational" in x.lower() or "mostek" in x.lower() or "bridge" in x.lower() for x in lims):
            lims.append(
                "Kontroler mostka USB może zgłaszać rotational=1 mimo pamięci półprzewodnikowej."
                if is_pl
                else "USB bridge controller may report rotational=1 even on flash/SSD media."
            )

    if lba_start is not None or lba_end is not None:
        lba_range_str = f"{lba_start if lba_start is not None else '?'} – {lba_end if lba_end is not None else '?'}"
    else:
        lba_range_str = loc_label

    if surface_pct is not None:
        lba_range_str = f"{lba_range_str} (~{surface_pct:.1f}%)"

    return {
        "available": bool(kat_map or l3_items or lims),
        "primary_classification": primary,
        "confidence_val": conf_val,
        "confidence_str": conf_str,
        "lba_range": lba_range_str,
        "is_exact_surface_order": exact_order,
        "layer3_diagnostics": l3_items,
        "limitations": lims,
    }

def _build_action_and_estimate(is_pl, code, is_ssd, is_usb, unc_n, slow_n, has_metrics, sig):
    if code == "UNKNOWN":
        est = "Brak danych skanu powierzchni — nie można ocenić stanu odczytu ani wiarygodnie oszacować zużycia." if is_pl else "No surface scan data — drive condition cannot be assessed."
    elif code == "HEALTHY" and unc_n == 0 and has_metrics:
        est = "Odczyt S.M.A.R.T. i powierzchni spójny — szacowanie zużycia/czasu pracy oparte na aktualnych danych." if is_pl else "S.M.A.R.T. and surface readings consistent — wear/runtime estimate based on current data."
    elif unc_n > 0:
        est = "Brak wiarygodnego oszacowania zużycia i czasu działania — wykryto błędy odczytu UNC." if is_pl else "Wear and runtime estimate unreliable — UNC read errors detected."
    elif not has_metrics:
        est = "Brak wiarygodnego oszacowania zużycia i czasu działania — brak pełnych danych S.M.A.R.T." if is_pl else "Wear and runtime estimate unavailable — incomplete S.M.A.R.T. telemetry."
    else:
        est = "Oszacowanie zużycia i czasu działania ograniczone przez aktywne ostrzeżenia lub odchylenia." if is_pl else "Wear and runtime estimate limited by active warnings or deviations."

    dev = "SSD/NVMe" if is_ssd else "HDD"
    lnk_pl = "mostka lub portu USB" if is_usb else "bezpośredniego złącza"
    lnk_en = "USB bridge/port" if is_usb else "direct link"

    if code == "UNKNOWN":
        adv = "Wykonaj skan powierzchni dysku, aby możliwa była ocena jego stanu." if is_pl else "Run a surface scan before assessing the drive condition."
    elif code == "CRITICAL" or unc_n > 0 or sig.get("ata_log"):
        _usb_hint = bool(is_usb and (sig.get("connection") or slow_n > 0))
        tail = (" Zweryfikuj także kabel/port/mostek USB." if _usb_hint else "") if is_pl else (" Also check USB cable/port/bridge." if _usb_hint else "")
        adv = (f"Natychmiast zrób kopię danych z {dev} i zaplanuj wymianę." + tail) if is_pl else (f"Back up critical data from {dev} now and plan replacement." + tail)
    elif code == "WARNING" or sig.get("connection") or slow_n > 0 or sig.get("smart_deg"):
        if is_pl:
            adv = f"Zrób kopię danych i obserwuj parametry S.M.A.R.T. oraz czasy odczytu {dev}."
            if sig.get("connection") or (is_usb and slow_n > 0):
                adv += f" Sprawdź również przewód, port i {lnk_pl} oraz powtórz test."
        else:
            adv = f"Back up data and monitor S.M.A.R.T. attributes and read latency on {dev}."
            if sig.get("connection") or (is_usb and slow_n > 0):
                adv += f" Also check the cable, port, and {lnk_en}, then re-run the test."
    else:
        adv = f"{dev} ({lnk_pl}) bez błędów — utrzymuj regularne kopie zapasowe i okresowe testy." if is_pl else f"{dev} ({lnk_en}) with no errors — keep regular backups and periodic checks."

    return est, adv

