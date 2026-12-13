from __future__ import annotations

from dataclasses import dataclass, asdict
from datetime import datetime, timezone
import ctypes
import errno
import fcntl
import io
import json
import math
import mmap
import os
from pathlib import Path
import random
import re
import statistics
import struct
import time

from device_profile import detect_device_profile

BLKGETSIZE64 = 0x80081272


@dataclass(frozen=True)
class BlockCalibrationStats:
    block_size: int
    samples_count: int
    errors_count: int
    latency_min_ms: float
    latency_median_ms: float
    latency_p95_ms: float
    latency_max_ms: float
    throughput_median_mbs: float
    throughput_max_mbs: float
    recommended_slow_threshold_ms: float
    vs_reference_ratio: float | None


@dataclass
class CalibrationBaseline:
    created_at: str
    device_path: str
    device_size_bytes: int
    drive_type: str
    is_usb: bool
    align: int
    blocks: list[BlockCalibrationStats]
    model: str | None = None
    serial: str | None = None

    def to_dict(self) -> dict[str, object]:
        return {
            "schema_version": 1,
            "created_at": self.created_at,
            "device_path": self.device_path,
            "device_size_bytes": self.device_size_bytes,
            "model": self.model,
            "serial": self.serial,
            "drive_type": self.drive_type,
            "is_usb": self.is_usb,
            "align": self.align,
            "blocks": [asdict(b) for b in self.blocks],
        }

    @classmethod
    def from_dict(cls, data: dict[str, object]) -> CalibrationBaseline:
        raw_blocks = data.get("blocks")
        blocks: list[BlockCalibrationStats] = []
        if isinstance(raw_blocks, list):
            for b in raw_blocks:
                if not isinstance(b, dict):
                    continue
                ratio_raw = b.get("vs_reference_ratio")
                blocks.append(
                    BlockCalibrationStats(
                        block_size=int(b.get("block_size", 0)),
                        samples_count=int(b.get("samples_count", 0)),
                        errors_count=int(b.get("errors_count", 0)),
                        latency_min_ms=float(b.get("latency_min_ms", 0.0)),
                        latency_median_ms=float(b.get("latency_median_ms", 0.0)),
                        latency_p95_ms=float(b.get("latency_p95_ms", 0.0)),
                        latency_max_ms=float(b.get("latency_max_ms", 0.0)),
                        throughput_median_mbs=float(b.get("throughput_median_mbs", 0.0)),
                        throughput_max_mbs=float(b.get("throughput_max_mbs", 0.0)),
                        recommended_slow_threshold_ms=float(b.get("recommended_slow_threshold_ms", 0.0)),
                        vs_reference_ratio=float(ratio_raw) if ratio_raw is not None else None,
                    )
                )
        return cls(
            created_at=str(data.get("created_at", "")),
            device_path=str(data.get("device_path", "")),
            device_size_bytes=int(data.get("device_size_bytes", 0)),
            model=str(data["model"]) if data.get("model") else None,
            serial=str(data["serial"]) if data.get("serial") else None,
            drive_type=str(data.get("drive_type", "unknown")),
            is_usb=bool(data.get("is_usb", False)),
            align=int(data.get("align", 4096)),
            blocks=blocks,
        )


