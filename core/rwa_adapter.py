from __future__ import annotations

from typing import Any
from datetime import datetime, timezone
from copy import deepcopy
from dataclasses import fields, is_dataclass

from .kat_analyzer import analyze_kat
from .rwa_record import build_rwa, set_analysis_result
from .bridge_profile_service import attach_bridge_profile_to_rwa
from .rwa_v2 import build_rwa_v2, validate_rwa_v2
from .rwa_metrics_v2 import compute_metrics_v2
from .kat_analyzer_v2 import analyze_kat_v2



def _to_json_value(value: Any, _seen: set[int] | None = None) -> Any:
    """Rekurencyjnie konwertuje modele i kolekcje do struktur JSON-safe."""
    if value is None or isinstance(value, (str, int, float, bool)):
        return value

    if _seen is None:
        _seen = set()

    if isinstance(value, (dict, list, tuple)) or is_dataclass(value):
        obj_id = id(value)
        if obj_id in _seen:
            return None
        _seen.add(obj_id)

        try:
            if isinstance(value, dict):
                return {
                    str(k): _to_json_value(v, _seen)
                    for k, v in value.items()
                }
            if isinstance(value, (list, tuple)):
                return [_to_json_value(v, _seen) for v in value]
            if is_dataclass(value) and not isinstance(value, type):
                return {
                    f.name: _to_json_value(getattr(value, f.name), _seen)
                    for f in fields(value)
                }
        finally:
            _seen.discard(obj_id)

    if hasattr(value, "to_dict") and callable(value.to_dict):
        try:
            converted = value.to_dict()
            if isinstance(converted, dict):
                return _to_json_value(converted, _seen)
        except Exception:
            pass

    if hasattr(value, "__dict__") and not isinstance(value, (str, bytes)):
        return _to_json_value(
            {k: v for k, v in vars(value).items() if not k.startswith("_")},
            _seen,
        )

    return str(value)


def _mapping(value: Any) -> dict[str, Any]:
    converted = _to_json_value(value)
    return converted if isinstance(converted, dict) else {}


def _normalize_sample(raw: Any) -> dict[str, Any]:
    if isinstance(raw, (str, bytes)):
        return {}
    if not isinstance(raw, dict) and hasattr(raw, "index"):
        raw = {
            "index": getattr(raw, "index", None),
            "lba": getattr(raw, "lba", None),
            "speed_mbs": getattr(raw, "throughput_mbs", None),
            "latency_ms": getattr(raw, "latency_ms", None),
            "status": getattr(raw, "status", "OK"),
        }
        raw = {k: v for k, v in raw.items() if v is not None}
        return raw
    if not isinstance(raw, dict):
        return {}
    out = dict(raw)
    if "speed_mbs" not in out and "throughput_mbs" in out:
        out["speed_mbs"] = out["throughput_mbs"]
    if "speed_mbs" not in out and "mb_s" in out:
        out["speed_mbs"] = out["mb_s"]
    if "status" in out:
        out["status"] = str(out["status"]).upper()
    elif "state" in out:
        out["status"] = str(out["state"]).upper()
    return out


def _normalize_samples(samples: list[Any]) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    for raw in samples:
        n = _normalize_sample(raw)
        if n:
            result.append(n)
    return result



def _attach_bridge_profile_if_enabled(
    rwa: dict[str, Any],
    service: Any | None,
    *,
    device_identity: dict[str, Any] | None = None,
    include_evidence: bool = False,
) -> dict[str, Any]:
    """Dołącza profil mostka, jeśli wywołujący jawnie przekazał serwis.

    Brak profilu nie jest interpretowany jako brak obsługi funkcji.
    Istniejący kontekst bridge_profile pozostaje niezmieniony.
    """
    if service is None:
        return rwa

    device = rwa.get("device")
    if not isinstance(device, dict):
        return rwa

    # Nie zastępujemy kontekstu zapisanego podczas wcześniejszej analizy.
    if "bridge_profile" in device:
        return rwa

    if device_identity is None:
        measurements = rwa.get("measurements")
        smart = (
            measurements.get("smart")
            if isinstance(measurements, dict)
            and isinstance(measurements.get("smart"), dict)
            else {}
        )
        device_identity = {
            "model": device.get("model") or smart.get("model"),
            "serial": device.get("serial") or smart.get("serial"),
            "firmware": (
                device.get("firmware")
                or smart.get("firmware")
                or smart.get("firmware_version")
            ),
        }

    device_path = str(device.get("path") or "")

    try:
        if device_path:
            resolution = service.resolve_for_device_path(
                device_path,
                device_identity=device_identity,
                include_evidence=include_evidence,
            )
        else:
            resolution = service.resolve(
                controller_identity={},
                device_identity=device_identity,
                include_evidence=include_evidence,
            )
    except (OSError, ValueError):
        # Np. urządzenie nie jest USB albo sysfs nie udostępnia jego
        # tożsamości. Zachowujemy jawny status niekompletnego dopasowania.
        resolution = service.resolve(
            controller_identity={},
            device_identity=device_identity,
            include_evidence=include_evidence,
        )

    return attach_bridge_profile_to_rwa(
        rwa,
        resolution,
        include_evidence=include_evidence,
    )



