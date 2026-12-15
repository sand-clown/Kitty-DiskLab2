from __future__ import annotations

import json
import re
import subprocess
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any


VALID_DRIVE_TYPES = ("nvme", "ssd", "hdd", "unknown")
VALID_CONNECTIONS = ("nvme", "sata", "usb", "scsi", "unknown")
VALID_CONFIDENCES = ("high", "medium", "low", "unknown")
VALID_SOURCES = ("sysfs", "lsblk", "smart", "heuristic", "none")

_SSD_MODEL_PATTERNS = (
    r"\bSSD\b",
    r"\bNVME\b",
    r"\bM\.2\b",
    r"\bMSATA\b",
    r"\bWDS\d",
    r"\bSN\d{3,4}\b",
    r"\b8[5-8]0\s*(EVO|PRO|QVO)\b",
    r"\b9[7-9]0\s*(EVO|PRO)\b",
    r"\bKC\d{3,4}\b",
    r"\bMX\d{3,4}\b",
    r"\bBX\d{3,4}\b",
)

_HDD_MODEL_PATTERNS = (
    r"\bHDD\b",
    r"\bBARRACUDA\b",
    r"\bWD\s*RED\b",
    r"\bWD\s*PURPLE\b",
    r"\bWD\s*GOLD\b",
    r"\bULTRASTAR\b",
    r"\bEXOS\b",
    r"\bIRONWOLF\b",
)


@dataclass
class MacaczInfo:
    device: str
    base_device: str
    drive_type: str = "unknown"
    connection: str = "unknown"
    bus_detail: str = "unknown"
    protocol: str = "unknown"
    rotational: int | None = None
    sysfs_path: str | None = None
    logical_sector_bytes: int | None = None
    physical_sector_bytes: int | None = None
    size_bytes: int | None = None
    model: str | None = None
    serial: str | None = None
    wwn: str | None = None
    source: str = "unknown"
    confidence: str = "unknown"
    classification: dict[str, str] = field(
        default_factory=lambda: {
            "drive_type_source": "none",
            "connection_source": "none",
            "bus_detail_source": "none",
            "rotational_source": "none",
        }
    )

    @property
    def is_ssd(self) -> bool:
        return self.drive_type in ("ssd", "nvme")

    @property
    def is_usb(self) -> bool:
        return self.connection == "usb"

    def to_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        payload["is_ssd"] = self.is_ssd
        payload["is_usb"] = self.is_usb
        return payload


def split_device_and_base(device_or_name: str) -> tuple[str, str]:
    """Zwraca (ścieżka /dev/..., nazwa urządzenia bazowego bez partycji)."""
    raw = str(device_or_name or "").strip()
    name = raw[5:] if raw.startswith("/dev/") else raw
    name = name.strip("/")
    if not name:
        return "/dev/", ""

    m_nvme = re.match(r"^(nvme\d+n\d+)(?:p\d+)?$", name)
    if m_nvme:
        return f"/dev/{name}", m_nvme.group(1)

    m_indexed = re.match(r"^((?:mmcblk|loop|nb|md)\d+)(?:p\d+)?$", name)
    if m_indexed:
        return f"/dev/{name}", m_indexed.group(1)

    if re.match(r"^sr\d+$", name):
        return f"/dev/{name}", name

    m_part = re.match(r"^([a-z]+)\d+$", name)
    if m_part:
        return f"/dev/{name}", m_part.group(1)

    return f"/dev/{name}", name


def _read_sysfs_text(path: Path) -> str | None:
    try:
        if path.exists():
            return path.read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return None
    return None


def _read_sysfs_int(path: Path) -> int | None:
    txt = _read_sysfs_text(path)
    if txt is None:
        return None
    try:
        return int(txt)
    except ValueError:
        return None


