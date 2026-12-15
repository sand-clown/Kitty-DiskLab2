from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import macacz


class TestMacacz(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.sys_block = self.root / "sys" / "block"
        self.sys_block.mkdir(parents=True, exist_ok=True)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _make_sysfs_device(
        self,
        base_dev: str,
        rel_topology: str,
        *,
        rotational: int | None = None,
        logical_block_size: int | None = 512,
        physical_block_size: int | None = 512,
        size_sectors_512: int | None = None,
        model: str | None = None,
        serial: str | None = None,
        wwn: str | None = None,
    ) -> Path:
        target = self.root / "sys" / "devices" / rel_topology.strip("/")
        (target / "device").mkdir(parents=True, exist_ok=True)
        (target / "queue").mkdir(parents=True, exist_ok=True)

        if rotational is not None:
            (target / "queue" / "rotational").write_text(f"{rotational}\n", encoding="utf-8")
        if logical_block_size is not None:
            (target / "queue" / "logical_block_size").write_text(f"{logical_block_size}\n", encoding="utf-8")
        if physical_block_size is not None:
            (target / "queue" / "physical_block_size").write_text(f"{physical_block_size}\n", encoding="utf-8")
        if size_sectors_512 is not None:
            (target / "size").write_text(f"{size_sectors_512}\n", encoding="utf-8")
        if model is not None:
            (target / "device" / "model").write_text(f"{model}\n", encoding="utf-8")
        if serial is not None:
            (target / "device" / "serial").write_text(f"{serial}\n", encoding="utf-8")
        if wwn is not None:
            (target / "device" / "wwn").write_text(f"{wwn}\n", encoding="utf-8")

        link = self.sys_block / base_dev
        link.symlink_to(target)
        return target

    def _patch_sysfs(self):
        orig_read = macacz._read_sysfs_text

        def _collect_from_tmp(base_device: str):
            block_dir = self.sys_block / base_device
            if not block_dir.exists():
                return {
                    "present": False,
                    "sysfs_path": None,
                    "chain_parts": [],
                    "rotational": None,
                    "logical_sector_bytes": None,
                    "physical_sector_bytes": None,
                    "size_bytes": None,
                    "model": None,
                    "serial": None,
                    "wwn": None,
                    "has_usb": False,
                    "has_nvme": False,
                    "has_ata": False,
                    "has_scsi": False,
                }
            resolved = block_dir.resolve()
            parts = [p.lower() for p in resolved.parts]
            rot = orig_read(resolved / "queue" / "rotational")
            lbs = orig_read(resolved / "queue" / "logical_block_size")
            pbs = orig_read(resolved / "queue" / "physical_block_size")
            sz = orig_read(resolved / "size")
            return {
                "present": True,
                "sysfs_path": str(resolved),
                "chain_parts": parts,
                "rotational": int(rot) if rot in ("0", "1") else None,
                "logical_sector_bytes": int(lbs) if lbs and lbs.isdigit() and int(lbs) > 0 else None,
                "physical_sector_bytes": int(pbs) if pbs and pbs.isdigit() and int(pbs) > 0 else None,
                "size_bytes": int(sz) * 512 if sz and sz.isdigit() and int(sz) >= 0 else None,
                "model": orig_read(resolved / "device" / "model"),
                "serial": orig_read(resolved / "device" / "serial"),
                "wwn": orig_read(resolved / "device" / "wwn"),
                "has_usb": any(p.startswith("usb") for p in parts),
                "has_nvme": "nvme" in parts or base_device.startswith("nvme"),
                "has_ata": any(len(p) > 3 and p.startswith("ata") and p[3:].isdigit() for p in parts),
                "has_scsi": "scsi" in parts or any(p.count(":") == 3 for p in parts),
            }

        return patch.object(macacz, "_collect_sysfs", side_effect=_collect_from_tmp)

    def test_partition_splitting_sda1_and_nvme0n1p1(self) -> None:
        self.assertEqual(macacz.split_device_and_base("/dev/sda1"), ("/dev/sda1", "sda"))
        self.assertEqual(macacz.split_device_and_base("sda1"), ("/dev/sda1", "sda"))
        self.assertEqual(macacz.split_device_and_base("/dev/nvme0n1p1"), ("/dev/nvme0n1p1", "nvme0n1"))
        self.assertEqual(macacz.split_device_and_base("nvme0n1p1"), ("/dev/nvme0n1p1", "nvme0n1"))
        self.assertEqual(macacz.split_device_and_base("/dev/nvme0n1"), ("/dev/nvme0n1", "nvme0n1"))

    def test_wdc_wds240g2g0a_sata_ssd_from_partition_sda1(self) -> None:
        self._make_sysfs_device(
            "sda",
            "pci0000:00/0000:00:17.0/ata1/host0/target0:0:0/0:0:0:0",
            rotational=0,
            logical_block_size=512,
            physical_block_size=4096,
            size_sectors_512=468862128,
            model="WDC WDS240G2G0A-00JH30",
            serial="200000000001",
            wwn="0x5001b448b1234567",
        )
        with self._patch_sysfs(), patch.object(macacz, "_collect_lsblk", return_value={}):
            info = macacz.inspect_device("/dev/sda1")
            data = info.to_dict()

        self.assertEqual(info.device, "/dev/sda1")
        self.assertEqual(info.base_device, "sda")
        self.assertEqual(info.drive_type, "ssd")
        self.assertEqual(info.connection, "sata")
        self.assertEqual(info.bus_detail, "sata")
        self.assertEqual(info.rotational, 0)
        self.assertTrue(info.is_ssd)
        self.assertFalse(info.is_usb)
        self.assertTrue(data["is_ssd"])
        self.assertFalse(data["is_usb"])
        self.assertEqual(info.logical_sector_bytes, 512)
        self.assertEqual(info.physical_sector_bytes, 4096)
        self.assertEqual(info.size_bytes, 468862128 * 512)
        self.assertEqual(info.wwn, "0x5001b448b1234567")
        self.assertEqual(info.confidence, "high")
        self.assertEqual(info.classification["drive_type_source"], "sysfs")
        self.assertEqual(info.classification["connection_source"], "sysfs")
        self.assertEqual(info.classification["rotational_source"], "sysfs")

    def test_nvme0n1p1_protocol_and_base_device(self) -> None:
        self._make_sysfs_device(
            "nvme0n1",
            "pci0000:00/0000:00:01.0/0000:01:00.0/nvme/nvme0/nvme0n1",
            rotational=0,
            logical_block_size=512,
            physical_block_size=512,
            size_sectors_512=1953525168,
            model="WD_BLACK SN770 1TB",
            wwn="eui.002538b011223344",
        )
        with self._patch_sysfs(), patch.object(macacz, "_collect_lsblk", return_value={}):
            info = macacz.inspect_device("/dev/nvme0n1p1")

        self.assertEqual(info.device, "/dev/nvme0n1p1")
        self.assertEqual(info.base_device, "nvme0n1")
        self.assertEqual(info.drive_type, "nvme")
        self.assertEqual(info.connection, "nvme")
        self.assertEqual(info.bus_detail, "nvme")
        self.assertTrue(info.is_ssd)
        self.assertFalse(info.is_usb)
        self.assertEqual(info.confidence, "high")
        self.assertEqual(info.wwn, "eui.002538b011223344")

    def test_usb_enclosure_unknown_bus_detail_vs_known_sata_bridge(self) -> None:
        self._make_sysfs_device(
            "sdb",
            "pci0000:00/0000:00:14.0/usb2/2-1/2-1:1.0/host1/target1:0:0/1:0:0:0",
            rotational=0,
            size_sectors_512=2000000,
            model="External USB Flash/Bridge",
        )
        with self._patch_sysfs(), patch.object(macacz, "_collect_lsblk", return_value={"tran": "usb"}):
            info_unknown_bus = macacz.inspect_device("/dev/sdb")

        self.assertEqual(info_unknown_bus.connection, "usb")
        self.assertEqual(info_unknown_bus.bus_detail, "unknown")
        self.assertTrue(info_unknown_bus.is_usb)
        self.assertEqual(info_unknown_bus.drive_type, "ssd")

        self._make_sysfs_device(
            "sdc",
            "pci0000:00/0000:00:14.0/usb2/2-2/2-2:1.0/ata5/host4/target4:0:0/4:0:0:0",
            rotational=1,
            size_sectors_512=4000000,
            model="Portable Drive",
        )
        with self._patch_sysfs(), patch.object(macacz, "_collect_lsblk", return_value={"tran": "usb"}):
            info_usb_sata = macacz.inspect_device("/dev/sdc")

        self.assertEqual(info_usb_sata.connection, "usb")
        self.assertEqual(info_usb_sata.bus_detail, "usb-sata")
        self.assertEqual(info_usb_sata.drive_type, "hdd")
        self.assertTrue(info_usb_sata.is_usb)
        self.assertFalse(info_usb_sata.is_ssd)

    def test_rotational_zero_without_ssd_signals_does_not_force_ssd(self) -> None:
        self._make_sysfs_device(
            "loop9",
            "virtual/block/loop9",
            rotational=0,
            logical_block_size=4096,
            physical_block_size=4096,
            size_sectors_512=1024,
            model=None,
        )
        with self._patch_sysfs(), patch.object(macacz, "_collect_lsblk", return_value={}):
            info = macacz.inspect_device("/dev/loop9")

        self.assertEqual(info.rotational, 0)
        self.assertEqual(info.drive_type, "unknown")
        self.assertEqual(info.connection, "unknown")
        self.assertFalse(info.is_ssd)
        self.assertFalse(info.is_usb)
        self.assertEqual(info.confidence, "unknown")
        self.assertEqual(info.size_bytes, 1024 * 512)


if __name__ == "__main__":
    unittest.main()


class TestMacaczExtensions(TestMacacz):
    def test_sr0_optical_drive_base_and_inspection(self) -> None:
        self.assertEqual(macacz.split_device_and_base("/dev/sr0"), ("/dev/sr0", "sr0"))
        self.assertEqual(macacz.split_device_and_base("sr0"), ("/dev/sr0", "sr0"))

        with self._patch_sysfs(), patch.object(macacz, "_collect_lsblk", return_value={}):
            info = macacz.inspect_device("/dev/sr0")

        self.assertEqual(info.device, "/dev/sr0")
        self.assertEqual(info.base_device, "sr0")
        self.assertEqual(info.drive_type, "unknown")
        self.assertEqual(info.connection, "unknown")
        self.assertFalse(info.is_ssd)
        self.assertFalse(info.is_usb)
        self.assertEqual(info.confidence, "unknown")

    def test_lsblk_fallback_when_sysfs_missing_or_partial(self) -> None:
        lsblk_payload = {
            "tran": "usb",
            "rota": 1,
            "model": "External Backup Drive",
            "serial": "SN-USB-999",
            "wwn": "0x5000c50011223344",
            "size_bytes": 500107862016,
            "type": "disk",
        }
        with self._patch_sysfs(), patch.object(macacz, "_collect_lsblk", return_value=lsblk_payload):
            info = macacz.inspect_device("/dev/sdd")

        self.assertEqual(info.base_device, "sdd")
        self.assertEqual(info.connection, "usb")
        self.assertEqual(info.bus_detail, "unknown")
        self.assertEqual(info.drive_type, "hdd")
        self.assertTrue(info.is_usb)
        self.assertFalse(info.is_ssd)
        self.assertEqual(info.model, "External Backup Drive")
        self.assertEqual(info.wwn, "0x5000c50011223344")
        self.assertEqual(info.confidence, "medium")
        self.assertEqual(info.classification["connection_source"], "lsblk")
        self.assertEqual(info.classification["rotational_source"], "lsblk")

    def test_smart_fallback_for_rpm_and_ssd_wear(self) -> None:
        # 1. Sygnał rotation_rate ze SMART wskazuje HDD
        with self._patch_sysfs(), patch.object(macacz, "_collect_lsblk", return_value={}):
            info_hdd = macacz.inspect_device(
                "/dev/sde",
                smart_data={"model": "Generic Block", "rotation_rate": 7200},
            )
        self.assertEqual(info_hdd.drive_type, "hdd")
        self.assertFalse(info_hdd.is_ssd)
        self.assertEqual(info_hdd.classification["drive_type_source"], "smart")

        # 2. Sygnał zużycia SSD ze SMART wskazuje SSD
        with self._patch_sysfs(), patch.object(macacz, "_collect_lsblk", return_value={}):
            info_ssd = macacz.inspect_device(
                "/dev/sdf",
                smart_data={"model": "Custom Flash Controller", "percentage_used": 14},
            )
        self.assertEqual(info_ssd.drive_type, "ssd")
        self.assertTrue(info_ssd.is_ssd)
        self.assertEqual(info_ssd.classification["drive_type_source"], "smart")

    def test_report_stores_macacz_dict_as_single_source_of_truth(self) -> None:
        self._make_sysfs_device(
            "sda",
            "pci0000:00/0000:00:17.0/ata1/host0/target0:0:0/0:0:0:0",
            rotational=0,
            logical_block_size=512,
            physical_block_size=4096,
            size_sectors_512=468862128,
            model="WDC WDS240G2G0A-00JH30",
            wwn="0x5001b444a80bf7b7",
        )
        with self._patch_sysfs(), patch.object(macacz, "_collect_lsblk", return_value={}):
            macacz_dict = macacz.inspect_device("/dev/sda").to_dict()

        report = {
            "device": macacz_dict["device"],
            "drive_type": macacz_dict["drive_type"],
            "connection": macacz_dict["connection"],
            "macacz": macacz_dict,
        }

        self.assertEqual(report["drive_type"], "ssd")
        self.assertEqual(report["connection"], "sata")
        self.assertEqual(report["macacz"]["wwn"], "0x5001b444a80bf7b7")
        self.assertTrue(report["macacz"]["is_ssd"])
        self.assertFalse(report["macacz"]["is_usb"])
        self.assertEqual(report["macacz"]["confidence"], "high")

    def test_end_to_end_macacz_consistency_across_profile_report_and_assessment(self) -> None:
        import assessment
        import device_profile

        with (
            patch.object(
                macacz,
                "_collect_sysfs",
                return_value={
                    "present": True,
                    "rotational": 0,
                    "logical_sector_bytes": 512,
                    "physical_sector_bytes": 4096,
                    "size_bytes": 240057409536,
                    "model": "WDC WDS240G2G0A-00JH30",
                    "serial": "2001A4800123",
                    "wwn": "0x5001b444a80bf7b7",
                    "has_usb": False,
                    "has_nvme": False,
                    "has_ata": True,
                    "has_scsi": False,
                },
            ),
            patch.object(macacz, "_collect_lsblk", return_value={}),
            patch.object(device_profile, "_resolve_block_sys_dir", return_value=("sda1", "sda", None)),
            patch.object(device_profile, "_lsblk_meta", return_value={"tran": None, "rota": None, "model": None, "serial": None}),
            patch.object(device_profile, "_by_id_meta", return_value=(None, None)),
            patch.object(device_profile, "_udev_serial", return_value=None),
            patch.object(device_profile, "_read_size_bytes", return_value=240057409536),
        ):
            info = macacz.inspect_device("/dev/sda1")
            prof = device_profile.detect_device_profile("/dev/sda1")

        mac_dict = info.to_dict()
        report_payload = {
            "device": "/dev/sda1",
            "model": prof.model,
            "serial": prof.serial,
            "drive_type": mac_dict["drive_type"],
            "connection": mac_dict["connection"],
            "macacz": mac_dict,
        }

        self.assertEqual(info.base_device, "sda")
        self.assertEqual(info.drive_type, "ssd")
        self.assertEqual(info.connection, "sata")
        self.assertEqual(info.bus_detail, "sata")
        self.assertFalse(info.is_usb)

        self.assertEqual(prof.base_device, "/dev/sda")
        self.assertEqual(prof.drive_type, info.drive_type)
        self.assertEqual(prof.transport, info.connection)
        self.assertEqual(prof.rotational, info.rotational)
        self.assertEqual(prof.is_usb, info.is_usb)

        self.assertEqual(report_payload["drive_type"], "ssd")
        self.assertEqual(report_payload["connection"], "sata")
        self.assertEqual(report_payload["macacz"]["wwn"], "0x5001b444a80bf7b7")

        self.assertEqual(
            assessment._detect_drive_kind(report_payload, "", ""),
            "ssd",
        )
        self.assertEqual(
            assessment._detect_drive_kind(
                {"model": prof.model or ""},
                prof.transport,
                prof.model or "",
            ),
            "ssd",
        )
