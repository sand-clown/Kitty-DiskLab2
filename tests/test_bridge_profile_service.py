from __future__ import annotations

import json
from pathlib import Path

import pytest

from core.bridge_profile_service import (
    BridgeProfileService,
    attach_bridge_profile_to_rwa,
    discover_usb_bridge_identity,
)


class FakeCombination:
    fingerprint = "disk-fingerprint-1"
    media_type = "SSD"
    media_type_provenance = {"SSD": ["ATA_DETECTED"]}
    observation_count = 3
    identity = {"model": "TEST SSD", "serial": "DISK-SERIAL", "firmware": "FW1"}
    tests = {
        "ata_dsm_trim_execution": {
            "aggregate_status": "ACCEPTED",
            "scope": "BRIDGE_AND_ATTACHED_DEVICE",
            "basis": "test command + post-read observation",
            "evidence_refs": [{"session_id": "session-1", "status": "ACCEPTED"}],
            "latest_status": "NOT_TESTED",
        },
        "device_geometry_consistency": {
            "aggregate_status": "INCOMPLETE",
            "scope": "BRIDGE_AND_ATTACHED_DEVICE",
            "basis": "SCSI/ATA primary-path comparison",
        },
    }

    def as_dict(self, include_evidence: bool = False):
        return {
            "device_fingerprint": self.fingerprint,
            "device_identity": dict(self.identity),
            "media_type": self.media_type,
            "media_type_provenance": dict(self.media_type_provenance),
            "observation_count": self.observation_count,
            "tests": dict(self.tests),
            "test_assessments": {
                "ata_dsm_trim_execution": {
                    "assessment_status": "ACCEPTED",
                    "raw_aggregate_status": "ACCEPTED",
                    "latest_observation_status": "NOT_TESTED",
                    "latest_session_id": "session-2",
                    "evidence_comparability": "NO_CONTRADICTION_IN_AGGREGATE",
                    "requires_manual_review": False,
                },
                "device_geometry_consistency": {
                    "assessment_status": "INCOMPLETE",
                    "raw_aggregate_status": "INCOMPLETE",
                    "latest_observation_status": "INCOMPLETE",
                    "requires_manual_review": True,
                    "note": "Brak wiarygodnej ścieżki ATA.",
                },
            },
            "recommended_next_tests": [],
            "warnings": [],
        }

    def warnings(self):
        return []


class FakeController:
    key = "1234-5678-test"
    identity = {
        "vid": "1234", "pid": "5678", "bcd_device": "0100",
        "manufacturer": "TestVendor", "product": "TestBridge", "serial": "BRIDGE-SERIAL",
    }

    def as_dict(self):
        return {
            "profile_key": self.key,
            "profile_schema_version": "1.6.0",
            "controller_identity": dict(self.identity),
            "observed_interface": {"drivers": ["uas"], "usb_speeds_mbps": ["5000"]},
            "coverage": {},
            "controller_level_observations": {},
            "device_combinations": [],
            "recommended_next_tests": [],
            "external_evidence_present": False,
        }

    def find_device_combinations(self, *, model, serial=None, firmware=None):
        identity = FakeCombination.identity
        if model != identity["model"]:
            return []
        if serial is not None and serial != identity["serial"]:
            return []
        if firmware is not None and firmware != identity["firmware"]:
            return []
        return [FakeCombination()]


class FakeBundle:
    manifest = {
        "format_id": "org.kitty-disklab.usb-sata-controller-profile-bundle",
        "format_version": "1.0.0",
        "exported_at_utc": "2026-12-18T00:00:00+00:00",
    }

    def __init__(self, controllers=None):
        self.controllers = list(controllers if controllers is not None else [FakeController()])

    def find_controllers(self, *, vid, pid, bcd_device=None, usb_serial=None):
        result = []
        for item in self.controllers:
            ident = item.identity
            if str(ident["vid"]).lower() != str(vid).lower():
                continue
            if str(ident["pid"]).lower() != str(pid).lower():
                continue
            if bcd_device is not None and str(ident["bcd_device"]).lower() != str(bcd_device).lower():
                continue
            if usb_serial is not None and ident.get("serial") != usb_serial:
                continue
            result.append(item)
        return result


