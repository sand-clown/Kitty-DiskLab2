from datetime import datetime
import json
from pathlib import Path
import re
from typing import Any
import os
import pwd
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
from core.rwa_adapter import snap_to_rwa_v2
from core.bridge_profile_paths import bridge_profile_bundle_candidates
from update_checker import start_background_update_check


def _load_bridge_profile_service():
    """Ładuje lokalne profile mostków USB-SATA z bezpiecznym fallbackiem."""
    override = os.environ.get("KDL_USB_SATA_PROFILE_BUNDLE")

    if override:
        profile_home = Path.home()
    else:
        # pkexec uruchamia proces jako root. PKEXEC_UID wskazuje
        # użytkownika, który wywołał launcher.
        pkexec_uid = os.environ.get("PKEXEC_UID")
        try:
            profile_home = (
                Path(pwd.getpwuid(int(pkexec_uid)).pw_dir)
                if pkexec_uid
                else Path.home()
            )
        except (ValueError, KeyError, OSError):
            profile_home = Path.home()

    candidates = bridge_profile_bundle_candidates(
        profile_home,
        override=override,
    )

    try:
        from core.bridge_profile_service import BridgeProfileService
    except Exception as exc:
        print(
            f"[Kitty-DiskLab2] Nie można załadować modułu profili USB-SATA: {exc}",
            file=sys.stderr,
        )
        return None

    for index, bundle_path in enumerate(candidates):
        if not bundle_path.is_file():
            if override:
                print(
                    f"[Kitty-DiskLab2] Nie znaleziono wskazanego pakietu profili: {bundle_path}",
                    file=sys.stderr,
                )
            continue

        try:
            service = BridgeProfileService.load(bundle_path)
            print(
                f"[Kitty-DiskLab2] Załadowano profile mostków USB-SATA: {bundle_path}",
                file=sys.stderr,
            )
            return service
        except Exception as exc:
            print(
                f"[Kitty-DiskLab2] Nie można załadować pakietu {bundle_path}: {exc}",
                file=sys.stderr,
            )

            # Jawny override jest wiążący. Nie przechodzimy wtedy
            # automatycznie do innego pakietu.
            if override:
                return None

            if index + 1 < len(candidates):
                print(
                    "[Kitty-DiskLab2] Próba użycia pakietu zapasowego.",
                    file=sys.stderr,
                )

    return None


