from dataclasses import dataclass
from typing import Any

import macacz

from data_layer.models import HealthStatus, SmartAttributeRow, SmartReportData
from i18n import Translator
from smart_catalog import classify_ata_attribute, get_ata_attr_texts, get_nvme_attr_texts


def _nvme_units_to_tb(units: Any) -> float | None:
    if not isinstance(units, (int, float)):
        return None
    return round((float(units) * 512.0 * 1000.0) / 1e12, 2)


def _format_hours(tr: Translator, hours: Any) -> str:
    if not isinstance(hours, (int, float)):
        return "—"
    h = int(hours)
    days = h // 24
    rem_h = h % 24
    return tr.t("duration_hm", hours=h, days=days, rem_h=rem_h)




def _resolve_macacz_dict(data: dict[str, Any], protocol: str = "", model: str = "") -> dict[str, Any]:
    existing = data.get("macacz")
    if isinstance(existing, dict) and existing.get("drive_type") in macacz.VALID_DRIVE_TYPES:
        return existing

    smart_payload = dict(data)
    if protocol and not smart_payload.get("protocol"):
        smart_payload["protocol"] = protocol
    if model and not smart_payload.get("model"):
        smart_payload["model"] = model

    dev_hint = (
        str(data.get("device") or data.get("device_path") or data.get("dev") or "").strip()
        or "unknown"
    )
    info = macacz.inspect_device(dev_hint, smart_data=smart_payload, use_lsblk=False)
    return info.to_dict()


def _detect_drive_kind(data: dict[str, Any], protocol: str, model: str) -> str:
    mac_info = _resolve_macacz_dict(data, protocol=protocol, model=model)
    dtype = str(mac_info.get("drive_type") or "").lower()
    if dtype in ("nvme", "ssd", "hdd"):
        return dtype
    return "hdd"

MAX_EST_REMAINING_HOURS = 60000.0


def _format_horizon(tr: Translator, hours_est: float | None) -> str | None:
    if hours_est is None or hours_est <= 0:
        return None
    total_months = max(1, int(round(hours_est / (24.0 * 30.4375))))
    years = total_months // 12
    months = total_months % 12
    if years == 1:
        if months > 0:
            return tr.t("horizon_year_sg_months", months=months)
        return tr.t("horizon_year_sg")
    if years > 1:
        is_few = (years % 10 in (2, 3, 4)) and not (12 <= years % 100 <= 14)
        if months > 0:
            key = "horizon_years_few_months" if is_few else "horizon_years_months"
            return tr.t(key, years=years, months=months)
        key = "horizon_years_few" if is_few else "horizon_years"
        return tr.t(key, years=years)
    return tr.t("horizon_months", months=months)


@dataclass
class ParsedSmartResult:
    report: SmartReportData
    temp_c: int | None = None
    permission_denied: bool = False
    error_message: str | None = None