def _collect_sysfs(base_device: str) -> dict[str, Any]:
    block_dir = Path("/sys/block") / base_device
    out: dict[str, Any] = {
        "present": block_dir.exists(),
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
    if not block_dir.exists():
        return out

    try:
        resolved = block_dir.resolve()
        out["sysfs_path"] = str(resolved)
        parts = [p.lower() for p in resolved.parts]
        out["chain_parts"] = parts
        out["has_usb"] = any(p.startswith("usb") for p in parts)
        out["has_nvme"] = "nvme" in parts or base_device.startswith("nvme")
        out["has_ata"] = any(re.match(r"^ata\d+$", p) for p in parts)
        out["has_scsi"] = "scsi" in parts or any(re.match(r"^\d+:\d+:\d+:\d+$", p) for p in parts)
    except OSError:
        out["sysfs_path"] = str(block_dir)

    rot = _read_sysfs_int(block_dir / "queue" / "rotational")
    if rot in (0, 1):
        out["rotational"] = rot

    lbs = _read_sysfs_int(block_dir / "queue" / "logical_block_size")
    if lbs and lbs > 0:
        out["logical_sector_bytes"] = lbs

    pbs = _read_sysfs_int(block_dir / "queue" / "physical_block_size")
    if pbs and pbs > 0:
        out["physical_sector_bytes"] = pbs

    sectors_512 = _read_sysfs_int(block_dir / "size")
    if sectors_512 is not None and sectors_512 >= 0:
        out["size_bytes"] = sectors_512 * 512

    for rel, key in (
        ("device/model", "model"),
        ("device/serial", "serial"),
        ("device/wwn", "wwn"),
    ):
        val = _read_sysfs_text(block_dir / rel)
        if val:
            out[key] = val

    return out


def _collect_lsblk(base_dev_path: str) -> dict[str, Any]:
    out: dict[str, Any] = {
        "tran": None,
        "rota": None,
        "model": None,
        "serial": None,
        "wwn": None,
        "size_bytes": None,
        "type": None,
    }
    try:
        proc = subprocess.run(
            ["lsblk", "-J", "-b", "-d", "-o", "NAME,TYPE,TRAN,ROTA,MODEL,SERIAL,WWN,SIZE", base_dev_path],
            capture_output=True,
            text=True,
            timeout=2.0,
            check=False,
        )
        if proc.returncode != 0 or not proc.stdout.strip():
            return out
        data = json.loads(proc.stdout)
        devs = data.get("blockdevices") or []
        if not devs or not isinstance(devs[0], dict):
            return out
        row = devs[0]
        tran = str(row.get("tran") or "").strip().lower()
        out["tran"] = tran or None
        rota_val = row.get("rota")
        if rota_val in (0, 1, True, False):
            out["rota"] = int(bool(rota_val))
        elif str(rota_val).strip() in ("0", "1"):
            out["rota"] = int(str(rota_val).strip())
        for k in ("model", "serial", "wwn", "type"):
            v = row.get(k)
            if v is not None and str(v).strip():
                out[k] = str(v).strip()
        sz = row.get("size")
        if isinstance(sz, (int, float)) and sz > 0:
            out["size_bytes"] = int(sz)
    except (OSError, subprocess.SubprocessError, ValueError, TypeError):
        return out
    return out


def _normalize_smart(smart_data: dict[str, Any] | None) -> dict[str, Any]:
    s = smart_data if isinstance(smart_data, dict) else {}
    proto = str(s.get("protocol") or s.get("transport") or s.get("interface") or "").strip().lower()
    model = str(s.get("model") or s.get("device_model") or "").strip() or None
    rpm_raw = s.get("rotation_rate")
    rpm = int(rpm_raw) if isinstance(rpm_raw, (int, float)) and not isinstance(rpm_raw, bool) else None

    wear_dict = s.get("ssd_wear_estimate") if isinstance(s.get("ssd_wear_estimate"), dict) else {}
    has_ssd_wear = any(
        s.get(k) is not None for k in ("percentage_used", "wear_percent", "available_spare")
    ) or (wear_dict.get("written_tb") is not None)

    return {
        "protocol": proto,
        "model": model,
        "rpm": rpm,
        "has_ssd_wear": has_ssd_wear,
    }


def _match_any(text: str, patterns: tuple[str, ...]) -> bool:
    up = text.upper()
    return any(re.search(pat, up) for pat in patterns)


def inspect_device(
    device: str,
    *,
    smart_data: dict[str, Any] | None = None,
    use_lsblk: bool = True,
) -> MacaczInfo:
    dev_path, base_dev = split_device_and_base(device)
    base_dev_path = f"/dev/{base_dev}" if base_dev else dev_path

    sys_info = _collect_sysfs(base_dev) if base_dev else {"present": False}
    blk_info = _collect_lsblk(base_dev_path) if (use_lsblk and base_dev) else {}
    smt_info = _normalize_smart(smart_data)

    info = MacaczInfo(
        device=dev_path,
        base_device=base_dev,
        sysfs_path=sys_info.get("sysfs_path"),
        logical_sector_bytes=sys_info.get("logical_sector_bytes"),
        physical_sector_bytes=sys_info.get("physical_sector_bytes"),
        size_bytes=sys_info.get("size_bytes") or blk_info.get("size_bytes"),
    )

    if sys_info.get("model"):
        info.model = sys_info["model"]
    elif blk_info.get("model"):
        info.model = blk_info["model"]
    elif smt_info.get("model"):
        info.model = smt_info["model"]

    info.serial = sys_info.get("serial") or blk_info.get("serial")
    info.wwn = sys_info.get("wwn") or blk_info.get("wwn")

    rot_source = "none"
    if sys_info.get("rotational") in (0, 1):
        info.rotational = sys_info["rotational"]
        rot_source = "sysfs"
    elif blk_info.get("rota") in (0, 1):
        info.rotational = blk_info["rota"]
        rot_source = "lsblk"

    conn_source = "none"
    bus_source = "none"
    tran_lsblk = str(blk_info.get("tran") or "").lower()
    proto_smart = str(smt_info.get("protocol") or "").lower()

    is_usb_conn = bool(sys_info.get("has_usb") or tran_lsblk == "usb" or "usb" in proto_smart)
    is_nvme_bus = bool(sys_info.get("has_nvme") or tran_lsblk == "nvme" or "nvme" in proto_smart)
    is_ata_bus = bool(sys_info.get("has_ata") or tran_lsblk == "sata" or "ata" in proto_smart or "sata" in proto_smart)
    is_scsi_bus = bool(sys_info.get("has_scsi") or tran_lsblk == "scsi" or "scsi" in proto_smart)

    if is_usb_conn:
        info.connection = "usb"
        conn_source = "sysfs" if sys_info.get("has_usb") else ("lsblk" if tran_lsblk == "usb" else "smart")
        if is_nvme_bus:
            info.bus_detail = "usb-nvme"
            info.protocol = "nvme"
            bus_source = conn_source
        elif is_ata_bus:
            info.bus_detail = "usb-sata"
            info.protocol = "sata"
            bus_source = conn_source
        else:
            info.bus_detail = "unknown"
            info.protocol = "scsi" if is_scsi_bus else "unknown"
            bus_source = "none"
    elif is_nvme_bus:
        info.connection = "nvme"
        info.bus_detail = "nvme"
        info.protocol = "nvme"
        conn_source = "sysfs" if sys_info.get("has_nvme") else ("lsblk" if tran_lsblk == "nvme" else "smart")
        bus_source = conn_source
    elif is_ata_bus:
        info.connection = "sata"
        info.bus_detail = "sata"
        info.protocol = "sata"
        conn_source = "sysfs" if sys_info.get("has_ata") else ("lsblk" if tran_lsblk == "sata" else "smart")
        bus_source = conn_source
    elif is_scsi_bus:
        info.connection = "scsi"
        info.bus_detail = "scsi"
        info.protocol = "scsi"
        conn_source = "sysfs" if sys_info.get("has_scsi") else ("lsblk" if tran_lsblk == "scsi" else "smart")
        bus_source = conn_source
    else:
        if base_dev.startswith("nvme"):
            info.connection = "nvme"
            info.bus_detail = "nvme"
            info.protocol = "nvme"
            conn_source = bus_source = "heuristic"
        elif re.match(r"^(sd|sr)[a-z]+$", base_dev):
            info.connection = "scsi"
            info.bus_detail = "unknown"
            info.protocol = "scsi"
            conn_source = bus_source = "heuristic"

    drive_source = "none"
    combined_label = " ".join(
        str(x or "")
        for x in (
            base_dev,
            info.model,
            smt_info.get("model"),
            info.sysfs_path,
        )
    )
    has_ssd_pattern = _match_any(combined_label, _SSD_MODEL_PATTERNS)
    has_hdd_pattern = _match_any(combined_label, _HDD_MODEL_PATTERNS)
    rpm = smt_info.get("rpm")
    has_positive_rpm = isinstance(rpm, int) and rpm > 0

    if info.connection == "nvme" or info.bus_detail == "usb-nvme" or base_dev.startswith("nvme"):
        info.drive_type = "nvme"
        drive_source = conn_source if conn_source != "none" else "heuristic"
    elif has_positive_rpm and not has_ssd_pattern:
        info.drive_type = "hdd"
        drive_source = "smart"
    elif smt_info.get("has_ssd_wear"):
        info.drive_type = "ssd"
        drive_source = "smart"
    elif info.rotational == 1 and not has_ssd_pattern:
        info.drive_type = "hdd"
        drive_source = rot_source if rot_source != "none" else "heuristic"
    elif info.rotational == 0:
        if has_hdd_pattern:
            info.drive_type = "hdd"
            drive_source = "heuristic"
        elif info.connection in ("sata", "nvme"):
            info.drive_type = "ssd"
            drive_source = rot_source if rot_source != "none" else "heuristic"
        elif has_ssd_pattern or info.connection == "usb" or info.model:
            info.drive_type = "ssd"
            drive_source = "heuristic" if has_ssd_pattern or info.model else (rot_source if rot_source != "none" else "heuristic")
        else:
            info.drive_type = "unknown"
            drive_source = "none"
    elif has_ssd_pattern:
        info.drive_type = "ssd"
        drive_source = "heuristic"
    elif has_hdd_pattern:
        info.drive_type = "hdd"
        drive_source = "heuristic"

    info.classification = {
        "drive_type_source": drive_source,
        "connection_source": conn_source,
        "bus_detail_source": bus_source,
        "rotational_source": rot_source,
    }

    if info.drive_type == "unknown" or drive_source == "none":
        info.source = "heuristic" if conn_source == "heuristic" else "unknown"
        info.confidence = "unknown"
    elif drive_source == "heuristic" or conn_source == "heuristic":
        info.source = "heuristic"
        info.confidence = "low"
    elif "sysfs" in (drive_source, conn_source) and drive_source in ("sysfs", "smart"):
        info.source = "sysfs" if drive_source == "sysfs" else "smart"
        info.confidence = "high"
    elif "lsblk" in (drive_source, conn_source, rot_source) or "smart" in (drive_source, conn_source):
        info.source = "lsblk" if "lsblk" in (drive_source, conn_source, rot_source) else "smart"
        info.confidence = "medium"
    else:
        info.source = "heuristic"
        info.confidence = "low"

    return info