def snap_to_rwa(
    snap: dict[str, Any] | None,
    *,
    run_kat: bool = True,
    bridge_profile_service: Any | None = None,
    include_bridge_evidence: bool = False,
) -> dict[str, Any]:
    s = snap if isinstance(snap, dict) else {}

    # Schema v1: RWA from previous run
    if s.get("schema_version") == 1 and isinstance(s.get("measurements"), dict) and isinstance(s.get("metrics"), dict):
        rwa = dict(s)
        rwa["measurements"] = {
            "samples": _normalize_samples(
                list((s.get("measurements") or {}).get("samples") or [])
            ),
            "smart": dict((s.get("measurements") or {}).get("smart") or {}),
            "errors": list((s.get("measurements") or {}).get("errors") or []),
        }
        rwa["analyses"] = dict(s.get("analyses") or {})

        rwa = _attach_bridge_profile_if_enabled(
            rwa,
            bridge_profile_service,
            include_evidence=include_bridge_evidence,
        )

        if run_kat and "kat" not in rwa["analyses"]:
            set_analysis_result(rwa, "kat", analyze_kat(rwa))
        return rwa

    # Legacy snapshot / DataStore snapshot
    dev_path = str(
        s.get("selected_device") or s.get("device") or s.get("device_path") or ""
    )

    # Odczyt metadanych dokładnie tego urządzenia, którego dotyczy snapshot.
    disk = {}
    for item in s.get("disks") or []:
        candidate = _mapping(item)
        if candidate.get("path") == dev_path:
            disk = candidate
            break

    profile = str(
        s.get("profile_label") or s.get("profile") or s.get("protocol") or ""
    )
    smart = {}
    for _src in ("smart_highlights", "smart", "smart_report", "smart_data", "smart_summary"):
        _val = s.get(_src)
        _candidate = _mapping(_val)
        if _candidate:
            smart = _candidate
            break

    model = str(s.get("model") or disk.get("model") or smart.get("model") or "")
    serial = s.get("serial") or smart.get("serial") or None
    bus = str(disk.get("bus") or s.get("connection") or "")
    raw_samples = s.get("samples") if isinstance(s.get("samples"), list) else []
    errors = s.get("errors") if isinstance(s.get("errors"), list) else []

    device = {
        "path": dev_path,
        "model": model,
        "serial": serial,
        "drive_type": s.get("drive_type") or "unknown",
        "connection": bus.lower() if bus else (
            "usb" if "USB" in profile.upper() else "unknown"
        ),
        "profile": profile,
    }

    scan = {
        "mode": s.get("scan_mode") or (
            "random" if int(s.get("random_sample_count") or 0) > 0 else "sequential"
        ),
        "block_size_bytes": int(s.get("block_size") or s.get("block_size_bytes") or 0),
        "duration_seconds": float(
            s.get("scan_duration_sec")
            or s.get("duration_seconds")
            or s.get("elapsed_s")
            or 0.0
        ),
        "device_bytes": int(s.get("device_bytes") or s.get("size_bytes") or 0),
        "samples_total": int(s.get("samples_total") or len(raw_samples)),
        "scanned_bytes": int(s.get("scanned_bytes") or 0),
        "counts": dict(s.get("counts") or {}),
        "throughput_mbs": dict(s.get("throughput_mbs") or {}),
        "latency_ms": dict(s.get("latency_ms") or {}),
    }

    measurements = {
        "samples": _normalize_samples(raw_samples),
        "smart": smart,
        "errors": _to_json_value(errors),
    }

    meta = {
        "created_at": s.get("generated_at") or s.get("created_at"),
        "source": s.get("source") or "snapshot",
        "app_version": s.get("version") or s.get("app_version"),
    }

    existing_analyses = dict(s.get("analyses") or {})

    rwa = build_rwa(
        device=device,
        scan=scan,
        measurements=measurements,
        analyses=existing_analyses,
        meta=meta,
    )

    bridge_device_identity = {
        "model": model or None,
        "serial": serial,
        "firmware": (
            s.get("firmware")
            or s.get("firmware_version")
            or disk.get("firmware")
            or smart.get("firmware")
            or smart.get("firmware_version")
        ),
    }
    rwa = _attach_bridge_profile_if_enabled(
        rwa,
        bridge_profile_service,
        device_identity=bridge_device_identity,
        include_evidence=include_bridge_evidence,
    )

    if run_kat and "kat" not in rwa["analyses"]:
        set_analysis_result(rwa, "kat", analyze_kat(rwa))

    return rwa


