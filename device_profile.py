from __future__ import annotations

from dataclasses import dataclass, asdict
import fcntl
import json
import os
from pathlib import Path
import re
import struct
import subprocess

BLKGETSIZE64 = 0x80081272


@dataclass(frozen=True)
class DeviceProfile:
    device_path: str
    sys_name: str
    base_device: str
    drive_type: str  # "nvme" | "ssd" | "hdd" | "unknown"
    is_usb: bool
    transport: str  # "nvme" | "usb" | "sata" | "scsi" | "unknown"
    rotational: int | None
    model: str | None = None
    serial: str | None = None
    size_bytes: int | None = None

    def to_dict(self) -> dict[str, object]:
        return asdict(self)

    def detailed_type_label(self) -> str:
        model_u = (self.model or "").upper()
        if self.drive_type == "nvme" or self.transport == "nvme":
            base = "NVMe"
        elif "MSATA" in model_u:
            base = "mSATA"
        elif self.drive_type == "ssd":
            base = "SSD SATA" if self.transport == "sata" else "SSD"
        elif self.drive_type == "hdd":
            rpm: str | None = None
            m = re.search(r"\b(4200|5400|5900|7200|10000|15000)\s*RPM\b", model_u)
            if m:
                rpm = f"{m.group(1)} RPM"
            else:
                try:
                    proc = subprocess.run(
                        ["smartctl", "-i", self.device_path],
                        capture_output=True,
                        text=True,
                        check=False,
                        timeout=1.5,
                    )
                    rm = re.search(r"Rotation Rate:\s*(\d+)\s*rpm", proc.stdout or "", re.I)
                    if rm:
                        rpm = f"{rm.group(1)} RPM"
                except OSError:
                    pass
            base = f"HDD {rpm}" if rpm else ("HDD SATA" if self.transport == "sata" else "HDD")
        else:
            base = self.drive_type.upper() if self.drive_type else "UNKNOWN"

        return f"{base} · USB" if self.is_usb else base

    def short_label(self) -> str:
        t_map = {
            "nvme": "NVMe",
            "ssd": "SSD",
            "hdd": "HDD",
            "unknown": "UNK",
        }
        base = t_map.get(self.drive_type, self.drive_type.upper())
        return f"{base} · USB" if self.is_usb else base


def _resolve_block_sys_dir(device_path: str) -> tuple[str, str, Path | None]:
    resolved = Path(os.path.realpath(device_path))
    sys_name = resolved.name

    direct_sys = Path("/sys/class/block") / sys_name
    if not direct_sys.exists():
        return sys_name, sys_name, None

    real_sys = Path(os.path.realpath(direct_sys))
    if (real_sys / "partition").exists():
        parent_sys = real_sys.parent
        return sys_name, parent_sys.name, parent_sys

    return sys_name, real_sys.name, real_sys


def _read_trimmed(path: Path) -> str | None:
    try:
        val = path.read_text(encoding="utf-8", errors="replace").strip()
        return val or None
    except OSError:
        return None


def _read_size_bytes(base_dev_path: str, base_name: str) -> int | None:
    fd: int | None = None
    try:
        fd = os.open(base_dev_path, os.O_RDONLY | getattr(os, "O_NONBLOCK", 0))
        st = os.fstat(fd)
        if st.st_size > 0:
            return int(st.st_size)
        buf = fcntl.ioctl(fd, BLKGETSIZE64, bytearray(8))
        if isinstance(buf, int):
            val = buf
        else:
            val = int(struct.unpack("Q", buf)[0])
        if val > 0:
            return val
    except OSError:
        pass
    finally:
        if fd is not None:
            try:
                os.close(fd)
            except OSError:
                pass

    sectors_raw = _read_trimmed(Path("/sys/block") / base_name / "size")
    if sectors_raw and sectors_raw.isdigit():
        return int(sectors_raw) * 512
    return None


