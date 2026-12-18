#!/usr/bin/env python3
"""Read-only Bridge Profile Service for Kitty-DiskLab2.

This service resolves a live USB bridge + attached drive against a validated
USB-SATA Controller Profile Bundle. It reads sysfs only; it never invokes
hardware commands, writes block devices, or changes profile data.

The matched context can be attached to RWA v2 under device.bridge_profile.
"""
from __future__ import annotations

import copy
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping

from .usb_sata_profile_reader import (
    AmbiguousControllerError,
    BundleValidationError,
    ControllerNotFoundError,
    DeviceCombinationNotFoundError,
    ProfileBundle,
    ProfileBundleError,
)

SERVICE_VERSION = "1.0.0"
SERVICE_SCHEMA_VERSION = "1.0.0"


def _text(value: Any) -> str | None:
    if value is None:
        return None
    result = str(value).strip()
    return result or None


def _read_text(path: Path) -> str | None:
    try:
        return _text(path.read_text(encoding="utf-8", errors="replace"))
    except OSError:
        return None


def _normalise_hex(value: Any, width: int = 4) -> str | None:
    text = _text(value)
    if text is None:
        return None
    text = text.lower().removeprefix("0x")
    try:
        return f"{int(text, 16):0{width}x}"
    except (TypeError, ValueError):
        return None


def discover_usb_bridge_identity(
    device_path: str,
    *,
    sysfs_root: str | os.PathLike[str] = "/sys",
) -> dict[str, Any]:
    """Discover the USB device/interface attached to a Linux block device.

    This is a sysfs-only lookup. A partition path such as /dev/sda1 is resolved
    to its parent disk. USB serial here is the bridge's USB descriptor serial,
    never the disk's ATA serial.

    Raises ValueError when no corresponding USB device can be identified.
    """
    root = Path(sysfs_root)
    block_name = Path(os.path.realpath(device_path)).name
    block_class = root / "class" / "block" / block_name
    if not block_class.exists():
        raise ValueError(f"Nie znaleziono urządzenia blokowego w sysfs: {device_path}")

    try:
        block_real = Path(os.path.realpath(block_class))
    except OSError as exc:
        raise ValueError(f"Nie można rozwiązać ścieżki sysfs dla {device_path}: {exc}") from exc

    # A partition's sysfs directory is a child of its whole-disk directory.
    if (block_real / "partition").exists():
        block_real = block_real.parent

    device_link = block_real / "device"
    if not device_link.exists():
        # In some sysfs layouts the resolved block path itself is sufficient.
        device_real = block_real
    else:
        device_real = Path(os.path.realpath(device_link))

    chain = [device_real, *device_real.parents]
    usb_device_dir: Path | None = None
    for candidate in chain:
        if (candidate / "idVendor").is_file() and (candidate / "idProduct").is_file():
            usb_device_dir = candidate
            break

    if usb_device_dir is None:
        raise ValueError(f"Urządzenie {device_path} nie ma rozpoznanego nadrzędnego urządzenia USB.")

    interface_dir: Path | None = None
    for candidate in chain:
        if candidate == usb_device_dir:
            break
        if (candidate / "bInterfaceNumber").is_file():
            interface_dir = candidate
            break

    driver = None
    if interface_dir is not None:
        driver_link = interface_dir / "driver"
        if driver_link.exists():
            driver = Path(os.path.realpath(driver_link)).name or None

    identity = {
        "vid": _normalise_hex(_read_text(usb_device_dir / "idVendor")),
        "pid": _normalise_hex(_read_text(usb_device_dir / "idProduct")),
        "bcd_device": _normalise_hex(_read_text(usb_device_dir / "bcdDevice")),
        "manufacturer": _read_text(usb_device_dir / "manufacturer"),
        "product": _read_text(usb_device_dir / "product"),
        "usb_serial": _read_text(usb_device_dir / "serial"),
        "speed_mbps": _read_text(usb_device_dir / "speed"),
        "driver": driver,
        "host_observation": {
            "device_path": str(device_path),
            "block_name": block_name,
            "sysfs_usb_device_path": str(usb_device_dir),
            "sysfs_interface_path": str(interface_dir) if interface_dir else None,
        },
    }
    if not identity["vid"] or not identity["pid"]:
        raise ValueError(f"Niepełne VID/PID w sysfs dla {device_path}.")
    return identity


