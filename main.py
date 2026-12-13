import os
import sys
from pathlib import Path

from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QApplication, QMessageBox

from data_layer.store import DataStore
from devices import load_devices_into_store
from i18n import Translator
from io_scanner import DirectIoScanner, ScanConfig
from smart_reader import refresh_device_smart_into_store
from ui.main_window import MainWindow
from ui.summary_dialog import ScanSummaryDialog


class _ScannerNotifier(QObject):
    error_occurred = Signal(str)
    scan_finished_naturally = Signal()


def main() -> int:
    app = QApplication(sys.argv)
    qss_path = Path(__file__).parent / "ui" / "theme.qss"
    if qss_path.exists():
        app.setStyleSheet(qss_path.read_text(encoding="utf-8"))

    translator = Translator(lang="pl")
    store = DataStore(tr=translator)
    is_root = os.geteuid() == 0

    disks = load_devices_into_store(store, include_virtual=False)

    def refresh_smart_for_device(device_path: str) -> None:
        res = refresh_device_smart_into_store(store, device_path, use_sudo=False)
        if res.permission_denied and not is_root:
            refresh_device_smart_into_store(store, device_path, use_sudo=True)

    if is_root:
        for d in disks:
            refresh_smart_for_device(d.path)

    notifier = _ScannerNotifier()
    notifier.error_occurred.connect(
        lambda msg: QMessageBox.warning(None, translator.t("app_title"), msg)
    )

    scanner = DirectIoScanner(
        store=store,
        config=ScanConfig(),
        on_error=notifier.error_occurred.emit,
    )

    def build_scan_config() -> ScanConfig:
        base = scanner.config
        return ScanConfig(
            block_size=window.current_block_size(),
            align=base.align,
            slow_threshold_ms=base.slow_threshold_ms,
            batch_size=base.batch_size,
            start_lba=base.start_lba,
            max_bytes=window.current_max_bytes(),
            random_sample_count=window.current_random_sample_count(),
        )

    def start_scan_for_device(device_path: str) -> None:
        nonlocal manual_stop
        manual_stop = False
        scanner.start(device_path, config=build_scan_config())

    manual_stop = False

    def stop_scan() -> None:
        nonlocal manual_stop
        manual_stop = True
        if scanner.is_running():
            scanner.stop()
        store.set_scan_running(False)

    def toggle_scan() -> None:
        nonlocal manual_stop
        if scanner.is_running():
            manual_stop = True
            scanner.pause()
            return
        manual_stop = False
        snap = store.snapshot_for_ui()
        dev = snap.get("selected_device")
        if not dev:
            QMessageBox.information(None, translator.t("app_title"), translator.t("device_none"))
            return
        scanner.start(dev, config=build_scan_config(), resume=True)

    app.aboutToQuit.connect(scanner.stop)

    window = MainWindow(
        store=store,
        tr=translator,
        on_toggle_scan=toggle_scan,
        on_stop_scan=stop_scan,
        on_start_scan_for_device=start_scan_for_device,
        on_refresh_smart=refresh_smart_for_device,
    )
    def _on_scan_finished_naturally() -> None:
        if manual_stop:
            return
        snap = store.snapshot_for_ui()
        if not snap.get("samples"):
            return
        dlg = ScanSummaryDialog(snap, lang=translator.lang, parent=window)
        dlg.exec()

    notifier.scan_finished_naturally.connect(_on_scan_finished_naturally)

    orig_set_running = store.set_scan_running

    def _wrapped_set_running(running: bool) -> None:
        was_running = bool(store.snapshot_for_ui().get("scan_running"))
        orig_set_running(running)
        if was_running and not running and not manual_stop:
            notifier.scan_finished_naturally.emit()

    store.set_scan_running = _wrapped_set_running  # type: ignore[method-assign]

    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
