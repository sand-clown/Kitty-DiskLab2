from datetime import datetime
import json
from pathlib import Path
import re
from typing import Any
import os
import sys
from pathlib import Path

from PySide6.QtCore import QObject, Qt, Signal
from version import APP_VERSION
from PySide6.QtWidgets import QApplication, QMessageBox

from data_layer.store import DataStore
from devices import load_devices_into_store
from i18n import Translator
from io_scanner import DirectIoScanner, ScanConfig
from smart_reader import refresh_device_smart_into_store
from ui.main_window import MainWindow
from ui.summary_dialog import ScanSummaryDialog
from update_checker import start_background_update_check


class _ScannerNotifier(QObject):
    error_occurred = Signal(str)
    scan_finished_naturally = Signal()
    sync_summary_requested = Signal()
    update_available = Signal(str, str)


def main() -> int:
    if len(sys.argv) > 1 and sys.argv[1] in {"version", "devices", "inspect"}:
        from cli import main as cli_main
        return cli_main(sys.argv[1:])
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

    known_paths: set[str] = {d.path for d in disks}
    if is_root:
        for d in disks:
            refresh_smart_for_device(d.path)
    def refresh_disks_list() -> None:
        nonlocal known_paths
        current = load_devices_into_store(store, include_virtual=False)
        current_paths = {d.path for d in current}
        if is_root:
            for d in current:
                if d.path not in known_paths:
                    refresh_smart_for_device(d.path)
        known_paths = current_paths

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
        on_refresh_disks=refresh_disks_list,
    )
    reports_dir = Path("/var/lib/kitty-disklab2/reports")
    reports_by_device: dict[str, dict[str, Any]] = {}

    def _safe_slug(dev_path: str) -> str:
        return re.sub(r"[^A-Za-z0-9._-]+", "_", dev_path.strip("/")) or "device"

    def _find_latest_report_on_disk(dev_path: str) -> dict[str, Any] | None:
        if not dev_path or not reports_dir.is_dir():
            return None
        prefix = f"{_safe_slug(dev_path)}_"
        for path in sorted(reports_dir.glob(f"{prefix}*.json"), reverse=True):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    return data
            except (OSError, ValueError):
                continue
        return None

    def _autosave_report_json(dev_path: str, report_dict: dict[str, Any]) -> None:
        try:
            reports_dir.mkdir(parents=True, exist_ok=True)
            stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            out_path = reports_dir / f"{_safe_slug(dev_path)}_{stamp}.json"
            out_path.write_text(
                json.dumps(report_dict, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        except OSError:
            pass

    def _get_or_load_report(dev_path: str) -> dict[str, Any] | None:
        if not dev_path:
            return None
        if dev_path in reports_by_device:
            return reports_by_device[dev_path]
        disk_rep = _find_latest_report_on_disk(dev_path)
        if disk_rep is not None:
            reports_by_device[dev_path] = disk_rep
            return disk_rep
        return None

    def _sync_summary_button() -> None:
        snap = store.snapshot_for_ui()
        dev = str(snap.get("selected_device") or "")
        rep = _get_or_load_report(dev)
        ts = str(rep.get("generated_at") or "") if isinstance(rep, dict) else ""
        window.set_summary_available(dev or None, rep is not None, ts)

    def _show_report_dialog(
        dev_path: str,
        report_dict: dict[str, Any] | None = None,
        snap: dict[str, Any] | None = None,
    ) -> None:
        dlg = ScanSummaryDialog(snap or {}, lang=translator.lang, parent=window)
        if isinstance(report_dict, dict):
            dlg.report_data = report_dict
            dlg.txt_report.setPlainText(dlg._format_readable_report())
        dlg.exec()
        def _on_update_available(latest_tag: str, release_url: str) -> None:
            msg = QMessageBox(window)
            msg.setIcon(QMessageBox.Icon.Information)
            msg.setWindowTitle(translator.t("app_title"))
            msg.setTextFormat(Qt.TextFormat.RichText)
            msg.setText(
                f"Dostępna jest nowa wersja <b>{latest_tag}</b> (obecnie zainstalowana: v{APP_VERSION}).<br>"
                f"<a href='{release_url}'>Otwórz stronę wydania na GitHubie</a>"
            )
            msg.setTextInteractionFlags(Qt.TextInteractionFlag.TextBrowserInteraction)
            msg.exec()

        notifier.update_available.connect(_on_update_available)
        start_background_update_check(notifier.update_available.emit)
        _sync_summary_button()
    def _on_open_summary_for_device(dev_path: str) -> None:
        try:
            rep = _get_or_load_report(dev_path)
            if rep is None:
                return
            snap = dict(store.snapshot_for_ui())
            snap.setdefault("random_sample_count", window.current_random_sample_count())
            _show_report_dialog(dev_path, report_dict=rep, snap=snap)
        except Exception as exc:
            print(f"[Kitty-DiskLab2] Błąd otwierania raportu dla {dev_path}: {exc}", file=sys.stderr)

    window.on_open_summary = _on_open_summary_for_device
    window.on_sync_summary_state = _sync_summary_button

    def _on_scan_finished_naturally() -> None:
        try:
            if manual_stop:
                return
            snap = dict(store.snapshot_for_ui())
            snap["random_sample_count"] = window.current_random_sample_count()
            samples = snap.get("samples") or []
            dev = str(snap.get("selected_device") or getattr(scanner, "_last_device_path", "") or "")
            if not samples or not dev:
                return
            snap["selected_device"] = dev
            builder_dlg = ScanSummaryDialog(snap, lang=translator.lang, parent=window)
            report_dict = builder_dlg.report_data
            reports_by_device[dev] = report_dict
            _autosave_report_json(dev, report_dict)
            _sync_summary_button()
            _show_report_dialog(dev, report_dict=report_dict, snap=snap)
        except Exception as exc:
            print(f"[Kitty-DiskLab2] Błąd generowania/zapisu raportu: {exc}", file=sys.stderr)

    notifier.scan_finished_naturally.connect(_on_scan_finished_naturally)
    notifier.sync_summary_requested.connect(_sync_summary_button)

    orig_set_running = store.set_scan_running
    orig_append_batch = store.append_scan_batch

    def _emit_running_transition(was_running: bool, now_running: bool) -> None:
        if was_running and not now_running and not manual_stop:
            notifier.scan_finished_naturally.emit()
        else:
            notifier.sync_summary_requested.emit()

    def _wrapped_set_running(running: bool) -> None:
        was_running = bool(store.snapshot_for_ui().get("scan_running"))
        orig_set_running(running)
        now_running = bool(store.snapshot_for_ui().get("scan_running"))
        _emit_running_transition(was_running, now_running)

    def _wrapped_append_scan_batch(batch, progress_pct, eta_text, running=None):
        was_running = bool(store.snapshot_for_ui().get("scan_running"))
        orig_append_batch(batch, progress_pct, eta_text, running=running)
        now_running = bool(store.snapshot_for_ui().get("scan_running"))
        _emit_running_transition(was_running, now_running)

    store.set_scan_running = _wrapped_set_running  # type: ignore[method-assign]
    store.append_scan_batch = _wrapped_append_scan_batch  # type: ignore[method-assign]

    _sync_summary_button()
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
