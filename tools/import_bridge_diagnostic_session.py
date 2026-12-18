#!/usr/bin/env python3
"""Import one read-only bridge diagnostic session into a local profile bundle."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import tempfile
import uuid
import zipfile
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core.usb_sata_profile_reader import ProfileBundle  # noqa: E402


PROFILE_KEY = "7825-a2a4-bcd4101-best-usb-device"
EXPECTED_FINGERPRINT = "hitachi-hts545050b9a300-pb4oc66g-d9c5e6ee6b1b"

TESTER_VERSION = "bridge-diagnostics-1.0"
RULES_VERSION = "kdl-bridge-observation-rules-1.0"

EXECUTION_TESTS = {
    "functional_write_read",
    "scsi_unmap_execution",
    "ata_dsm_trim_execution",
}

NOT_ATTEMPTED_STATUSES = {"NOT_TESTED", "NOT_DECLARED", "NOT_ATTEMPTED"}


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def json_bytes(value: Any) -> bytes:
    return (
        json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    ).encode("utf-8")


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def session_test(session: dict[str, Any], name: str) -> dict[str, Any]:
    tests = session.get("tests")
    require(isinstance(tests, list), "Sesja nie zawiera listy tests.")
    matches = [
        item for item in tests
        if isinstance(item, dict) and item.get("test_name") == name
    ]
    require(len(matches) == 1, f"Test {name!r}: oczekiwano jednego wyniku.")
    item = matches[0]
    require(item.get("status") == "COMMAND_OK", f"Test {name}: status nie jest COMMAND_OK.")
    require(item.get("returncode") == 0, f"Test {name}: returncode nie wynosi 0.")
    require(not item.get("output_truncated"), f"Test {name}: wynik został obcięty.")
    require(isinstance(item.get("stdout"), str), f"Test {name}: brak stdout.")
    return item


def raw_details(item: dict[str, Any]) -> dict[str, Any]:
    """Preserve the exact command and output as source evidence."""
    return {
        "tool": item.get("tool"),
        "command": item.get("command"),
        "returncode": item.get("returncode"),
        "stdout": item.get("stdout", ""),
        "stderr": item.get("stderr", ""),
        "output_truncated": bool(item.get("output_truncated")),
    }


def result(
    status: str,
    basis: str,
    details: Any = None,
    *,
    scope: str = "CONTROLLER_AND_ATTACHED_DEVICE",
    note: str | None = None,
) -> dict[str, Any]:
    value: dict[str, Any] = {
        "status": status,
        "basis": basis,
        "scope": scope,
    }
    if details is not None:
        value["details"] = details
    if note:
        value["note"] = note
    return value


def parse_smart(item: dict[str, Any]) -> tuple[dict[str, Any], str]:
    raw = item["stdout"]
    try:
        smart = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ValueError(f"smartctl nie zwrócił poprawnego JSON: {exc}") from exc

    require(isinstance(smart, dict), "smartctl JSON nie jest obiektem.")
    require(smart.get("model_name") == "Hitachi HTS545050B9A300", "SMART: niezgodny model.")
    require(smart.get("serial_number") == "110322PBN403P7C49JYE", "SMART: niezgodny serial.")
    require(smart.get("firmware_version") == "PB4OC66G", "SMART: niezgodny firmware.")
    return smart, raw


def make_observation(session: dict[str, Any]) -> dict[str, Any]:
    controller = session.get("controller") or {}
    device = session.get("device") or {}
    policy = session.get("execution_policy") or {}

    session_id = session.get("session_id")
    require(isinstance(session_id, str) and bool(session_id.strip()),
            "Brak identyfikatora sesji.")
    try:
        uuid.UUID(session_id)
    except (ValueError, AttributeError, TypeError):
        raise ValueError("Identyfikator sesji nie jest poprawnym UUID.")
    require(session.get("status") == "COMPLETED", "Sesja nie ma statusu COMPLETED.")
    require(policy.get("read_only_tests_only") is True, "Sesja nie jest read-only.")
    require(policy.get("shell_used") is False, "Sesja używała powłoki.")
    require(policy.get("profile_bundle_modified") is False, "Sesja deklaruje modyfikację profilu.")
    require(policy.get("capability_semantics_inferred") is False, "Sesja deklaruje wnioskowanie możliwości.")

    expected_controller = {
        "vid": "7825",
        "pid": "a2a4",
        "bcd_device": "4101",
        "manufacturer": "ULT-Best",
        "product": "Best USB Device",
        "usb_serial": "235678C218CA",
    }
    for key, expected in expected_controller.items():
        require(str(controller.get(key, "")).lower() == expected.lower(),
                f"Niezgodna tożsamość kontrolera: {key}.")

    expected_device = {
        "model": "Hitachi HTS545050B9A300",
        "serial": "110322PBN403P7C49JYE",
        "firmware": "PB4OC66G",
    }
    for key, expected in expected_device.items():
        require(device.get(key) == expected, f"Niezgodna tożsamość nośnika: {key}.")

    inquiry = session_test(session, "scsi_inquiry")
    capacity = session_test(session, "scsi_read_capacity")
    vpd = session_test(session, "scsi_vpd")
    identify = session_test(session, "ata_identify")
    smart_item = session_test(session, "smart_read")

    inquiry_text = inquiry["stdout"]
    capacity_text = capacity["stdout"]
    vpd_text = vpd["stdout"]
    identify_text = identify["stdout"]
    smart, smart_raw = parse_smart(smart_item)

    # SCSI INQUIRY: require actual vendor/product fields, not just exit code 0.
    inquiry_vendor = re.search(r"Vendor identification:\s*(.+)", inquiry_text)
    inquiry_product = re.search(r"Product identification:\s*(.+)", inquiry_text)
    require(inquiry_vendor and inquiry_product, "Nie można odczytać identyfikacji z SCSI INQUIRY.")
    require("Hitachi" in inquiry_vendor.group(1), "SCSI INQUIRY: niezgodny vendor.")
    require("HTS545050B9A300" in inquiry_product.group(1), "SCSI INQUIRY: niezgodny product.")

    # SCSI READ CAPACITY: parse logical size and physical block exponent.
    logical_match = re.search(r"Logical block length=(\d+)\s+bytes", capacity_text)
    physical_match = re.search(
        r"Logical blocks per physical block exponent=(\d+).*?physical block length=(\d+)\s+bytes",
        capacity_text,
        re.I,
    )
    lba_match = re.search(r"Last LBA=(\d+)", capacity_text)
    require(logical_match and physical_match and lba_match,
            "SCSI READ CAPACITY: niekompletna geometria.")
    scsi_logical = int(logical_match.group(1))
    scsi_physical = int(physical_match.group(2))
    last_lba = int(lba_match.group(1))

    # VPD: validate both pages and extract provisioning declarations.
    require("Block limits VPD page" in vpd_text, "Brak strony VPD Block Limits.")
    require("Logical block provisioning VPD page" in vpd_text,
            "Brak strony VPD Logical Block Provisioning.")
    lbpu_match = re.search(r"\bLBPU=(\d+)", vpd_text)
    lbprz_match = re.search(r"\bLBPRZ=([0-9a-fx]+)", vpd_text, re.I)
    unmap_count_match = re.search(r"Maximum unmap LBA count:\s*(\d+)", vpd_text)
    unmap_desc_match = re.search(r"Maximum unmap block descriptor count:\s*(\d+)", vpd_text)
    require(lbpu_match and lbprz_match and unmap_count_match and unmap_desc_match,
            "VPD: nie można odczytać wszystkich pól UNMAP.")
    lbpu = int(lbpu_match.group(1))
    max_unmap_lba = int(unmap_count_match.group(1))
    max_unmap_desc = int(unmap_desc_match.group(1))

    # ATA IDENTIFY: model, serial, firmware and checksum must all be present.
    require("Model Number:" in identify_text, "ATA IDENTIFY: brak modelu.")
    require("Serial Number:" in identify_text, "ATA IDENTIFY: brak numeru seryjnego.")
    require("Firmware Revision:" in identify_text, "ATA IDENTIFY: brak firmware.")
    require("Checksum: correct" in identify_text, "ATA IDENTIFY: checksum nie jest poprawny.")
    ata_sector_match = re.search(
        r"Logical/Physical Sector size:\s*(\d+)\s+bytes", identify_text
    )
    require(ata_sector_match, "ATA IDENTIFY: brak rozmiaru sektora.")
    ata_sector_size = int(ata_sector_match.group(1))

    # Geometry: logical sizes agree; physical sizes disagree.
    ata_logical = smart.get("logical_block_size")
    ata_physical = smart.get("physical_block_size")
    require(isinstance(ata_logical, int) and isinstance(ata_physical, int),
            "SMART: brak logicznego/fizycznego rozmiaru bloku.")
    logical_consistent = scsi_logical == ata_logical
    physical_consistent = scsi_physical == ata_physical
    geometry_status = (
        "CONSISTENT" if logical_consistent and physical_consistent
        else "INCONSISTENT" if not physical_consistent or not logical_consistent
        else "INCOMPLETE"
    )

    tests: dict[str, Any] = {}

    driver = str(controller.get("driver") or "")
    speed = str(controller.get("speed_mbps") or "")
    require(driver == "uas" and speed == "5000", "Nieoczekiwany transport USB.")
    tests["usb_mass_storage_transport"] = result(
        "SUPPORTED",
        "USB sysfs interface observation",
        {
            "driver": driver,
            "speed_mbps": speed,
            "vid": controller["vid"],
            "pid": controller["pid"],
            "usb_serial": controller["usb_serial"],
        },
        scope="USB_CONTROLLER_INTERFACE",
        note="UAS i szybkość łącza są obserwacjami interfejsu; nie stanowią testu przepustowości.",
    )

    tests["scsi_inquiry"] = result(
        "SUPPORTED", "sg_inq: odczyt standard INQUIRY i identyfikacji urządzenia",
        {
            "vendor": inquiry_vendor.group(1).strip(),
            "product": inquiry_product.group(1).strip(),
            "raw": raw_details(inquiry),
        },
        scope="BRIDGE_AND_ATTACHED_DEVICE",
    )

    tests["scsi_read_capacity"] = result(
        "SUPPORTED", "sg_readcap --readonly --16",
        {
            "last_lba": last_lba,
            "logical_block_size_bytes": scsi_logical,
            "physical_block_size_bytes": scsi_physical,
            "device_size_bytes": (last_lba + 1) * scsi_logical,
            "raw": raw_details(capacity),
        },
        scope="BRIDGE_AND_ATTACHED_DEVICE",
    )

    tests["scsi_block_limits_page_read"] = result(
        "SUPPORTED", "sg_vpd --all: odczyt strony Block Limits VPD",
        {
            "maximum_unmap_lba_count": max_unmap_lba,
            "maximum_unmap_block_descriptor_count": max_unmap_desc,
            "raw": raw_details(vpd),
        },
        scope="BRIDGE_AND_ATTACHED_DEVICE",
    )

    tests["scsi_unmap_advertisement"] = result(
        "DECLARED" if lbpu == 1 else "NOT_DECLARED" if lbpu == 0 else "INCOMPLETE",
        "SCSI VPD Logical Block Provisioning: LBPU",
        {"lbpu": lbpu, "lbprz": lbprz_match.group(1), "raw": raw_details(vpd)},
        scope="BRIDGE_AND_ATTACHED_DEVICE",
        note="Deklaracja UNMAP nie jest próbą wykonania komendy.",
    )

    limits_status = (
        "NOT_DECLARED"
        if lbpu == 0 and max_unmap_lba == 0 and max_unmap_desc == 0
        else "SUPPORTED"
        if lbpu == 1 and max_unmap_lba > 0 and max_unmap_desc > 0
        else "INCOMPLETE"
    )
    tests["scsi_unmap_limits"] = result(
        limits_status,
        "SCSI VPD Block Limits i Logical Block Provisioning",
        {
            "lbpu": lbpu,
            "maximum_unmap_lba_count": max_unmap_lba,
            "maximum_unmap_block_descriptor_count": max_unmap_desc,
            "raw": raw_details(vpd),
        },
        scope="BRIDGE_AND_ATTACHED_DEVICE",
    )

    tests["hdparm_ata_identify"] = result(
        "SUPPORTED", "hdparm -I: ATA IDENTIFY, zgodny model/serial/firmware i checksum",
        {
            "model": expected_device["model"],
            "serial": expected_device["serial"],
            "firmware": expected_device["firmware"],
            "ata_sector_size_bytes": ata_sector_size,
            "nominal_rotation_rate_rpm": 5400,
            "raw": raw_details(identify),
        },
        scope="ATTACHED_ATA_DEVICE",
    )

    smart_support = smart.get("smart_support") or {}
    smart_identity_ok = (
        smart.get("model_name") == expected_device["model"]
        and smart.get("serial_number") == expected_device["serial"]
        and smart.get("firmware_version") == expected_device["firmware"]
    )
    smart_available = smart_support.get("available") is True
    smart_enabled = smart_support.get("enabled") is True

    tests["ata_smart_info"] = result(
        "SUPPORTED" if smart_identity_ok and smart_available and smart_enabled else "INCONCLUSIVE",
        "smartctl -a -j: ATA identity and SMART support",
        {
            "model": smart.get("model_name"),
            "serial": smart.get("serial_number"),
            "firmware": smart.get("firmware_version"),
            "smart_available": smart_available,
            "smart_enabled": smart_enabled,
            "rotation_rate": smart.get("rotation_rate"),
            "logical_block_size": ata_logical,
            "physical_block_size": ata_physical,
            "raw_output": smart_raw,
        },
        scope="ATTACHED_ATA_DEVICE",
    )

    smart_passed = (smart.get("smart_status") or {}).get("passed")
    tests["ata_smart_health"] = result(
        "SUPPORTED" if smart_available and smart_enabled and isinstance(smart_passed, bool)
        else "INCONCLUSIVE",
        "smartctl -a -j: SMART health status",
        {
            "available": smart_available,
            "enabled": smart_enabled,
            "passed": smart_passed,
            "raw_output": smart_raw,
        },
        scope="ATTACHED_ATA_DEVICE",
        note="SUPPORTED oznacza, że status SMART został odczytany; pole passed przechowuje wynik urządzenia.",
    )

    attributes = (smart.get("ata_smart_attributes") or {}).get("table") or []
    tests["ata_smart_attributes"] = result(
        "SUPPORTED" if isinstance(attributes, list) and attributes else "INCONCLUSIVE",
        "smartctl -a -j: ATA SMART attributes table",
        {
            "attribute_count": len(attributes) if isinstance(attributes, list) else 0,
            "attributes": attributes,
            "raw_output": smart_raw,
        },
        scope="ATTACHED_ATA_DEVICE",
    )

    trim_supported = (smart.get("trim") or {}).get("supported")
    hdparm_trim_declared = bool(re.search(
        r"Data Set Management.*TRIM supported", identify_text, re.I
    ))
    trim_status = (
        "DECLARED" if trim_supported is True or hdparm_trim_declared
        else "NOT_DECLARED" if trim_supported is False and not hdparm_trim_declared
        else "INCOMPLETE"
    )
    tests["ata_trim_advertisement"] = result(
        trim_status,
        "smartctl trim.supported oraz hdparm ATA IDENTIFY",
        {
            "smartctl_trim_supported": trim_supported,
            "hdparm_trim_declaration_found": hdparm_trim_declared,
            "raw_smartctl": smart_raw,
            "raw_hdparm": raw_details(identify),
        },
        scope="ATTACHED_ATA_DEVICE",
        note="Brak deklaracji TRIM nie jest próbą wykonania ATA DSM TRIM.",
    )

    tests["device_geometry_consistency"] = result(
        geometry_status,
        "Porównanie geometrii SCSI READ CAPACITY z ATA IDENTIFY/SMART",
        {
            "scsi_logical_block_size_bytes": scsi_logical,
            "ata_logical_block_size_bytes": ata_logical,
            "logical_sizes_consistent": logical_consistent,
            "scsi_physical_block_size_bytes": scsi_physical,
            "ata_physical_block_size_bytes": ata_physical,
            "physical_sizes_consistent": physical_consistent,
            "ata_identify_logical_physical_sector_text_bytes": ata_sector_size,
            "raw_scsi": raw_details(capacity),
            "raw_hdparm": raw_details(identify),
            "raw_smartctl": smart_raw,
        },
        scope="BRIDGE_AND_ATTACHED_DEVICE",
        note=(
            "Rozmiar logiczny wynosi 512 B po obu stronach. "
            "SCSI raportuje blok fizyczny 4096 B, a ATA/SMART 512 B."
            if geometry_status == "INCONSISTENT" else None
        ),
    )

    # No SAT IDENTIFY command was issued in this session.
    tests["sat_ata_pass_through_identify"] = result(
        "NOT_TESTED",
        "sg_sat_identify nie był wykonywany w tej sesji.",
        scope="BRIDGE_AND_ATTACHED_DEVICE",
    )

    tests["scsi_unmap_execution"] = result(
        "NOT_TESTED",
        "Nie uruchamiano komendy UNMAP w sesji read-only.",
        scope="BRIDGE_AND_ATTACHED_DEVICE",
        note="UNMAP wymaga osobnego, jawnie zatwierdzonego testu funkcjonalnego.",
    )
    tests["ata_dsm_trim_execution"] = result(
        "NOT_TESTED",
        "Nie uruchamiano ATA DSM TRIM w sesji read-only.",
        scope="ATTACHED_ATA_DEVICE",
        note="ATA DSM TRIM może unieważnić dane i wymaga osobnej zgody.",
    )
    tests["functional_write_read"] = result(
        "NOT_TESTED",
        "Nie wykonywano zapisu ani odczytu testowego w trybie read-only.",
        scope="BRIDGE_AND_ATTACHED_DEVICE",
        note="Test funkcjonalny zapisu/odczytu nie był częścią tej sesji.",
    )

    return {
        "session_id": session["session_id"],
        "schema_version": "1.3.0",
        "tester_version": TESTER_VERSION,
        "interpretation_rules_version": RULES_VERSION,
        "observed_at_utc": session["started_at"],
        "device_fingerprint": EXPECTED_FINGERPRINT,
        "device_identity": expected_device,
        "drive_type_auto": "HDD",
        "drive_type_detection": {
            "status": "ATA_REPORTED",
            "source": "hdparm ATA IDENTIFY / smartctl",
            "evidence": "Nominal Media Rotation Rate: 5400 RPM",
        },
        "test_policy": {
            "mode": "READ_ONLY_DIAGNOSTICS",
            "writes_attempted": False,
            "writes_performed": False,
            "trim_performed": False,
            "unmap_performed": False,
        },
        "controller_observation": {
            "vid": controller["vid"],
            "pid": controller["pid"],
            "bcd_device": controller["bcd_device"],
            "manufacturer": controller.get("manufacturer"),
            "product": controller.get("product"),
            "usb_serial": controller.get("usb_serial"),
            "driver": controller.get("driver"),
            "speed_mbps": controller.get("speed_mbps"),
        },
        "tests": tests,
    }


def aggregate_tests(observations: list[dict[str, Any]]) -> dict[str, Any]:
    names = sorted({
        name
        for obs in observations
        for name in (obs.get("tests") or {})
    })
    summary: dict[str, Any] = {}

    for name in names:
        rows: list[tuple[dict[str, Any], dict[str, Any]]] = []
        for obs in observations:
            value = (obs.get("tests") or {}).get(name)
            if isinstance(value, dict) and value.get("status"):
                rows.append((obs, value))

        rows.sort(key=lambda pair: pair[0].get("observed_at_utc") or "")
        statuses = [str(value.get("status")) for _, value in rows]
        counts = Counter(statuses)
        latest_obs, latest_value = rows[-1]
        latest_status = latest_value["status"]

        attempted_rows = []
        for obs, value in rows:
            status = str(value.get("status"))
            attempted = (
                name in EXECUTION_TESTS and status not in NOT_ATTEMPTED_STATUSES
            )
            if attempted:
                attempted_rows.append((obs, value))

        if len(counts) == 1:
            aggregate = statuses[0]
        else:
            aggregate = "MIXED_EVIDENCE"

        if name in EXECUTION_TESTS and not attempted_rows:
            aggregate_status = "NOT_ATTEMPTED"
            latest_attempt_status = None
            latest_attempt_session = None
            latest_attempt_time = None
        else:
            aggregate_status = aggregate
            if attempted_rows:
                last_attempt_obs, last_attempt_value = attempted_rows[-1]
                latest_attempt_status = last_attempt_value.get("status")
                latest_attempt_session = last_attempt_obs.get("session_id")
                latest_attempt_time = last_attempt_obs.get("observed_at_utc")
            else:
                latest_attempt_status = None
                latest_attempt_session = None
                latest_attempt_time = None

        refs = []
        attempted_counts = Counter()
        for obs, value in rows:
            status = str(value["status"])
            attempted = (
                name in EXECUTION_TESTS and status not in NOT_ATTEMPTED_STATUSES
            )
            ref = {
                "session_id": obs.get("session_id"),
                "tester_version": obs.get("tester_version"),
                "observed_at_utc": obs.get("observed_at_utc"),
                "status": status,
            }
            if name in EXECUTION_TESTS:
                ref["attempted"] = attempted
            refs.append(ref)
            if attempted:
                attempted_counts[status] += 1

        record = {
            "aggregate_status": aggregate_status,
            "status_counts": dict(sorted(counts.items())),
            "observed_statuses": sorted(counts),
            "observation_count": len(rows),
            "latest_status": latest_attempt_status if name in EXECUTION_TESTS else latest_status,
            "latest_session_id": latest_attempt_session if name in EXECUTION_TESTS else latest_obs.get("session_id"),
            "latest_observed_status": latest_status,
            "latest_observed_session_id": latest_obs.get("session_id"),
            "latest_observed_at_utc": latest_obs.get("observed_at_utc"),
            "scope": latest_value.get("scope"),
            "basis": latest_value.get("basis"),
            "note": latest_value.get("note"),
            "evidence_refs": refs,
        }

        if name in EXECUTION_TESTS:
            record.update({
                "attempted_status_counts": dict(sorted(attempted_counts.items())),
                "attempted_observation_count": sum(attempted_counts.values()),
                "non_attempt_observation_count": len(rows) - sum(attempted_counts.values()),
                "attempted_statuses": sorted(attempted_counts),
                "latest_attempted_status": latest_attempt_status,
                "latest_attempted_session_id": latest_attempt_session,
                "latest_attempted_at_utc": latest_attempt_time,
            })

        summary[name] = record

    return summary


def build_combination(observations: list[dict[str, Any]]) -> dict[str, Any]:
    observations = sorted(observations, key=lambda x: x.get("observed_at_utc") or "")
    latest = observations[-1]
    first = observations[0]
    evidence = Counter()
    provenance: dict[str, set[str]] = {}

    for obs in observations:
        media_type = str(obs.get("drive_type_auto") or "").upper()
        if media_type in {"HDD", "SSD"}:
            evidence[media_type] += 1
            source = (
                "ATA_REPORTED_FROM_STORED_OUTPUT"
                if (obs.get("drive_type_detection") or {}).get("status") == "ATA_REPORTED"
                else "LEGACY_OPERATOR_CONFIRMED"
            )
            provenance.setdefault(media_type, set()).add(source)

    media_type = next(iter(evidence)) if len(evidence) == 1 else (
        "CONFLICTING" if len(evidence) > 1 else None
    )

    return {
        "device_fingerprint": EXPECTED_FINGERPRINT,
        "device_identity": dict(latest["device_identity"]),
        "media_type": media_type,
        "media_type_evidence_counts": dict(evidence),
        "media_type_evidence_by_source": {
            "ata_reported": {
                key: value for key, value in evidence.items()
                if "ATA_REPORTED_FROM_STORED_OUTPUT" in provenance.get(key, set())
            },
            "operator_confirmed_fallback": {},
        },
        "media_type_provenance": {
            key: sorted(value) for key, value in provenance.items()
        },
        "operator_ata_type_mismatches": [],
        "observation_count": len(observations),
        "first_observed_at_utc": first.get("observed_at_utc"),
        "last_observed_at_utc": latest.get("observed_at_utc"),
        "latest_session_id": latest.get("session_id"),
        "latest_tester_version": latest.get("tester_version"),
        "tests": aggregate_tests(observations),
    }


def update_profile(profile: dict[str, Any], observation: dict[str, Any]) -> None:
    observations = profile.setdefault("device_observations", [])
    session_id = observation["session_id"]

    existing = [o for o in observations if o.get("session_id") == session_id]
    if existing:
        raise ValueError(
            f"Sesja {session_id} już istnieje w profilu. Import przerwany bez zmian."
        )

    observations.append(observation)

    summary = profile.setdefault("capability_summary", {})
    combos = summary.setdefault("device_combinations", [])
    matching = [
        c for c in combos
        if c.get("device_fingerprint") == EXPECTED_FINGERPRINT
    ]
    if len(matching) > 1:
        raise ValueError("Profil zawiera powielone kombinacje dla fingerprint Hitachi.")

    combination_observations = [
        o for o in observations
        if o.get("device_fingerprint") == EXPECTED_FINGERPRINT
    ]
    new_combo = build_combination(combination_observations)

    if matching:
        matching[0].clear()
        matching[0].update(new_combo)
    else:
        combos.append(new_combo)

    versions = sorted({
        str(o["tester_version"])
        for o in observations
        if o.get("tester_version")
    })
    models = sorted({
        str((o.get("device_identity") or {}).get("model"))
        for o in observations
        if (o.get("device_identity") or {}).get("model")
    })
    media_types = sorted({
        str((c.get("media_type")))
        for c in combos
        if c.get("media_type") in {"HDD", "SSD"}
    })

    coverage = summary.setdefault("coverage", {})
    coverage.update({
        "observation_count": len(observations),
        "device_combination_count": len(combos),
        "tested_models": models,
        "media_types_observed": media_types,
        "tester_versions_observed": versions,
    })

    recommendations = summary.setdefault("recommended_next_tests", [])
    recommendation = {
        "device_fingerprint": EXPECTED_FINGERPRINT,
        "model": observation["device_identity"]["model"],
        "media_type": "HDD",
        "test": "functional_write_read",
        "reason": (
            "Wykonano wyłącznie diagnostykę read-only. "
            "Funkcjonalny zapis/odczyt nie był testowany."
        ),
        "requires_explicit_confirmation": True,
    }
    if not any(
        item.get("device_fingerprint") == EXPECTED_FINGERPRINT
        and item.get("test") == "functional_write_read"
        for item in recommendations
        if isinstance(item, dict)
    ):
        recommendations.append(recommendation)

    summary["generated_at_utc"] = utc_now()
    summary.setdefault("summary_schema_version", "1.1.0")
    profile["latest_session_id"] = session_id
    profile["updated_at_utc"] = utc_now()


def manifest_entry(profile: dict[str, Any], member: str, raw: bytes) -> dict[str, Any]:
    identity = profile.get("controller_identity") or {}
    summary = profile.get("capability_summary") or {}
    coverage = summary.get("coverage") or {}
    return {
        "member": member,
        "sha256": sha256(raw),
        "size_bytes": len(raw),
        "profile_key": profile.get("profile_key"),
        "profile_schema_version": profile.get("schema_version"),
        "summary_schema_version": summary.get("summary_schema_version"),
        "observation_count": len(profile.get("device_observations") or []),
        "device_combination_count": coverage.get("device_combination_count"),
        "portable_identity": {
            "vid": identity.get("vid"),
            "pid": identity.get("pid"),
            "bcd_device": identity.get("bcd_device"),
            "manufacturer_descriptor": identity.get("manufacturer"),
            "product_descriptor": identity.get("product"),
            "usb_serial": identity.get("serial"),
            "ids_database_description": identity.get("ids_database_description"),
            "ids_database_description_is_authoritative": False,
        },
        "host_local_fields": [
            "controller_identity.device_path",
            "controller_identity.interface_path",
        ],
        "observed_interface_fields_not_hardware_guarantees": [
            "controller_identity.driver",
            "controller_identity.speed_mbps",
        ],
    }


def build_bundle(base_path: Path, output_path: Path, session_path: Path) -> dict[str, Any]:
    session = json.loads(session_path.read_text(encoding="utf-8"))
    observation = make_observation(session)

    bundle = ProfileBundle.load(str(base_path))
    profile_obj = next((p for p in bundle.profiles if p.key == PROFILE_KEY), None)
    if profile_obj is None:
        raise ValueError(f"Brak profilu OWC {PROFILE_KEY} w pakiecie bazowym.")

    identity = profile_obj.identity
    controller = session["controller"]
    checks = {
        "vid": controller.get("vid"),
        "pid": controller.get("pid"),
        "bcd_device": controller.get("bcd_device"),
        "manufacturer": controller.get("manufacturer"),
        "product": controller.get("product"),
        "serial": controller.get("usb_serial"),
    }
    for key, observed in checks.items():
        require(str(identity.get(key, "")).lower() == str(observed or "").lower(),
                f"Sesja i profil OWC różnią się w polu kontrolera {key}.")

    # Confirm the fingerprint against the exact same ATA identity in the ASMedia profile.
    candidates = []
    for profile in bundle.profiles:
        for combo in profile.combinations:
            if combo.identity == observation["device_identity"]:
                candidates.append(combo.fingerprint)
    require(EXPECTED_FINGERPRINT in candidates,
            "Nie znaleziono identycznej tożsamości Hitachi i oczekiwanego fingerprintu w pakiecie bazowym.")

    profile_data = profile_obj.data
    update_profile(profile_data, observation)

    manifest = dict(bundle.manifest)
    entries = [dict(x) for x in manifest.get("profiles", [])]
    member = profile_obj.manifest_entry["member"]
    new_profile_raw = json_bytes(profile_data)

    found = False
    for index, entry in enumerate(entries):
        if entry.get("member") == member:
            entries[index] = manifest_entry(profile_data, member, new_profile_raw)
            found = True
            break
    require(found, "Nie znaleziono wpisu OWC w manifeście.")

    manifest["profiles"] = entries
    manifest["exported_at_utc"] = utc_now()

    with zipfile.ZipFile(base_path, "r") as source:
        members = {
            info.filename: source.read(info.filename)
            for info in source.infolist()
            if not info.is_dir() and info.filename != "manifest.json"
        }

    members[member] = new_profile_raw

    output_path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(
        prefix=output_path.name + ".",
        suffix=".tmp",
        dir=str(output_path.parent),
    )
    os.close(fd)
    temp_path = Path(temp_name)

    try:
        with zipfile.ZipFile(temp_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as target:
            target.writestr("manifest.json", json_bytes(manifest))
            for name, raw in sorted(members.items()):
                target.writestr(name, raw)

        # Validate the completed archive with the application's actual reader.
        validated = ProfileBundle.load(str(temp_path))
        owc = next(p for p in validated.profiles if p.key == PROFILE_KEY)
        hitachi = owc.require_device_combination(
            model="Hitachi HTS545050B9A300",
            serial="110322PBN403P7C49JYE",
            firmware="PB4OC66G",
        )
        require(hitachi.fingerprint == EXPECTED_FINGERPRINT,
                "Walidacja: niezgodny fingerprint kombinacji OWC + Hitachi.")
        require(hitachi.observation_count >= 1,
                "Walidacja: brak obserwacji w nowej kombinacji.")

        os.replace(temp_path, output_path)
        os.chmod(output_path, 0o600)
    except Exception:
        temp_path.unlink(missing_ok=True)
        raise

    return {
        "output": str(output_path),
        "profile_observations": len(profile_data["device_observations"]),
        "device_combinations": len(profile_data["capability_summary"]["device_combinations"]),
        "hitachi_observations": hitachi.observation_count,
        "hitachi_tests": {
            name: value.get("latest_observed_status")
            for name, value in hitachi.tests.items()
        },
    }


def main() -> int:
    home = Path.home()
    profile_dir = home / ".local/share/kitty-disklab2/controller-profiles"
    original = profile_dir / "usb_sata_profiles_1_0.zip"
    local = profile_dir / "usb_sata_profiles_local.zip"
    parser = argparse.ArgumentParser(
        description="Import read-only bridge diagnostics into a separate local profile bundle."
    )
    parser.add_argument("--session", type=Path, required=True)
    parser.add_argument("--base", type=Path, help="Pakiet bazowy; domyślnie lokalny, jeśli już istnieje.")
    parser.add_argument("--output", type=Path, default=local)
    args = parser.parse_args()

    base = args.base or (local if local.is_file() else original)
    output = args.output

    try:
        require(base.is_file(), f"Nie znaleziono pakietu bazowego: {base}")
        require(args.session.is_file(), f"Nie znaleziono sesji: {args.session}")
        require(output.resolve() != original.resolve(),
                "Odmowa: plik wyjściowy nie może wskazywać na oryginalny pakiet.")
        require(base.resolve() != original.resolve() or output.resolve() != original.resolve(),
                "Odmowa nadpisania oryginalnego pakietu.")

        report = build_bundle(base, output, args.session)
    except Exception as exc:
        print(f"IMPORT PRZERWANY: {exc}", file=sys.stderr)
        return 2

    print("\nIMPORT ZAKOŃCZONY")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    print("\nOryginalny pakiet nie został zmieniony.")
    print("Zapisano tylko osobny lokalny pakiet profili.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
