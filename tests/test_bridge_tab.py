import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

import ui.tab_bridge as tab_module
from ui.tab_bridge import BridgeTab


class FakeTranslation:
    lang = "pl"


class FakeTranslationEnglish:
    lang = "en"


class FakeResolution:
    def to_rwa_context(self, *, include_evidence=False):
        return {
            "lookup_status": "MATCHED",
            "capabilities": {
                "smart": {
                    "status": "SUPPORTED",
                    "scope": "ATTACHED_DEVICE_AS_REPORTED_THROUGH_SAT",
                    "basis": "smartctl -a -j: odczyt danych SMART",
                },
                "ata_smart_attributes": {
                    "status": "SUPPORTED",
                    "scope": "ATTACHED_ATA_DEVICE",
                    "basis": "smartctl -a -j: ATA SMART attributes table",
                },
                "trim": {
                    "status": "ACCEPTED",
                    "latest_observation_status": "NOT_TESTED",
                    "scope": "ATTACHED_DEVICE_AS_REPORTED_THROUGH_SAT",
                    "basis": "Functional command acceptance plus readback",
                    "latest_observation_basis": "not run by read-only build",
                    "latest_attempt_basis": "Functional command acceptance plus readback",
                    "latest_attempted_session_id": "session-trim-accepted",
                    "note": "Komenda przyjęta przez testowaną ścieżkę.",
                },
                "unmap": {
                    "status": "ACCEPTED",
                    "scope": "BRIDGE_AND_ATTACHED_DEVICE",
                },
            },
            "limitations": [],
            "warnings": ["Wynik dotyczy badanej kombinacji."],
            "recommendations": [{
                "test": "functional_write_read",
                "reason": "Test funkcjonalny nie był wykonywany.",
                "requires_explicit_confirmation": True,
            }],
        }


class FakeService:
    def __init__(self):
        self.calls = []

    def resolve(self, *, controller_identity, device_identity, include_evidence=False):
        self.calls.append((controller_identity, device_identity))
        return FakeResolution()


def _app():
    return QApplication.instance() or QApplication([])


def test_bridge_tab_displays_controller_and_capabilities(monkeypatch):
    _app()

    identity = {
        "vid": "174c",
        "pid": "55aa",
        "bcd_device": "0100",
        "manufacturer": "ASMedia",
        "product": "ASMT1153e",
        "speed_mbps": "5000",
        "driver": "uas",
        "usb_serial": "123456789156",
    }

    monkeypatch.setattr(
        tab_module,
        "discover_usb_bridge_identity",
        lambda path: identity,
    )

    service = FakeService()
    snapshot = {
        "selected_device": "/dev/sdb",
        "device_model": "TEAM T253LE240G",
        "device_serial": "TPBF2006290020300431",
        "firmware": "SBFM61.3",
        "smart": {"model": "TEAM T253LE240G"},
    }

    tab = BridgeTab(
        tr=FakeTranslation(),
        bridge_profile_service=service,
        snapshot_provider=lambda: snapshot,
    )

    try:
        tab.render(snapshot, force=True)
        visible = tab.browser.toPlainText()

        assert "ASMedia" in visible
        assert "ASMT1153e" in visible
        assert "174c:55aa" in visible
        assert "5000 Mbps" in visible
        assert "TEAM T253LE240G" in visible
        assert "SUPPORTED" in visible
        assert "ACCEPTED" in visible
        assert "NOT_TESTED" in visible
        assert "Najnowsza obserwacja" in visible
        assert "Ostatnia wykonana próba" in visible
        assert "Podstawa najnowszej obserwacji" in visible
        assert "Podstawa" in visible
        assert "Zakres" in visible
        assert "Podstawa / Basis" not in visible
        assert "smartctl -a -j: odczyt danych SMART" in visible
        assert "ATTACHED_DEVICE_AS_REPORTED_THROUGH_SAT" in visible
        assert "Zalecane dalsze testy" in visible
        assert "Test funkcjonalny zapisu i odczytu" in visible
        assert "Test funkcjonalny nie był wykonywany." in visible
        assert "Wymaga osobnego, jawnego potwierdzenia." in visible
        assert len(service.calls) == 1
        assert service.calls[0][1]["firmware"] == "SBFM61.3"

        # Zwykłe renderowanie tego samego urządzenia nie powtarza lookup.
        tab.render(snapshot)
        assert len(service.calls) == 1
    finally:
        tab.close()


def test_bridge_tab_reports_no_usb_bridge_without_error(monkeypatch):
    _app()

    def no_usb(path):
        raise ValueError("Brak nadrzędnego urządzenia USB.")

    monkeypatch.setattr(
        tab_module,
        "discover_usb_bridge_identity",
        no_usb,
    )

    service = FakeService()
    snapshot = {"selected_device": "/dev/sda"}

    tab = BridgeTab(
        tr=FakeTranslation(),
        bridge_profile_service=service,
        snapshot_provider=lambda: snapshot,
    )

    try:
        tab.render(snapshot, force=True)
        visible = tab.browser.toPlainText()

        assert "Nie wykryto kontrolera USB" in visible
        assert "Nie oznacza to" in visible
        assert service.calls == []
    finally:
        tab.close()


