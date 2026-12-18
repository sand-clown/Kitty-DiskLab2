import json
import subprocess
from pathlib import Path
from types import SimpleNamespace

import core.bridge_diagnostics as diagnostics


CONTROLLER = {
    "vid": "174c",
    "pid": "55aa",
    "bcd_device": "0100",
    "manufacturer": "ASMedia",
    "product": "ASMT1153e",
    "speed_mbps": "5000",
    "driver": "uas",
}


def _fake_target(path):
    assert path == "/dev/sda"
    return "/dev/sda", CONTROLLER


def _fake_which(name):
    return f"/usr/bin/{name}"


def test_runner_executes_fixed_read_only_command_set(
    tmp_path,
    monkeypatch,
):
    monkeypatch.setattr(diagnostics.shutil, "which", _fake_which)

    calls = []

    def fake_run(command, **kwargs):
        calls.append((list(command), kwargs))
        return SimpleNamespace(
            returncode=0,
            stdout=f"wynik {Path(command[0]).name}",
            stderr="",
        )

    progress = []

    session = diagnostics.run_bridge_diagnostics(
        "/dev/sda",
        {
            "model": "TEAM T253LE240G",
            "serial": "TPBF2006290020300431",
            "firmware": "SBFM61.3",
        },
        session_directory=tmp_path,
        target_validator=_fake_target,
        command_runner=fake_run,
        progress_callback=progress.append,
    )

    assert session["status"] == "COMPLETED"
    assert session["summary"]["total"] == 5
    assert session["summary"]["command_ok"] == 5
    assert session["device"]["model"] == "TEAM T253LE240G"
    assert session["controller"]["vid"] == "174c"
    assert len(calls) == 5
    assert len(progress) == 10

    names = [item["test_name"] for item in session["tests"]]
    assert names == [
        "scsi_inquiry",
        "scsi_read_capacity",
        "scsi_vpd",
        "ata_identify",
        "smart_read",
    ]

    # Fixed allow-list: no write, TRIM, UNMAP or shell execution.
    flat_commands = [part.lower() for command, _ in calls for part in command]
    assert not any(
        token in flat_commands
        for token in ("-w", "--write", "--trim", "--unmap")
    )

    for command, kwargs in calls:
        assert kwargs["shell"] is False
        assert kwargs["timeout"] == diagnostics.COMMAND_TIMEOUT_SECONDS
        assert kwargs["capture_output"] is True

    saved = Path(session["session_file"])
    assert saved.exists()
    assert saved.stat().st_mode & 0o777 == 0o600

    stored = json.loads(saved.read_text(encoding="utf-8"))
    assert stored["schema"] == diagnostics.DIAGNOSTICS_SCHEMA
    assert stored["execution_policy"]["profile_bundle_modified"] is False


def test_nonzero_exit_is_not_interpreted_as_unsupported(
    tmp_path,
    monkeypatch,
):
    monkeypatch.setattr(diagnostics.shutil, "which", _fake_which)

    def fake_run(command, **kwargs):
        if Path(command[0]).name == "smartctl":
            return SimpleNamespace(
                returncode=4,
                stdout='{"smart_status": {"passed": true}}',
                stderr="SMART warning",
            )
        return SimpleNamespace(returncode=0, stdout="ok", stderr="")

    session = diagnostics.run_bridge_diagnostics(
        "/dev/sda",
        session_directory=tmp_path,
        target_validator=_fake_target,
        command_runner=fake_run,
    )

    smart = next(
        item for item in session["tests"]
        if item["test_name"] == "smart_read"
    )

    assert smart["status"] == "NONZERO_EXIT"
    assert smart["returncode"] == 4
    assert session["status"] == "COMPLETED_WITH_WARNINGS"


def test_timeout_and_missing_program_are_recorded(
    tmp_path,
    monkeypatch,
):
    monkeypatch.setattr(
        diagnostics.shutil,
        "which",
        lambda name: None if name == "sg_vpd" else f"/usr/bin/{name}",
    )

    def fake_run(command, **kwargs):
        if Path(command[0]).name == "sg_inq":
            raise subprocess.TimeoutExpired(command, timeout=15)
        return SimpleNamespace(returncode=0, stdout="ok", stderr="")

    session = diagnostics.run_bridge_diagnostics(
        "/dev/sda",
        session_directory=tmp_path,
        target_validator=_fake_target,
        command_runner=fake_run,
    )

    results = {item["test_name"]: item for item in session["tests"]}

    assert results["scsi_inquiry"]["status"] == "TIMEOUT"
    assert results["scsi_vpd"]["status"] == "NOT_AVAILABLE"
    assert session["status"] == "INCOMPLETE"
    assert session["summary"]["timeout"] == 1
    assert session["summary"]["not_available"] == 1


def test_preflight_failure_runs_no_commands_and_saves_nothing(tmp_path):
    calls = []

    def reject_target(path):
        raise ValueError("Partycja nie może być celem testów.")

    def fake_run(command, **kwargs):
        calls.append(command)
        raise AssertionError("Komenda nie powinna zostać uruchomiona.")

    try:
        diagnostics.run_bridge_diagnostics(
            "/dev/sda1",
            session_directory=tmp_path,
            target_validator=reject_target,
            command_runner=fake_run,
        )
    except ValueError as exc:
        assert "Partycja" in str(exc)
    else:
        raise AssertionError("Oczekiwano odrzucenia celu.")

    assert calls == []
    assert list(tmp_path.iterdir()) == []


def test_missing_device_identity_is_preserved_as_unknown(tmp_path, monkeypatch):
    monkeypatch.setattr(diagnostics.shutil, "which", _fake_which)

    session = diagnostics.run_bridge_diagnostics(
        "/dev/sdb",
        {},
        session_directory=tmp_path,
        target_validator=lambda path: (path, CONTROLLER),
        command_runner=lambda command, **kwargs: SimpleNamespace(
            returncode=0,
            stdout="ok",
            stderr="",
        ),
    )

    assert session["device"] == {"path": "/dev/sdb"}
    assert session["status"] == "COMPLETED"