@dataclass(frozen=True)
class BridgeProfileResolution:
    """Resolution result without boolean coercion of capability states."""

    status: str
    controller_identity: dict[str, Any]
    device_identity: dict[str, Any]
    controller_profile: Any | None = None
    device_combination: Any | None = None
    match: dict[str, Any] | None = None
    warnings: tuple[str, ...] = ()
    error: str | None = None
    bundle_info: dict[str, Any] | None = None

    @property
    def matched_controller(self) -> bool:
        return self.controller_profile is not None

    @property
    def matched_device_combination(self) -> bool:
        return self.device_combination is not None

    def to_dict(self, *, include_evidence: bool = False) -> dict[str, Any]:
        controller = None
        if self.controller_profile is not None:
            controller = self.controller_profile.as_dict()

        combination = None
        if self.device_combination is not None:
            combination = self.device_combination.as_dict(include_evidence=include_evidence)

        return {
            "service_version": SERVICE_VERSION,
            "service_schema_version": SERVICE_SCHEMA_VERSION,
            "lookup_status": self.status,
            "match": copy.deepcopy(self.match or {}),
            "controller_identity_observed": copy.deepcopy(self.controller_identity),
            "attached_device_identity_observed": copy.deepcopy(self.device_identity),
            "controller_profile": controller,
            "device_combination": combination,
            "bundle": copy.deepcopy(self.bundle_info or {}),
            "warnings": list(self.warnings),
            "error": self.error,
        }

    def to_rwa_context(self, *, include_evidence: bool = False) -> dict[str, Any]:
        """Return a JSON-safe, provenance-preserving object for RWA v2.

        The context is intentionally nested under device.bridge_profile. A
        missing profile never becomes an inferred unsupported capability.
        """
        result = self.to_dict(include_evidence=include_evidence)
        result["source"] = "USB_SATA_PROFILE_BUNDLE"
        result["capability_policy"] = {
            "statuses_are_not_booleans": True,
            "accepted_is_not_physical_erasure_proof": True,
            "device_combination_scope_is_preserved": True,
            "missing_profile_does_not_mean_unsupported": True,
        }
        if self.device_combination is None:
            result["capabilities"] = None
            result["limitations"] = [{
                "code": "BRIDGE_PROFILE_UNAVAILABLE",
                "status": self.status,
                "message": self.error or "Brak dopasowanego profilu mostek–nośnik; nie można ocenić ograniczeń.",
            }]
            return result

        combo_dict = self.device_combination.as_dict(include_evidence=include_evidence)
        tests = combo_dict.get("tests") if isinstance(combo_dict.get("tests"), dict) else {}
        assessments = combo_dict.get("test_assessments") if isinstance(combo_dict.get("test_assessments"), dict) else {}
        capabilities: dict[str, Any] = {}
        limitations: list[dict[str, Any]] = []

        for name, assessment in assessments.items():
            raw = tests.get(name) if isinstance(tests.get(name), dict) else {}
            capabilities[name] = {
                "status": assessment.get("assessment_status", "UNKNOWN"),
                "raw_aggregate_status": assessment.get("raw_aggregate_status", "UNKNOWN"),
                "latest_observation_status": assessment.get("latest_observation_status"),
                "latest_session_id": assessment.get("latest_session_id"),
                "evidence_comparability": assessment.get("evidence_comparability"),
                "requires_manual_review": bool(assessment.get("requires_manual_review")),
                "scope": assessment.get("scope") or raw.get("scope"),
                "basis": assessment.get("basis") or raw.get("basis"),
                "source_note": assessment.get("source_note") or raw.get("note"),
                "latest_observation_basis": assessment.get("latest_observation_basis"),
                "latest_observation_note": assessment.get("latest_observation_note"),
                "latest_attempt_basis": assessment.get("latest_attempt_basis"),
                "latest_attempt_note": assessment.get("latest_attempt_note"),
                "latest_observation_session_id": assessment.get("latest_observation_session_id"),
                "latest_attempted_session_id": assessment.get("latest_attempted_session_id"),
                "evidence_refs": copy.deepcopy(raw.get("evidence_refs") or []),
                "note": assessment.get("note") or raw.get("note") or assessment.get("source_note"),
            }
            state = str(assessment.get("assessment_status", "UNKNOWN"))
            if state in {"NOT_DECLARED", "NOT_ATTEMPTED", "NOT_TESTED", "INCOMPLETE", "INCONCLUSIVE", "INCONSISTENT", "SEMANTICS_UNVERIFIED", "MIXED_EVIDENCE", "UNKNOWN"}:
                limitations.append({
                    "code": f"BRIDGE_CAPABILITY_{name.upper()}",
                    "status": state,
                    "scope": assessment.get("scope") or raw.get("scope"),
                    "message": (
                        assessment.get("note")
                        or raw.get("note")
                        or assessment.get("source_note")
                        or f"Status funkcji {name}: {state}."
                    ),
                    "requires_manual_review": bool(assessment.get("requires_manual_review")),
                })

        result["capabilities"] = capabilities
        result["limitations"] = limitations
        result["device_combination"] = combo_dict
        result["recommendations"] = copy.deepcopy(combo_dict.get("recommended_next_tests") or [])
        return result