def _lsblk_meta(base_dev_path: str) -> dict[str, str | None]:
    try:
        proc = subprocess.run(
            ["lsblk", "-d", "-n", "-o", "TRAN,ROTA,MODEL,SERIAL", base_dev_path],
            capture_output=True,
            text=True,
            check=False,
            timeout=1.5,
        )
    except OSError:
        return {"tran": None, "rota": None, "model": None, "serial": None}

    if proc.returncode != 0 or not proc.stdout.strip():
        return {"tran": None, "rota": None, "model": None, "serial": None}

    line = proc.stdout.strip().splitlines()[0]
    parts = line.split(None, 3)
    return {
        "tran": parts[0].strip().lower() if len(parts) > 0 and parts[0].strip() else None,
        "rota": parts[1].strip() if len(parts) > 1 and parts[1].strip() else None,
        "model": parts[2].strip() if len(parts) > 2 and parts[2].strip() else None,
        "serial": parts[3].strip() if len(parts) > 3 and parts[3].strip() else None,
    }


def _by_id_meta(base_dev_path: str) -> tuple[str | None, str | None]:
    by_id_dir = Path("/dev/disk/by-id")
    if not by_id_dir.exists():
        return None, None

    target_real = os.path.realpath(base_dev_path)
    try:
        links = sorted(by_id_dir.iterdir())
    except OSError:
        return None, None

    for link in links:
        if link.name.startswith("wwn-"):
            continue
        try:
            if os.path.realpath(link) != target_real:
                continue
        except OSError:
            continue

        cleaned = re.sub(r"^(ata|nvme|usb|scsi)-", "", link.name)
        if "_" not in cleaned:
            continue
        left, right = cleaned.rsplit("_", 1)
        serial = right.strip() or None
        model = left.replace("_", " ").strip() or None
        if model or serial:
            return model, serial

    return None, None


def _udev_serial(base_dev_path: str) -> str | None:
    try:
        proc = subprocess.run(
            ["udevadm", "info", "--query=property", "--name", base_dev_path],
            capture_output=True,
            text=True,
            check=False,
            timeout=1.5,
        )
    except OSError:
        return None

    if proc.returncode != 0 or not proc.stdout:
        return None

    props: dict[str, str] = {}
    for line in proc.stdout.splitlines():
        if "=" in line:
            k, v = line.split("=", 1)
            props[k.strip()] = v.strip()

    return props.get("ID_SERIAL_SHORT") or props.get("ID_SERIAL") or None


def detect_device_profile(device_path: str) -> DeviceProfile:
    sys_name, base_name, base_sys = _resolve_block_sys_dir(device_path)
    base_dev_path = f"/dev/{base_name}" if base_name else device_path

    dev_chain = os.path.realpath(base_sys) if base_sys is not None else ""
    chain_parts = set(dev_chain.split("/"))

    is_usb = "usb" in chain_parts or base_name.startswith("usb")
    rot_raw = _read_trimmed(base_sys / "queue" / "rotational") if base_sys else None
    rotational: int | None = int(rot_raw) if rot_raw in ("0", "1") else None
    model = _read_trimmed(base_sys / "device" / "model") if base_sys else None
    serial: str | None = None

    fb = _lsblk_meta(base_dev_path)
    if not is_usb and fb["tran"] == "usb":
        is_usb = True
    if rotational is None and fb["rota"] in ("0", "1"):
        rotational = int(fb["rota"])
    if not model and fb["model"]:
        model = fb["model"]
    if fb["serial"]:
        serial = fb["serial"]

    by_id_model, by_id_serial = _by_id_meta(base_dev_path)
    if not model:
        model = by_id_model
    if not serial:
        serial = by_id_serial
    if not serial:
        serial = _udev_serial(base_dev_path)

    if base_name.startswith("nvme") or "nvme" in chain_parts:
        drive_type = "nvme"
        transport = "usb" if is_usb else "nvme"
    elif rotational == 1:
        drive_type = "hdd"
        transport = "usb" if is_usb else ("sata" if "ata" in dev_chain else "scsi")
    elif rotational == 0:
        drive_type = "ssd"
        transport = "usb" if is_usb else ("sata" if "ata" in dev_chain else "scsi")
    else:
        drive_type = "unknown"
        transport = "usb" if is_usb else "unknown"

    size_bytes = _read_size_bytes(base_dev_path, base_name)

    return DeviceProfile(
        device_path=device_path,
        sys_name=sys_name,
        base_device=base_dev_path,
        drive_type=drive_type,
        is_usb=is_usb,
        transport=transport,
        rotational=rotational,
        model=model,
        serial=serial,
        size_bytes=size_bytes,
    )


def profile_to_json(profile: DeviceProfile) -> str:
    return json.dumps(profile.to_dict(), ensure_ascii=False, indent=2)
