"""Niezależny kontrakt RWA v2 i bezpieczna migracja z RWA v1."""

from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone
from typing import Any
import json
import math


RWA_V2_SCHEMA_VERSION = 2

REQUIRED_SECTIONS = (
    "meta",
    "device",
    "scan",
    "measurements",
    "spatial",
    "metrics",
    "analyses",
)

REQUIRED_MEASUREMENTS = ("samples", "smart", "errors", "visual")

ERROR_CATEGORIES = {
    "read_error",
    "unc",
    "media_error",
    "interface_error",
    "device_log",
    "application_error",
    "unknown",
}


def _mapping(value: Any) -> dict:
    return deepcopy(value) if isinstance(value, dict) else {}


def _list(value: Any) -> list:
    return deepcopy(value) if isinstance(value, list) else []


def _json_value(value: Any) -> Any:
    """Konwertuje dane do postaci możliwej do zapisania w JSON."""
    if value is None or isinstance(value, (str, int, float, bool)):
        return value

    if isinstance(value, dict):
        return {str(k): _json_value(v) for k, v in value.items()}

    if isinstance(value, (list, tuple)):
        return [_json_value(v) for v in value]

    if hasattr(value, "__dataclass_fields__"):
        from dataclasses import asdict
        return _json_value(asdict(value))

    if hasattr(value, "to_dict"):
        try:
            result = value.to_dict()
            if isinstance(result, dict):
                return _json_value(result)
        except Exception:
            pass

    if hasattr(value, "__dict__"):
        return _json_value(vars(value))

    return str(value)


def _first_present(source: dict, *keys: str) -> Any:
    for key in keys:
        if key in source:
            return source[key]
    return None


def normalize_sample_v2(sample: Any) -> dict:
    """
    Normalizuje próbkę bez dopowiadania brakujących zakresów.

    Stare pole lba pozostaje zachowane. lba_start może być z niego
    wyprowadzone, ale lba_count i length_bytes pozostają None,
    jeżeli źródło ich nie dostarcza.
    """
    source = _json_value(sample)
    if not isinstance(source, dict):
        return {"legacy_original_value": deepcopy(source)}

    result = deepcopy(source)

    lba_start = _first_present(source, "lba_start", "lba")
    lba_count = source.get("lba_count")
    offset_bytes = source.get("offset_bytes")
    length_bytes = source.get("length_bytes")

    result.update({
        "index": source.get("index"),
        "lba_start": lba_start,
        "lba_count": lba_count,
        "offset_bytes": offset_bytes,
        "length_bytes": length_bytes,
        "latency_ms": _first_present(source, "latency_ms"),
        "throughput_mbs": _first_present(
            source, "throughput_mbs", "speed_mbs", "mb_s"
        ),
        "status": (
            str(_first_present(source, "status", "state")).upper()
            if _first_present(source, "status", "state") is not None
            else "UNKNOWN"
        ),
        "operation": source.get("operation"),
        "scan_mode": source.get("scan_mode"),
        "error_ref": source.get("error_ref"),
    })

    return result


def _normalize_error(error: Any, index: int) -> dict:
    source = _json_value(error)
    if not isinstance(source, dict):
        source = {"original_value": source}

    result = deepcopy(source)

    lba_start = _first_present(source, "lba_start", "lba")
    message = _first_present(source, "message", "msg")

    original_category = source.get("category")
    category = (
        str(original_category).lower()
        if original_category is not None
        else "unknown"
    )
    if category not in ERROR_CATEGORIES:
        result["original_category"] = deepcopy(original_category)
        category = "unknown"

    result.update({
        "id": source.get("id", f"legacy-error-{index}"),
        "timestamp": source.get("timestamp"),
        "source": source.get("source", "legacy"),
        # Nie klasyfikujemy historycznych błędów na podstawie tekstu.
        "category": category,
        "code": source.get("code"),
        "message": message,
        "lba_start": lba_start,
        "lba_count": source.get("lba_count"),
        "related_sample": source.get("related_sample"),
        "details": deepcopy(source["details"]) if "details" in source else {},
    })

    return result