def test_bridge_tab_handles_missing_profile_service(monkeypatch):
    _app()

    monkeypatch.setattr(
        tab_module,
        "discover_usb_bridge_identity",
        lambda path: {
            "vid": "7825",
            "pid": "a2a4",
            "manufacturer": "OWC",
            "product": "Best USB Device",
        },
    )

    snapshot = {"selected_device": "/dev/sdb"}

    tab = BridgeTab(
        tr=FakeTranslation(),
        bridge_profile_service=None,
        snapshot_provider=lambda: snapshot,
    )

    try:
        tab.render(snapshot, force=True)
        visible = tab.browser.toPlainText()

        assert "7825:a2a4" in visible
        assert "Pakiet profili nie został załadowany" in visible
    finally:
        tab.close()



class FakeSignal:
    def __init__(self):
        self.callbacks = []

    def connect(self, callback):
        self.callbacks.append(callback)

    def emit(self, value):
        for callback in list(self.callbacks):
            callback(value)


class FakeDiagnosticsWorker:
    last_instance = None

    def __init__(self, device_path, device_identity, *, parent=None):
        self.device_path = device_path
        self.device_identity = device_identity
        self.parent = parent
        self.progress = FakeSignal()
        self.completed = FakeSignal()
        self.failed = FakeSignal()
        self.started = False
        FakeDiagnosticsWorker.last_instance = self

    def start(self):
        self.started = True


def test_bridge_tab_starts_read_only_diagnostics_worker(monkeypatch):
    _app()

    snapshot = {
        "selected_device": "/dev/sda",
        "device_model": "TEAM T253LE240G",
        "device_serial": "TPBF2006290020300431",
        "firmware": "SBFM61.3",
        "scan_running": False,
    }

    monkeypatch.setattr(
        tab_module,
        "BridgeDiagnosticsWorker",
        FakeDiagnosticsWorker,
    )
    monkeypatch.setattr(
        tab_module.QMessageBox,
        "question",
        lambda *args, **kwargs: tab_module.QMessageBox.StandardButton.Yes,
    )

    tab = BridgeTab(
        tr=FakeTranslation(),
        bridge_profile_service=None,
        snapshot_provider=lambda: snapshot,
    )

    try:
        tab.btn_run_tests.click()

        worker = FakeDiagnosticsWorker.last_instance
        assert worker is not None
        assert worker.started is True
        assert worker.device_path == "/dev/sda"
        assert worker.device_identity["model"] == "TEAM T253LE240G"
        assert worker.device_identity["serial"] == "TPBF2006290020300431"
        assert worker.device_identity["firmware"] == "SBFM61.3"
        assert tab._diagnostics_running is True
        assert tab.btn_run_tests.isEnabled() is False

    finally:
        tab.close()


def test_bridge_tab_displays_completed_diagnostics_session():
    _app()

    tab = BridgeTab(
        tr=FakeTranslation(),
        bridge_profile_service=None,
        snapshot_provider=lambda: {"selected_device": "/dev/sda"},
    )

    session = {
        "status": "COMPLETED_WITH_WARNINGS",
        "device": {"path": "/dev/sda"},
        "summary": {
            "total": 5,
            "command_ok": 4,
            "nonzero_exit": 1,
            "timeout": 0,
            "not_available": 0,
            "execution_error": 0,
        },
        "session_file": "/tmp/test-session.json",
        "tests": [
            {
                "test_name": "scsi_inquiry",
                "label": "SCSI INQUIRY",
                "status": "COMMAND_OK",
                "returncode": 0,
                "duration_ms": 12.5,
                "command": ["sg_inq", "/dev/sda"],
                "stdout": "ASMedia ASMT1153e",
                "stderr": "",
            },
            {
                "test_name": "smart_read",
                "label": "S.M.A.R.T.",
                "status": "NONZERO_EXIT",
                "returncode": 4,
                "duration_ms": 50,
                "command": ["smartctl", "-a", "-j", "/dev/sda"],
                "stdout": '{"smart_status": {"passed": true}}',
                "stderr": "SMART warning",
            },
        ],
    }

    try:
        tab._diagnostics_running = True
        tab.btn_run_tests.setEnabled(False)
        tab._on_diagnostics_completed(session)

        visible = tab.results_browser.toPlainText()
        assert "COMPLETED_WITH_WARNINGS" in visible or "Zakończono z ostrzeżeniami" in visible
        assert "SCSI INQUIRY" in visible
        assert "ASMT1153e" in visible
        assert "NONZERO_EXIT" in visible
        assert "SMART warning" in visible
        assert "COMMAND_OK oznacza tylko" in visible
        assert tab._diagnostics_running is False
        assert tab.btn_run_tests.isEnabled() is True
        assert tab.progress_bar.value() == 100

    finally:
        tab.close()


