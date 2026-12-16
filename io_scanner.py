from __future__ import annotations

from calibration import ensure_device_baseline, threshold_for_block_size
from device_profile import detect_device_profile

from dataclasses import dataclass
import errno
import io
import random
import mmap
import os
import threading
import time
from typing import Callable

from data_layer.models import CellStatus, ScanSample
from data_layer.store import DataStore

DEFAULT_ALIGN = 4096
DEFAULT_BLOCK_SIZE = 1024 * 1024  # 1 MiB na krok skanowania


@dataclass
class ScanConfig:
    block_size: int = DEFAULT_BLOCK_SIZE
    align: int = DEFAULT_ALIGN
    slow_threshold_ms: float = 50.0
    batch_size: int = 16
    start_lba: int = 0
    max_bytes: int | None = None
    random_sample_count: int | None = None


def _get_block_device_size_bytes(fd: int, device_path: str) -> int:
    try:
        st = os.fstat(fd)
        if st.st_size > 0:
            return int(st.st_size)
    except OSError:
        pass

    try:
        end_pos = os.lseek(fd, 0, os.SEEK_END)
        os.lseek(fd, 0, os.SEEK_SET)
        if end_pos > 0:
            return int(end_pos)
    except OSError:
        pass

    sys_name = os.path.basename(os.path.realpath(device_path))
    sys_size = f"/sys/class/block/{sys_name}/size"
    try:
        with open(sys_size, "r", encoding="utf-8") as fh:
            sectors = int(fh.read().strip())
            if sectors > 0:
                return sectors * 512
    except OSError:
        pass

    return 0


class AlignedDirectBuffer:
    """Bufor w pamięci wyrównany do `align` bajtów na potrzeby `os.O_DIRECT`."""

    def __init__(self, size: int, align: int = DEFAULT_ALIGN) -> None:
        if size <= 0 or size % align != 0:
            raise ValueError(f"Rozmiar bufora ({size}) musi być dodatnią wielokrotnością {align}")
        self.size = size
        self.align = align
        self._mmap = mmap.mmap(-1, size + align)
        mv = memoryview(self._mmap)
        addr = ctypes_addressof_mmap(self._mmap)
        offset = (align - (addr % align)) % align
        self._view = mv[offset : offset + size]

    def view(self) -> memoryview:
        return self._view

    def close(self) -> None:
        self._view.release()
        self._mmap.close()


def ctypes_addressof_mmap(mm: mmap.mmap) -> int:
    import ctypes

    c_char_p = ctypes.POINTER(ctypes.c_char)
    buf = c_char_p()
    ctypes.pythonapi.PyObject_AsReadBuffer(ctypes.py_object(mm), ctypes.byref(buf), ctypes.byref(ctypes.c_ssize_t()))
    return ctypes.cast(buf, ctypes.c_void_p).value or 0


def _classify_status(latency_ms: float, slow_threshold_ms: float, failed: bool) -> CellStatus:
    if failed:
        return "UNC"
    if latency_ms > slow_threshold_ms:
        return "SLOW"
    return "OK"


def _format_eta(seconds_left: float) -> str:
    if seconds_left <= 0 or seconds_left == float("inf"):
        return "00:00"
    total_sec = int(seconds_left)
    mins, secs = divmod(total_sec, 60)
    hours, mins = divmod(mins, 60)
    if hours > 0:
        return f"{hours:02d}:{mins:02d}:{secs:02d}"
    return f"{mins:02d}:{secs:02d}"