def _normalize_smart(smart: Any) -> dict:
    source = _json_value(smart)
    if not isinstance(source, dict):
        if source is None or source == []:
            return {
                "status": "not_available",
                "captured_at": None,
                "source": "legacy",
                "raw": None,
                "parsed": {},
                "parser_version": None,
            }
        return {
            "status": "invalid_data",
            "captured_at": None,
            "source": "legacy",
            "raw": None,
            "parsed": {},
            "parser_version": None,
            "legacy_original_value": deepcopy(source),
        }

    # Już ustrukturyzowany SMART v2.
    if "parsed" in source or "raw" in source or "captured_at" in source:
        result = deepcopy(source)
        result.setdefault("status", "unknown")
        result.setdefault("captured_at", None)
        result.setdefault("source", "legacy")
        result.setdefault("raw", None)
        result.setdefault("parsed", {})
        result.setdefault("parser_version", None)
        return result

    # Historyczny płaski SMART to dane sparsowane, nie raw smartctl.
    return {
        "status": "parsed_only" if source else "not_available",
        "captured_at": None,
        "source": "legacy",
        "raw": None,
        "parsed": deepcopy(source),
        "parser_version": None,
    }


def _empty_data_quality() -> dict:
    """Domyślne metadane pochodzenia i dostępności danych."""
    dimensions = ("samples", "smart", "errors", "visual")
    result = {
        name: {
            "origin": "unknown",
            "availability": "unknown",
            "source": None,
            "method": None,
        }
        for name in dimensions
    }
    result["visual"]["availability"] = "not_collected"
    return result


def _normalize_data_quality(value: Any) -> dict:
    """Scala metadane jakości z domyślnym kontraktem, bez zgadywania."""
    result = _empty_data_quality()

    if not isinstance(value, dict):
        return result

    legacy_unparsed = {}
    known_dimensions = ("samples", "smart", "errors", "visual")

    for name in known_dimensions:
        if name not in value:
            continue

        dimension = value[name]
        if isinstance(dimension, dict):
            result[name].update(deepcopy(dimension))
        else:
            legacy_unparsed[name] = deepcopy(dimension)

    for key, item in value.items():
        if key not in known_dimensions and key != "legacy_unparsed":
            result[key] = deepcopy(item)

    previous_unparsed = value.get("legacy_unparsed")
    if isinstance(previous_unparsed, dict):
        legacy_unparsed = {
            **deepcopy(previous_unparsed),
            **legacy_unparsed,
        }
    elif previous_unparsed is not None:
        legacy_unparsed["original_value"] = deepcopy(previous_unparsed)

    if legacy_unparsed:
        result["legacy_unparsed"] = legacy_unparsed

    return result


def _empty_v2() -> dict:
    return {
        "schema_version": RWA_V2_SCHEMA_VERSION,
        "meta": {},
        "device": {},
        "scan": {},
        "measurements": {
            "samples": [],
            "smart": _normalize_smart({}),
            "errors": [],
            "visual": {
                "status": "not_collected",
                "buckets_expected": 4096,
                "buckets": None,
            },
            "data_quality": _empty_data_quality(),
        },
        "spatial": {
            "device_geometry": {
                "capacity_bytes": None,
                "logical_sector_size": None,
                "physical_sector_size": None,
                "total_lba_count": None,
            },
            "scan_coverage": {},
            "regions": [],
            "localization": "unknown",
        },
        "metrics": {
            "version": 1,
            "status": "not_computed",
            "throughput": {},
            "latency": {},
            "coverage": {},
        },
        "analyses": {},
    }