def build_disk_report(dev: str, snap: dict | None = None) -> dict:
    snap_data = dict(snap or {})
    samples = list(snap_data.get("samples") or [])
    count = len(samples)

    latencies = [float(getattr(s, "latency_ms", 0.0) or 0.0) for s in samples]
    speeds = [
        float(getattr(s, "throughput_mbs", 0.0) or 0.0)
        for s in samples
        if float(getattr(s, "throughput_mbs", 0.0) or 0.0) > 0.05
    ]
    unc_count = sum(
        1 for s in samples if str(getattr(s, "status", "OK") or "OK").upper() == "UNC"
    )

    avg_lat = (sum(latencies) / count) if count else 0.0
    max_lat = max(latencies, default=0.0)
    min_spd = min(speeds, default=0.0)
    max_spd = max(speeds, default=0.0)
    avg_spd = (sum(speeds) / len(speeds)) if speeds else 0.0

    kat_report = None
    try:
        from data_layer.kat_classifier import run_kat_analysis
        kat_report = run_kat_analysis(samples, snap=snap_data)
    except Exception:
        kat_report = None

    report: dict = {
        "device": str(dev or snap_data.get("selected_device") or ""),
        "samples_count": count,
        "progress_pct": float(snap_data.get("progress_pct") or 0.0),
        "block_size": int(snap_data.get("block_size") or 0),
        "profile_label": str(snap_data.get("profile_label") or "-"),
        "avg_latency_ms": round(avg_lat, 2),
        "max_latency_ms": round(max_lat, 2),
        "min_throughput_mbs": round(min_spd, 1),
        "max_throughput_mbs": round(max_spd, 1),
        "avg_throughput_mbs": round(avg_spd, 1),
        "unc_count": unc_count,
        "kat": kat_report,
    }

    try:
        from ui.tab_chart import compute_surface_speed_profile, compute_uniformity_pct
        report["uniformity_pct"] = compute_uniformity_pct(speeds)
        report["surface_profile"] = compute_surface_speed_profile(speeds)
    except Exception:
        pass

    from data_layer.kat_classifier import run_kat_analysis
    def _collect_macacz_metadata() -> dict:
        info: dict = {}
        if isinstance(snap_data, dict):
            for k in (
                "access_mode",
                "scan_mode",
                "io_op",
                "drive_type",
                "is_usb",
                "start_lba",
                "end_lba",
                "total_bytes",
                "logical_block_size",
                "device",
            ):
                if k in snap_data and snap_data.get(k) is not None:
                    info[k] = snap_data.get(k)

        dev_path = info.get("device") or (snap_data.get("device") if isinstance(snap_data, dict) else None)
        if dev_path:
            try:
                import macacz as _macacz
                inspect_fn = getattr(_macacz, "inspect_device", None)
                if callable(inspect_fn):
                    mac_obj = inspect_fn(dev_path)
                    if mac_obj is not None:
                        mac_dict = mac_obj.to_dict() if callable(getattr(mac_obj, "to_dict", None)) else {}
                        if isinstance(mac_dict, dict):
                            for k, v in mac_dict.items():
                                if v is not None and k not in info:
                                    info[k] = v
                        for attr in (
                            "device",
                            "base_device",
                            "drive_type",
                            "connection",
                            "bus_detail",
                            "protocol",
                            "rotational",
                            "logical_sector_bytes",
                            "physical_sector_bytes",
                            "size_bytes",
                            "model",
                        ):
                            val = getattr(mac_obj, attr, None)
                            if val is not None and info.get(attr) is None:
                                info[attr] = val
                        if callable(getattr(mac_obj, "is_usb", None)):
                            info["is_usb"] = bool(mac_obj.is_usb())
                        elif str(info.get("connection") or "").lower() == "usb":
                            info["is_usb"] = True
            except Exception:
                pass

        if info.get("logical_block_size") is None and info.get("logical_sector_bytes") is not None:
            info["logical_block_size"] = info["logical_sector_bytes"]
        if info.get("total_bytes") is None and info.get("size_bytes") is not None:
            info["total_bytes"] = info["size_bytes"]

        mode_raw = str(info.get("access_mode") or info.get("scan_mode") or "").lower()
        if "rand" in mode_raw or "los" in mode_raw:
            info["access_mode"] = "random"
        elif "seq" in mode_raw or "sekw" in mode_raw:
            info["access_mode"] = "sequential"

        op_raw = str(info.get("io_op") or "").lower()
        if "write" in op_raw or "zapis" in op_raw:
            info["io_op"] = "write"
        elif "read" in op_raw or "odczyt" in op_raw:
            info["io_op"] = "read"

        if "is_usb" in info:
            info["is_usb"] = bool(info["is_usb"])

        return info

    macacz_info = _collect_macacz_metadata()
    kat_report = run_kat_analysis(samples, snap=snap_data, macacz_info=macacz_info)
    return report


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
    bridge_profile_service = _load_bridge_profile_service()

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
        bridge_profile_service=bridge_profile_service,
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
        ts = ""
        if isinstance(rep, dict):
            meta = rep.get("meta") if isinstance(rep.get("meta"), dict) else {}
            ts = str(rep.get("generated_at") or meta.get("created_at") or "")
        window.set_summary_available(dev or None, rep is not None, ts)

    def _show_report_dialog(
        dev_path: str,
        report_dict: dict[str, Any] | None = None,
        snap: dict[str, Any] | None = None,
    ) -> None:
        canonical_rwa = None
        if isinstance(report_dict, dict):
            if (
                report_dict.get("schema_version") in (1, 2)
                and all(
                    isinstance(report_dict.get(key), dict)
                    for key in ("device", "scan", "measurements", "metrics")
                )
            ):
                canonical_rwa = report_dict
            elif isinstance(report_dict.get("rwa"), dict):
                canonical_rwa = report_dict["rwa"]

        dlg = ScanSummaryDialog(
            snap or {},
            lang=translator.lang,
            parent=window,
            bridge_profile_service=bridge_profile_service,
            rwa=canonical_rwa,
        )
        if isinstance(report_dict, dict):
            dlg.report_data = report_dict
            dlg.txt_report.setPlainText(dlg._format_readable_report())
        dlg.exec()

    def _on_open_summary_for_device(dev_path: str) -> None:
        try:
            rep = _get_or_load_report(dev_path)
            if rep is None:
                return
            snap = dict(store.snapshot_for_ui())
            snap_device = str(snap.get("selected_device") or "")
            if snap_device != str(dev_path):
                snap = {}
            else:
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

            # Jeden kanoniczny rekord RWA v2 dla całego raportu.
            rwa = snap_to_rwa_v2(
                snap,
                run_kat=True,
                bridge_profile_service=bridge_profile_service,
            )

            # Warstwa prezentacji otrzymuje ten sam rekord, bez budowania v1.
            presentation_dialog = ScanSummaryDialog(
                snap,
                lang=translator.lang,
                parent=window,
                bridge_profile_service=bridge_profile_service,
                rwa=rwa,
            )
            presentation = dict(presentation_dialog.report_data)
            presentation.pop("rwa", None)

            disk_rep = dict(rwa)
            disk_rep["presentation"] = presentation

            _autosave_report_json(dev, disk_rep)
            reports_by_device[dev] = disk_rep
            _sync_summary_button()

            # Wykorzystujemy już utworzony dialog — bez tworzenia drugiego okna.
            presentation_dialog.report_data = disk_rep
            presentation_dialog.txt_report.setPlainText(
                presentation_dialog._format_readable_report(disk_rep)
            )
            presentation_dialog.exec()
        except Exception as exc:
            print(f"[Kitty-DiskLab2] Błąd generowania/zapisu raportu: {exc}", file=sys.stderr)
    notifier.scan_finished_naturally.connect(_on_scan_finished_naturally)
    notifier.sync_summary_requested.connect(_sync_summary_button)

    orig_set_running = store.set_scan_running
    orig_append_batch = store.append_scan_batch

    def _emit_running_transition(
        was_running: bool,
        now_running: bool,
        scan_completed: bool,
    ) -> None:
        if (
            was_running
            and not now_running
            and not manual_stop
            and scan_completed
        ):
            notifier.scan_finished_naturally.emit()
        else:
            notifier.sync_summary_requested.emit()

    def _wrapped_set_running(running: bool) -> None:
        was_running, _ = store.scan_state_flags()
        orig_set_running(running)
        now_running, scan_completed = store.scan_state_flags()
        _emit_running_transition(was_running, now_running, scan_completed)

    def _wrapped_append_scan_batch(batch, progress_pct, eta_text, running=None):
        was_running, _ = store.scan_state_flags()
        orig_append_batch(batch, progress_pct, eta_text, running=running)
        now_running, scan_completed = store.scan_state_flags()
        _emit_running_transition(was_running, now_running, scan_completed)

    store.set_scan_running = _wrapped_set_running  # type: ignore[method-assign]
    store.append_scan_batch = _wrapped_append_scan_batch  # type: ignore[method-assign]

    _sync_summary_button()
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

    notifier.update_available.connect(_on_update_available, Qt.ConnectionType.QueuedConnection)
    start_background_update_check(notifier.update_available.emit)

    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
