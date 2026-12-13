from __future__ import annotations

from version import APP_VERSION
from dataclasses import dataclass, field

from datetime import datetime
import json
from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt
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

# Orientacyjne, uśrednione punkty odniesienia dla klas nośników (do szybkiego porównania)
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
        "current_pending_sector",
        "pending_sectors",
        "media_errors",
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


def _enrich_report_from_snap(r: dict[str, Any], snap: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(r, dict) or not isinstance(snap, dict):
        return r

    sec = dict(r.get("sections") or {})
    spd = dict(sec.get("speed_mbs") or {})
    lat = dict(sec.get("latency_ms") or {})
    cnt = dict(sec.get("counts") or {})
    samples = snap.get("samples") or []

    speeds: list[float] = []
    lats: list[float] = []
    ok_c = slow_c = unc_c = 0

    for s in samples:
        st = getattr(s, "status", None) if not isinstance(s, dict) else s.get("status")
        st_u = str(st or "").upper()
        if st_u == "OK":
            ok_c += 1
        elif st_u == "SLOW":
            slow_c += 1
        elif st_u == "UNC":
            unc_c += 1

        for attr in ("throughput_mbs", "speed_mbs", "mb_s"):
            raw_sp = getattr(s, attr, None) if not isinstance(s, dict) else s.get(attr)
            sp = _safe_float(raw_sp)
            if sp is not None and sp > 0:
                speeds.append(sp)
                break

        for attr in ("latency_ms", "ms"):
            raw_lt = getattr(s, attr, None) if not isinstance(s, dict) else s.get(attr)
            lt = _safe_float(raw_lt)
            if lt is not None and lt >= 0:
                lats.append(lt)
                break

    if (ok_c + slow_c + unc_c) > 0 and (
        int(cnt.get("OK", 0)) == 0 and int(cnt.get("SLOW", 0)) == 0 and int(cnt.get("UNC", 0)) == 0
    ):
        cnt = {"OK": ok_c, "SLOW": slow_c, "UNC": unc_c}
        r["samples_total"] = ok_c + slow_c + unc_c

    if speeds and float(spd.get("avg") or 0.0) == 0.0:
        spd = {
            "min": round(min(speeds), 2),
            "avg": round(sum(speeds) / len(speeds), 2),
            "max": round(max(speeds), 2),
        }

    if lats and float(lat.get("avg") or 0.0) == 0.0:
        lat = {
            "min": round(min(lats), 2),
            "avg": round(sum(lats) / len(lats), 2),
            "max": round(max(lats), 2),
        }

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
    return r


class ScanSummaryDialog(QDialog):
    def __init__(self, snap: dict[str, Any], lang: str = "pl", parent=None) -> None:
        super().__init__(parent)
        self.lang = (lang or "pl").lower()
        is_pl = self.lang == "pl"
        self.snap = snap or {}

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

        started_ts = snap.get("scan_started_epoch")
        try:
            duration_s: float | None = (
                round(max(0.0, datetime.now().timestamp() - float(started_ts)), 1)
                if started_ts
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

        _raw_report = {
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
            "sectors_estimate": {
                "sector_512": sectors_512,
                "sector_4096": sectors_4096,
            },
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
        return _enrich_report_from_snap(_raw_report, snap)


    def _format_readable_report(self, r: dict[str, Any] | None = None) -> str:
        r = r if isinstance(r, dict) else (getattr(self, "report_data", None) or {})
        tr_obj = getattr(self, "tr", None)
        tr_lang = getattr(tr_obj, "lang", None) if (tr_obj is not None and not callable(tr_obj)) else None
        raw_lang = getattr(self, "_lang", None) or tr_lang or r.get("lang") or "pl"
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
        proto_up = str(smart.get("protocol") or "").upper()
        profile_txt = str(r.get("profile") or "")
        is_ssd = "NVME" in proto_up or "SSD" in profile_txt.upper()

        smart_clean = {k: v for k, v in smart.items() if k != "ssd_wear_estimate"}
        if is_ssd and isinstance(smart.get("ssd_wear_estimate"), dict):
            smart_clean["ssd_wear_estimate"] = smart["ssd_wear_estimate"]

        import json
        smart_txt = json.dumps(smart_clean, ensure_ascii=False, indent=2)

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
            kind_str = "Dysk SSD / NVMe" if is_ssd else "Dysk HDD (mechaniczny)"
            conn_str = "USB" if "USB" in profile_txt.upper() else (proto_up or "Bezpośrednie")

            cap_gb = _safe_float(r.get("capacity_gb"))
            if cap_gb is None and s512 > 0:
                cap_gb = round((s512 * 512) / 1e9, 1)
            cap_str = f"{cap_gb:.0f} GB" if isinstance(cap_gb, (int, float)) and cap_gb > 0 else "brak danych"

            gen_date = str(r.get("generated_at") or "").split("T")[0]
            slow_n = int(cnt.get("SLOW", 0))
            unc_n = int(cnt.get("UNC", 0))
            ok_n = int(cnt.get("OK", 0))
            tot_n = int(r.get("samples_total", ok_n + slow_n + unc_n))

            if slow_n == 1:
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

            wear_extra = ""
            if is_ssd and isinstance(smart.get("ssd_wear_estimate"), dict):
                w = smart["ssd_wear_estimate"]
                wear_extra = (
                    f"\n- Szacunkowe zużycie SSD: {w.get('estimated_wear_pct')}% "
                    f"(pozostało {w.get('remaining_life_pct')}%, orientacyjny budżet ~{w.get('estimated_tbw_budget')} TB)."
                )

            rekomendacja_txt = (
                "DYSK MOŻE BYĆ NADAL UŻYTKOWANY"
                if unc_n == 0
                else "ZALECANA ARCHIWIZACJA DANYCH I WYMIANA NOŚNIKA"
            )

            return (
                f"RAPORT STANU DYSKU\n"
                f"Wynik diagnostyki: {verdict_pl}\n"
                f"Badany dysk: {r.get('model') or r.get('device')}\n"
                f"Pojemność: {cap_str}\n"
                f"Rodzaj: {kind_str}\n"
                f"Podłączenie: {conn_str}\n"
                f"Temperatura podczas badania: {temp_str}\n"
                f"Ocena parametrów S.M.A.R.T.: {score_str}\n\n"
                f"[1. OPIS KOŃCOWY]\n"
                f"{sec.get('overview', '')}\n"
                f"- Wynik diagnostyki: {verdict_pl}.\n"
                f"- Nie wykryto błędów odczytu danych (UNC: {unc_n}).\n"
                f"- Parametry S.M.A.R.T.: {status_raw or 'OK'} ({score_str}).\n"
                f"- Temperatura pracy: {temp_str}.\n"
                f"{slow_bullet}\n"
                f"- Rodzaj nośnika: {kind_str}; połączenie: {conn_str}.\n"
                f"- Szczegóły S.M.A.R.T.:\n{smart_txt}\n\n"
                f"[2. DANE Z CZASU SKANOWANIA]\n"
                f"Tryb skanowania: {r.get('scan_mode')}\n"
                f"Rozmiar bloku: {r.get('block_size_bytes')} B\n"
                f"Czas skanowania: {dur_str}\n"
                f"Średnia prędkość odczytu: {spd['avg']} MB/s\n"
                f"Najwyższa prędkość odczytu: {spd['max']} MB/s\n"
                f"Najniższa prędkość odczytu: {spd['min']} MB/s\n"
                f"Średni czas dostępu: {lat['avg']} ms\n"
                f"Najdłuższy czas dostępu: {lat['max']} ms\n"
                f"Najkrótszy czas dostępu: {lat['min']} ms\n"
                f"Temperatura: {temp_str}\n"
                f"Wyniki próbek: OK={ok_n}, SLOW={slow_n}, UNC={unc_n}, łącznie={tot_n}\n"
                f"{slow_note_3}\n\n"
                f"[3. ILOŚĆ SEKTORÓW I BLOKÓW]\n"
                f"Pojemność dysku: {cap_str}\n"
                f"Przebadana objętość: {scanned_mib:.1f} MiB\n"
                f"Liczba sektorów 512 B: ~{s512:,}\n"
                f"Liczba sektorów 4096 B: ~{s4096:,}\n"
                f"Rozmiar bloku testowego: {r.get('block_size_bytes')} B\n\n"
                f"[4. ZALECENIA CO DO DYSKU]\n"
                f"{recs_numbered}\n"
                f"Rekomendacja końcowa: {rekomendacja_txt}.\n\n"
                f"[5. PRZEWIDYWANY CZAS BEZAWARYJNEJ PRACY]\n"
                f"{sec.get('uptime_estimate', {}).get('label', '')}\n"
                f"{sec.get('uptime_estimate', {}).get('detail', '')}\n"
                f"{wear_extra.lstrip()}\n\n"
                f"Raport przedstawia wyniki diagnostyki wykonanej w dniu {gen_date}. "
                f"Ocena dotyczy wyłącznie danych zebranych podczas badania i nie stanowi gwarancji dalszej bezawaryjnej pracy urządzenia."
            )

        return (
            f"Program: {r['app']} v{r['version']} | Date: {r['generated_at']}\n"
            f"Device: {r['device']} | Model: {r['model']} | S/N: {r['serial']}\n"
            f"Mode: {r['scan_mode']} | Block: {r['block_size_bytes']} B | Duration: {dur_str}\n\n"
            f"[1. OVERVIEW]\n{sec.get('overview', '')}\n\n"
            f"[2. PERFORMANCE]\n"
            f"Speed min/avg/max: {spd['min']} / {spd['avg']} / {spd['max']} MB/s\n"
            f"Latency min/avg/max: {lat['min']} / {lat['avg']} / {lat['max']} ms\n\n"
            f"[3. SAMPLES]\n"
            f"Total={r['samples_total']} (OK={cnt['OK']}, SLOW={cnt['SLOW']}, UNC={cnt['UNC']}), "
            f"Scanned={scanned_mib:.1f} MiB\n\n"
            f"[4. RECOMMENDATIONS]\n" + "\n".join(f"- {x}" for x in (r.get("recommendations") or [])) + "\n\n"
            f"[5. RELIABILITY ESTIMATE]\n"
            f"{sec.get('uptime_estimate', {}).get('label', '')} — {sec.get('uptime_estimate', {}).get('detail', '')}\n\n"
            f"S.M.A.R.T.:\n{smart_txt}"
        )

    def _save_json(self) -> None:
        default_path = str(Path.home() / f"{self._default_base_name()}.json")
        out_path, _ = QFileDialog.getSaveFileName(
            self,
            "Zapisz raport JSON" if self.lang == "pl" else "Save JSON Report",
            default_path,
            "JSON (*.json)",
        )
        if not out_path:
            return
        Path(out_path).write_text(json.dumps(self.report_data, ensure_ascii=False, indent=2), encoding="utf-8")
        QMessageBox.information(
            self,
            "Zapisano" if self.lang == "pl" else "Saved",
            f"{out_path}",
        )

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
        Path(out_path).write_text(self.txt_report.toPlainText(), encoding="utf-8")
        QMessageBox.information(
            self,
            "Zapisano" if self.lang == "pl" else "Saved",
            f"{out_path}",
        )