def build_rwa_v2(
    *,
    meta: dict | None = None,
    device: dict | None = None,
    scan: dict | None = None,
    measurements: dict | None = None,
    spatial: dict | None = None,
    metrics: dict | None = None,
    analyses: dict | None = None,
) -> dict:
    """Buduje niezależny rekord RWA v2, zachowując niepoprawne dane."""
    result = _empty_v2()
    root_unparsed = {}

    # Niepoprawne sekcje główne zachowujemy poza ich typowanymi polami.
    for name, value in (
        ("meta", meta),
        ("device", device),
        ("scan", scan),
        ("analyses", analyses),
        ("metrics", metrics),
    ):
        if value is not None and not isinstance(value, dict):
            root_unparsed[name] = deepcopy(value)

    if isinstance(meta, dict):
        result["meta"].update(deepcopy(meta))

    if isinstance(device, dict):
        result["device"].update(deepcopy(device))

    if isinstance(scan, dict):
        result["scan"].update(deepcopy(scan))

    if isinstance(analyses, dict):
        result["analyses"].update(deepcopy(analyses))

    if isinstance(metrics, dict):
        result["metrics"].update(deepcopy(metrics))

    incoming = measurements if isinstance(measurements, dict) else {}

    if measurements is not None and not isinstance(measurements, dict):
        root_unparsed["measurements"] = deepcopy(measurements)

    samples_input = incoming.get("samples", [])
    errors_input = incoming.get("errors", [])

    result["measurements"]["samples"] = [
        normalize_sample_v2(item)
        for item in _list(samples_input)
    ]
    result["measurements"]["smart"] = _normalize_smart(
        incoming.get("smart")
    )
    result["measurements"]["errors"] = [
        _normalize_error(item, i)
        for i, item in enumerate(_list(errors_input))
    ]

    legacy_measurements = _mapping(incoming.get("legacy_unparsed"))

    data_quality_input = incoming.get("data_quality")
    if isinstance(data_quality_input, dict):
        result["measurements"]["data_quality"] = (
            _normalize_data_quality(data_quality_input)
        )
    elif "data_quality" in incoming:
        legacy_measurements["data_quality"] = deepcopy(data_quality_input)

    if "samples" in incoming and not isinstance(samples_input, list):
        legacy_measurements["samples"] = deepcopy(samples_input)

    if "errors" in incoming and not isinstance(errors_input, list):
        legacy_measurements["errors"] = deepcopy(errors_input)

    known_measurement_fields = {
        "samples", "smart", "errors", "visual",
        "data_quality", "legacy_unparsed"
    }

    for key, value in incoming.items():
        if key not in known_measurement_fields:
            result["measurements"][key] = deepcopy(value)

    visual = incoming.get("visual")
    if isinstance(visual, dict):
        result["measurements"]["visual"].update(deepcopy(visual))
    elif "visual" in incoming:
        legacy_measurements["visual"] = deepcopy(visual)

    if legacy_measurements:
        result["measurements"]["legacy_unparsed"] = legacy_measurements

    spatial_input = spatial if isinstance(spatial, dict) else {}

    if spatial is not None and not isinstance(spatial, dict):
        root_unparsed["spatial"] = deepcopy(spatial)

    spatial_unparsed = _mapping(spatial_input.get("legacy_unparsed"))
    geometry_input = spatial_input.get("device_geometry")

    if isinstance(geometry_input, dict):
        result["spatial"]["device_geometry"].update(
            deepcopy(geometry_input)
        )
    elif "device_geometry" in spatial_input:
        spatial_unparsed["device_geometry"] = deepcopy(geometry_input)

    for key, value in spatial_input.items():
        if key not in ("device_geometry", "legacy_unparsed"):
            result["spatial"][key] = deepcopy(value)

    if spatial_unparsed:
        result["spatial"]["legacy_unparsed"] = spatial_unparsed

    if root_unparsed:
        existing = result["meta"].get("legacy_unparsed")
        if isinstance(existing, dict):
            preserved = deepcopy(existing)
        else:
            preserved = {}
            if "legacy_unparsed" in result["meta"]:
                preserved["meta_legacy_unparsed"] = deepcopy(existing)

        preserved.update(root_unparsed)
        result["meta"]["legacy_unparsed"] = preserved

    return result