def parse_and_assess_smart(
    device_path: str,
    data: dict[str, Any],
    returncode: int,
    stderr_fallback: str = "",
    tr: Translator | None = None,
) -> ParsedSmartResult:
    t = tr or Translator(lang="pl")
    reasons: list[str] = []
    metrics: dict[str, str] = {}
    attributes: list[SmartAttributeRow] = []
    error_log_entries: list[str] = []
    penalty = 0

    messages = data.get("smartctl", {}).get("messages", [])
    msg_text = " | ".join(
        m.get("string", "") for m in messages if isinstance(m, dict) and m.get("string")
    )

    if "Permission denied" in msg_text or "Permission denied" in stderr_fallback:
        err_msg = msg_text or stderr_fallback or "Permission denied"
        return ParsedSmartResult(
            report=SmartReportData(
                device_path=device_path,
                status="UNKNOWN",
                score=0,
                reasons=[t.t("smart_permission_denied", detail=err_msg)],
            ),
            permission_denied=True,
            error_message=err_msg,
        )

    dev_obj = data.get("device") if isinstance(data.get("device"), dict) else {}
    model = str(data.get("model_name") or dev_obj.get("name") or "")
    serial = str(data.get("serial_number") or "")
    firmware = str(data.get("firmware_version") or "")
    protocol = str(dev_obj.get("protocol") or dev_obj.get("type") or "")
    nvme_ver = (
        data.get("nvme_version", {}).get("string")
        if isinstance(data.get("nvme_version"), dict)
        else None
    )
    if protocol.upper() == "NVME" and nvme_ver:
        protocol = f"NVMe {nvme_ver}"

    lbs = data.get("logical_block_size")
    pbs = data.get("physical_block_size") or lbs
    sector_info = f"{lbs}B / {pbs}B" if lbs else ""

    temp_c: int | None = None
    temp_limits = ""
    temp_obj = data.get("temperature")
    if isinstance(temp_obj, dict):
        if isinstance(temp_obj.get("current"), (int, float)):
            temp_c = int(temp_obj["current"])
        w_lim = temp_obj.get("op_limit_max")
        c_lim = temp_obj.get("critical_limit_max")
        if w_lim is not None or c_lim is not None:
            temp_limits = t.t("temp_limits", warn=w_lim or "—", crit=c_lim or "—")

    smart_status = data.get("smart_status")
    passed: bool | None = None
    if isinstance(smart_status, dict) and "passed" in smart_status:
        passed = bool(smart_status["passed"])
        if passed is False:
            penalty += 60
            reasons.append(t.t("smart_passed_false"))

    self_test_info = ""
    nvme_st = data.get("nvme_self_test_log")
    if isinstance(nvme_st, dict):
        cur_op = nvme_st.get("current_self_test_operation", {})
        if isinstance(cur_op, dict) and cur_op.get("string"):
            self_test_info = str(cur_op["string"])
        st_table = nvme_st.get("table")
        if isinstance(st_table, list) and st_table:
            last_st = st_table[0]
            if isinstance(last_st, dict):
                res_str = last_st.get("self_test_result", {}).get("string", "")
                poh_st = last_st.get("power_on_hours", "?")
                tail = t.t("smart_selftest_last", hours=poh_st, result=res_str)
                self_test_info = f"{self_test_info} | {tail}" if self_test_info else tail

    nvme_log = data.get("nvme_smart_health_information_log")
    ata_table = data.get("ata_smart_attributes", {}).get("table", [])

    if isinstance(nvme_log, dict):
        if isinstance(nvme_log.get("temperature"), (int, float)):
            temp_c = int(nvme_log["temperature"])

        poh = nvme_log.get("power_on_hours")
        pcy = nvme_log.get("power_cycles")
        unsafe = nvme_log.get("unsafe_shutdowns")
        used_pct = nvme_log.get("percentage_used")
        spare_pct = nvme_log.get("available_spare")
        spare_thresh = nvme_log.get("available_spare_threshold")
        media_err = nvme_log.get("media_errors")
        err_entries = nvme_log.get("num_err_log_entries")
        busy_min = nvme_log.get("controller_busy_time")
        warn_temp_t = nvme_log.get("warning_temp_time")
        crit_temp_t = nvme_log.get("critical_comp_time")
        read_tb = _nvme_units_to_tb(nvme_log.get("data_units_read"))
        written_tb = _nvme_units_to_tb(nvme_log.get("data_units_written"))

        metrics[t.t("metric_temp")] = f"{temp_c}°C" if temp_c is not None else "—"
        metrics[t.t("metric_ssd_wear")] = (
            t.t("metric_ssd_wear_val", used=used_pct, spare=spare_pct)
            if used_pct is not None
            else "—"
        )
        metrics[t.t("metric_poh")] = _format_hours(t, poh)
        metrics[t.t("metric_read")] = f"{read_tb} TB" if read_tb is not None else "—"
        metrics[t.t("metric_written")] = f"{written_tb} TB" if written_tb is not None else "—"
        metrics[t.t("metric_cycles")] = str(pcy) if pcy is not None else "—"
        metrics[t.t("metric_unsafe_shutdowns")] = str(unsafe) if unsafe is not None else "—"
        metrics[t.t("metric_media_errors")] = str(media_err) if media_err is not None else "—"

        if isinstance(media_err, (int, float)) and media_err > 0:
            penalty += 45
            reasons.append(t.t("smart_media_errors_reason", count=int(media_err)))

        if isinstance(used_pct, (int, float)):
            if used_pct >= 90:
                penalty += 35
                reasons.append(t.t("smart_used_crit", pct=int(used_pct)))
            elif used_pct >= 70:
                penalty += 15
                reasons.append(t.t("smart_used_warn", pct=int(used_pct)))

        if isinstance(spare_pct, (int, float)):
            thresh = spare_thresh if isinstance(spare_thresh, (int, float)) else 5
            if spare_pct <= thresh:
                penalty += 40
                reasons.append(t.t("smart_spare_low_thresh", spare=spare_pct, thresh=thresh))
            elif spare_pct <= 15:
                penalty += 15
                reasons.append(t.t("smart_spare_low", spare=spare_pct))

        if isinstance(crit_temp_t, (int, float)) and crit_temp_t > 0:
            penalty += 20
            reasons.append(t.t("smart_crit_temp_time", minutes=int(crit_temp_t)))

        if isinstance(err_entries, (int, float)) and err_entries > 1000 and (media_err or 0) == 0:
            reasons.append(t.t("smart_nvme_err_entries_info", count=int(err_entries)))

        err_log_obj = data.get("nvme_error_information_log")
        if isinstance(err_log_obj, dict) and isinstance(err_log_obj.get("table"), list):
            for entry in err_log_obj["table"][:8]:
                if not isinstance(entry, dict):
                    continue
                ec = entry.get("error_count", "?")
                sqid = entry.get("submission_queue_id", "?")
                cid = entry.get("command_id", "?")
                st_str = entry.get("status_field", {}).get("string", "Unknown")
                lba_val = entry.get("lba", {}).get("value", 0)
                error_log_entries.append(
                    f"#{ec} | SQ:{sqid} CID:{cid} | LBA:{lba_val} | {st_str}"
                )

        rem_pct = max(0, 100 - int(used_pct or 0))
        busy_h = round((busy_min or 0) / 60, 1) if isinstance(busy_min, (int, float)) else 0.0

        nvme_rows_spec = [
            (
                "critical_warning",
                f"0x{int(nvme_log.get('critical_warning', 0)):02x}",
                "100%",
                "CRIT" if (nvme_log.get("critical_warning") or 0) != 0 else "OK",
            ),
            (
                "temperature",
                f"{temp_c} °C" if temp_c is not None else "—",
                temp_limits or "—",
                "WARN" if (temp_c or 0) >= 65 else "OK",
            ),
            (
                "available_spare",
                f"{spare_pct} %",
                t.t("nvme_norm_spare", thresh=spare_thresh),
                "WARN" if (spare_pct or 100) <= 15 else "OK",
            ),
            (
                "percentage_used",
                f"{used_pct} %",
                t.t("nvme_norm_rem", rem=rem_pct),
                "WARN" if (used_pct or 0) >= 70 else "OK",
            ),
            (
                "data_units_read",
                f"{nvme_log.get('data_units_read')} ({read_tb} TB)",
                "—",
                "OK",
            ),
            (
                "data_units_written",
                f"{nvme_log.get('data_units_written')} ({written_tb} TB)",
                "—",
                "OK",
            ),
            (
                "host_reads",
                f"{int(nvme_log.get('host_reads')):,}".replace(",", " ") if isinstance(nvme_log.get('host_reads'), (int, float)) else "—",
                "—",
                "OK",
            ),
            (
                "host_writes",
                f"{int(nvme_log.get('host_writes')):,}".replace(",", " ") if isinstance(nvme_log.get('host_writes'), (int, float)) else "—",
                "—",
                "OK",
            ),
            (
                "controller_busy_time",
                t.t("nvme_val_busy", min=busy_min, hours=busy_h),
                "—",
                "OK",
            ),
            (
                "power_cycles",
                str(pcy),
                "—",
                "OK",
            ),
            (
                "power_on_hours",
                _format_hours(t, poh),
                "—",
                "OK",
            ),
            (
                "unsafe_shutdowns",
                str(unsafe),
                "—",
                "WARN" if (unsafe or 0) > 200 else "OK",
            ),
            (
                "media_errors",
                str(media_err),
                t.t("nvme_norm_crit_gt0"),
                "CRIT" if (media_err or 0) > 0 else "OK",
            ),
            (
                "num_err_log_entries",
                str(err_entries),
                t.t("nvme_norm_err_log"),
                "WARN" if (err_entries or 0) > 1000 else "OK",
            ),
            (
                "warning_temp_time",
                f"{warn_temp_t} min",
                "—",
                "WARN" if (warn_temp_t or 0) > 0 else "OK",
            ),
            (
                "critical_comp_time",
                f"{crit_temp_t} min",
                "—",
                "CRIT" if (crit_temp_t or 0) > 0 else "OK",
            ),
        ]
        for key, val_str, norm_str, flag in nvme_rows_spec:
            if key in nvme_log:
                label, desc = get_nvme_attr_texts(t, key, fallback_name=key)
                attributes.append(
                    SmartAttributeRow(
                        key=key,
                        name=label,
                        value=val_str,
                        normalized=norm_str,
                        flag=flag,
                        description=desc,
                    )
                )

    elif isinstance(ata_table, list) and ata_table:
        by_id: dict[int, dict[str, Any]] = {
            int(row["id"]): row
            for row in ata_table
            if isinstance(row, dict) and isinstance(row.get("id"), int)
        }
        metrics[t.t("metric_temp")] = f"{temp_c}°C" if temp_c is not None else "—"
        metrics[t.t("metric_poh")] = (
            _format_hours(t, by_id[9].get("raw", {}).get("value")) if 9 in by_id else "—"
        )
        metrics[t.t("metric_cycles")] = (
            str(by_id[12].get("raw", {}).get("value", "—")) if 12 in by_id else "—"
        )
        metrics[t.t("metric_realloc")] = (
            str(by_id[5].get("raw", {}).get("value", "0")) if 5 in by_id else "—"
        )
        metrics[t.t("metric_pending")] = (
            str(by_id[197].get("raw", {}).get("value", "0")) if 197 in by_id else "—"
        )
        metrics[t.t("metric_offline_unc")] = (
            str(by_id[198].get("raw", {}).get("value", "0")) if 198 in by_id else "—"
        )

        for attr_id, penalty_pts in [
            (5, 35),
            (187, 40),
            (197, 40),
            (198, 45),
        ]:
            if attr_id in by_id:
                raw_val = by_id[attr_id].get("raw", {}).get("value")
                if isinstance(raw_val, (int, float)) and raw_val > 0:
                    penalty += penalty_pts
                    attr_label, _ = get_ata_attr_texts(
                        t, attr_id, fallback_name=str(by_id[attr_id].get("name", attr_id))
                    )
                    reasons.append(
                        t.t(
                            "smart_ata_attr_reason",
                            name=attr_label,
                            attr_id=attr_id,
                            value=int(raw_val),
                        )
                    )

        for row in ata_table:
            attr_id = row.get("id")
            if not isinstance(attr_id, int):
                continue
            raw_name = str(row.get("name", ""))
            loc_name, loc_desc = get_ata_attr_texts(t, attr_id, fallback_name=raw_name)
            display_name = (
                f"{loc_name} ({raw_name})"
                if raw_name and raw_name.lower() != loc_name.lower()
                else loc_name
            )

            val_norm = row.get("value", "—")
            worst = row.get("worst", "—")
            thresh = row.get("thresh", "—")
            raw_obj = row.get("raw", {}) if isinstance(row.get("raw"), dict) else {}
            raw_str = str(raw_obj.get("string") or raw_obj.get("value") or "")
            raw_num = raw_obj.get("value")

            flag, cls_note = classify_ata_attribute(
                tr=t, attr_id=attr_id, raw_val=raw_num, model_name=model
            )
            full_desc = f"{loc_desc} | {cls_note}" if loc_desc else cls_note

            attributes.append(
                SmartAttributeRow(
                    key=f"ID {attr_id}",
                    name=display_name,
                    value=raw_str,
                    normalized=t.t("ata_norm_fmt", val=val_norm, worst=worst, thresh=thresh),
                    flag=flag,
                    description=full_desc,
                )
            )

    ata_err_log = data.get("ata_smart_error_log")
    if isinstance(ata_err_log, dict):
        summary_obj = ata_err_log.get("summary") if isinstance(ata_err_log.get("summary"), dict) else {}
        err_total = summary_obj.get("count")
        if not isinstance(err_total, (int, float)):
            err_total = ata_err_log.get("count")
        log_table = ata_err_log.get("table") if isinstance(ata_err_log.get("table"), list) else []
        unc_log_count = 0
        for item in log_table:
            if not isinstance(item, dict):
                continue
            err_num = item.get("error_number", "?")
            err_type = str(item.get("type", {}).get("string") or item.get("type") or "")
            err_desc = str(item.get("error_description") or item.get("sense_key") or item.get("status", {}).get("string") or "")
            lba_raw = item.get("lba")
            lba_val = lba_raw.get("value", 0) if isinstance(lba_raw, dict) else (lba_raw if lba_raw is not None else 0)
            combined_txt = f"{err_type} {err_desc}".strip()
            if "UNC" in combined_txt.upper() or "UNCORRECTABLE" in combined_txt.upper():
                unc_log_count += 1
            entry_line = f"#{err_num} | LBA:{lba_val} | {combined_txt or 'ATA error'}"
            if len(error_log_entries) < 12 and entry_line not in error_log_entries:
                error_log_entries.append(entry_line)
        total_i = int(err_total) if isinstance(err_total, (int, float)) else len(log_table)
        is_pl_lang = str(getattr(t, "lang", "pl")).lower().startswith("pl")
        if total_i > 0:
            penalty += 25 if unc_log_count > 0 else 10
            msg = f"Wpisy w dzienniku błędów ATA: {total_i}" if is_pl_lang else f"ATA error log entries: {total_i}"
            if unc_log_count > 0:
                msg += f" (w tym UNC: {unc_log_count})" if is_pl_lang else f" (UNC: {unc_log_count})"
            reasons.append(msg)

    if "by_id" not in locals(): by_id = {}
    if 199 in by_id:
        crc_raw = by_id[199].get("raw", {}) if isinstance(by_id[199].get("raw"), dict) else {}
        crc_val = crc_raw.get("value")
        if isinstance(crc_val, (int, float)) and int(crc_val) > 0:
            penalty += 10
            is_pl_lang = str(getattr(t, "lang", "pl")).lower().startswith("pl")
            reasons.append(f"Błędy UDMA CRC (ID 199): {int(crc_val)}" if is_pl_lang else f"UDMA CRC errors (ID 199): {int(crc_val)}")

    if temp_c is not None:
        if temp_c >= 75:
            penalty += 25
            reasons.append(t.t("smart_temp_high", temp=temp_c))
        elif temp_c >= 65:
            penalty += 10
            reasons.append(t.t("smart_temp_elevated", temp=temp_c))

    # --- Ocena naturalnego zużycia, zalecenie skanu i orientacyjny szacunek trwałości ---
    if passed is not False:
        drive_kind = _detect_drive_kind(data, protocol, model)
        poh_val: float | None = None
        remap_ev_val = 0
        realloc_val = 0
        pending_val = 0
        offline_unc_val = 0

        if isinstance(nvme_log, dict):
            nvme_poh = nvme_log.get("power_on_hours")
            if isinstance(nvme_poh, (int, float)):
                poh_val = float(nvme_poh)
        elif isinstance(ata_table, list) and ata_table:
            by_id_wear = {
                int(r["id"]): r
                for r in ata_table
                if isinstance(r, dict) and isinstance(r.get("id"), int)
            }
            if 9 in by_id_wear and isinstance(by_id_wear[9].get("raw", {}).get("value"), (int, float)):
                poh_val = float(by_id_wear[9]["raw"]["value"])
            if 196 in by_id_wear and isinstance(by_id_wear[196].get("raw", {}).get("value"), (int, float)):
                remap_ev_val = int(by_id_wear[196]["raw"]["value"])
            if 5 in by_id_wear and isinstance(by_id_wear[5].get("raw", {}).get("value"), (int, float)):
                realloc_val = int(by_id_wear[5]["raw"]["value"])
            if 197 in by_id_wear and isinstance(by_id_wear[197].get("raw", {}).get("value"), (int, float)):
                pending_val = int(by_id_wear[197]["raw"]["value"])
            if 198 in by_id_wear and isinstance(by_id_wear[198].get("raw", {}).get("value"), (int, float)):
                offline_unc_val = int(by_id_wear[198]["raw"]["value"])

        # Progi godzin pracy, kara punktowa i bazowy horyzont wg rodzaju nośnika
        kind_profiles: dict[str, tuple[float, int, float]] = {
            "hdd": (15000.0, 5, 35000.0),
            "ssd": (20000.0, 5, 45000.0),
            "nvme": (25000.0, 5, 50000.0),
        }
        poh_threshold, wear_penalty, base_life_hours = kind_profiles.get(
            drive_kind, (15000.0, 5, 35000.0)
        )

        no_active_sector_faults = (realloc_val == 0 and pending_val == 0 and offline_unc_val == 0)
        wear_noted = False

        if remap_ev_val > 0 and no_active_sector_faults and drive_kind == "hdd":
            reasons.append(t.t("smart_wear_remap_history_scan", count=remap_ev_val))
            penalty += 10
            wear_noted = True
        elif isinstance(poh_val, (int, float)) and poh_val >= poh_threshold and no_active_sector_faults:
            reasons.append(t.t("smart_wear_scan_recommended", hours=int(poh_val)))
            penalty += wear_penalty
            wear_noted = True

        est_rem_hours: float | None = None
        nvme_used_pct = nvme_log.get("percentage_used") if isinstance(nvme_log, dict) else None
        if isinstance(nvme_used_pct, (int, float)) and 0 < nvme_used_pct < 100 and isinstance(poh_val, (int, float)) and poh_val > 0:
            total_life_est = poh_val / (float(nvme_used_pct) / 100.0)
            est_rem_hours = max(0.0, total_life_est - poh_val)
        elif isinstance(poh_val, (int, float)) and poh_val > 0:
            baseline_life = base_life_hours if poh_val < base_life_hours else poh_val * 1.25
            est_rem_hours = max(0.0, baseline_life - poh_val)

        if wear_noted and est_rem_hours is not None:
            est_rem_hours = min(est_rem_hours, MAX_EST_REMAINING_HOURS)
            horizon_str = _format_horizon(t, est_rem_hours)
            if horizon_str:
                reasons.append(t.t("smart_wear_est_horizon", horizon=horizon_str))

    if not attributes and returncode != 0:
        err_out = msg_text or stderr_fallback.strip() or f"smartctl exit code {returncode}"
        return ParsedSmartResult(
            report=SmartReportData(
                device_path=device_path,
                model=model,
                serial=serial,
                firmware=firmware,
                protocol=protocol,
                status="UNKNOWN",
                score=0,
                reasons=[err_out],
                metrics=metrics,
            ),
            temp_c=temp_c,
            error_message=err_out,
        )

    score = max(0, min(100, 100 - penalty))
    if passed is False or score < 45:
        status: HealthStatus = "CRITICAL"
    elif score < 80:
        status = "WARNING"
    else:
        status = "HEALTHY"

    if not reasons:
        reasons.append(t.t("smart_all_ok"))

    return ParsedSmartResult(
        report=SmartReportData(
            device_path=device_path,
            model=model,
            serial=serial,
            firmware=firmware,
            protocol=protocol,
            sector_info=sector_info,
            temp_limits=temp_limits,
            self_test_info=self_test_info,
            status=status,
            score=score,
            reasons=reasons,
            metrics=metrics,
            error_log_entries=error_log_entries,
            attributes=attributes,
        ),
        temp_c=temp_c,
    )