class _AlignedBuffer:
    def __init__(self, size: int, align: int = 4096) -> None:
        self.size = max(align, ((size + align - 1) // align) * align)
        self._raw = mmap.mmap(-1, self.size + align)
        raw_mv = memoryview(self._raw)
        try:
            buf_ptr = ctypes.c_char.from_buffer(self._raw)
            ptr_val = ctypes.addressof(buf_ptr)
            offset = (-ptr_val) % align
        except Exception:
            offset = (-id(self._raw)) % align
        self._view = raw_mv[offset : offset + self.size]

    @property
    def view(self) -> memoryview:
        return self._view

    def close(self) -> None:
        self._view.release()
        self._raw.close()


def _get_device_size_bytes(fd: int) -> int:
    try:
        st = os.fstat(fd)
        if st.st_size > 0:
            return int(st.st_size)
    except OSError:
        pass
    try:
        arg = bytearray(8)
        res = fcntl.ioctl(fd, BLKGETSIZE64, arg)
        val = int(struct.unpack("Q", arg)[0])
        if val > 0:
            return val
        if isinstance(res, int) and res > 0:
            return res
    except OSError:
        pass
    return 0


def _reference_latency_ms(block_size: int, drive_type: str, is_usb: bool) -> float:
    profiles = {
        "nvme": (0.25, 2500.0),
        "ssd": (0.80, 450.0),
        "hdd": (12.00, 120.0),
        "unknown": (4.00, 200.0),
    }
    base_ms, ref_mbs = profiles.get(drive_type, profiles["unknown"])
    usb_add_ms = 0.4 if (is_usb and drive_type == "nvme") else (2.0 if is_usb else 0.0)
    mib = block_size / (1024 * 1024)
    xfer_ms = (mib / ref_mbs) * 1000.0
    return base_ms + usb_add_ms + xfer_ms


def _percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = min(len(ordered) - 1, max(0, int(round((pct / 100.0) * (len(ordered) - 1)))))
    return ordered[idx]


def run_quick_calibration(
    device_path: str,
    *,
    drive_type: str | None = None,
    is_usb: bool | None = None,
    block_sizes: tuple[int, ...] = (65536, 262144, 1048576, 4194304),
    samples_per_block: int = 16,
    align: int = 4096,
    seed: int | None = 42,
    tolerance_factor: float = 1.75,
) -> CalibrationBaseline:
    ident = detect_device_profile(device_path)
    eff_drive_type = drive_type if drive_type is not None else ident.drive_type
    eff_is_usb = is_usb if is_usb is not None else ident.is_usb

    rng = random.Random(seed)
    flags = os.O_RDONLY | getattr(os, "O_DIRECT", 0)
    fd = os.open(device_path, flags)
    stream = io.FileIO(fd, mode="r", closefd=False)

    try:
        total_size = _get_device_size_bytes(fd)
        if total_size <= align:
            raise RuntimeError(f"Nieprawidłowy rozmiar urządzenia: {device_path}")

        block_results: list[BlockCalibrationStats] = []

        for raw_bs in block_sizes:
            bs = max(align, (int(raw_bs) // align) * align)
            if bs > total_size:
                continue

            max_offset = ((total_size - bs) // align) * align
            slots = max(1, (max_offset // align) + 1)

            latencies_ms: list[float] = []
            throughputs_mbs: list[float] = []
            errors = 0

            buf = _AlignedBuffer(bs, align=align)
            try:
                for _ in range(samples_per_block):
                    slot_idx = rng.randrange(slots)
                    offset = slot_idx * align

                    t0_ns = time.perf_counter_ns()
                    try:
                        os.lseek(fd, offset, os.SEEK_SET)
                        read_bytes = stream.readinto(buf.view)
                    except OSError as exc:
                        if exc.errno in (errno.EIO, errno.EFAULT, errno.ENODATA, errno.ENOMEDIUM):
                            errors += 1
                            continue
                        raise
                    t1_ns = time.perf_counter_ns()

                    if not read_bytes or read_bytes <= 0:
                        errors += 1
                        continue

                    elapsed_ns = max(1, t1_ns - t0_ns)
                    lat_ms = elapsed_ns / 1_000_000.0
                    mbs = (read_bytes / (1024 * 1024)) / (elapsed_ns / 1_000_000_000.0)

                    latencies_ms.append(lat_ms)
                    throughputs_mbs.append(mbs)
            finally:
                buf.close()

            if latencies_ms:
                med_lat = statistics.median(latencies_ms)
                p95_lat = _percentile(latencies_ms, 95.0)
                min_lat = min(latencies_ms)
                max_lat = max(latencies_ms)
                med_mbs = statistics.median(throughputs_mbs)
                max_mbs = max(throughputs_mbs)

                ref_ms = _reference_latency_ms(bs, eff_drive_type, eff_is_usb)
                ratio = round(med_lat / ref_ms, 2) if ref_ms > 0 else None
                rec_slow = round(max(med_lat * tolerance_factor, p95_lat * 1.25), 2)
            else:
                med_lat = p95_lat = min_lat = max_lat = med_mbs = max_mbs = 0.0
                rec_slow = 0.0
                ratio = None

            block_results.append(
                BlockCalibrationStats(
                    block_size=bs,
                    samples_count=len(latencies_ms),
                    errors_count=errors,
                    latency_min_ms=round(min_lat, 3),
                    latency_median_ms=round(med_lat, 3),
                    latency_p95_ms=round(p95_lat, 3),
                    latency_max_ms=round(max_lat, 3),
                    throughput_median_mbs=round(med_mbs, 2),
                    throughput_max_mbs=round(max_mbs, 2),
                    recommended_slow_threshold_ms=rec_slow,
                    vs_reference_ratio=ratio,
                )
            )

        return CalibrationBaseline(
            created_at=datetime.now(timezone.utc).isoformat(),
            device_path=device_path,
            device_size_bytes=total_size,
            drive_type=eff_drive_type,
            is_usb=eff_is_usb,
            align=align,
            blocks=block_results,
            model=ident.model,
            serial=ident.serial,
        )
    finally:
        stream.close()
        os.close(fd)


def threshold_for_block_size(
    baseline: CalibrationBaseline | None,
    block_size: int,
    *,
    drive_type: str = "unknown",
    is_usb: bool = False,
    fallback_ms: float = 50.0,
    min_threshold_ms: float = 1.0,
    log_scale: bool = True,
) -> float:
    if block_size <= 0:
        return max(min_threshold_ms, float(fallback_ms))

    if baseline is not None and baseline.blocks:
        valid: list[BlockCalibrationStats] = sorted(
            (
                b
                for b in baseline.blocks
                if b.block_size > 0 and b.samples_count > 0 and b.recommended_slow_threshold_ms > 0
            ),
            key=lambda b: b.block_size,
        )
        if valid:
            for item in valid:
                if item.block_size == block_size:
                    return round(max(min_threshold_ms, item.recommended_slow_threshold_ms), 3)

            first = valid[0]
            if block_size < first.block_size:
                return round(max(min_threshold_ms, first.recommended_slow_threshold_ms), 3)

            last = valid[-1]
            if block_size > last.block_size:
                if len(valid) >= 2:
                    prev = valid[-2]
                    delta_b = max(1, last.block_size - prev.block_size)
                    delta_t = max(0.0, last.recommended_slow_threshold_ms - prev.recommended_slow_threshold_ms)
                    slope_per_byte = delta_t / delta_b
                    extrapolated = last.recommended_slow_threshold_ms + (block_size - last.block_size) * slope_per_byte
                else:
                    extrapolated = last.recommended_slow_threshold_ms * min(block_size / last.block_size, 4.0)
                return round(max(min_threshold_ms, extrapolated), 3)

            def axis(x: int) -> float:
                return math.log2(x) if log_scale else float(x)

            target_x = axis(block_size)
            for left, right in zip(valid, valid[1:]):
                if left.block_size <= block_size <= right.block_size:
                    x0, x1 = axis(left.block_size), axis(right.block_size)
                    y0, y1 = left.recommended_slow_threshold_ms, right.recommended_slow_threshold_ms
                    if x1 == x0:
                        val = y0
                    else:
                        t = (target_x - x0) / (x1 - x0)
                        val = y0 + t * (y1 - y0)
                    return round(max(min_threshold_ms, val), 3)

    ref_ms = _reference_latency_ms(block_size, drive_type, is_usb)
    computed = max(float(fallback_ms), ref_ms * 1.75)
    return round(max(min_threshold_ms, computed), 3)


def _slugify(text: str | None, fallback: str = "unknown") -> str:
    if not text:
        return fallback
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", text.strip()).strip("_").lower()
    return cleaned or fallback


def baselines_dir(project_root: str | Path | None = None) -> Path:
    if project_root is not None:
        return Path(project_root) / "baselines"
    return Path("/var/lib/kitty-disklab2/baselines")


def _transport_tag(drive_type: str | None = None, is_usb: bool = False, transport: str | None = None) -> str:
    if transport:
        return _slugify(transport, "unknown")
    if is_usb:
        return "usb"
    if drive_type == "nvme":
        return "nvme"
    return "local"


def _build_latest_filename(
    model: str | None,
    size_bytes: int,
    *,
    drive_type: str | None = None,
    is_usb: bool = False,
    transport: str | None = None,
) -> str:
    model_slug = _slugify(model, "unknown_model")
    size_tag = f"{round(size_bytes / (1024**3))}gib" if size_bytes > 0 else "0gib"
    t_tag = _transport_tag(drive_type=drive_type, is_usb=is_usb, transport=transport)
    return f"latest_{model_slug}_{size_tag}_{t_tag}.json"



def save_calibration_baseline(
    baseline: CalibrationBaseline,
    *,
    project_root: str | Path | None = None,
    fallback_model: str | None = None,
) -> tuple[Path, Path]:
    ident = detect_device_profile(baseline.device_path)

    resolved_model = baseline.model or ident.model or fallback_model
    resolved_serial = baseline.serial or ident.serial
    resolved_size = (
        baseline.device_size_bytes
        if baseline.device_size_bytes > 0
        else int(ident.size_bytes or 0)
    )

    baseline.model = resolved_model
    baseline.serial = resolved_serial
    if resolved_size > 0:
        baseline.device_size_bytes = resolved_size

    out_dir = baselines_dir(project_root)
    out_dir.mkdir(parents=True, exist_ok=True)

    model_slug = _slugify(resolved_model, "unknown_model")
    serial_slug = _slugify(resolved_serial, "noserial")
    size_tag = f"{round(resolved_size / (1024**3))}gib" if resolved_size > 0 else "0gib"
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")

    history_path = out_dir / f"{model_slug}_{size_tag}_{serial_slug}_{stamp}.json"
    latest_path = out_dir / _build_latest_filename(resolved_model, resolved_size, drive_type=baseline.drive_type, is_usb=baseline.is_usb, transport=ident.transport)

    payload = json.dumps(baseline.to_dict(), ensure_ascii=False, indent=2) + "\n"
    history_path.write_text(payload, encoding="utf-8")
    latest_path.write_text(payload, encoding="utf-8")
    return history_path, latest_path


def load_calibration_baseline(
    device_path: str | None = None,
    *,
    model: str | None = None,
    size_bytes: int | None = None,
    explicit_path: str | Path | None = None,
    project_root: str | Path | None = None,
) -> CalibrationBaseline | None:
    if explicit_path is not None:
        p = Path(explicit_path)
        if not p.exists():
            return None
        data = json.loads(p.read_text(encoding="utf-8"))
        return CalibrationBaseline.from_dict(data)

    out_dir = baselines_dir(project_root)
    if not out_dir.exists():
        return None

    resolved_model = model
    resolved_size = size_bytes

    if device_path and (resolved_model is None or resolved_size is None):
        ident = detect_device_profile(device_path)
        if resolved_model is None:
            resolved_model = ident.model
        if resolved_size is None:
            resolved_size = ident.size_bytes

    transport_hint: str | None = None
    is_usb_hint = False
    drive_type_hint: str | None = None
    if device_path:
        ident_hint = detect_device_profile(device_path)
        transport_hint = ident_hint.transport
        is_usb_hint = ident_hint.is_usb
        drive_type_hint = ident_hint.drive_type
        if resolved_model is None:
            resolved_model = ident_hint.model
        if resolved_size is None:
            resolved_size = ident_hint.size_bytes

    if resolved_model or (resolved_size and resolved_size > 0):
        latest_candidate = out_dir / _build_latest_filename(
            resolved_model,
            int(resolved_size or 0),
            drive_type=drive_type_hint,
            is_usb=is_usb_hint,
            transport=transport_hint,
        )
        if latest_candidate.exists():
            data = json.loads(latest_candidate.read_text(encoding="utf-8"))
            return CalibrationBaseline.from_dict(data)

    if resolved_model:
        model_slug = _slugify(resolved_model, "unknown_model")
        matches = sorted(
            (p for p in out_dir.glob(f"{model_slug}_*.json") if not p.name.startswith("latest_")),
            reverse=True,
        )
        for m_path in matches:
            try:
                data = json.loads(m_path.read_text(encoding="utf-8"))
                return CalibrationBaseline.from_dict(data)
            except (OSError, json.JSONDecodeError):
                continue

    return None


def ensure_device_baseline(
    device_path: str,
    *,
    force_recalibrate: bool = False,
    project_root: str | Path | None = None,
    block_sizes: tuple[int, ...] = (65536, 262144, 1048576, 4194304),
    samples_per_block: int = 16,
) -> tuple[CalibrationBaseline, bool]:
    """Zwraca (baseline, was_calibrated). Kalibruje tylko przy braku pliku lub force_recalibrate=True."""
    profile = detect_device_profile(device_path)
    if not force_recalibrate:
        existing = load_calibration_baseline(
            device_path,
            model=profile.model,
            size_bytes=profile.size_bytes,
            project_root=project_root,
        )
        if existing is not None:
            return existing, False

    calibrated = run_quick_calibration(
        device_path,
        drive_type=profile.drive_type,
        is_usb=profile.is_usb,
        block_sizes=block_sizes,
        samples_per_block=samples_per_block,
    )
    save_calibration_baseline(calibrated, project_root=project_root, fallback_model=profile.model)
    return calibrated, True
