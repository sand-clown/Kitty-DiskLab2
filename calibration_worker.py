from __future__ import annotations

from PySide6.QtCore import QThread, Signal

from calibration import CalibrationBaseline, ensure_device_baseline, threshold_for_block_size
from device_profile import detect_device_profile


class RecalibrateWorker(QThread):
    finished_calibration = Signal(object, str, float, str)
    failed_calibration = Signal(str)

    def __init__(
        self,
        device_path: str,
        *,
        block_size: int = 1048576,
        fallback_slow_ms: float = 50.0,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.device_path = device_path
        self.block_size = max(4096, int(block_size or 1048576))
        self.fallback_slow_ms = float(fallback_slow_ms or 50.0)

    def run(self) -> None:
        try:
            profile = detect_device_profile(self.device_path)
            baseline: CalibrationBaseline
            baseline, _was_calibrated = ensure_device_baseline(
                self.device_path,
                force_recalibrate=True,
            )
            slow_ms = threshold_for_block_size(
                baseline,
                self.block_size,
                drive_type=profile.drive_type,
                is_usb=profile.is_usb,
                fallback_ms=self.fallback_slow_ms,
            )
            info_txt = (
                f"{profile.model or 'Unknown'} "
                f"[{profile.short_label()} · {profile.transport}]"
            )
            self.finished_calibration.emit(
                baseline,
                profile.short_label(),
                float(slow_ms),
                info_txt,
            )
        except Exception as exc:
            self.failed_calibration.emit(str(exc))
