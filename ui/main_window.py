from PySide6.QtWidgets import QMessageBox, QPushButton
from calibration_worker import RecalibrateWorker
from collections.abc import Callable
from typing import Any
import time

from PySide6.QtCore import QTimer
from ui.about_dialog import AboutDialog, load_app_icon
from PySide6.QtWidgets import (
    QMessageBox,
    QToolButton,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QProgressBar,
    QPushButton,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from data_layer.store import DataStore
from io_scanner import DEFAULT_BLOCK_SIZE
from i18n import Translator
from ui.tab_chart import ChartTab
from ui.tab_disks import DisksTab
from ui.tab_grid import GridTab
from ui.tab_smart import SmartTab
from ui.tab_bridge import BridgeTab


class MainWindow(QMainWindow):
    def __init__(
        self,
        store: DataStore,
        tr: Translator,
        on_toggle_scan: Callable[[], None] | None = None,
        on_stop_scan: Callable[[], None] | None = None,
        on_start_scan_for_device: Callable[[str], None] | None = None,
        on_refresh_smart: Callable[[str], None] | None = None,
        on_open_summary: Callable[[str], None] | None = None,
        on_refresh_disks: Callable[[], None] | None = None,
        bridge_profile_service: Any | None = None,
    ) -> None:
        super().__init__()
        self.store = store
        self.tr = tr
        self.on_toggle_scan_cb = on_toggle_scan
        self.on_stop_scan_cb = on_stop_scan
        self.on_start_scan_for_device_cb = on_start_scan_for_device
        self.on_refresh_smart_cb = on_refresh_smart
        self.on_refresh_disks_cb = on_refresh_disks
        self.bridge_profile_service = bridge_profile_service
        self._disk_poll_ticks = 0
        self._last_revision = -1
        self._last_chart_render_time = 0.0
        self._last_lang = self.tr.lang

        self.resize(1220, 780)

        root = QWidget()
        self.setCentralWidget(root)
        main_layout = QVBoxLayout(root)
        main_layout.setContentsMargins(10, 10, 10, 10)
        main_layout.setSpacing(8)

        top_bar = QFrame()
        top_bar.setObjectName("TopBar")
        top_layout = QHBoxLayout(top_bar)
        top_layout.setContentsMargins(10, 6, 10, 6)

        self.lbl_device = QLabel()
        self.lbl_device.setStyleSheet("font-weight: bold;")
        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.lbl_eta = QLabel()

        self.btn_toggle = QPushButton()
        self.btn_toggle.setObjectName("PrimaryBtn")
        self.btn_toggle.clicked.connect(self._handle_toggle_scan)

        self.btn_stop = QPushButton()
        self.btn_stop.setObjectName("SecondaryBtn")
        self.btn_stop.clicked.connect(self._handle_stop_scan)

        self.btn_quit = QPushButton()
        self.btn_quit.setObjectName("SecondaryBtn")
        self.btn_quit.clicked.connect(self.close)

        self.lbl_lang = QLabel()
        self.combo_lang = QComboBox()
        for code in self.tr.available_languages():
            self.combo_lang.addItem(code.upper(), code)
        idx = self.combo_lang.findData(self.tr.lang)
        if idx >= 0:
            self.combo_lang.setCurrentIndex(idx)
        self.combo_lang.currentIndexChanged.connect(self._handle_lang_change)

        self._ensure_scanner_controls()
        if not hasattr(self, "btn_block_help"):
            self.btn_block_help = QToolButton()
            self.btn_block_help.setText("?")
            self.btn_block_help.setFixedSize(22, 22)
            self.btn_block_help.clicked.connect(self._show_block_size_help)
        top_layout.addWidget(self.lbl_device)
        top_layout.addWidget(self.lbl_block_size)
        top_layout.addWidget(self.cmb_block_size)
        top_layout.addWidget(self.btn_block_help)
        top_layout.addWidget(self.lbl_scan_limit)
        top_layout.addWidget(self.cmb_scan_limit)
        top_layout.addStretch()
        top_layout.addWidget(self.progress_bar, stretch=2)
        top_layout.addWidget(self.lbl_eta)
        top_layout.addWidget(self.btn_toggle)
        top_layout.addWidget(self.btn_stop)
        main_layout.addWidget(top_bar)

        self.tabs = QTabWidget()
        self.tab_disks = DisksTab(
            tr=self.tr,
            on_select_device_only=self._handle_select_only,
            on_select_and_scan=self._handle_select_and_scan,
            on_refresh_smart=self._handle_refresh_smart,
        )
        self.tab_chart = ChartTab(tr=self.tr)
        self.tab_smart = SmartTab(tr=self.tr)
        self.tab_grid = GridTab(tr=self.tr)
        self.tab_bridge = BridgeTab(
            tr=self.tr,
            bridge_profile_service=self.bridge_profile_service,
            snapshot_provider=self.store.snapshot_for_ui,
        )

        self.tabs.addTab(self.tab_disks, "")
        self.tabs.addTab(self.tab_chart, "")
        self.tabs.addTab(self.tab_smart, "")
        self.tabs.addTab(self.tab_grid, "")
        self.tabs.addTab(self.tab_bridge, "")
        self.tabs.currentChanged.connect(lambda _i: self._refresh(force=True))
        main_layout.addWidget(self.tabs)

        self._apply_static_translations()

        self.timer = QTimer(self)
        self.timer.setInterval(100)
        self.timer.timeout.connect(self._refresh)
        self.timer.start()
        self._attach_recalibrate_control()
        self._refresh(force=True)

    _BLOCK_SIZE_OPTIONS = [
        ("64 KiB", 64 * 1024),
        ("256 KiB", 256 * 1024),
        ("1 MiB", 1024 * 1024),
        ("4 MiB", 4 * 1024 * 1024),
    ]

    _SCAN_LIMIT_OPTIONS = [
        ("unlimited", None),
        ("512 MiB", 512 * 1024 * 1024),
        ("1 GiB", 1024 * 1024 * 1024),
        ("4 GiB", 4 * 1024 * 1024 * 1024),
        ("16 GiB", 16 * 1024 * 1024 * 1024),
        ("64 GiB", 64 * 1024 * 1024 * 1024),
    ]


    def _t_or(self, key: str, fallback: str) -> str:
        val = self.tr.t(key)
        return fallback if not val or val == key else val

    def _ensure_scanner_controls(self) -> None:
        if not hasattr(self, "lbl_block_size"):
            self.lbl_block_size = QLabel()
        if not hasattr(self, "cmb_block_size"):
            self.cmb_block_size = QComboBox()
        if not hasattr(self, "lbl_scan_limit"):
            self.lbl_scan_limit = QLabel()
        if not hasattr(self, "cmb_scan_limit"):
            self.cmb_scan_limit = QComboBox()

    def _populate_scanner_combos(self) -> None:
        self._ensure_scanner_controls()
        prev_block = self.current_block_size()
        prev_limit = self.current_max_bytes()

        self.cmb_block_size.blockSignals(True)
        self.cmb_block_size.clear()
        for label, size_bytes in self._BLOCK_SIZE_OPTIONS:
            self.cmb_block_size.addItem(label, size_bytes)
        idx_b = self.cmb_block_size.findData(prev_block)
        if idx_b < 0:
            idx_b = self.cmb_block_size.findData(DEFAULT_BLOCK_SIZE)
        if idx_b >= 0:
            self.cmb_block_size.setCurrentIndex(idx_b)
        self.cmb_block_size.blockSignals(False)

        unlimited_label = self._t_or(
            "scan_limit_unlimited",
            "Bez limitu" if self.tr.lang == "pl" else "Unlimited",
        )
        self.cmb_scan_limit.blockSignals(True)
        self.cmb_scan_limit.clear()
        for code_or_label, limit_bytes in self._SCAN_LIMIT_OPTIONS:
            text_label = unlimited_label if code_or_label == "unlimited" else code_or_label
            self.cmb_scan_limit.addItem(text_label, limit_bytes)
        quick_label = self._t_or(
            "scan_limit_random_quick",
            "Szybki losowy (250 próbek)" if self.tr.lang == "pl" else "Quick Random (250 samples)",
        )
        self.cmb_scan_limit.addItem(quick_label, "random_quick")
        idx_l = self.cmb_scan_limit.findData(prev_limit)
        if idx_l >= 0:
            self.cmb_scan_limit.setCurrentIndex(idx_l)
        self.cmb_scan_limit.blockSignals(False)

    def current_block_size(self) -> int:
        if not hasattr(self, "cmb_block_size"):
            return DEFAULT_BLOCK_SIZE
        val = self.cmb_block_size.currentData()
        return int(val) if isinstance(val, int) and val > 0 else DEFAULT_BLOCK_SIZE

    def current_max_bytes(self) -> int | None:
        if not hasattr(self, "cmb_scan_limit"):
            return None
        val = self.cmb_scan_limit.currentData()
        return int(val) if isinstance(val, int) and val > 0 else None

    def current_random_sample_count(self) -> int | None:
        if not hasattr(self, "cmb_scan_limit"):
            return None
        if self.cmb_scan_limit.currentData() == "random_quick":
            return 250
        return None

    def _handle_open_summary(self) -> None:
        snap = self.store.snapshot_for_ui()
        dev = snap.get("selected_device") or self._summary_device_path
        if dev and callable(self.on_open_summary):
            self.on_open_summary(str(dev))

    def set_summary_available(
        self,
        device_path: str | None,
        available: bool,
        timestamp_label: str = "",
    ) -> None:
        if not hasattr(self, "btn_summary"):
            return
        self._summary_device_path = device_path
        self.btn_summary.setEnabled(bool(available and device_path))
        is_pl = self.tr.lang == "pl"
        if available and device_path:
            tip = (
                f"Otwórz zapisany raport dla {device_path}"
                + (f" ({timestamp_label})" if timestamp_label else "")
                if is_pl
                else f"Open saved report for {device_path}"
                + (f" ({timestamp_label})" if timestamp_label else "")
            )
        else:
            tip = (
                "Brak zapisanego raportu dla wybranego dysku"
                if is_pl
                else "No saved report for selected device"
            )
        self.btn_summary.setToolTip(tip)

    def _apply_static_translations(self) -> None:
        self.setWindowTitle(self.tr.t("app_title"))
        self._ensure_scanner_controls()
        self.lbl_lang.setText(self.tr.t("lang_label"))
        if hasattr(self, "btn_summary"):
            self.btn_summary.setText("Raport" if self.tr.lang == "pl" else "Report")
        if hasattr(self, "btn_about"):
            self.btn_about.setText("O programie" if self.tr.lang == "pl" else "About")
        if hasattr(self, "btn_stop"):
            self.btn_stop.setText(self._t_or("btn_stop", "Stop"))
        if hasattr(self, "btn_quit"):
            self.btn_quit.setText(self._t_or("btn_quit", "Wyjście" if self.tr.lang == "pl" else "Quit"))
        self.lbl_block_size.setText(
            self._t_or("block_size_label", "Blok:" if self.tr.lang == "pl" else "Block:")
        )
        self.lbl_scan_limit.setText(
            self._t_or("scan_limit_label", "Limit:" if self.tr.lang == "pl" else "Limit:")
        )
        self._populate_scanner_combos()
        self.lbl_block_size.setText(
            self._t_or("block_size_label", "Blok:" if self.tr.lang == "pl" else "Block:")
        )
        self.lbl_scan_limit.setText(
            self._t_or("scan_limit_label", "Limit:" if self.tr.lang == "pl" else "Limit:")
        )
        self._populate_scanner_combos()

        self.tabs.setTabText(0, self.tr.t("tab_disks"))
        self.tabs.setTabText(1, self.tr.t("tab_chart"))
        self.tabs.setTabText(2, self.tr.t("tab_smart"))
        self.tabs.setTabText(3, self.tr.t("tab_grid"))
        self.tabs.setTabText(
            4,
            "USB–SATA" if self.tr.lang == "pl" else "USB–SATA",
        )

    def _show_block_size_help(self) -> None:
        if getattr(self.tr, "lang", "pl") == "pl":
            title = "Wpływ wielkości bloku na skanowanie"
            text = (
                "<b>Jak wielkość bloku wpływa na skanowanie:</b><br><br>"
                "• <b>Mniejsze bloki (np. 64 KiB – 256 KiB):</b> wyższa rozdzielczość diagnostyczna — "
                "łatwiej wykryć lokalne spowolnienia lub pojedyncze błędy odczytu (UNC), "
                "ale rośnie liczba operacji I/O i czas pełnego skanu.<br>"
                "• <b>1 MiB (domyślnie dla HDD):</b> sensowny kompromis między czasem skanu "
                "a czytelnością mapy sektorów na dyskach talerzowych.<br>"
                "• <b>4 MiB (domyślnie dla NVMe):</b> szybkie skanowanie pojemnych dysków NVMe "
                "z wysoką przepustowością, kosztem mniejszej szczegółowości dla wąskich stref."
            )
        else:
            title = "How block size affects scanning"
            text = (
                "<b>Block size trade-offs during a scan:</b><br><br>"
                "• <b>Smaller blocks (e.g., 64 KiB – 256 KiB):</b> higher diagnostic resolution — "
                "better for pinpointing localized slowdowns or read errors (UNC), "
                "at the cost of more I/O operations and a longer full scan.<br>"
                "• <b>1 MiB (default for HDD):</b> balanced scan duration and sector map readability "
                "on spinning hard drives.<br>"
                "• <b>4 MiB (default for NVMe):</b> fast scans on high-throughput NVMe drives, "
                "with coarser granularity for narrow regions."
            )
        QMessageBox.information(self, title, text)

    def _apply_default_block_size_for_device(self, device_path: str) -> None:
        if not device_path or not hasattr(self, "cmb_block_size"):
            return
        try:
            prof = detect_device_profile(device_path)
            dtype = str(getattr(prof, "drive_type", "") or "").lower()
        except Exception:
            dtype = ""

        target_bytes = None
        if "nvme" in dtype:
            target_bytes = 4 * 1024 * 1024
        elif "hdd" in dtype:
            target_bytes = 1 * 1024 * 1024

        if target_bytes is not None:
            idx = self.cmb_block_size.findData(target_bytes)
            if idx >= 0:
                self.cmb_block_size.setCurrentIndex(idx)

    def _handle_lang_change(self) -> None:
        code = self.combo_lang.currentData()
        if isinstance(code, str):
            self.store.set_language(code)
            self._apply_static_translations()
            self._refresh(force=True)

    def _handle_select_only(self, path: str) -> None:
        self._apply_default_block_size_for_device(path)
        self.store.select_device(path)
        self._refresh(force=True)

    def _handle_select_and_scan(self, path: str) -> None:
        self._apply_default_block_size_for_device(path)
        self.store.select_device(path)
        self.tabs.setCurrentWidget(self.tab_chart)
        if self.on_start_scan_for_device_cb is not None:
            self.on_start_scan_for_device_cb(path)
        else:
            self.store.set_scan_running(True)
        self._refresh(force=True)

    def _handle_refresh_smart(self, path: str) -> None:
        if self.on_refresh_smart_cb is not None:
            self.on_refresh_smart_cb(path)
        self._refresh(force=True)

    def _handle_toggle_scan(self) -> None:
        if self.on_toggle_scan_cb is not None:
            self.on_toggle_scan_cb()
        else:
            snap = self.store.snapshot_for_ui()
            self.store.set_scan_running(not snap["scan_running"])
        self._refresh(force=True)

    def closeEvent(self, event: object) -> None:
        if self.on_stop_scan_cb is not None:
            self.on_stop_scan_cb()
        self.store.set_scan_running(False)
        super().closeEvent(event)  # type: ignore[arg-type]

    def _handle_stop_scan(self) -> None:
        if self.on_stop_scan_cb is not None:
            self.on_stop_scan_cb()
        elif self.on_toggle_scan_cb is not None and self.store.snapshot_for_ui().get("scan_running"):
            self.on_toggle_scan_cb()
        self.store.set_scan_running(False)
        self._refresh(force=True)

    def _style_locked_widget(self, w: object, locked: bool) -> None:
        if w is None or not hasattr(w, "setEnabled"):
            return
        w.setEnabled(not locked)
        if not hasattr(w, "property") or not hasattr(w, "setProperty") or not hasattr(w, "setStyleSheet"):
            return
        if locked:
            if w.property("_orig_style") is None:
                try:
                    w.setProperty("_orig_style", w.styleSheet() or "")
                except Exception:
                    pass
            locked_css = (
                "color: #b4bac4; background-color: #3e434e; "
                "border: 1px solid #585f6e; opacity: 0.88;"
            )
            try:
                w.setStyleSheet(locked_css)
            except Exception:
                pass
        else:
            orig = w.property("_orig_style")
            if orig is not None:
                try:
                    w.setStyleSheet(str(orig))
                except Exception:
                    pass

    def _set_scan_locks(self, locked: bool) -> None:
        for attr in ("cmb_block_size", "cmb_scan_limit", "btn_block_help", "tab_disks"):
            self._style_locked_widget(getattr(self, attr, None), locked)

        for attr in ("btn_recalibrate", "_recal_btn", "recal_btn"):
            self._style_locked_widget(getattr(self, attr, None), locked)

        for btn in self.findChildren(object):
            if btn is self or not hasattr(btn, "setEnabled") or not hasattr(btn, "text"):
                continue
            try:
                txt = (btn.text() or "").lower()
            except Exception:
                continue
            if "kalibr" in txt or "calibr" in txt or "recalibr" in txt:
                self._style_locked_widget(btn, locked)

        if hasattr(self, "tabs") and hasattr(self.tabs, "tabBar"):
            bar = self.tabs.tabBar()
            for i in range(bar.count()):
                title = (bar.tabText(i) or "").lower()
                if "dysk" in title or "disk" in title:
                    bar.setTabEnabled(i, not locked)

    def _refresh(self, force: bool = False) -> None:
        self._disk_poll_ticks += 1
        if force or self._disk_poll_ticks >= 20:
            self._disk_poll_ticks = 0
            if callable(getattr(self, "on_refresh_disks_cb", None)):
                self.on_refresh_disks_cb()
        lang_changed = self.tr.lang != self._last_lang
        current_revision = self.store.get_revision()
        if not force and not lang_changed and current_revision == self._last_revision:
            return

        snap = self.store.snapshot_for_ui()
        self._last_revision = snap["revision"]
        self._last_lang = self.tr.lang

        dev = snap["selected_device"]
        if dev:
            self.lbl_device.setText(self.tr.t("device_selected", path=dev))
        else:
            self.lbl_device.setText(self.tr.t("device_none"))

        self._set_scan_locks(bool(snap.get("scan_running")))
        sync_cb = getattr(self, "on_sync_summary_state", None)
        if callable(sync_cb):
            sync_cb()
        self.progress_bar.setValue(int(snap["progress_pct"]))
        self.lbl_eta.setText(self.tr.t("eta_label", eta=snap["eta_text"]))
        running = bool(snap.get("scan_running"))
        self.btn_toggle.setText(
            self._t_or("btn_pause", "Pauza" if self.tr.lang == "pl" else "Pause")
            if running
            else self._t_or("btn_start", "Start")
        )
        if hasattr(self, "btn_stop"):
            self.btn_stop.setText(self._t_or("btn_stop", "Stop"))
            self.btn_stop.setEnabled(running)

        current = self.tabs.currentWidget()
        if current is self.tab_disks:
            self.tab_disks.render(snap)
        elif current is self.tab_chart:
            now = time.monotonic()
            if (
                force
                or lang_changed
                or now - self._last_chart_render_time >= 1.0
            ):
                snap["random_sample_count"] = self.current_random_sample_count()
                snap["visual_buckets"] = self.store.get_visual_buckets_snapshot()
                self.tab_chart.render(snap)
                self._last_chart_render_time = now
        elif current is self.tab_smart:
            self.tab_smart.render(snap)
        elif current is self.tab_grid:
            self.tab_grid.render(snap)
        elif current is self.tab_bridge:
            self.tab_bridge.render(snap)

    def _resolve_recalibrate_target_layout(self):
        from PySide6.QtWidgets import QLayout, QTabWidget, QWidget

        attr_candidates = (
            "control_panel",
            "controls_panel",
            "scan_controls",
            "scan_panel",
            "settings_panel",
            "settings_tab",
            "settings_widget",
            "calibration_panel",
        )
        for attr in attr_candidates:
            target = getattr(self, attr, None)
            if isinstance(target, QLayout):
                return target
            if isinstance(target, QWidget) and target.layout() is not None:
                return target.layout()

        for tabs in self.findChildren(QTabWidget):
            for idx in range(tabs.count()):
                title = (tabs.tabText(idx) or "").lower()
                page = tabs.widget(idx)
                obj_name = (page.objectName() or "").lower() if page is not None else ""
                keywords = ("ustaw", "setting", "sterow", "control", "kalibr", "calibr")
                if any(k in title or k in obj_name for k in keywords):
                    if page is not None and page.layout() is not None:
                        return page.layout()

        for widget in self.findChildren(QWidget):
            name = (widget.objectName() or "").lower()
            if any(k in name for k in ("control_panel", "settings_panel", "controls_layout", "scan_bar")):
                if widget.layout() is not None:
                    return widget.layout()

        return None

    def _attach_recalibrate_control(self) -> None:
        if hasattr(self, "btn_recalibrate"):
            return
        self.btn_recalibrate = QPushButton("Ponowna kalibracja", self)
        self.btn_recalibrate.setToolTip(
            "Wymusza nową kalibrację O_DIRECT dla bieżącego podłączenia/hosta i zapisuje baseline"
        )
        self.btn_recalibrate.clicked.connect(self._on_recalibrate_clicked)

        self.btn_about = QPushButton("O programie" if self.tr.lang == "pl" else "About", self)
        self.btn_about.setObjectName("SecondaryBtn")
        self.btn_about.clicked.connect(self._open_about_dialog)

        if not hasattr(self, "btn_summary"):
            self.btn_summary = QPushButton("Raport" if self.tr.lang == "pl" else "Report")
            self.btn_summary.setEnabled(False)
            self.btn_summary.clicked.connect(self._handle_open_summary)

        target_layout = self._resolve_recalibrate_target_layout()
        if target_layout is not None:
            target_layout.addWidget(self.btn_recalibrate)
            target_layout.addWidget(self.btn_summary)
            target_layout.addWidget(self.btn_about)
            if hasattr(self, "lbl_lang"):
                target_layout.addWidget(self.lbl_lang)
            if hasattr(self, "combo_lang"):
                target_layout.addWidget(self.combo_lang)
            if hasattr(self, "btn_quit"):
                target_layout.addWidget(self.btn_quit)
        else:
            tb = self.addToolBar("Kalibracja")
            tb.setMovable(False)
            tb.addWidget(self.btn_recalibrate)
            tb.addWidget(self.btn_summary)
            tb.addWidget(self.btn_about)
            if hasattr(self, "lbl_lang"):
                tb.addWidget(self.lbl_lang)
            if hasattr(self, "combo_lang"):
                tb.addWidget(self.combo_lang)
            if hasattr(self, "btn_quit"):
                tb.addWidget(self.btn_quit)

    def _selected_device_path(self) -> str | None:
        snap = self.store.snapshot_for_ui() if hasattr(self, "store") else {}
        dev = snap.get("selected_device") or getattr(getattr(self, "store", None), "selected_device", None)
        return str(dev) if dev else None

    def _is_recal_thread_running(self) -> bool:
        thread = getattr(self, "_recal_thread", None)
        if thread is None:
            return False
        try:
            return bool(thread.isRunning())
        except RuntimeError:
            self._recal_thread = None
            return False

    def _on_recalibrate_clicked(self) -> None:
        device_path = self._selected_device_path()
        if not device_path:
            QMessageBox.warning(self, "Kalibracja", "Najpierw wybierz urządzenie blokowe (/dev/...).")
            return

        if self._is_recal_thread_running():
            return

        snap = self.store.snapshot_for_ui() if hasattr(self, "store") else {}
        blk_sz = int(snap.get("block_size") or 1048576)
        fallback_ms = float(snap.get("slow_threshold_ms") or 50.0)

        self.btn_recalibrate.setEnabled(False)
        self.btn_recalibrate.setText("Kalibracja...")

        worker = RecalibrateWorker(
            device_path,
            block_size=blk_sz,
            fallback_slow_ms=fallback_ms,
            parent=self,
        )
        worker.finished_calibration.connect(self._on_recalibration_done)
        worker.failed_calibration.connect(self._on_recalibration_error)
        worker.finished.connect(worker.deleteLater)
        self._recal_thread = worker
        worker.start()

    def _on_recalibration_done(
        self,
        baseline,
        profile_label: str,
        slow_threshold_ms: float,
        info_txt: str,
    ) -> None:
        self.btn_recalibrate.setEnabled(True)
        self.btn_recalibrate.setText("Ponowna kalibracja")

        if hasattr(self, "store") and hasattr(self.store, "set_scan_profile_meta"):
            self.store.set_scan_profile_meta(profile_label, slow_threshold_ms)
        if hasattr(self, "_refresh"):
            self._refresh(force=True)

        QMessageBox.information(
            self,
            "Kalibracja zakończona",
            f"Zapisano nowy baseline dla: {info_txt}\nAktywny próg: {slow_threshold_ms:.1f} ms",
        )

    def _on_recalibration_error(self, err_msg: str) -> None:
        self.btn_recalibrate.setEnabled(True)
        self.btn_recalibrate.setText("Ponowna kalibracja")
        QMessageBox.critical(
            self,
            "Błąd kalibracji",
            f"Nie udało się wykonać ponownej kalibracji:\n{err_msg}",
        )

    def _open_about_dialog(self) -> None:
        AboutDialog(lang=getattr(self.tr, "lang", "pl"), parent=self).exec()