def migrate_rwa_v1_to_v2(rwa: Any) -> dict:
    """
    Migruje RWA v1 do v2.

    Nie mutuje wejścia, nie wymyśla długości próbek ani danych SMART raw.
    Ponowna migracja v2 jest jawnie odrzucana.
    """
    if not isinstance(rwa, dict):
        raise TypeError("RWA v1 musi być słownikiem")

    version = rwa.get("schema_version", 1)

    if version == RWA_V2_SCHEMA_VERSION:
        raise ValueError("Rekord jest już w schemacie RWA v2")

    if version != 1:
        raise ValueError(f"Nieobsługiwana wersja wejściowa RWA: {version}")

    source = deepcopy(rwa)

    # Niepoprawne sekcje o znanych nazwach zachowujemy przed
    # normalizacją, która w przeciwnym razie mogłaby je odrzucić.
    root_unparsed = {}
    for section in (
        "meta", "device", "scan", "measurements",
        "spatial", "metrics", "analyses",
    ):
        value = source.get(section)
        if value is not None and not isinstance(value, dict):
            root_unparsed[section] = deepcopy(value)

    old_measurements = _mapping(source.get("measurements"))

    samples = old_measurements.get("samples", source.get("samples", []))
    smart = old_measurements.get("smart", source.get("smart", {}))
    errors = old_measurements.get("errors", source.get("errors", []))

    device = _mapping(source.get("device"))
    scan = _mapping(source.get("scan"))
    spatial = _mapping(source.get("spatial"))
    legacy_metrics = _mapping(source.get("metrics"))
    analyses = _mapping(source.get("analyses"))

    # Obsługa płaskich historycznych snapshotów.
    if not device:
        for key in (
            "path", "device_path", "model", "serial", "firmware",
            "protocol", "drive_type", "bus",
        ):
            if key in source:
                target = "path" if key in ("device_path",) else key
                device[target] = deepcopy(source[key])

        if isinstance(source.get("device"), str):
            device["path"] = source["device"]

    if not scan:
        for key in (
            "mode", "block_size_bytes", "block_size", "samples_total",
            "scanned_bytes", "device_bytes", "counts", "duration_seconds",
            "throughput_mbs", "latency_ms",
        ):
            if key in source:
                target = (
                    "block_size_bytes" if key == "block_size"
                    else key
                )
                scan[target] = deepcopy(source[key])

    meta = _mapping(source.get("meta"))

    # Zachowujemy wcześniejszą historię migracji zamiast ją nadpisywać.
    previous_migration = meta.pop("migration", None)
    if previous_migration is not None:
        meta["legacy_migration"] = deepcopy(previous_migration)

    meta["migration"] = {
        "source_schema_version": 1,
        "target_schema_version": 2,
        "migrated_at": datetime.now(timezone.utc).isoformat(),
        "method": "migrate_rwa_v1_to_v2",
    }

    # Nie zakładamy, że stare agregaty wizualne są mapą przestrzenną.
    visual = {
        "status": "not_collected",
        "buckets_expected": 4096,
        "buckets": None,
    }

    migrated_measurements = deepcopy(old_measurements)
    migrated_measurements.update({
        "samples": samples,
        "smart": smart,
        "errors": errors,
        "visual": visual,
    })

    result = build_rwa_v2(
        meta=meta,
        device=device,
        scan=scan,
        measurements=migrated_measurements,
        spatial=spatial,
        metrics={
            "version": 1,
            "status": "legacy_unverified",
            "legacy_metrics": legacy_metrics,
            "throughput": {},
            "latency": {},
            "coverage": {},
        },
        analyses=analyses,
    )

    # Dołączamy uszkodzone sekcje źródłowe do zachowanych danych.
    if root_unparsed:
        existing = result["meta"].get("legacy_unparsed")
        if isinstance(existing, dict):
            preserved = deepcopy(existing)
        else:
            preserved = {}
            if "legacy_unparsed" in result["meta"]:
                preserved["meta_legacy_unparsed"] = deepcopy(existing)

        preserved.update(root_unparsed)
        result["meta"]["legacy_unparsed"] = preserved

    # Zachowanie dodatkowych danych źródłowych bez nadawania im
    # nowego znaczenia semantycznego.
    known = {
        "schema_version", "meta", "device", "scan", "measurements",
        "samples", "smart", "errors", "metrics", "analyses", "spatial",
    }
    extras = {k: deepcopy(v) for k, v in source.items() if k not in known}
    if extras:
        result["meta"]["legacy_extra_fields"] = extras

    # Oryginalny skan pozostaje dostępny, także jeśli miał pola
    # nieuwzględnione w nowym kontrakcie.
    return result