class BridgeProfileService:
    """Read-only lookup service over a validated profile bundle."""

    def __init__(self, bundle: ProfileBundle):
        self._bundle = bundle

    @classmethod
    def load(cls, bundle_path: str | os.PathLike[str]) -> "BridgeProfileService":
        return cls(ProfileBundle.load(str(bundle_path)))

    @property
    def bundle(self) -> ProfileBundle:
        return self._bundle

    def resolve(
        self,
        *,
        controller_identity: Mapping[str, Any],
        device_identity: Mapping[str, Any] | None,
        include_evidence: bool = False,
    ) -> BridgeProfileResolution:
        """Resolve exact USB controller and (when possible) disk combination."""
        controller = dict(controller_identity or {})
        device = dict(device_identity or {})
        vid = _text(controller.get("vid"))
        pid = _text(controller.get("pid"))
        bcd = _text(controller.get("bcd_device"))
        usb_serial = _text(controller.get("usb_serial") or controller.get("serial"))
        bundle_info = {
            "format_id": self._bundle.manifest.get("format_id"),
            "format_version": self._bundle.manifest.get("format_version"),
            "exported_at_utc": self._bundle.manifest.get("exported_at_utc"),
        }
        if not vid or not pid:
            return BridgeProfileResolution(
                status="CONTROLLER_IDENTITY_INCOMPLETE",
                controller_identity=controller,
                device_identity=device,
                warnings=("Brak VID lub PID; dopasowanie kontrolera jest niemożliwe.",),
                error="Wymagane są VID i PID urządzenia USB.",
                bundle_info=bundle_info,
            )

        try:
            matches = self._bundle.find_controllers(
                vid=vid, pid=pid, bcd_device=bcd, usb_serial=usb_serial
            )
        except (ValueError, ProfileBundleError) as exc:
            return BridgeProfileResolution(
                status="CONTROLLER_IDENTITY_INVALID",
                controller_identity=controller,
                device_identity=device,
                warnings=(str(exc),),
                error=str(exc),
                bundle_info=bundle_info,
            )

        if not matches:
            return BridgeProfileResolution(
                status="CONTROLLER_PROFILE_NOT_FOUND",
                controller_identity=controller,
                device_identity=device,
                match={"match_scope": "USB_CONTROLLER_IDENTITY", "vid": vid, "pid": pid, "bcd_device": bcd},
                warnings=("Brak profilu dla tego kontrolera. Nie oznacza to braku obsługi funkcji.",),
                error="Nie znaleziono profilu kontrolera USB.",
                bundle_info=bundle_info,
            )
        if len(matches) > 1:
            return BridgeProfileResolution(
                status="AMBIGUOUS_CONTROLLER_PROFILE",
                controller_identity=controller,
                device_identity=device,
                match={"match_scope": "USB_CONTROLLER_IDENTITY", "candidate_profile_keys": [p.key for p in matches]},
                warnings=("Tożsamość USB pasuje do kilku profili; wymagane BCD device i/lub USB serial.",),
                error="Niejednoznaczne dopasowanie profilu kontrolera.",
                bundle_info=bundle_info,
            )

        profile = matches[0]
        match_quality = (
            "EXACT_USB_IDENTITY" if bcd is not None and usb_serial is not None
            else "VID_PID_BCD_MATCH_SERIAL_NOT_CHECKED" if bcd is not None
            else "VID_PID_SERIAL_MATCH_NO_BCD" if usb_serial is not None
            else "VID_PID_ONLY_POTENTIALLY_AMBIGUOUS"
        )
        match = {
            "match_scope": "USB_CONTROLLER_IDENTITY",
            "match_quality": match_quality,
            "profile_key": profile.key,
            "vid": _normalise_hex(vid),
            "pid": _normalise_hex(pid),
            "bcd_device": _normalise_hex(bcd) if bcd else None,
            "usb_serial_checked": usb_serial is not None,
            "matched_usb_serial": profile.identity.get("serial"),
        }

        model = _text(device.get("model"))
        disk_serial = _text(device.get("serial") or device.get("device_serial"))
        firmware = _text(device.get("firmware"))
        if not model:
            return BridgeProfileResolution(
                status="DEVICE_IDENTITY_INCOMPLETE",
                controller_identity=controller,
                device_identity=device,
                controller_profile=profile,
                match=match,
                warnings=("Profil kontrolera dopasowano, ale brakuje modelu nośnika. Nie użyto wyników innych dysków.",),
                error="Do dopasowania kombinacji wymagany jest model nośnika.",
                bundle_info=bundle_info,
            )

        combinations = profile.find_device_combinations(
            model=model, serial=disk_serial, firmware=firmware
        )
        if not combinations:
            return BridgeProfileResolution(
                status="DEVICE_COMBINATION_NOT_FOUND",
                controller_identity=controller,
                device_identity=device,
                controller_profile=profile,
                match=match,
                warnings=("Profil mostka istnieje, ale nie ma obserwacji tej kombinacji mostek–nośnik. Nie przeniesiono możliwości z innego dysku.",),
                error="Nie znaleziono profilu dla tej kombinacji mostek–nośnik.",
                bundle_info=bundle_info,
            )
        if len(combinations) > 1:
            return BridgeProfileResolution(
                status="AMBIGUOUS_DEVICE_COMBINATION",
                controller_identity=controller,
                device_identity=device,
                controller_profile=profile,
                match=match,
                warnings=("Model pasuje do wielu obserwacji; podaj dokładny numer seryjny i/lub firmware.",),
                error="Niejednoznaczne dopasowanie kombinacji mostek–nośnik.",
                bundle_info=bundle_info,
            )

        combo = combinations[0]
        if not include_evidence:
            warnings = tuple(combo.warnings())
        else:
            warnings = tuple(combo.warnings())
        return BridgeProfileResolution(
            status="MATCHED",
            controller_identity=controller,
            device_identity=device,
            controller_profile=profile,
            device_combination=combo,
            match=match,
            warnings=warnings,
            bundle_info=bundle_info,
        )

    def resolve_for_device_path(
        self,
        device_path: str,
        *,
        device_identity: Mapping[str, Any] | None,
        sysfs_root: str | os.PathLike[str] = "/sys",
        include_evidence: bool = False,
    ) -> BridgeProfileResolution:
        controller = discover_usb_bridge_identity(device_path, sysfs_root=sysfs_root)
        return self.resolve(
            controller_identity=controller,
            device_identity=device_identity,
            include_evidence=include_evidence,
        )


def attach_bridge_profile_to_rwa(
    rwa: Mapping[str, Any],
    resolution: BridgeProfileResolution,
    *,
    overwrite: bool = False,
    include_evidence: bool = False,
) -> dict[str, Any]:
    """Return a copied RWA with profile context under device.bridge_profile.

    Existing RWA data is preserved. By default an existing bridge_profile is
    not overwritten, preventing a later lookup from silently replacing the
    provenance captured during the scan.
    """
    if not isinstance(rwa, Mapping):
        raise TypeError("RWA musi być mapowaniem/dict.")
    result = copy.deepcopy(dict(rwa))
    device = result.get("device")
    if device is None:
        device = {}
        result["device"] = device
    if not isinstance(device, dict):
        raise TypeError("RWA.device musi być słownikiem.")
    if "bridge_profile" in device and not overwrite:
        raise ValueError("RWA.device.bridge_profile już istnieje; podaj overwrite=True, aby zastąpić.")
    device["bridge_profile"] = resolution.to_rwa_context(include_evidence=include_evidence)
    return result
