from copy import deepcopy
from dataclasses import dataclass, field
from threading import Lock
from typing import Any

from data_layer.models import DiskTileData, ScanSample, SmartReportData
from i18n import Translator

BUCKET_KEYS = ["<=5ms", "<=20ms", "<=50ms", "<=150ms", ">150ms", "UNC"]
VISUAL_BUCKET_COUNT = 4096


@dataclass
class DataStore:
    """Warstwa pośrednia: przyjmuje dane z modułów/workerów i udostępnia spójny stan dla GUI."""

    tr: Translator = field(default_factory=lambda: Translator(lang="pl"), repr=False)
    _lock: Lock = field(default_factory=Lock, repr=False)
    selected_device: str | None = None
    scan_running: bool = False
    progress_pct: float = 0.0
    eta_text: str = "--:--"
    disks: list[DiskTileData] = field(default_factory=list)
    smart_by_device: dict[str, SmartReportData] = field(default_factory=dict)
    _raw_smart_by_device: dict[str, dict[str, Any]] = field(default_factory=dict, repr=False)
    samples: list[ScanSample] = field(default_factory=list)
    active_block_size: int = 0
    visual_start_offset: int = 0
    visual_end_offset: int = 0
    visual_sector_size: int = 512
    device_profile_label: str = "-"
    active_slow_threshold_ms: float = 0.0
    latency_buckets: dict[str, int] = field(default_factory=lambda: {k: 0 for k in BUCKET_KEYS})

    # Statystyki skanu aktualizowane przy dopisywaniu partii próbek.
    sample_count: int = 0
    latency_sum: float = 0.0
    latency_max: float = 0.0
    speed_count: int = 0
    speed_sum: float = 0.0
    speed_min: float = 0.0
    speed_max: float = 0.0

    # Odpowiedniki positive_speeds używane przez ChartTab.
    positive_speed_count: int = 0
    positive_speed_sum: float = 0.0
    speed_min_after_first: float = 0.0
    first_positive_speed_seen: bool = False

    unc_count: int = 0

    # Lekki akumulator przestrzenny przeznaczony wyłącznie do wizualizacji.
    visual_buckets: list[dict[str, Any]] = field(
        default_factory=lambda: [
            {
                "speed_sum": 0.0,
                "speed_count": 0,
                "speed_min": None,
                "speed_max": 0.0,
                "ok_count": 0,
                "slow_count": 0,
                "unc_count": 0,
            }
            for _ in range(VISUAL_BUCKET_COUNT)
        ],
        repr=False,
    )

    revision: int = 0
    scan_started_epoch: float | None = None
    scan_duration_sec: float | None = None
    scan_completed: bool = False

    def set_language(self, lang_code: str) -> None:
        from assessment import parse_and_assess_smart

        with self._lock:
            self.tr.set_language(lang_code)
            updated_reports: dict[str, SmartReportData] = {}
            for dev_path, raw in self._raw_smart_by_device.items():
                parsed = parse_and_assess_smart(
                    device_path=dev_path,
                    data=raw.get("data", {}),
                    returncode=int(raw.get("returncode", 0)),
                    stderr_fallback=str(raw.get("stderr", "")),
                    tr=self.tr,
                )
                updated_reports[dev_path] = parsed.report
                for disk in self.disks:
                    if disk.path == dev_path:
                        disk.health_status = parsed.report.status
                        disk.health_score = parsed.report.score

            self.smart_by_device.update(updated_reports)
            self.revision += 1

    def set_raw_smart_result(
        self,
        device_path: str,
        data: dict[str, Any],
        returncode: int,
        stderr: str = "",
    ) -> SmartReportData:
        from assessment import parse_and_assess_smart

        with self._lock:
            self._raw_smart_by_device[device_path] = {
                "data": data,
                "returncode": returncode,
                "stderr": stderr,
            }
            parsed = parse_and_assess_smart(
                device_path=device_path,
                data=data,
                returncode=returncode,
                stderr_fallback=stderr,
                tr=self.tr,
            )
            self.smart_by_device[device_path] = parsed.report
            for disk in self.disks:
                if disk.path == device_path:
                    disk.health_status = parsed.report.status
                    disk.health_score = parsed.report.score
                    if parsed.temp_c is not None:
                        disk.temp_c = parsed.temp_c
            self.revision += 1
            return parsed.report

    def set_disks(self, disks: list[DiskTileData]) -> None:
        with self._lock:
            self.disks = list(disks)
            if self.selected_device is None and disks:
                self.selected_device = disks[0].path
            self.revision += 1

    def set_smart_report(self, report: SmartReportData) -> None:
        with self._lock:
            self.smart_by_device[report.device_path] = report
            for disk in self.disks:
                if disk.path == report.device_path:
                    disk.health_status = report.status
                    disk.health_score = report.score
            self.revision += 1

    def select_device(self, device_path: str) -> None:
        with self._lock:
            self.selected_device = device_path
            self.scan_running = False
            self.scan_started_epoch = None
            self.scan_duration_sec = None
            self.scan_completed = False
            self.samples.clear()
            self.visual_start_offset = 0
            self.visual_end_offset = 0
            self.progress_pct = 0.0
            self.eta_text = "--:--"
            for key in BUCKET_KEYS:
                self.latency_buckets[key] = 0
            self._reset_scan_statistics()
            self.revision += 1

    def _reset_scan_statistics(self) -> None:
        self.sample_count = 0
        self.latency_sum = 0.0
        self.latency_max = 0.0
        self.speed_count = 0
        self.speed_sum = 0.0
        self.speed_min = 0.0
        self.speed_max = 0.0
        self.positive_speed_count = 0
        self.positive_speed_sum = 0.0
        self.speed_min_after_first = 0.0
        self.first_positive_speed_seen = False
        self.unc_count = 0
        self.visual_buckets = [
            {
                "speed_sum": 0.0,
                "speed_count": 0,
                "speed_min": None,
                "speed_max": 0.0,
                "ok_count": 0,
                "slow_count": 0,
                "unc_count": 0,
            }
            for _ in range(VISUAL_BUCKET_COUNT)
        ]

    def _accumulate_visual_sample(self, item: ScanSample) -> None:
        """Aktualizuje agregat przestrzenny bez przetwarzania historii."""
        try:
            lba = int(item.lba)
            speed = float(item.throughput_mbs)
        except (TypeError, ValueError, OverflowError):
            return

        if lba < 0:
            return

        start = self.visual_start_offset
        end = self.visual_end_offset
        sector = self.visual_sector_size

        if end <= start or sector <= 0:
            return

        sample_offset = lba * sector

        if sample_offset < start or sample_offset >= end:
            return

        span = end - start
        index = ((sample_offset - start) * VISUAL_BUCKET_COUNT) // span
        index = min(VISUAL_BUCKET_COUNT - 1, max(0, index))

        bucket = self.visual_buckets[index]

        status = str(item.status or "OK").upper()
        if status == "UNC":
            bucket["unc_count"] += 1
            return
        if status == "SLOW":
            bucket["slow_count"] += 1
        else:
            bucket["ok_count"] += 1

        if speed < 0.0:
            return

        bucket["speed_sum"] += speed
        bucket["speed_count"] += 1
        current_min = bucket["speed_min"]
        bucket["speed_min"] = speed if current_min is None else min(current_min, speed)
        bucket["speed_max"] = max(bucket["speed_max"], speed)

    def set_visual_scan_range(
        self,
        start_offset: int,
        end_offset: int,
        sector_size: int,
    ) -> None:
        """Ustawia stały zakres przestrzenny agregacji wizualnej."""
        start = int(start_offset)
        end = int(end_offset)
        sector = int(sector_size)

        if start < 0 or end <= start or sector <= 0:
            raise ValueError("Nieprawidłowy zakres wizualny skanu")

        with self._lock:
            self.visual_start_offset = start
            self.visual_end_offset = end
            self.visual_sector_size = sector
            self.revision += 1

    def set_active_block_size(self, block_size: int) -> None:
        with self._lock:
            self.active_block_size = int(block_size)
            self.revision += 1

    def set_scan_profile_meta(self, profile_label: str, slow_threshold_ms: float) -> None:
        with self._lock:
            self.device_profile_label = str(profile_label or "-")
            self.active_slow_threshold_ms = float(slow_threshold_ms or 0.0)
            self.revision += 1

    def set_scan_running(self, running: bool) -> None:
        with self._lock:
            self.scan_running = running
            self.revision += 1

    def set_scan_timing(
        self,
        started_epoch: float,
        duration_sec: float,
        *,
        completed: bool,
    ) -> None:
        with self._lock:
            self.scan_started_epoch = float(started_epoch)
            self.scan_duration_sec = max(0.0, float(duration_sec))
            self.scan_completed = bool(completed)
            self.revision += 1

    def reset_scan(self) -> None:
        with self._lock:
            self.scan_running = False
            self.scan_started_epoch = None
            self.scan_duration_sec = None
            self.scan_completed = False
            self.samples.clear()
            self.visual_start_offset = 0
            self.visual_end_offset = 0
            self.progress_pct = 0.0
            self.eta_text = "--:--"
            for key in BUCKET_KEYS:
                self.latency_buckets[key] = 0
            self._reset_scan_statistics()
            self.revision += 1

    def append_scan_batch(
        self,
        batch: list[ScanSample],
        progress_pct: float,
        eta_text: str,
        running: bool | None = None,
    ) -> None:
        with self._lock:
            self.samples.extend(batch)
            self.progress_pct = max(0.0, min(100.0, progress_pct))
            self.eta_text = eta_text
            if running is not None:
                self.scan_running = running
            for item in batch:
                bucket = self._bucket_for(item)
                self.latency_buckets[bucket] = self.latency_buckets.get(bucket, 0) + 1

                self.sample_count += 1
                self.latency_sum += float(item.latency_ms)
                self.latency_max = max(self.latency_max, float(item.latency_ms))

                if item.status == "UNC":
                    self.unc_count += 1

                self._accumulate_visual_sample(item)

                speed = float(item.throughput_mbs)
                if speed >= 0.0:
                    self.speed_sum += speed
                    self.speed_count += 1
                    if speed > 0.05:
                        self.positive_speed_count += 1
                        self.positive_speed_sum += speed

                        if not self.first_positive_speed_seen:
                            self.first_positive_speed_seen = True
                        else:
                            if (
                                self.speed_min_after_first == 0.0
                                or speed < self.speed_min_after_first
                            ):
                                self.speed_min_after_first = speed

                        if self.speed_min == 0.0 or speed < self.speed_min:
                            self.speed_min = speed
                        self.speed_max = max(self.speed_max, speed)

            self.revision += 1

    @staticmethod
    def _bucket_for(item: ScanSample) -> str:
        if item.status == "UNC":
            return "UNC"
        if item.latency_ms <= 5.0:
            return "<=5ms"
        if item.latency_ms <= 20.0:
            return "<=20ms"
        if item.latency_ms <= 50.0:
            return "<=50ms"
        if item.latency_ms <= 150.0:
            return "<=150ms"
        return ">150ms"

    def scan_state_flags(self) -> tuple[bool, bool]:
        """Zwraca lekkie flagi stanu skanu bez kopiowania historii próbek."""
        with self._lock:
            return self.scan_running, self.scan_completed

    def get_revision(self) -> int:
        """Zwraca numer rewizji bez kopiowania danych interfejsu."""
        with self._lock:
            return self.revision

    def get_visual_buckets_snapshot(self) -> tuple[tuple, ...]:
        """Zwraca spójny, niemutowalny snapshot agregatów wykresu."""
        with self._lock:
            return tuple(
                (
                    bucket["speed_sum"],
                    bucket["speed_count"],
                    bucket["speed_min"],
                    bucket["speed_max"],
                    bucket["ok_count"],
                    bucket["slow_count"],
                    bucket["unc_count"],
                )
                for bucket in self.visual_buckets
            )

    def snapshot_for_ui(self) -> dict[str, Any]:
        with self._lock:
            selected_smart = (
                self.smart_by_device.get(self.selected_device)
                if self.selected_device
                else None
            )
            raw_smart = (
                self._raw_smart_by_device.get(self.selected_device)
                if self.selected_device
                else None
            )
            if not isinstance(raw_smart, dict):
                raw_smart = {}

            return {
                "lang": self.tr.lang,
                "revision": self.revision,
                "selected_device": self.selected_device,
                "scan_running": self.scan_running,
                "scan_started_epoch": self.scan_started_epoch,
                "scan_duration_sec": self.scan_duration_sec,
                "scan_completed": self.scan_completed,
                "progress_pct": self.progress_pct,
                "eta_text": self.eta_text,
                "disks": list(self.disks),
                "smart": selected_smart,
                "smart_raw": deepcopy(raw_smart.get("data")),
                "smart_raw_returncode": raw_smart.get("returncode"),
                "smart_raw_stderr": str(raw_smart.get("stderr") or ""),
                "samples": list(self.samples),
                "block_size": self.active_block_size,
                "visual_start_offset": self.visual_start_offset,
                "visual_end_offset": self.visual_end_offset,
                "visual_sector_size": self.visual_sector_size,
                "profile_label": self.device_profile_label,
                "slow_threshold_ms": self.active_slow_threshold_ms,
                "block_size": self.active_block_size,
                "buckets": dict(self.latency_buckets),
                "statistics": {
                    "sample_count": self.sample_count,
                    "latency_sum": self.latency_sum,
                    "latency_max": self.latency_max,
                    "speed_count": self.speed_count,
                    "speed_sum": self.speed_sum,
                    "speed_min": self.speed_min,
                    "speed_max": self.speed_max,
                    "positive_speed_count": self.positive_speed_count,
                    "positive_speed_sum": self.positive_speed_sum,
                    "speed_min_after_first": self.speed_min_after_first,
                    "first_positive_speed_seen": self.first_positive_speed_seen,
                    "unc_count": self.unc_count,
                },
            }
