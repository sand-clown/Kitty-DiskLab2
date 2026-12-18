from __future__ import annotations

from collections.abc import Callable
from html import escape
from typing import Any

from PySide6.QtWidgets import (
    QMessageBox,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QTabWidget,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from core.bridge_profile_service import discover_usb_bridge_identity
from core.bridge_diagnostics import BridgeDiagnosticsWorker
from ui.bridge_i18n import capability_label, diagnostic_label, localize_profile_text, translate


_CAPABILITY_LABELS = {
    "smart": "S.M.A.R.T.",
    "trim": "ATA DSM TRIM",
    "ata_dsm_trim": "ATA DSM TRIM",
    "unmap": "SCSI UNMAP",
    "scsi_unmap": "SCSI UNMAP",
    "geometry": "Geometria",
    "device_geometry": "Geometria",
    "functional_write_read": "Test zapisu i odczytu",
    "write_read": "Test zapisu i odczytu",
    "ata_dsm_trim_execution": "Wykonanie ATA DSM TRIM",
    "ata_smart_attributes": "Atrybuty S.M.A.R.T.",
    "ata_smart_health": "Stan S.M.A.R.T.",
    "ata_smart_info": "Informacje S.M.A.R.T.",
    "ata_trim_advertisement": "Deklaracja obsługi TRIM",
    "device_geometry_consistency": "Spójność geometrii nośnika",
    "hdparm_ata_identify": "ATA IDENTIFY (hdparm)",
    "sat_ata_pass_through_identify": "SAT ATA PASS-THROUGH / IDENTIFY",
    "scsi_block_limits_page_read": "SCSI BLOCK LIMITS",
    "scsi_inquiry": "SCSI INQUIRY",
    "scsi_read_capacity": "SCSI READ CAPACITY",
    "scsi_unmap_advertisement": "Deklaracja obsługi UNMAP",
    "scsi_unmap_execution": "Wykonanie SCSI UNMAP",
    "scsi_unmap_limits": "Limity SCSI UNMAP",
    "usb_mass_storage_transport": "Transport USB Mass Storage",
}

_STATUS_COLORS = {
    "ACCEPTED": "#16803c",
    "SUPPORTED": "#16803c",
    "UNSUPPORTED": "#c0392b",
    "NOT_DECLARED": "#777777",
    "NOT_TESTED": "#777777",
    "NOT_ATTEMPTED": "#777777",
    "INCOMPLETE": "#b9770e",
    "INCONCLUSIVE": "#b9770e",
    "INCONSISTENT": "#c0392b",
    "SEMANTICS_UNVERIFIED": "#b9770e",
    "MIXED_EVIDENCE": "#b9770e",
    "DECLARED": "#777777",
    "CONSISTENT": "#16803c",
    "UNKNOWN": "#777777",
}


class BridgeTab(QWidget):
    """Zakładka wykrywania i oceny kontrolera USB–SATA."""

    def __init__(
        self,
        *,
        tr: Any,
        bridge_profile_service: Any | None,
        snapshot_provider: Callable[[], dict[str, Any]],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)

        self.tr = tr
        self.bridge_profile_service = bridge_profile_service
        self.snapshot_provider = snapshot_provider
        self._last_key: tuple[Any, ...] | None = None

        self.lbl_status = QLabel()

        self.btn_refresh = QPushButton()
        self.btn_refresh.clicked.connect(self._refresh_clicked)

        self.btn_run_tests = QPushButton()
        self.btn_run_tests.clicked.connect(self._start_diagnostics_clicked)

        self.lbl_progress = QLabel()
        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setVisible(False)
        self.lbl_progress.setVisible(False)

        self._diagnostics_worker = None
        self._diagnostics_running = False
        self._diagnostics_device_path: str | None = None
        self._last_diagnostics_session: dict[str, Any] | None = None

        top = QHBoxLayout()
        top.addWidget(self.lbl_status, stretch=1)
        top.addWidget(self.btn_refresh)
        top.addWidget(self.btn_run_tests)

        self.browser = QTextBrowser()
        self.browser.setOpenExternalLinks(False)
        self.browser.setMinimumHeight(300)
        self.browser.document().setDefaultStyleSheet(
            """
            body {
                font-family: sans-serif;
                font-size: 10pt;
                color: #20242a;
                margin: 8px;
            }
            h2 {
                font-size: 16pt;
                margin-top: 2px;
                margin-bottom: 12px;
            }
            h3 {
                font-size: 12pt;
                margin-top: 17px;
                margin-bottom: 7px;
            }
            p {
                margin-top: 6px;
                margin-bottom: 8px;
            }
            table {
                width: 100%;
                border-collapse: collapse;
                margin-top: 5px;
                margin-bottom: 13px;
            }
            td, th {
                padding: 7px 9px;
                border: 1px solid #aeb8c2;
                vertical-align: middle;
            }
            th {
                background-color: #e8edf2;
                font-weight: bold;
            }
            """
        )

        self.results_browser = QTextBrowser()
        self.results_browser.setOpenExternalLinks(False)
        self.results_browser.document().setDefaultStyleSheet(
            """
            body { font-family: sans-serif; font-size: 10pt; margin: 8px; }
            h2 { font-size: 15pt; }
            h3 { font-size: 12pt; margin-top: 16px; }
            table { width: 100%; border-collapse: collapse; }
            td, th { padding: 7px; border: 1px solid #aeb8c2; }
            th { background-color: #e8edf2; }
            pre {
                white-space: pre-wrap;
                font-family: monospace;
                font-size: 9pt;
                background-color: #edf0f3;
                padding: 8px;
            }
            """
        )

        self.view_tabs = QTabWidget()
        self.view_tabs.addTab(
            self.browser,
            "Profil kontrolera" if self._is_pl() else "Controller profile",
        )
        self.view_tabs.addTab(
            self.results_browser,
            "Wyniki diagnostyki" if self._is_pl() else "Diagnostic results",
        )

        layout = QVBoxLayout(self)
        layout.addLayout(top)
        layout.addWidget(self.lbl_progress)
        layout.addWidget(self.progress_bar)
        layout.addWidget(self.view_tabs, stretch=1)

        self.results_browser.setHtml(
            "<p>Nie wykonano jeszcze testów diagnostycznych."
            "</p>"
            if self._is_pl()
            else
            "<p>No diagnostic tests have been run yet.</p>"
        )

        self._translate()

    def _translate(self) -> None:
        is_pl = str(getattr(self.tr, "lang", "pl")).lower().startswith("pl")
        self.lbl_status.setText(
            "Rozpoznawanie kontrolera USB–SATA"
            if is_pl
            else "USB–SATA controller detection"
        )
        self.btn_refresh.setText(
            "Rozpoznaj kontroler" if is_pl else "Detect controller"
        )
        self.btn_run_tests.setText(
            "Uruchom testy odczytowe"
            if is_pl
            else "Run read-only tests"
        )
        self.view_tabs.setTabText(
            0,
            "Profil kontrolera" if is_pl else "Controller profile",
        )
        self.view_tabs.setTabText(
            1,
            "Wyniki diagnostyki" if is_pl else "Diagnostic results",
        )

    @staticmethod
    def _mapping(value: Any) -> dict[str, Any]:
        if isinstance(value, dict):
            return value
        if hasattr(value, "to_dict") and callable(value.to_dict):
            try:
                result = value.to_dict()
                return result if isinstance(result, dict) else {}
            except Exception:
                return {}
        if hasattr(value, "__dict__"):
            return {
                key: item
                for key, item in vars(value).items()
                if not key.startswith("_")
            }
        return {}

    @staticmethod
    def _first(*values: Any) -> Any:
        for value in values:
            if value is not None and str(value).strip() not in ("", "-", "unknown"):
                return value
        return None

    def _device_identity(self, snap: dict[str, Any]) -> dict[str, Any]:
        device_path = str(snap.get("selected_device") or "")

        disk: dict[str, Any] = {}
        for item in snap.get("disks") or []:
            candidate = self._mapping(item)
            if str(candidate.get("path") or "") == device_path:
                disk = candidate
                break

        smart = {}
        for key in (
            "smart_highlights",
            "smart",
            "smart_report",
            "smart_data",
            "smart_summary",
        ):
            candidate = self._mapping(snap.get(key))
            if candidate:
                smart = candidate
                break

        model = self._first(
            snap.get("model"),
            snap.get("device_model"),
            disk.get("model"),
            smart.get("model"),
            smart.get("model_name"),
        )

        serial = self._first(
            snap.get("serial"),
            snap.get("device_serial"),
            disk.get("serial"),
            disk.get("serial_number"),
            smart.get("serial"),
            smart.get("serial_number"),
        )

        firmware = self._first(
            snap.get("firmware"),
            snap.get("firmware_version"),
            disk.get("firmware"),
            smart.get("firmware"),
            smart.get("firmware_version"),
        )

        return {
            "model": str(model) if model is not None else None,
            "serial": str(serial) if serial is not None else None,
            "firmware": str(firmware) if firmware is not None else None,
        }

    def _start_diagnostics_clicked(self) -> None:
        if self._diagnostics_running:
            return

        try:
            snapshot = self.snapshot_provider()
        except Exception as exc:
            self._show_error(f"Nie można pobrać stanu urządzenia: {exc}")
            return

        device_path = str(snapshot.get("selected_device") or "")
        if not device_path:
            QMessageBox.warning(
                self,
                "USB–SATA",
                "Najpierw wybierz dysk na zakładce Dyski.",
            )
            return

        if snapshot.get("scan_running"):
            QMessageBox.warning(
                self,
                "USB–SATA",
                "Zatrzymaj bieżące skanowanie powierzchni przed "
                "uruchomieniem diagnostyki mostka.",
            )
            return

        device_identity = self._device_identity(snapshot)

        is_pl = self._is_pl()
        title = "Potwierdzenie diagnostyki" if is_pl else "Confirm diagnostics"
        message = (
            f"Uruchomić pięć testów odczytowych dla urządzenia {device_path}?\n\n"
            "Testy obejmują SCSI INQUIRY, READ CAPACITY, VPD, "
            "ATA IDENTIFY i odczyt S.M.A.R.T.\n\n"
            "Nie będą wykonywane operacje zapisu, TRIM ani UNMAP. "
            "Polecenia mogą chwilowo wybudzić nośnik."
            if is_pl
            else
            f"Run five read-only tests for {device_path}?\n\n"
            "Tests include SCSI INQUIRY, READ CAPACITY, VPD, "
            "ATA IDENTIFY and S.M.A.R.T. reading.\n\n"
            "No write, TRIM or UNMAP commands will be executed. "
            "Commands may temporarily wake the drive."
        )

        answer = QMessageBox.question(
            self,
            title,
            message,
            QMessageBox.StandardButton.Yes
            | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )

        if answer != QMessageBox.StandardButton.Yes:
            return

        try:
            worker = BridgeDiagnosticsWorker(
                device_path,
                device_identity,
                parent=self,
            )

            worker.progress.connect(self._on_diagnostics_progress)
            worker.completed.connect(self._on_diagnostics_completed)
            worker.failed.connect(self._on_diagnostics_failed)

            self._diagnostics_worker = worker
            self._diagnostics_running = True
            self._diagnostics_device_path = device_path

            self.btn_run_tests.setEnabled(False)
            self.btn_refresh.setEnabled(False)
            self.progress_bar.setValue(0)
            self.progress_bar.setVisible(True)
            self.lbl_progress.setVisible(True)
            self.lbl_progress.setText(
                "Przygotowanie diagnostyki..."
                if is_pl
                else "Preparing diagnostics..."
            )

            self.results_browser.setHtml(
                f"<h2>Diagnostyka: {self._e(device_path)}</h2>"
                "<p>Przygotowywanie testów odczytowych...</p>"
            )
            self.view_tabs.setCurrentIndex(1)

            worker.start()

        except Exception as exc:
            self._diagnostics_running = False
            self.btn_run_tests.setEnabled(True)
            self.btn_refresh.setEnabled(True)
            self._show_error(f"Nie można uruchomić testów: {exc}")

    def _on_diagnostics_progress(self, progress: dict[str, Any]) -> None:
        if not isinstance(progress, dict):
            return

        index = int(progress.get("index") or 0)
        total = max(1, int(progress.get("total") or 5))
        phase = str(progress.get("phase") or "")
        label = diagnostic_label(
            progress.get("test_name"),
            self.tr.lang,
            progress.get("label"),
        )

        if phase == "starting":
            percent = int((max(0, index - 1) / total) * 100)
            text = (
                f"Test {index}/{total}: {label} — wykonywanie..."
                if self._is_pl()
                else f"Test {index}/{total}: {label} — running..."
            )
        else:
            percent = int((index / total) * 100)
            status = str(progress.get("status") or "UNKNOWN")
            duration = float(progress.get("duration_ms") or 0.0)
            text = (
                f"Test {index}/{total}: {label} — {status} "
                f"({duration:.0f} ms)"
                if self._is_pl()
                else f"Test {index}/{total}: {label} — {status} "
                     f"({duration:.0f} ms)"
            )

        self.progress_bar.setValue(percent)
        self.lbl_progress.setText(text)

    def _on_diagnostics_completed(self, session: dict[str, Any]) -> None:
        self._diagnostics_running = False
        self._last_diagnostics_session = session

        self.btn_run_tests.setEnabled(True)
        self.btn_refresh.setEnabled(True)
        self.progress_bar.setValue(100)
        self.lbl_progress.setVisible(True)

        self._render_diagnostics_session(session)

        status = str(session.get("status") or "UNKNOWN")
        self.lbl_progress.setText(
            f"Diagnostyka zakończona: {status}"
            if self._is_pl()
            else f"Diagnostics completed: {status}"
        )

    def _on_diagnostics_failed(self, message: str) -> None:
        self._diagnostics_running = False
        self.btn_run_tests.setEnabled(True)
        self.btn_refresh.setEnabled(True)

        self.lbl_progress.setText(
            "Diagnostyka nie powiodła się."
            if self._is_pl()
            else "Diagnostics failed."
        )
        self.results_browser.setHtml(
            f"<h2 style='color:#c0392b'>"
            f"{'Błąd diagnostyki' if self._is_pl() else 'Diagnostic error'}"
            f"</h2><pre>{self._e(message)}</pre>"
        )
        self.view_tabs.setCurrentIndex(1)

    def _render_diagnostics_session(self, session: dict[str, Any]) -> None:
        summary = session.get("summary")
        summary = summary if isinstance(summary, dict) else {}

        status = str(session.get("status") or "UNKNOWN")
        device = session.get("device")
        device = device if isinstance(device, dict) else {}
        device_path = device.get("path") or self._diagnostics_device_path or "-"

        if self._is_pl():
            title = "Wyniki diagnostyki USB–SATA"
            labels = {
                "COMPLETED": "Zakończono",
                "COMPLETED_WITH_WARNINGS": "Zakończono z ostrzeżeniami",
                "INCOMPLETE": "Niepełna diagnostyka",
            }
            summary_title = "Podsumowanie"
            test_title = "Wyniki poszczególnych testów"
            command_title = "Polecenie"
            output_title = "Wyjście programu"
            error_title = "Komunikaty błędów"
            no_output = "Brak danych wyjściowych."
            device_label = "Urządzenie"
            status_heading = "Status"
            summary_headers = (
                "Wszystkie", "Poprawne zakończenia", "Kody niezerowe",
                "Timeout", "Brak narzędzia", "Błędy",
            )
            test_headers = ("Test", "Status", "Kod wyjścia", "Czas")
            caution = (
                "COMMAND_OK oznacza tylko poprawne zakończenie programu. "
                "Nie jest automatycznie potwierdzeniem obsługi funkcji "
                "przez kontroler."
            )
        else:
            title = "USB–SATA diagnostic results"
            labels = {
                "COMPLETED": "Completed",
                "COMPLETED_WITH_WARNINGS": "Completed with warnings",
                "INCOMPLETE": "Incomplete diagnostics",
            }
            summary_title = "Summary"
            test_title = "Individual test results"
            command_title = "Command"
            output_title = "Program output"
            error_title = "Error messages"
            no_output = "No output."
            device_label = "Device"
            status_heading = "Status"
            summary_headers = (
                "Total", "Successful exits", "Non-zero exit codes",
                "Timeouts", "Unavailable tools", "Errors",
            )
            test_headers = ("Test", "Status", "Exit code", "Duration")
            caution = (
                "COMMAND_OK means only that the program exited successfully. "
                "It does not automatically confirm controller capability."
            )

        status_label = labels.get(status, status)
        status_color = (
            "#16803c" if status == "COMPLETED"
            else "#b9770e" if status == "COMPLETED_WITH_WARNINGS"
            else "#c0392b"
        )

        parts = [
            f"<h2>{self._e(title)}</h2>",
            f"<p><b>{self._e(device_label)}:</b> {self._e(device_path)}</p>",
            f"<p><b>{self._e(status_heading)}:</b> "
            f"<span style='color:{status_color}'><b>{self._e(status_label)}</b></span></p>",
            f"<h3>{self._e(summary_title)}</h3>",
            "<table width='100%' border='1' cellspacing='0' cellpadding='6'>",
            "<tr>" + "".join(
                f"<th>{self._e(item)}</th>" for item in summary_headers
            ) + "</tr>",
            "<tr>"
            f"<td>{int(summary.get('total') or 0)}</td>"
            f"<td>{int(summary.get('command_ok') or 0)}</td>"
            f"<td>{int(summary.get('nonzero_exit') or 0)}</td>"
            f"<td>{int(summary.get('timeout') or 0)}</td>"
            f"<td>{int(summary.get('not_available') or 0)}</td>"
            f"<td>{int(summary.get('execution_error') or 0)}</td>"
            "</tr></table>",
            f"<h3>{self._e(test_title)}</h3>",
            "<table width='100%' border='1' cellspacing='0' cellpadding='6'>",
            "<tr>" + "".join(
                f"<th>{self._e(item)}</th>" for item in test_headers
            ) + "</tr>",
        ]

        results = session.get("tests")
        results = results if isinstance(results, list) else []

        colors = {
            "COMMAND_OK": "#16803c",
            "NONZERO_EXIT": "#b9770e",
            "TIMEOUT": "#c0392b",
            "NOT_AVAILABLE": "#777777",
            "EXECUTION_ERROR": "#c0392b",
        }

        for result in results:
            if not isinstance(result, dict):
                continue

            test_status = str(result.get("status") or "UNKNOWN")
            color = colors.get(test_status, "#777777")
            parts.append(
                "<tr>"
                f"<td>{self._e(diagnostic_label(result.get('test_name'), self.tr.lang, result.get('label')))}</td>"
                f"<td style='color:{color}'><b>{self._e(test_status)}</b></td>"
                f"<td>{self._e(result.get('returncode') if result.get('returncode') is not None else '-')}</td>"
                f"<td>{float(result.get('duration_ms') or 0.0):.0f} ms</td>"
                "</tr>"
            )

        parts.append("</table>")
        parts.append(f"<p><i>{self._e(caution)}</i></p>")

        for result in results:
            if not isinstance(result, dict):
                continue

            label = diagnostic_label(
                result.get("test_name"),
                self.tr.lang,
                result.get("label"),
            )
            command = result.get("command") or []
            if isinstance(command, list):
                command_text = " ".join(str(item) for item in command)
            else:
                command_text = str(command)

            stdout = str(result.get("stdout") or "")
            stderr = str(result.get("stderr") or "")
            display_limit = 20000

            truncated_suffix = (
                "\\n[Widok skrócony; pełne dane znajdują się w pliku sesji.]"
                if self._is_pl()
                else
                "\\n[Display truncated; full output is available in the session file.]"
            )
            if len(stdout) > display_limit:
                stdout = stdout[:display_limit] + truncated_suffix
            if len(stderr) > display_limit:
                stderr = stderr[:display_limit] + truncated_suffix

            parts.extend([
                f"<h3>{self._e(label)}</h3>",
                f"<p><b>{self._e(command_title)}:</b></p>",
                f"<pre>{self._e(command_text)}</pre>",
                f"<p><b>{self._e(output_title)}:</b></p>",
                f"<pre>{self._e(stdout or no_output)}</pre>",
            ])

            if stderr:
                parts.extend([
                    f"<p><b>{self._e(error_title)}:</b></p>",
                    f"<pre>{self._e(stderr)}</pre>",
                ])

        session_file = session.get("session_file")
        if session_file:
            parts.extend([
                "<hr>",
                f"<p><b>{self._e(translate(self.tr.lang, 'Plik sesji', 'Session file'))}:</b></p>",
                f"<pre>{self._e(session_file)}</pre>",
            ])

        self.results_browser.setHtml("".join(parts))
        self.results_browser.verticalScrollBar().setValue(0)
        self.view_tabs.setCurrentIndex(1)

    def _refresh_clicked(self) -> None:
        self._last_key = None
        try:
            snapshot = self.snapshot_provider()
        except Exception as exc:
            self._show_error(f"Nie można pobrać stanu urządzenia: {exc}")
            return
        self.render(snapshot, force=True)

    def render(
        self,
        snapshot: dict[str, Any],
        *,
        force: bool = False,
    ) -> None:
        snap = snapshot if isinstance(snapshot, dict) else {}
        device_path = str(snap.get("selected_device") or "")
        device_identity = self._device_identity(snap)

        key = (
            device_path,
            device_identity.get("model"),
            device_identity.get("serial"),
            device_identity.get("firmware"),
            getattr(self.tr, "lang", "pl"),
        )

        if not force and key == self._last_key:
            return

        self._last_key = key
        self._translate()

        if not device_path:
            self._show_message(
                "Wybierz urządzenie na zakładce Dyski."
                if self._is_pl()
                else "Select a device in the Disks tab."
            )
            return

        try:
            controller_identity = discover_usb_bridge_identity(device_path)
        except (OSError, ValueError) as exc:
            self._show_no_usb(device_path, str(exc))
            return

        self._resolve_and_display(
            device_path,
            controller_identity,
            device_identity,
        )

    def _is_pl(self) -> bool:
        return str(getattr(self.tr, "lang", "pl")).lower().startswith("pl")

    @staticmethod
    def _e(value: Any) -> str:
        return escape(str(value)) if value is not None else "-"

    def _set_html(self, html: str) -> None:
        self.browser.setHtml(html)
        self.browser.verticalScrollBar().setValue(0)

    def _show_message(self, message: str) -> None:
        self.lbl_status.setText("Oczekuje na urządzenie" if self._is_pl() else "Waiting for device")
        self._set_html(f"<p>{self._e(message)}</p>")

    def _show_error(self, message: str) -> None:
        self.lbl_status.setText("Błąd" if self._is_pl() else "Error")
        self._set_html(
            f'<h3 style="color:#c0392b">{self._e(message)}</h3>'
        )

    def _show_no_usb(self, path: str, reason: str) -> None:
        if self._is_pl():
            html = (
                "<h2>Nie wykryto kontrolera USB</h2>"
                f"<p><b>Urządzenie:</b> {self._e(path)}</p>"
                "<p>Urządzenie może być podłączone bezpośrednio przez SATA/NVMe "
                "albo system nie udostępnia tożsamości mostka w sysfs.</p>"
                f"<p><b>Informacja systemowa:</b> {self._e(reason)}</p>"
                "<p>Nie oznacza to, że urządzenie jest uszkodzone.</p>"
            )
            status = "Nie wykryto mostka USB"
        else:
            html = (
                "<h2>No USB controller detected</h2>"
                f"<p><b>Device:</b> {self._e(path)}</p>"
                "<p>The device may be directly connected through SATA/NVMe, "
                "or sysfs may not expose the bridge identity.</p>"
                f"<p><b>System information:</b> {self._e(reason)}</p>"
                "<p>This does not indicate a device failure.</p>"
            )
            status = "No USB bridge detected"

        self.lbl_status.setText(status)
        self._set_html(html)

    def _resolve_and_display(
        self,
        path: str,
        controller: dict[str, Any],
        device: dict[str, Any],
    ) -> None:
        if self._is_pl():
            title = "Kontroler USB–SATA"
            status_title = "Stan dopasowania profilu"
            identity_title = "Tożsamość wykryta w systemie"
            device_title = "Podłączony nośnik"
            capabilities_title = "Możliwości testowanej kombinacji"
            limitations_title = "Ograniczenia"
            warnings_title = "Uwagi"
            recommendations_title = "Zalecane dalsze testy"
        else:
            title = "USB–SATA Controller"
            status_title = "Profile matching status"
            identity_title = "Identity detected by system"
            device_title = "Attached device"
            capabilities_title = "Tested combination capabilities"
            limitations_title = "Limitations"
            warnings_title = "Warnings"
            recommendations_title = "Recommended next tests"

        manufacturer = controller.get("manufacturer") or "-"
        product = controller.get("product") or "-"
        vid = controller.get("vid") or "?"
        pid = controller.get("pid") or "?"
        bcd = controller.get("bcd_device") or "-"
        speed = controller.get("speed_mbps") or "-"
        driver = controller.get("driver") or "-"
        usb_serial = controller.get("usb_serial") or "-"

        identity_rows = [
            (translate(self.tr.lang, "Producent", "Manufacturer"), manufacturer),
            (translate(self.tr.lang, "Model kontrolera", "Controller model"), product),
            ("USB VID:PID", f"{vid}:{pid}"),
            ("BCD device", bcd),
            (translate(self.tr.lang, "Szybkość USB", "USB link speed"), f"{speed} Mbps" if speed != "-" else "-"),
            (translate(self.tr.lang, "Sterownik USB", "USB driver"), driver),
            ("USB serial", usb_serial),
        ]

        device_rows = [
            (translate(self.tr.lang, "Model nośnika", "Drive model"), device.get("model") or "-"),
            ("ATA serial", device.get("serial") or "-"),
            ("Firmware", device.get("firmware") or "-"),
        ]

        info_rows_html = [
            "<table width='100%' border='1' cellspacing='0' cellpadding='7'>",
            f"<tr>"
            f"<th colspan='2' width='50%'>{self._e(identity_title)}</th>"
            f"<th colspan='2' width='50%'>{self._e(device_title)}</th>"
            f"</tr>",
        ]

        for index in range(max(len(identity_rows), len(device_rows))):
            left = identity_rows[index] if index < len(identity_rows) else ("", "")
            right = device_rows[index] if index < len(device_rows) else ("", "")

            info_rows_html.append(
                "<tr>"
                f"<td width='16%'><b>{self._e(left[0])}</b></td>"
                f"<td width='34%'>{self._e(left[1])}</td>"
                f"<td width='16%'><b>{self._e(right[0])}</b></td>"
                f"<td width='34%'>{self._e(right[1])}</td>"
                "</tr>"
            )

        info_rows_html.append("</table>")

        parts = [
            f"<h2>{self._e(title)}</h2>",
            "".join(info_rows_html),
            f"<p><b>{self._e(translate(self.tr.lang, 'Ścieżka urządzenia', 'Device path'))}:</b> {self._e(path)}</p>",
        ]

        if self.bridge_profile_service is None:
            parts.extend([
                f"<h3>{self._e(status_title)}</h3>",
                "<p>Pakiet profili nie został załadowany. "
                "Wykryto kontroler USB, ale nie można dopasować profilu.</p>",
            ])
            self.lbl_status.setText("Wykryto USB — brak bazy profili")
            self._set_html("".join(parts))
            return

        try:
            resolution = self.bridge_profile_service.resolve(
                controller_identity=controller,
                device_identity=device,
                include_evidence=False,
            )
            context = resolution.to_rwa_context(include_evidence=False)
        except Exception as exc:
            self._show_error(f"Nie udało się dopasować profilu: {exc}")
            return

        lookup_status = str(context.get("lookup_status") or "UNKNOWN")
        self.lbl_status.setText(
            f"{translate(self.tr.lang, 'Kontroler', 'Controller')}: {product} | {lookup_status}"
        )

        status_label = {
            "MATCHED": "Dopasowano kontroler i nośnik"
            if self._is_pl()
            else "Controller and device matched",
            "CONTROLLER_PROFILE_NOT_FOUND": "Brak profilu kontrolera"
            if self._is_pl()
            else "Controller profile not found",
            "DEVICE_COMBINATION_NOT_FOUND": "Brak profilu tej kombinacji"
            if self._is_pl()
            else "Device combination profile not found",
            "DEVICE_IDENTITY_INCOMPLETE": "Niepełna tożsamość nośnika"
            if self._is_pl()
            else "Incomplete device identity",
            "AMBIGUOUS_CONTROLLER_PROFILE": "Niejednoznaczny profil kontrolera"
            if self._is_pl()
            else "Ambiguous controller profile",
            "AMBIGUOUS_DEVICE_COMBINATION": "Niejednoznaczna kombinacja"
            if self._is_pl()
            else "Ambiguous device combination",
        }.get(lookup_status, lookup_status)

        parts.extend([
            f"<h3>{self._e(status_title)}</h3>",
            f"<p><b>{self._e(status_label)}</b> "
            f"(<code>{self._e(lookup_status)}</code>)</p>",
        ])

        capabilities = context.get("capabilities")
        capabilities = capabilities if isinstance(capabilities, dict) else {}

        if capabilities:
            parts.append(f"<h3>{self._e(capabilities_title)}</h3>")
            parts.append(
                "<table width='100%' border='1' cellspacing='0' cellpadding='7'>"
                "<tr>"
                f"<th width='34%'>{self._e(translate(self.tr.lang, 'Funkcja', 'Capability'))}</th>"
                f"<th width='14%'>{self._e(translate(self.tr.lang, 'Status', 'Status'))}</th>"
                f"<th width='22%'>{self._e(translate(self.tr.lang, 'Zakres', 'Scope'))}</th>"
                f"<th width='30%'>{self._e(translate(self.tr.lang, 'Podstawa', 'Basis'))}</th>"
                "</tr>"
            )

            for name, result in sorted(capabilities.items()):
                if not isinstance(result, dict):
                    continue

                key = str(name).lower()
                fallback_label = str(name).replace("_", " ").capitalize()
                label = capability_label(key, self.tr.lang, fallback_label)
                state = str(result.get("status") or "UNKNOWN").upper()
                color = _STATUS_COLORS.get(state, "#777777")
                latest_status = str(
                    result.get("latest_observation_status") or ""
                ).upper()
                scope = result.get("scope") or "-"
                basis = localize_profile_text(result.get("basis") or "-", self.tr.lang)
                latest_basis = localize_profile_text(
                    result.get("latest_observation_basis") or "", self.tr.lang
                )

                status_html = f"<b>{self._e(state)}</b>"
                if latest_status and latest_status != state:
                    latest_label = translate(
                        self.tr.lang,
                        "Najnowsza obserwacja",
                        "Latest observation",
                    )
                    status_html += (
                        "<small style='display:block; color:#777; margin-top:4px'>"
                        f"{self._e(latest_label)}: "
                        f"<b>{self._e(latest_status)}</b>"
                        "</small>"
                    )

                basis_html = ""
                if result.get("latest_attempted_session_id"):
                    attempt_label = translate(
                        self.tr.lang,
                        "Ostatnia wykonana próba",
                        "Last attempted test",
                    )
                    basis_html += (
                        "<small style='display:block; color:#777; margin-bottom:3px'>"
                        f"{self._e(attempt_label)}"
                        "</small>"
                    )

                basis_html += f"<div>{self._e(basis)}</div>"

                if latest_basis and latest_basis != basis and latest_basis != "-":
                    latest_basis_label = translate(
                        self.tr.lang,
                        "Podstawa najnowszej obserwacji",
                        "Latest observation basis",
                    )
                    basis_html += (
                        "<small style='display:block; color:#777; margin-top:4px'>"
                        f"{self._e(latest_basis_label)}: "
                        f"{self._e(latest_basis)}"
                        "</small>"
                    )

                parts.append(
                    "<tr>"
                    f"<td>{self._e(label)}</td>"
                    f"<td style='color:{color}'>{status_html}</td>"
                    f"<td>{self._e(scope)}</td>"
                    f"<td>{basis_html}</td>"
                    "</tr>"
                )

                note = localize_profile_text(result.get("note"), self.tr.lang)
                if note and note != "-":
                    parts.append(
                        f"<tr><td colspan='4'>{self._e(note)}</td></tr>"
                    )

            parts.append("</table>")
        else:
            parts.append(
                f"<p>{self._e(translate(self.tr.lang, 'Nie ma danych pozwalających ocenić możliwości tej kombinacji. Brak profilu nie oznacza braku obsługi funkcji.', 'There is no evidence to assess this combination. A missing profile does not mean that a capability is unsupported.'))}</p>"
            )

        for field, heading in (
            ("limitations", limitations_title),
            ("warnings", warnings_title),
            ("recommendations", recommendations_title),
        ):
            values = context.get(field)
            if not isinstance(values, list) or not values:
                continue

            if field == "recommendations":
                parts.append(
                    f"<h3 style='margin-top:20px; padding-top:9px; "
                    f"border-top:1px solid #888;'>{self._e(heading)}</h3>"
                )
            else:
                parts.append(f"<h3>{self._e(heading)}</h3>")

            parts.append("<ul>")
            for item in values:
                if isinstance(item, dict):
                    if field == "recommendations":
                        test_name = str(item.get("test") or item.get("name") or "")
                        labels = {
                            "functional_write_read": (
                                "Test funkcjonalny zapisu i odczytu"
                                if self._is_pl()
                                else "Functional write/read test"
                            ),
                            "SCSI_UNMAP": "SCSI UNMAP",
                            "ATA_DSM_TRIM": "ATA DSM TRIM",
                        }
                        value = labels.get(
                            test_name,
                            item.get("title") or test_name or str(item),
                        )
                        reason = localize_profile_text(item.get("reason"), self.tr.lang)
                        confirmation = item.get("requires_explicit_confirmation")

                        parts.append(f"<li><b>{self._e(value)}</b>")
                        if reason:
                            parts.append(f"<br>{self._e(reason)}")
                        if confirmation:
                            confirmation_text = (
                                "Wymaga osobnego, jawnego potwierdzenia."
                                if self._is_pl()
                                else "Requires separate explicit confirmation."
                            )
                            parts.append(
                                f"<br><i>{self._e(confirmation_text)}</i>"
                            )
                        parts.append("</li>")
                    else:
                        value = (
                            item.get("message")
                            or item.get("title")
                            or item.get("code")
                            or str(item)
                        )
                        value = localize_profile_text(value, self.tr.lang)
                        parts.append(f"<li>{self._e(value)}</li>")
                else:
                    value = localize_profile_text(item, self.tr.lang)
                    parts.append(f"<li>{self._e(value)}</li>")
            parts.append("</ul>")

        has_accepted = any(
            isinstance(item, dict)
            and str(item.get("status") or "").upper() == "ACCEPTED"
            for item in capabilities.values()
        )
        if has_accepted:
            parts.append(
                "<hr><p><i>ACCEPTED oznacza przyjęcie komendy przez testowaną "
                "ścieżkę urządzenie–mostek. Nie jest dowodem fizycznego wymazania NAND.</i></p>"
                if self._is_pl()
                else
                "<hr><p><i>ACCEPTED means the command was accepted by the tested "
                "device–bridge path. It is not proof of physical NAND erasure.</i></p>"
            )

        self._set_html("".join(parts))