def test_bridge_tab_refuses_diagnostics_during_surface_scan(monkeypatch):
    _app()

    snapshot = {
        "selected_device": "/dev/sda",
        "scan_running": True,
    }

    started = []

    class ShouldNotStartWorker(FakeDiagnosticsWorker):
        def start(self):
            started.append(True)

    monkeypatch.setattr(
        tab_module,
        "BridgeDiagnosticsWorker",
        ShouldNotStartWorker,
    )
    monkeypatch.setattr(
        tab_module.QMessageBox,
        "warning",
        lambda *args, **kwargs: None,
    )

    tab = BridgeTab(
        tr=FakeTranslation(),
        bridge_profile_service=None,
        snapshot_provider=lambda: snapshot,
    )

    try:
        tab.btn_run_tests.click()
        assert started == []
        assert tab._diagnostics_running is False
    finally:
        tab.close()


def test_bridge_tab_displays_complete_english_profile(monkeypatch):
    _app()

    identity = {
        "vid": "7825",
        "pid": "a2a4",
        "bcd_device": "4101",
        "manufacturer": "ULT-Best",
        "product": "Best USB Device",
        "speed_mbps": "5000",
        "driver": "uas",
        "usb_serial": "235678C218CA",
    }
    monkeypatch.setattr(
        tab_module,
        "discover_usb_bridge_identity",
        lambda path: identity,
    )

    snapshot = {
        "selected_device": "/dev/sdb",
        "device_model": "Hitachi HTS545050B9A300",
        "device_serial": "110322PBN403P7C49JYE",
        "firmware": "PB4OC66G",
        "smart": {"model": "Hitachi HTS545050B9A300"},
    }

    tab = BridgeTab(
        tr=FakeTranslationEnglish(),
        bridge_profile_service=FakeService(),
        snapshot_provider=lambda: snapshot,
    )

    try:
        tab.render(snapshot, force=True)
        visible = tab.browser.toPlainText()

        assert "USB–SATA Controller" in visible
        assert "Identity detected by system" in visible
        assert "Attached device" in visible
        assert "Manufacturer" in visible
        assert "Controller model" in visible
        assert "Drive model" in visible
        assert "Profile matching status" in visible
        assert "Tested combination capabilities" in visible
        assert "Capability" in visible
        assert "Scope" in visible
        assert "Basis" in visible
        assert "Latest observation" in visible
        assert "Last attempted test" in visible
        assert "Latest observation basis" in visible
        assert "NOT_TESTED" in visible
        assert "Not run by the read-only build." in visible
        assert "S.M.A.R.T. attributes" in visible
        assert "smartctl -a -j: SMART data read." in visible
        assert "Recommended next tests" in visible
        assert "The functional write/read test has not been performed." in visible
        assert "Requires separate explicit confirmation." in visible
        assert "Producent" not in visible
        assert "Ograniczenia" not in visible
    finally:
        tab.close()


def test_diagnostic_summary_and_test_labels_are_english():
    _app()

    tab = BridgeTab(
        tr=FakeTranslationEnglish(),
        bridge_profile_service=None,
        snapshot_provider=lambda: {},
    )

    try:
        tab._render_diagnostics_session({
            "status": "COMPLETED",
            "device": {"path": "/dev/sdb"},
            "summary": {
                "total": 5,
                "command_ok": 5,
                "nonzero_exit": 0,
                "timeout": 0,
                "not_available": 0,
                "execution_error": 0,
            },
            "tests": [
                {
                    "test_name": "scsi_vpd",
                    "label": "SCSI VPD — wszystkie deklarowane strony",
                    "status": "COMMAND_OK",
                    "returncode": 0,
                    "duration_ms": 12,
                    "command": ["sg_vpd", "--all", "/dev/sdb"],
                    "stdout": "VPD output",
                },
            ],
            "session_file": "/tmp/session.json",
        })

        visible = tab.results_browser.toPlainText()

        assert "USB–SATA diagnostic results" in visible
        assert "Device:" in visible
        assert "Summary" in visible
        assert "Total" in visible
        assert "Successful exits" in visible
        assert "Non-zero exit codes" in visible
        assert "Unavailable tools" in visible
        assert "Individual test results" in visible
        assert "Exit code" in visible
        assert "Duration" in visible
        assert "SCSI VPD — all advertised pages" in visible
        assert "Session file:" in visible
        assert "Urządzenie:" not in visible
        assert "Wszystkie" not in visible
        assert "Brak narzędzia" not in visible

        tab._on_diagnostics_progress({
            "phase": "starting",
            "index": 3,
            "total": 5,
            "test_name": "scsi_vpd",
            "label": "SCSI VPD — wszystkie deklarowane strony",
        })
        assert "SCSI VPD — all advertised pages" in tab.lbl_progress.text()
        assert "wykonywanie" not in tab.lbl_progress.text()
    finally:
        tab.close()