def _service(bundle=None):
    return BridgeProfileService(bundle or FakeBundle())


def test_resolve_exact_controller_and_device_combination():
    result = _service().resolve(
        controller_identity={
            "vid": "1234", "pid": "5678", "bcd_device": "0100", "usb_serial": "BRIDGE-SERIAL"
        },
        device_identity={"model": "TEST SSD", "serial": "DISK-SERIAL", "firmware": "FW1"},
    )
    assert result.status == "MATCHED"
    assert result.matched_controller is True
    assert result.matched_device_combination is True
    assert result.device_combination.media_type == "SSD"


def test_missing_controller_profile_does_not_infer_unsupported():
    result = _service(FakeBundle([])).resolve(
        controller_identity={"vid": "9999", "pid": "0001"},
        device_identity={"model": "TEST SSD"},
    )
    assert result.status == "CONTROLLER_PROFILE_NOT_FOUND"
    context = result.to_rwa_context()
    assert context["capabilities"] is None
    assert context["limitations"][0]["code"] == "BRIDGE_PROFILE_UNAVAILABLE"


def test_controller_match_without_device_combo_does_not_borrow_other_disk_data():
    result = _service().resolve(
        controller_identity={"vid": "1234", "pid": "5678", "bcd_device": "0100"},
        device_identity={"model": "OTHER DISK", "serial": "OTHER"},
    )
    assert result.status == "DEVICE_COMBINATION_NOT_FOUND"
    context = result.to_rwa_context()
    assert context["capabilities"] is None
    assert context["device_combination"] is None


def test_ambiguous_controller_is_reported():
    result = _service(FakeBundle([FakeController(), FakeController()])).resolve(
        controller_identity={"vid": "1234", "pid": "5678"},
        device_identity={"model": "TEST SSD"},
    )
    assert result.status == "AMBIGUOUS_CONTROLLER_PROFILE"


def test_rwa_context_preserves_status_and_scope_without_boolean_conversion():
    result = _service().resolve(
        controller_identity={"vid": "1234", "pid": "5678", "bcd_device": "0100"},
        device_identity={"model": "TEST SSD", "serial": "DISK-SERIAL", "firmware": "FW1"},
    )
    context = result.to_rwa_context()
    trim = context["capabilities"]["ata_dsm_trim_execution"]
    assert trim["status"] == "ACCEPTED"
    assert trim["raw_aggregate_status"] == "ACCEPTED"
    assert trim["latest_observation_status"] == "NOT_TESTED"
    assert trim["scope"] == "BRIDGE_AND_ATTACHED_DEVICE"
    assert trim["status"] is not True


def test_attach_to_rwa_returns_copy_and_preserves_existing_fields():
    result = _service().resolve(
        controller_identity={"vid": "1234", "pid": "5678", "bcd_device": "0100"},
        device_identity={"model": "TEST SSD", "serial": "DISK-SERIAL", "firmware": "FW1"},
    )
    original = {"schema_version": 2, "device": {"model": "TEST SSD", "serial": "DISK-SERIAL"}, "meta": {"x": 1}}
    enriched = attach_bridge_profile_to_rwa(original, result)
    assert "bridge_profile" not in original["device"]
    assert enriched["device"]["model"] == "TEST SSD"
    assert enriched["device"]["bridge_profile"]["lookup_status"] == "MATCHED"
    assert enriched["meta"] == {"x": 1}


def test_attach_does_not_overwrite_existing_bridge_context_by_default():
    result = _service().resolve(
        controller_identity={"vid": "1234", "pid": "5678", "bcd_device": "0100"},
        device_identity={"model": "TEST SSD", "serial": "DISK-SERIAL", "firmware": "FW1"},
    )
    original = {"device": {"bridge_profile": {"source": "manual"}}}
    with pytest.raises(ValueError):
        attach_bridge_profile_to_rwa(original, result)