class DirectIoScanner:
    """Skaner powierzchni dysku oparty o `os.O_DIRECT` i `time.perf_counter_ns()`."""

    def __init__(
        self,
        store: DataStore,
        config: ScanConfig | None = None,
        on_error: Callable[[str], None] | None = None,
    ) -> None:
        self.store = store
        self.config = config or ScanConfig()
        self.on_error = on_error
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._paused = False
        self._last_device_path: str | None = None
        self._resume_offset: int | None = None
        self._next_sample_idx: int = 0
        self._elapsed_scan_ns: int = 0
        self._scan_started_epoch: float | None = None

    def pause(self) -> None:
        self._paused = True
        self._stop_event.set()
        self.store.set_scan_running(False)

    def can_resume(self, device_path: str) -> bool:
        return (
            self._paused
            and self._last_device_path == device_path
            and self._resume_offset is not None
            and len(self.store.samples) > 0
        )

    def start(self, device_path: str, config: ScanConfig | None = None, *, resume: bool = False) -> None:
        allow_resume = resume and self.can_resume(device_path)
        self.stop()
        if config is not None and not allow_resume:
            self.config = config
        self._stop_event.clear()
        self._paused = False
        if not allow_resume:
            self._resume_offset = None
            self._next_sample_idx = 0
            self._elapsed_scan_ns = 0
            self._scan_started_epoch = None
            self.store.reset_scan()
        self._last_device_path = device_path
        self.store.set_scan_running(True)
        self._thread = threading.Thread(
            target=self._run,
            args=(device_path,),
            name=f"DirectIoScanner-{os.path.basename(device_path)}",
            daemon=True,
        )
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=2.0)
        self._thread = None

    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive() and not self._stop_event.is_set()

    def _run(self, device_path: str) -> None:
        cfg = self.config
        align = cfg.align
        block_size = max(align, (cfg.block_size // align) * align)
        self.store.set_active_block_size(block_size)
        profile = detect_device_profile(device_path)
        force_recal = bool(getattr(cfg, "force_recalibrate", False))
        baseline, _was_calibrated = ensure_device_baseline(
            device_path,
            force_recalibrate=force_recal,
        )
        if force_recal and hasattr(cfg, "force_recalibrate"):
            try:
                setattr(cfg, "force_recalibrate", False)
            except Exception:
                pass
        effective_slow_ms = threshold_for_block_size(baseline, block_size, drive_type=profile.drive_type, is_usb=profile.is_usb, fallback_ms=float(cfg.slow_threshold_ms))
        if hasattr(self.store, "set_scan_profile_meta"):
            self.store.set_scan_profile_meta(profile.short_label(), effective_slow_ms)
        sector_size = 512

        flags = os.O_RDONLY | getattr(os, "O_DIRECT", 0)
        fd: int | None = None
        stream: io.FileIO | None = None
        buf: AlignedDirectBuffer | None = None
        segment_start_ns: int | None = None
        finished_all = False
        completed_successfully = False

        try:
            fd = os.open(device_path, flags)
            stream = io.FileIO(fd, mode="r", closefd=False)
            total_size = _get_block_device_size_bytes(fd, device_path)
            if total_size <= 0:
                raise RuntimeError(f"Nie udało się ustalić rozmiaru urządzenia: {device_path}")

            start_offset = (cfg.start_lba * sector_size // align) * align
            end_offset = total_size if cfg.max_bytes is None else min(total_size, start_offset + cfg.max_bytes)
            end_offset = (end_offset // align) * align

            if end_offset <= start_offset:
                raise RuntimeError("Zakres skanowania jest pusty (end_offset <= start_offset)")

            buf = AlignedDirectBuffer(block_size, align=align)
            mv = buf.view()

            scan_span = max(1, end_offset - start_offset)
            self.store.set_visual_scan_range(
                start_offset,
                end_offset,
                sector_size,
            )
            is_fresh_start = not (self._resume_offset is not None and start_offset <= self._resume_offset < end_offset)

            if is_fresh_start and not self._stop_event.is_set():
                # Rozgrzewanie (~3 s): losowe odczyty w środkowej strefie (25%-75% zakresu),
                # aby wybudzić/rozkręcić napęd i odparkować głowice przed pomiarem od początku.
                span_lo = start_offset + (scan_span // 4)
                span_hi = start_offset + ((scan_span * 3) // 4)
                if span_hi <= span_lo:
                    span_lo, span_hi = start_offset, end_offset
                max_aligned_off = max(span_lo, ((span_hi - read_len_min) // align) * align) if (read_len_min := min(block_size, max(align, scan_span))) > 0 else span_lo
                warmup_rng = random.Random(os.getpid() ^ int(time.monotonic_ns() & 0xFFFFFFFF))
                warmup_deadline_ns = time.perf_counter_ns() + 3_000_000_000

                while time.perf_counter_ns() < warmup_deadline_ns and not self._stop_event.is_set():
                    if max_aligned_off > span_lo:
                        rand_off = span_lo + ((warmup_rng.randrange(0, (max_aligned_off - span_lo) // align + 1)) * align)
                    else:
                        rand_off = span_lo
                    w_len = min(block_size, max(align, ((end_offset - rand_off) // align) * align))
                    if w_len <= 0:
                        break
                    w_mv = mv if w_len == block_size else mv[:w_len]
                    try:
                        os.lseek(fd, rand_off, os.SEEK_SET)
                        stream.readinto(w_mv)
                    except OSError:
                        pass

            # Pomiar czasu aktywnego zaczyna się po rozgrzewaniu.
            # Przy wznowieniu zachowujemy poprzedni czas i datę rozpoczęcia.
            t_start_ns = time.perf_counter_ns()
            measured_bytes = 0
            if not self._stop_event.is_set():
                segment_start_ns = t_start_ns
                if self._scan_started_epoch is None:
                    self._scan_started_epoch = time.time()
            batch: list[ScanSample] = []
            sample_idx = self._next_sample_idx
            rand_count = int(getattr(cfg, "random_sample_count", 0) or 0)
            random_offsets: list[int] | None = None

            if rand_count > 0 and is_fresh_start:
                max_steps = max(1, ((end_offset - start_offset) // block_size))
                k = min(rand_count, max_steps)
                rng = random.Random(os.getpid() ^ int(time.monotonic_ns() & 0xFFFFFFFF))
                picked_steps = sorted(rng.sample(range(max_steps), k))
                random_offsets = [start_offset + step_i * block_size for step_i in picked_steps]
                rand_pos = 0
                total_plan_bytes = max(1, len(random_offsets) * block_size)
            else:
                rand_pos = 0
                total_plan_bytes = scan_span

            if not is_fresh_start and self._resume_offset is not None:
                offset = self._resume_offset
            else:
                offset = random_offsets[0] if random_offsets else start_offset

            while (
                (rand_pos < len(random_offsets)) if random_offsets is not None else (offset < end_offset)
            ) and not self._stop_event.is_set():
                if random_offsets is not None:
                    offset = random_offsets[rand_pos]
                    remaining = end_offset - offset
                    read_len = block_size if remaining >= block_size else (remaining // align) * align
                else:
                    remaining = end_offset - offset
                    read_len = block_size if remaining >= block_size else (remaining // align) * align
                if read_len <= 0:
                    break

                target_mv = mv if read_len == block_size else mv[:read_len]
                failed = False

                t0_ns = time.perf_counter_ns()
                try:
                    os.lseek(fd, offset, os.SEEK_SET)
                    bytes_read = stream.readinto(target_mv)
                    if bytes_read is None or bytes_read <= 0:
                        failed = True
                        bytes_read = 0
                except OSError as exc:
                    if exc.errno == errno.EBADF:
                        raise
                    failed = True
                    bytes_read = 0
                t1_ns = time.perf_counter_ns()

                elapsed_ns = max(1, t1_ns - t0_ns)
                latency_ms = elapsed_ns / 1_000_000.0
                seconds = elapsed_ns / 1_000_000_000.0
                throughput_mbs = (bytes_read / (1024 * 1024)) / seconds if (not failed and seconds > 0) else 0.0
                step_slow_ms = threshold_for_block_size(baseline, read_len, drive_type=profile.drive_type, is_usb=profile.is_usb, fallback_ms=float(cfg.slow_threshold_ms)) if read_len != block_size else effective_slow_ms
                status = _classify_status(latency_ms, step_slow_ms, failed)

                batch.append(
                    ScanSample(
                        index=sample_idx,
                        lba=offset // sector_size,
                        latency_ms=round(latency_ms, 3),
                        throughput_mbs=round(throughput_mbs, 2),
                        status=status,
                    )
                )
                sample_idx += 1
                self._next_sample_idx = sample_idx
                if random_offsets is not None:
                    rand_pos += 1
                    self._resume_offset = random_offsets[rand_pos] if rand_pos < len(random_offsets) else end_offset
                if not failed and bytes_read:
                    measured_bytes += int(bytes_read)
                if random_offsets is None:
                    if failed:
                        step_1m = 1024 * 1024
                        rel = max(0, offset - start_offset)
                        next_rel = ((rel // step_1m) + 1) * step_1m
                        next_off = start_offset + next_rel
                        next_off = ((next_off + align - 1) // align) * align
                        offset = min(end_offset, max(offset + max(align, read_len), next_off))
                    else:
                        offset += read_len
                    self._resume_offset = offset

                is_done_now = (
                    (rand_pos >= len(random_offsets))
                    if random_offsets is not None
                    else (offset >= end_offset)
                )

                if len(batch) >= cfg.batch_size or is_done_now:
                    if random_offsets is not None:
                        done_bytes = min(total_plan_bytes, rand_pos * block_size)
                        span_ref = max(1, total_plan_bytes)
                    else:
                        done_bytes = offset - start_offset
                        span_ref = max(1, scan_span)
                    pct = min(100.0, max(0.0, (done_bytes / span_ref) * 100.0))
                    elapsed_total_s = max(1e-6, (time.perf_counter_ns() - t_start_ns) / 1_000_000_000.0)
                    speed_bps = measured_bytes / elapsed_total_s
                    eta_s = (max(0, span_ref - done_bytes) / speed_bps) if speed_bps > 0 else 0.0
                    still_running = (not is_done_now) and (not self._stop_event.is_set())

                    self.store.append_scan_batch(
                        batch=batch,
                        progress_pct=pct,
                        eta_text=_format_eta(eta_s),
                        # Nie kończymy stanu scan_running przed zapisaniem
                        # końcowego czasu w bloku finally.
                        running=(still_running or is_done_now),
                    )
                    batch = []

            finished_all = (rand_pos >= len(random_offsets)) if random_offsets is not None else (offset >= end_offset)
            if not self._paused and finished_all:
                self._resume_offset = None
                self._next_sample_idx = 0
            if batch:
                done_bytes = (
                    min(total_plan_bytes, rand_pos * block_size)
                    if random_offsets is not None
                    else (offset - start_offset)
                )
                span_ref = total_plan_bytes if random_offsets is not None else scan_span
                pct = (done_bytes / max(1, span_ref)) * 100.0
                self.store.append_scan_batch(
                    batch=batch,
                    progress_pct=pct,
                    eta_text="00:00",
                    running=True,
                )

            completed_successfully = bool(finished_all)

        except Exception as exc:
            completed_successfully = False
            if self.on_error is not None:
                self.on_error(str(exc))
        finally:
            # Sumujemy wyłącznie aktywny fragment tego uruchomienia.
            # Pauza i rozgrzewanie nie zwiększają czasu pomiaru.
            if segment_start_ns is not None:
                self._elapsed_scan_ns += max(
                    0, time.perf_counter_ns() - segment_start_ns
                )

            # Czas publikujemy tylko po prawidłowym ukończeniu zakresu.
            # Błąd lub pauza nie tworzą kompletnego raportu.
            if completed_successfully and self._scan_started_epoch is not None:
                self.store.set_scan_timing(
                    self._scan_started_epoch,
                    self._elapsed_scan_ns / 1_000_000_000.0,
                    completed=True,
                )

            self.store.set_scan_running(False)
            if buf is not None:
                buf.close()
            if stream is not None:
                stream.close()
            if fd is not None:
                try:
                    os.close(fd)
                except OSError:
                    pass
