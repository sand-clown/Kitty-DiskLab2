import json
import subprocess
from pathlib import Path
from typing import Any

from data_layer.models import DiskTileData
from data_layer.store import DataStore


def _collect_mountpoints(node: dict[str, Any], out: list[str]) -> None:
    mps = node.get("mountpoints")
    if isinstance(mps, list):
        for mp in mps:
            if isinstance(mp, str) and mp and mp not in out:
                out.append(mp)
    mp_single = node.get("mountpoint")
    if isinstance(mp_single, str) and mp_single and mp_single not in out:
        out.append(mp_single)

    children = node.get("children")
    if isinstance(children, list):
        for child in children:
            if isinstance(child, dict):
                _collect_mountpoints(child, out)


def _detect_bus(dev_name: str, tran: str | None) -> str:
    tran_norm = (tran or "").strip().lower()
    if tran_norm == "nvme" or dev_name.startswith("nvme"):
        return "NVMe"
    if tran_norm == "usb":
        return "USB"
    if tran_norm == "sata":
        return "SATA"
    if tran_norm in ("sas", "scsi", "ata"):
        return tran_norm.upper()
    if dev_name.startswith("mmcblk"):
        return "MMC/SD"
    if dev_name.startswith("vd"):
        return "VirtIO"

    sys_device = Path("/sys/class/block") / dev_name / "device"
    if sys_device.exists():
        resolved = str(sys_device.resolve()).lower()
        if "usb" in resolved:
            return "USB"
        if "nvme" in resolved:
            return "NVMe"
        if "ata" in resolved or "ahci" in resolved:
            return "SATA"

    return tran.upper() if tran else "DISK"


def _parse_size_gb(raw_size: Any, dev_name: str) -> float:
    if isinstance(raw_size, (int, float)) and raw_size > 0:
        return round(float(raw_size) / 1e9, 1)
    if isinstance(raw_size, str):
        cleaned = raw_size.strip()
        if cleaned.isdigit():
            return round(int(cleaned) / 1e9, 1)

    sys_sectors = Path("/sys/class/block") / dev_name / "size"
    if sys_sectors.exists():
        try:
            sectors = int(sys_sectors.read_text(encoding="utf-8").strip())
            return round((sectors * 512) / 1e9, 1)
        except (OSError, ValueError):
            pass
    return 0.0


def list_block_devices(include_virtual: bool = False, timeout: int = 10) -> list[DiskTileData]:
    cmd = [
        "lsblk",
        "-J",
        "-b",
        "-o",
        "NAME,PATH,TYPE,SIZE,MODEL,TRAN,MOUNTPOINTS",
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except FileNotFoundError:
        return []
    except subprocess.TimeoutExpired:
        return []

    if proc.returncode != 0 and not proc.stdout:
        # Starsze wersje lsblk mogą nie wspierać MOUNTPOINTS — fallback na MOUNTPOINT
        cmd_fallback = ["lsblk", "-J", "-b", "-o", "NAME,PATH,TYPE,SIZE,MODEL,TRAN,MOUNTPOINT"]
        proc = subprocess.run(cmd_fallback, capture_output=True, text=True, timeout=timeout)

    try:
        payload = json.loads(proc.stdout or "{}")
    except json.JSONDecodeError:
        return []

    blockdevices = payload.get("blockdevices")
    if not isinstance(blockdevices, list):
        return []

    disks: list[DiskTileData] = []
    for node in blockdevices:
        if not isinstance(node, dict):
            continue
        dev_type = str(node.get("type") or "").lower()
        dev_name = str(node.get("name") or "")
        if not dev_name:
            continue

        if dev_type != "disk":
            continue

        if not include_virtual and (
            dev_name.startswith("loop")
            or dev_name.startswith("ram")
            or dev_name.startswith("zram")
            or dev_name.startswith("sr")
        ):
            continue

        dev_path = str(node.get("path") or f"/dev/{dev_name}")
        model = str(node.get("model") or "").strip() or dev_name
        bus = _detect_bus(dev_name=dev_name, tran=node.get("tran"))
        size_gb = _parse_size_gb(node.get("size"), dev_name=dev_name)

        mounts: list[str] = []
        _collect_mountpoints(node, mounts)
        mounted_info = ", ".join(mounts) if mounts else "unmounted"

        disks.append(
            DiskTileData(
                path=dev_path,
                model=model,
                bus=bus,
                size_gb=size_gb,
                temp_c=None,
                health_status="UNKNOWN",
                health_score=0,
                mounted_info=mounted_info,
            )
        )

    return disks


def load_devices_into_store(
    store: DataStore,
    include_virtual: bool = False,
) -> list[DiskTileData]:
    detected = list_block_devices(include_virtual=include_virtual)
    with store._lock:
        existing_by_path = {d.path: d for d in store.disks}
        for d in detected:
            prev = existing_by_path.get(d.path)
            if prev is not None:
                d.temp_c = prev.temp_c
                d.health_status = prev.health_status
                d.health_score = prev.health_score
    store.set_disks(detected)
    return detected
