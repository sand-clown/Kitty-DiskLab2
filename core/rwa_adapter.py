from __future__ import annotations

from typing import Any
from dataclasses import fields, is_dataclass

from .kat_analyzer import analyze_kat
from .rwa_record import build_rwa, set_analysis_result
from .bridge_profile_service import attach_bridge_profile_to_rwa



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