def test_discover_usb_bridge_identity_from_fake_sysfs(tmp_path: Path):
    root = tmp_path / "sys"
    usb = root / "devices/pci0000:00/usb1/1-2"
    interface = usb / "1-2:1.0"
    scsi_device = interface / "host0/target0:0:0/0:0:0:0"
    block = scsi_device / "block/sda"
    block_class = root / "class/block/sda"
    driver = root / "bus/usb/drivers/uas"
    for directory in (block, block_class.parent, driver):
        directory.mkdir(parents=True, exist_ok=True)
    (block / "device").symlink_to(scsi_device, target_is_directory=True)
    block_class.symlink_to(block, target_is_directory=True)
    (interface / "bInterfaceNumber").write_text("00\n")
    (interface / "driver").symlink_to(driver, target_is_directory=True)
    values = {
        "idVendor": "174c", "idProduct": "55aa", "bcdDevice": "0100",
        "manufacturer": "asmedia", "product": "ASMT1153e", "serial": "BRIDGE-SERIAL", "speed": "5000",
    }
    for name, value in values.items():
        (usb / name).write_text(value + "\n")

    identity = discover_usb_bridge_identity("/dev/sda", sysfs_root=root)
    assert identity["vid"] == "174c"
    assert identity["pid"] == "55aa"
    assert identity["bcd_device"] == "0100"
    assert identity["usb_serial"] == "BRIDGE-SERIAL"
    assert identity["driver"] == "uas"
    assert identity["speed_mbps"] == "5000"


def test_partition_path_resolves_to_parent_disk(tmp_path: Path):
    root = tmp_path / "sys"
    usb = root / "devices/usb1/1-2"
    interface = usb / "1-2:1.0"
    scsi_device = interface / "host0/target0:0:0/0:0:0:0"
    block = scsi_device / "block/sda"
    partition = block / "sda1"
    block_class = root / "class/block/sda"
    partition_class = root / "class/block/sda1"
    driver = root / "bus/usb/drivers/uas"
    partition.mkdir(parents=True, exist_ok=True)
    block_class.parent.mkdir(parents=True, exist_ok=True)
    driver.mkdir(parents=True, exist_ok=True)
    (block / "device").symlink_to(scsi_device, target_is_directory=True)
    block_class.symlink_to(block, target_is_directory=True)
    (partition / "partition").write_text("1\n")
    partition_class.symlink_to(partition, target_is_directory=True)
    (interface / "bInterfaceNumber").write_text("00\n")
    (interface / "driver").symlink_to(driver, target_is_directory=True)
    for name, value in {"idVendor": "174c", "idProduct": "55aa"}.items():
        (usb / name).write_text(value + "\n")

    identity = discover_usb_bridge_identity("/dev/sda1", sysfs_root=root)
    assert identity["vid"] == "174c"
    assert identity["pid"] == "55aa"


def test_resolve_actual_supplied_bundle_when_available():
    import os

    candidates = [
        Path(os.environ["KDL_USB_SATA_PROFILE_BUNDLE"])
        if os.environ.get("KDL_USB_SATA_PROFILE_BUNDLE") else None,
        Path.home() / "Pobrane" / "usb_sata_profiles_1_0.zip",
        Path.home() / "Downloads" / "usb_sata_profiles_1_0.zip",
        Path("/mnt/data/usb_sata_profiles_1_0.zip"),
    ]
    sample = next((p for p in candidates if p is not None and p.is_file()), None)
    if sample is None:
        pytest.skip("Pakiet przykładowy nie jest dostępny; ustaw KDL_USB_SATA_PROFILE_BUNDLE.")
    service = BridgeProfileService.load(str(sample))
    result = service.resolve(
        controller_identity={
            "vid": "174c", "pid": "55aa", "bcd_device": "0100", "usb_serial": "123456789156"
        },
        device_identity={
            "model": "TEAM T253LE240G", "serial": "TPBF2006290020300431", "firmware": "SBFM61.3"
        },
    )
    assert result.status == "MATCHED"
    ctx = result.to_rwa_context()
    assert ctx["capabilities"]["scsi_unmap_execution"]["status"] == "ACCEPTED"
    assert ctx["capabilities"]["ata_dsm_trim_execution"]["status"] == "ACCEPTED"