def validate_rwa_v2(rwa: Any) -> list[str]:
    """Sprawdza strukturę i wymagane pola kontraktu RWA v2."""
    errors = []

    if not isinstance(rwa, dict):
        return ["RWA musi być słownikiem"]

    if rwa.get("schema_version") != RWA_V2_SCHEMA_VERSION:
        errors.append("schema_version musi mieć wartość 2")

    for section in REQUIRED_SECTIONS:
        if section not in rwa:
            errors.append(f"Brak wymaganej sekcji: {section}")
        elif not isinstance(rwa[section], dict):
            errors.append(f"Sekcja {section} musi być słownikiem")

    # Walidacja znanych pól sekcji meta, device i scan.
    text_fields = {
        "meta": ("created_at", "source", "app_version"),
        "device": (
            "path", "model", "serial",
            "drive_type", "connection", "profile",
        ),
        "scan": ("mode",),
    }

    for section, fields in text_fields.items():
        section_data = rwa.get(section)
        if not isinstance(section_data, dict):
            continue

        for field in fields:
            value = section_data.get(field)
            if value is not None and not isinstance(value, str):
                errors.append(
                    f"{section}.{field} musi być tekstem lub None"
                )

    scan = rwa.get("scan")
    if isinstance(scan, dict):
        integer_fields = (
            "block_size_bytes",
            "device_bytes",
            "samples_total",
            "scanned_bytes",
        )

        for field in integer_fields:
            value = scan.get(field)
            if value is None:
                continue

            if (
                not isinstance(value, int)
                or isinstance(value, bool)
                or value < 0
            ):
                errors.append(
                    f"scan.{field} musi być nieujemną liczbą "
                    "całkowitą lub None"
                )

        value = scan.get("duration_seconds")
        if value is not None and (
            isinstance(value, bool)
            or not isinstance(value, (int, float))
            or value < 0
            or (isinstance(value, float) and not math.isfinite(value))
        ):
            errors.append(
                "scan.duration_seconds musi być nieujemną, "
                "skończoną liczbą lub None"
            )

        for field in ("counts", "throughput_mbs", "latency_ms"):
            value = scan.get(field)
            if value is not None and not isinstance(value, dict):
                errors.append(
                    f"scan.{field} musi być słownikiem lub None"
                )

    measurements = rwa.get("measurements")
    if isinstance(measurements, dict):
        for key in REQUIRED_MEASUREMENTS:
            if key not in measurements:
                errors.append(f"Brak wymaganej sekcji measurements.{key}")

        for key in ("samples", "errors"):
            value = measurements.get(key)
            if value is not None and not isinstance(value, list):
                errors.append(f"measurements.{key} musi być listą")
            elif isinstance(value, list):
                for i, item in enumerate(value):
                    if not isinstance(item, dict):
                        errors.append(
                            f"measurements.{key}[{i}] musi być słownikiem"
                        )
                        continue

                    if key == "samples":
                        integer_fields = (
                            "index",
                            "lba_start",
                            "lba_count",
                            "offset_bytes",
                            "length_bytes",
                        )
                        numeric_fields = (
                            "latency_ms",
                            "throughput_mbs",
                        )

                        for field in integer_fields:
                            if field not in item or item[field] is None:
                                continue

                            field_value = item[field]
                            if (
                                not isinstance(field_value, int)
                                or isinstance(field_value, bool)
                                or field_value < 0
                            ):
                                errors.append(
                                    f"measurements.samples[{i}].{field} "
                                    "musi być nieujemną liczbą całkowitą lub None"
                                )

                        for field in numeric_fields:
                            if field not in item or item[field] is None:
                                continue

                            field_value = item[field]
                            if (
                                isinstance(field_value, bool)
                                or not isinstance(field_value, (int, float))
                                or not math.isfinite(field_value)
                                or field_value < 0
                            ):
                                errors.append(
                                    f"measurements.samples[{i}].{field} "
                                    "musi być nieujemną, skończoną liczbą lub None"
                                )

                        if "status" in item:
                            status = item["status"]
                            if not isinstance(status, str) or not status.strip():
                                errors.append(
                                    f"measurements.samples[{i}].status "
                                    "musi być niepustym tekstem"
                                )

                    elif key == "errors":
                        required_text_fields = ("id", "source", "category")

                        for field in required_text_fields:
                            field_value = item.get(field)
                            if (
                                not isinstance(field_value, str)
                                or not field_value.strip()
                            ):
                                errors.append(
                                    f"measurements.errors[{i}].{field} "
                                    "musi być niepustym tekstem"
                                )

                        category = item.get("category")
                        if (
                            isinstance(category, str)
                            and category not in ERROR_CATEGORIES
                        ):
                            errors.append(
                                f"measurements.errors[{i}].category "
                                "ma nieznaną wartość"
                            )

                        for field in ("lba_start", "lba_count"):
                            if field not in item or item[field] is None:
                                continue

                            field_value = item[field]
                            if (
                                not isinstance(field_value, int)
                                or isinstance(field_value, bool)
                                or field_value < 0
                            ):
                                errors.append(
                                    f"measurements.errors[{i}].{field} "
                                    "musi być nieujemną liczbą całkowitą lub None"
                                )

        smart = measurements.get("smart")
        if not isinstance(smart, dict):
            errors.append("measurements.smart musi być słownikiem")
        else:
            smart_fields = (
                "status", "captured_at", "source",
                "raw", "parsed", "parser_version",
            )
            for field in smart_fields:
                if field not in smart:
                    errors.append(
                        f"Brak wymaganego pola measurements.smart.{field}"
                    )

            for field in ("status", "source"):
                if field in smart:
                    value = smart[field]
                    if not isinstance(value, str) or not value.strip():
                        errors.append(
                            f"measurements.smart.{field} musi być "
                            "niepustym tekstem"
                        )

            for field in ("captured_at", "parser_version"):
                if field in smart:
                    value = smart[field]
                    if value is not None and not isinstance(value, str):
                        errors.append(
                            f"measurements.smart.{field} musi być "
                            "tekstem lub None"
                        )

            if "raw" in smart:
                value = smart["raw"]
                if value is not None and not isinstance(value, dict):
                    errors.append(
                        "measurements.smart.raw musi być słownikiem lub None"
                    )

            if "parsed" in smart and not isinstance(smart["parsed"], dict):
                errors.append("measurements.smart.parsed musi być słownikiem")

        data_quality = measurements.get("data_quality")
        if not isinstance(data_quality, dict):
            errors.append(
                "measurements.data_quality musi być słownikiem"
            )
        else:
            allowed_origins = {
                "measured",
                "reported",
                "derived",
                "estimated",
                "legacy_unverified",
                "unknown",
            }
            allowed_availability = {
                "available",
                "not_available",
                "not_collected",
                "unknown",
                "invalid_data",
            }
            dimensions = ("samples", "smart", "errors", "visual")

            for dimension in dimensions:
                item = data_quality.get(dimension)

                if not isinstance(item, dict):
                    errors.append(
                        f"measurements.data_quality.{dimension} "
                        "musi być słownikiem"
                    )
                    continue

                origin = item.get("origin")
                if (
                    not isinstance(origin, str)
                    or origin not in allowed_origins
                ):
                    errors.append(
                        f"measurements.data_quality.{dimension}.origin "
                        "ma nieznaną wartość"
                    )

                availability = item.get("availability")
                if (
                    not isinstance(availability, str)
                    or availability not in allowed_availability
                ):
                    errors.append(
                        f"measurements.data_quality.{dimension}.availability "
                        "ma nieznaną wartość"
                    )

                for field in ("source", "method"):
                    value = item.get(field)
                    if value is not None and (
                        not isinstance(value, str) or not value.strip()
                    ):
                        errors.append(
                            f"measurements.data_quality.{dimension}.{field} "
                            "musi być niepustym tekstem lub None"
                        )

        visual = measurements.get("visual")
        if not isinstance(visual, dict):
            errors.append("measurements.visual musi być słownikiem")
        else:
            visual_fields = ("status", "buckets_expected", "buckets")
            for field in visual_fields:
                if field not in visual:
                    errors.append(
                        f"Brak wymaganego pola measurements.visual.{field}"
                    )

            if "status" in visual and not isinstance(visual["status"], str):
                errors.append("measurements.visual.status musi być tekstem")
            if (
                "buckets_expected" in visual
                and (
                    not isinstance(visual["buckets_expected"], int)
                    or isinstance(visual["buckets_expected"], bool)
                    or visual["buckets_expected"] < 0
                )
            ):
                errors.append(
                    "measurements.visual.buckets_expected musi być "
                    "nieujemną liczbą całkowitą"
                )
            if (
                "buckets" in visual
                and visual["buckets"] is not None
                and not isinstance(visual["buckets"], list)
            ):
                errors.append(
                    "measurements.visual.buckets musi być listą lub None"
                )

    spatial = rwa.get("spatial")
    if isinstance(spatial, dict):
        geometry = spatial.get("device_geometry")
        if not isinstance(geometry, dict):
            errors.append("spatial.device_geometry musi być słownikiem")
        else:
            geometry_fields = (
                "capacity_bytes",
                "logical_sector_size",
                "physical_sector_size",
                "total_lba_count",
            )
            for field in geometry_fields:
                if field not in geometry:
                    errors.append(
                        f"Brak wymaganego pola spatial.device_geometry.{field}"
                    )

            non_negative_fields = (
                "capacity_bytes",
                "total_lba_count",
            )
            positive_fields = (
                "logical_sector_size",
                "physical_sector_size",
            )

            for field in non_negative_fields:
                value = geometry.get(field)
                if value is None:
                    continue
                if (
                    not isinstance(value, int)
                    or isinstance(value, bool)
                    or value < 0
                ):
                    errors.append(
                        f"spatial.device_geometry.{field} musi być "
                        "nieujemną liczbą całkowitą lub None"
                    )

            for field in positive_fields:
                value = geometry.get(field)
                if value is None:
                    continue
                if (
                    not isinstance(value, int)
                    or isinstance(value, bool)
                    or value <= 0
                ):
                    errors.append(
                        f"spatial.device_geometry.{field} musi być "
                        "dodatnią liczbą całkowitą lub None"
                    )

            capacity = geometry.get("capacity_bytes")
            logical_sector = geometry.get("logical_sector_size")
            total_lba = geometry.get("total_lba_count")

            geometry_values_valid = (
                isinstance(capacity, int)
                and not isinstance(capacity, bool)
                and capacity >= 0
                and isinstance(logical_sector, int)
                and not isinstance(logical_sector, bool)
                and logical_sector > 0
                and isinstance(total_lba, int)
                and not isinstance(total_lba, bool)
                and total_lba >= 0
            )

            if (
                geometry_values_valid
                and capacity != total_lba * logical_sector
            ):
                errors.append(
                    "spatial.device_geometry.capacity_bytes jest "
                    "niespójne z total_lba_count * logical_sector_size"
                )

        if "scan_coverage" not in spatial:
            errors.append("Brak wymaganej sekcji spatial.scan_coverage")
        elif not isinstance(spatial["scan_coverage"], dict):
            errors.append("spatial.scan_coverage musi być słownikiem")

        if "regions" not in spatial:
            errors.append("Brak wymaganej sekcji spatial.regions")
        elif not isinstance(spatial["regions"], list):
            errors.append("spatial.regions musi być listą")
        else:
            for i, region in enumerate(spatial["regions"]):
                if not isinstance(region, dict):
                    errors.append(
                        f"spatial.regions[{i}] musi być słownikiem"
                    )

        localization = spatial.get("localization")
        allowed_localizations = {
            "direct", "aggregated", "estimated", "unknown"
        }
        if (
            not isinstance(localization, str)
            or localization not in allowed_localizations
        ):
            errors.append(
                "spatial.localization musi mieć wartość: "
                "direct, aggregated, estimated lub unknown"
            )

    return errors


def rwa_v2_to_json(rwa: dict) -> str:
    """Serializuje rekord v2 bez utraty wartości null i zera."""
    errors = validate_rwa_v2(rwa)
    if errors:
        raise ValueError("; ".join(errors))
    return json.dumps(rwa, ensure_ascii=False, allow_nan=False)
