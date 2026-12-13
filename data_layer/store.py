from dataclasses import dataclass, field
from threading import Lock
from typing import Any

from data_layer.models import DiskTileData, ScanSample, SmartReportData
from i18n import Translator

BUCKET_KEYS = ["<=5ms", "<=20ms", "<=50ms", "<=150ms", ">150ms", "UNC"]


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
    device_profile_label: str = "-"
    active_slow_threshold_ms: float = 0.0
    latency_buckets: dict[str, int] = field(default_factory=lambda: {k: 0 for k in BUCKET_KEYS})
    revision: int = 0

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
            self.samples.clear()
            self.progress_pct = 0.0
            self.eta_text = "--:--"
            for key in BUCKET_KEYS:
                self.latency_buckets[key] = 0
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

    def reset_scan(self) -> None:
        with self._lock:
            self.scan_running = False
            self.samples.clear()
            self.progress_pct = 0.0
            self.eta_text = "--:--"
            for key in BUCKET_KEYS:
                self.latency_buckets[key] = 0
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

    def snapshot_for_ui(self) -> dict[str, Any]:
        with self._lock:
            selected_smart = (
                self.smart_by_device.get(self.selected_device)
                if self.selected_device
                else None
            )
            return {
                "lang": self.tr.lang,
                "revision": self.revision,
                "selected_device": self.selected_device,
                "scan_running": self.scan_running,
                "progress_pct": self.progress_pct,
                "eta_text": self.eta_text,
                "disks": list(self.disks),
                "smart": selected_smart,
                "samples": list(self.samples),
                "block_size": self.active_block_size,
                "profile_label": self.device_profile_label,
                "slow_threshold_ms": self.active_slow_threshold_ms,
                "block_size": self.active_block_size,
                "buckets": dict(self.latency_buckets),
            }