def build_rwa_from_scan(
    samples: list[Any],
    *,
    device: dict[str, Any] | None = None,
    scan: dict[str, Any] | None = None,
    smart: dict[str, Any] | None = None,
    errors: list[Any] | None = None,
    analyses: dict[str, Any] | None = None,
    meta: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Buduje RWA bezposrednio z listy probek (np. obiektow ScanSample)."""
    norm_samples = _normalize_samples(list(samples or []))
    norm_errors = [e if isinstance(e, dict) else {"msg": str(e)} for e in (errors or [])]
    rwa = build_rwa(
        device=device,
        scan=scan,
        measurements={"samples": norm_samples, "smart": dict(smart or {}), "errors": norm_errors},
        analyses=dict(analyses) if isinstance(analyses, dict) else {},
        meta=meta,
    )
    return rwa


def snap_to_rwa_v2(
    snap: dict[str, Any] | None,
    *,
    run_kat: bool = True,
    bridge_profile_service: Any | None = None,
    include_bridge_evidence: bool = False,
) -> dict[str, Any]:
    """
    Buduje RWA v2 z aktualnego snapshotu DataStore.

    Adapter zapisuje dostępne fakty. Nie oblicza metryk KAT,
    nie klasyfikuje błędów na podstawie tekstu i nie uzupełnia
    nieznanych zakresów próbek.
    """
    s = snap if isinstance(snap, dict) else {}

    if s.get("schema_version") == 1:
        raise ValueError(
            "Wejściem jest RWA v1, a nie snapshot. "
            "Użyj migrate_rwa_v1_to_v2()."
        )

    if s.get("schema_version") == 2:
        raise ValueError(
            "Wejściowy rekord jest już RWA v2. "
            "Adapter przyjmuje snapshot, nie gotowy rekord RWA."
        )

    # Urządzenie wybrane w DataStore.
    dev_path = str(
        s.get("selected_device")
        or s.get("device_path")
        or (s.get("device") if isinstance(s.get("device"), str) else "")
        or ""
    )

    disk = {}
    disks = s.get("disks")
    if isinstance(disks, list):
        for item in disks:
            candidate = _mapping(item)
            if candidate.get("path") == dev_path:
                disk = candidate
                break

    # SMART report jest wynikiem parsera, a smart_raw oryginalnym
    # dokumentem JSON zwróconym przez smartctl.
    smart_report = {}
    for key in (
        "smart",
        "smart_report",
        "smart_summary",
        "smart_data",
        "smart_highlights",
    ):
        candidate = _mapping(s.get(key))
        if candidate:
            smart_report = candidate
            break

    raw_candidate = s.get("smart_raw")
    smart_raw = (
        deepcopy(raw_candidate)
        if isinstance(raw_candidate, dict)
        else None
    )

    raw_available = smart_raw is not None and bool(smart_raw)
    report_available = bool(smart_report)

    if raw_available:
        smart_status = "captured"
        smart_source = "smartctl"
    elif smart_raw is not None:
        smart_status = "invalid_data"
        smart_source = "smartctl"
    elif report_available:
        smart_status = "parsed_only"
        smart_source = "datastore_report"
    else:
        smart_status = "not_available"
        smart_source = "unknown"

    smart_payload = {
        "status": smart_status,
        "captured_at": s.get("smart_raw_captured_at"),
        "source": smart_source,
        "raw": smart_raw,
        "parsed": smart_report,
        "parser_version": s.get("smart_parser_version"),
    }

    returncode = s.get("smart_raw_returncode")
    stderr = s.get("smart_raw_stderr")
    if returncode is not None or stderr:
        smart_payload["capture"] = {
            "returncode": returncode,
            "stderr": str(stderr or ""),
        }

    raw_model = (
        smart_raw.get("model_name")
        or _mapping(smart_raw.get("device")).get("name")
        if smart_raw else None
    )
    raw_serial = smart_raw.get("serial_number") if smart_raw else None
    raw_firmware = smart_raw.get("firmware_version") if smart_raw else None

    model = (
        s.get("model")
        or disk.get("model")
        or smart_report.get("model")
        or raw_model
    )
    serial = (
        s.get("serial")
        or smart_report.get("serial")
        or raw_serial
    )
    firmware = (
        s.get("firmware")
        or s.get("firmware_version")
        or disk.get("firmware")
        or smart_report.get("firmware")
        or raw_firmware
    )

    profile = str(
        s.get("profile_label")
        or s.get("profile")
        or s.get("protocol")
        or ""
    )

    bus = str(disk.get("bus") or s.get("connection") or "")
    connection = bus.lower() if bus else "unknown"

    device = {
        "path": dev_path or None,
        "model": model,
        "serial": serial,
        "drive_type": s.get("drive_type") or "unknown",
        "connection": connection,
        "profile": profile or None,
    }
    if firmware is not None:
        device["firmware"] = firmware

    # Próbki konwertujemy do struktur słownikowych, ale zakresy
    # pozostają nieznane, jeżeli skaner ich nie zapisał.
    raw_samples = s.get("samples")
    if not isinstance(raw_samples, list):
        raw_samples = []

    samples = [_to_json_value(item) for item in raw_samples]

    random_count = s.get("random_sample_count") or 0
    try:
        is_random = int(random_count) > 0
    except (TypeError, ValueError, OverflowError):
        is_random = False

    scan_mode = str(
        s.get("scan_mode")
        or ("random" if is_random else "sequential")
    )

    block_size = s.get("block_size_bytes")
    if block_size is None:
        block_size = s.get("block_size")
    if block_size == 0:
        block_size = None

    duration = s.get("scan_duration_sec")
    if duration is None:
        duration = s.get("duration_seconds")
    if duration is None:
        duration = s.get("elapsed_s")

    device_bytes = s.get("device_bytes")
    if device_bytes is None:
        device_bytes = s.get("size_bytes")

    samples_total = s.get("samples_total")
    if samples_total is None and samples:
        samples_total = len(samples)

    scan = {
        "mode": scan_mode,
        "block_size_bytes": block_size,
        "duration_seconds": duration,
        "device_bytes": device_bytes,
        "samples_total": samples_total,
        "scanned_bytes": s.get("scanned_bytes"),
        "counts": (
            deepcopy(s["counts"])
            if isinstance(s.get("counts"), dict)
            else None
        ),
        "throughput_mbs": (
            deepcopy(s["throughput_mbs"])
            if isinstance(s.get("throughput_mbs"), dict)
            else None
        ),
        "latency_ms": (
            deepcopy(s["latency_ms"])
            if isinstance(s.get("latency_ms"), dict)
            else None
        ),
    }

    errors_input = s.get("errors")
    errors_available = isinstance(errors_input, list)
    errors = deepcopy(errors_input) if errors_available else []

    # Jakość danych opisuje rzeczywiste pochodzenie i dostępność.
    data_quality = {
        "samples": {
            "origin": "measured" if samples else "unknown",
            "availability": "available" if samples else "not_collected",
            "source": "io_scanner" if samples else None,
            "method": scan_mode if samples else None,
        },
        "smart": {
            "origin": (
                "reported" if raw_available
                else "derived" if report_available
                else "unknown"
            ),
            "availability": (
                "available"
                if raw_available or report_available
                else "not_available"
            ),
            "source": smart_source if raw_available or report_available else None,
            "method": (
                "smartctl_json" if raw_available
                else "parsed_report" if report_available
                else None
            ),
        },
        "errors": {
            "origin": "measured" if errors_available else "unknown",
            "availability": "available" if errors_available else "not_collected",
            "source": "snapshot" if errors_available else None,
            "method": "explicit_error_records" if errors_available else None,
        },
        "visual": {
            "origin": "unknown",
            "availability": "not_collected",
            "source": None,
            "method": None,
        },
    }

    # Nie utożsamiamy latency_buckets z przestrzennymi bucketami.
    visual = {
        "status": "not_collected",
        "buckets_expected": 4096,
        "buckets": None,
    }

    measurements = {
        "samples": samples,
        "smart": smart_payload,
        "errors": errors,
        "visual": visual,
        "data_quality": data_quality,
    }

    # Geometria urządzenia może być przekazana wyłącznie jawnie.
    spatial_source = _mapping(s.get("spatial"))
    geometry_source = _mapping(
        spatial_source.get("device_geometry")
        or s.get("device_geometry")
    )

    geometry = {
        "capacity_bytes": geometry_source.get(
            "capacity_bytes", s.get("capacity_bytes")
        ),
        "logical_sector_size": geometry_source.get(
            "logical_sector_size", s.get("logical_sector_size")
        ),
        "physical_sector_size": geometry_source.get(
            "physical_sector_size", s.get("physical_sector_size")
        ),
        "total_lba_count": geometry_source.get(
            "total_lba_count", s.get("total_lba_count")
        ),
    }

    coverage = _mapping(spatial_source.get("scan_coverage"))

    # Offsety i jednostka LBA są kontekstem zakresu skanowania,
    # a nie deklaracją geometrii sektorów logicznych urządzenia.
    start_offset = s.get("visual_start_offset")
    end_offset = s.get("visual_end_offset")
    lba_unit_bytes = s.get("visual_sector_size")

    if (
        isinstance(start_offset, int)
        and not isinstance(start_offset, bool)
        and isinstance(end_offset, int)
        and not isinstance(end_offset, bool)
        and end_offset > start_offset
    ):
        coverage.setdefault("start_offset_bytes", start_offset)
        coverage.setdefault("end_offset_bytes", end_offset)

    if (
        isinstance(lba_unit_bytes, int)
        and not isinstance(lba_unit_bytes, bool)
        and lba_unit_bytes > 0
    ):
        coverage.setdefault("lba_unit_bytes", lba_unit_bytes)

    has_direct_lba = any(
        isinstance(item, dict)
        and isinstance(item.get("lba_start", item.get("lba")), int)
        and not isinstance(item.get("lba_start", item.get("lba")), bool)
        for item in samples
    )

    localization = spatial_source.get("localization")
    if localization not in ("direct", "aggregated", "estimated", "unknown"):
        localization = "direct" if has_direct_lba else "unknown"

    regions = spatial_source.get("regions")
    if not isinstance(regions, list):
        regions = []

    spatial = {
        "device_geometry": geometry,
        "scan_coverage": coverage,
        "regions": deepcopy(regions),
        "localization": localization,
    }

    created_at = s.get("generated_at") or s.get("created_at")
    if created_at is None:
        created_at = datetime.now(timezone.utc).isoformat()

    meta = {
        "created_at": created_at,
        "source": str(s.get("source") or "datastore_snapshot"),
        "app_version": s.get("version") or s.get("app_version"),
    }

    analyses = (
        deepcopy(s["analyses"])
        if isinstance(s.get("analyses"), dict)
        else {}
    )

    rwa = build_rwa_v2(
        meta=meta,
        device=device,
        scan=scan,
        measurements=measurements,
        spatial=spatial,
        analyses=analyses,
    )

    # Metryki v2 są obliczane wyłącznie z danych zapisanych w RWA.
    rwa["metrics"] = compute_metrics_v2(rwa)

    bridge_device_identity = {
        "model": model,
        "serial": serial,
        "firmware": firmware,
    }
    rwa = _attach_bridge_profile_if_enabled(
        rwa,
        bridge_profile_service,
        device_identity=bridge_device_identity,
        include_evidence=include_bridge_evidence,
    )

    if run_kat:
        rwa["analyses"]["kat"] = analyze_kat_v2(rwa)

    validation_errors = validate_rwa_v2(rwa)
    if validation_errors:
        raise ValueError(
            "Nie można utworzyć poprawnego RWA v2 z snapshotu: "
            + "; ".join(validation_errors)
        )

    return rwa
