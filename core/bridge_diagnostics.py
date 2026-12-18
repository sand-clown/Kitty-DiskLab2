from __future__ import annotations

import json
import os
import platform
import pwd
import shutil
import stat
import subprocess
import uuid

from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from core.bridge_profile_service import discover_usb_bridge_identity


DIAGNOSTICS_SCHEMA = "org.kitty-disklab.bridge-diagnostic-session"
DIAGNOSTICS_SCHEMA_VERSION = "1.0.0"

COMMAND_TIMEOUT_SECONDS = 15
MAX_OUTPUT_CHARS = 100_000


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def default_session_directory() -> Path:
    """Return a session directory belonging to the desktop user.

    The application is normally launched through pkexec. In that case
    PKEXEC_UID identifies the desktop user rather than root.
    """
    home = Path.home()

    uid = os.environ.get("PKEXEC_UID")
    if uid:
        try:
            home = Path(pwd.getpwuid(int(uid)).pw_dir)
        except (ValueError, KeyError, OSError):
            pass

    return (
        home
        / ".local"
        / "share"
        / "kitty-disklab2"
        / "bridge-diagnostics"
        / "sessions"
    )


def _prepare_session_directory(directory: Path) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    directory.chmod(0o700)

    uid = os.environ.get("PKEXEC_UID")
    if uid:
        try:
            account = pwd.getpwuid(int(uid))
            os.chown(directory, account.pw_uid, account.pw_gid)
        except (ValueError, KeyError, OSError):
            # Do not make diagnostics fail only because ownership
            # adjustment is unavailable. The JSON file remains protected.
            pass


def _write_session_atomic(
    session: dict[str, Any],
    directory: Path,
) -> Path:
    _prepare_session_directory(directory)

    target = directory / f"{session['session_id']}.json"
    temporary = directory / f".{session['session_id']}.json.tmp"

    payload = json.dumps(
        session,
        ensure_ascii=False,
        indent=2,
    )

    fd = os.open(
        temporary,
        os.O_WRONLY | os.O_CREAT | os.O_EXCL,
        0o600,
    )

    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(payload)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())

        uid = os.environ.get("PKEXEC_UID")
        if uid:
            try:
                account = pwd.getpwuid(int(uid))
                os.chown(temporary, account.pw_uid, account.pw_gid)
            except (ValueError, KeyError, OSError):
                pass

        os.replace(temporary, target)
        target.chmod(0o600)
        return target

    except Exception:
        try:
            temporary.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def _validate_usb_block_device(
    device_path: str,
) -> tuple[str, dict[str, Any]]:
    """Accept only a whole USB block device, never a partition."""
    if not device_path or not os.path.isabs(device_path):
        raise ValueError("Nieprawidłowa ścieżka urządzenia.")

    real_path = os.path.realpath(device_path)

    try:
        if os.path.commonpath((real_path, "/dev")) != "/dev":
            raise ValueError("Urządzenie musi znajdować się w /dev.")
    except ValueError as exc:
        raise ValueError("Urządzenie musi znajdować się w /dev.") from exc

    try:
        file_stat = os.stat(real_path)
    except OSError as exc:
        raise ValueError(f"Nie można otworzyć urządzenia {real_path}: {exc}") from exc

    if not stat.S_ISBLK(file_stat.st_mode):
        raise ValueError(f"{real_path} nie jest urządzeniem blokowym.")

    block_name = Path(real_path).name
    sysfs_block = Path("/sys/class/block") / block_name

    if not sysfs_block.exists():
        raise ValueError(f"Brak urządzenia {block_name} w sysfs.")

    if (sysfs_block / "partition").exists():
        raise ValueError(
            f"{real_path} jest partycją. Testy można uruchamiać wyłącznie "
            "na całym urządzeniu."
        )

    controller = discover_usb_bridge_identity(real_path)
    return real_path, controller


def _command_definitions(
    device_path: str,
) -> list[dict[str, Any]]:
    """Fixed allow-list of read-only diagnostic commands.

    No caller-controlled command, shell expression or extra argument
    can be passed through this interface.
    """
    definitions = [
        (
            "scsi_inquiry",
            "SCSI INQUIRY",
            "sg_inq",
            [device_path],
        ),
        (
            "scsi_read_capacity",
            "SCSI READ CAPACITY (16)",
            "sg_readcap",
            ["--readonly", "--16", device_path],
        ),
        (
            "scsi_vpd",
            "SCSI VPD — wszystkie deklarowane strony",
            "sg_vpd",
            ["--all", device_path],
        ),
        (
            "ata_identify",
            "ATA IDENTIFY",
            "hdparm",
            ["-I", device_path],
        ),
        (
            "smart_read",
            "S.M.A.R.T. — odczyt informacji i atrybutów",
            "smartctl",
            ["-a", "-j", device_path],
        ),
    ]

    result: list[dict[str, Any]] = []

    for test_name, label, program, arguments in definitions:
        executable = shutil.which(program)
        result.append({
            "test_name": test_name,
            "label": label,
            "tool": program,
            "available": bool(executable),
            "command": [executable or program, *arguments],
        })

    return result


def _output_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    return str(value)


def _truncate_output(value: Any) -> tuple[str, bool]:
    text = _output_text(value)
    if len(text) <= MAX_OUTPUT_CHARS:
        return text, False
    return text[:MAX_OUTPUT_CHARS], True


def _run_command(
    spec: dict[str, Any],
    *,
    command_runner: Callable[..., Any],
    timeout: int,
) -> dict[str, Any]:
    started_at = _utc_now()
    start_clock = __import__("time").monotonic()

    result: dict[str, Any] = {
        "test_name": spec["test_name"],
        "label": spec["label"],
        "tool": spec["tool"],
        "command": list(spec["command"]),
        "started_at": started_at,
        "duration_ms": 0.0,
        "timeout_seconds": timeout,
        "returncode": None,
        "status": "UNKNOWN",
        "stdout": "",
        "stderr": "",
        "output_truncated": False,
    }

    if not spec["available"]:
        result["status"] = "NOT_AVAILABLE"
        result["stderr"] = f"Nie znaleziono programu: {spec['tool']}"
        return result

    environment = os.environ.copy()
    environment["LC_ALL"] = "C"

    try:
        process = command_runner(
            spec["command"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
            shell=False,
            env=environment,
        )

        stdout, stdout_truncated = _truncate_output(process.stdout)
        stderr, stderr_truncated = _truncate_output(process.stderr)

        result.update({
            "returncode": int(process.returncode),
            "status": (
                "COMMAND_OK"
                if int(process.returncode) == 0
                else "NONZERO_EXIT"
            ),
            "stdout": stdout,
            "stderr": stderr,
            "output_truncated": stdout_truncated or stderr_truncated,
        })

    except subprocess.TimeoutExpired as exc:
        stdout, stdout_truncated = _truncate_output(exc.stdout)
        stderr, stderr_truncated = _truncate_output(exc.stderr)

        result.update({
            "status": "TIMEOUT",
            "stdout": stdout,
            "stderr": stderr,
            "output_truncated": stdout_truncated or stderr_truncated,
        })

    except FileNotFoundError as exc:
        result.update({
            "status": "NOT_AVAILABLE",
            "stderr": str(exc),
        })

    except OSError as exc:
        result.update({
            "status": "EXECUTION_ERROR",
            "stderr": str(exc),
        })

    finally:
        result["duration_ms"] = round(
            (__import__("time").monotonic() - start_clock) * 1000.0,
            2,
        )

    return result


def run_bridge_diagnostics(
    device_path: str,
    device_identity: dict[str, Any] | None = None,
    *,
    session_directory: str | os.PathLike[str] | None = None,
    timeout_seconds: int = COMMAND_TIMEOUT_SECONDS,
    progress_callback: Callable[[dict[str, Any]], None] | None = None,
    command_runner: Callable[..., Any] | None = None,
    target_validator: Callable[
        [str], tuple[str, dict[str, Any]]
    ] | None = None,
) -> dict[str, Any]:
    """Run the fixed set of read-only tests and persist one JSON session.

    The default validator requires a whole USB block device. Test doubles
    can be injected by unit tests; production callers should use defaults.
    """
    if not 1 <= int(timeout_seconds) <= 60:
        raise ValueError("Limit czasu musi mieścić się w zakresie 1–60 sekund.")

    validator = target_validator or _validate_usb_block_device
    runner = command_runner or subprocess.run

    resolved_path, controller_identity = validator(device_path)

    supplied_identity = device_identity if isinstance(device_identity, dict) else {}
    attached_identity = {
        key: str(supplied_identity[key])
        for key in ("model", "serial", "firmware")
        if supplied_identity.get(key) not in (None, "")
    }

    session_id = str(uuid.uuid4())
    started_at = _utc_now()
    definitions = _command_definitions(resolved_path)

    test_results: list[dict[str, Any]] = []
    total = len(definitions)

    for index, spec in enumerate(definitions, start=1):
        if progress_callback:
            progress_callback({
                "phase": "starting",
                "index": index,
                "total": total,
                "test_name": spec["test_name"],
                "label": spec["label"],
            })

        result = _run_command(
            spec,
            command_runner=runner,
            timeout=int(timeout_seconds),
        )
        test_results.append(result)

        if progress_callback:
            progress_callback({
                "phase": "finished",
                "index": index,
                "total": total,
                "test_name": spec["test_name"],
                "label": spec["label"],
                "status": result["status"],
                "returncode": result["returncode"],
                "duration_ms": result["duration_ms"],
            })

    statuses = [item["status"] for item in test_results]
    incomplete = any(
        status in {"TIMEOUT", "NOT_AVAILABLE", "EXECUTION_ERROR"}
        for status in statuses
    )
    warnings = any(status == "NONZERO_EXIT" for status in statuses)

    if incomplete:
        session_status = "INCOMPLETE"
    elif warnings:
        session_status = "COMPLETED_WITH_WARNINGS"
    else:
        session_status = "COMPLETED"

    session: dict[str, Any] = {
        "schema": DIAGNOSTICS_SCHEMA,
        "schema_version": DIAGNOSTICS_SCHEMA_VERSION,
        "session_id": session_id,
        "status": session_status,
        "started_at": started_at,
        "completed_at": _utc_now(),
        "host": {
            "system": platform.system(),
            "release": platform.release(),
            "machine": platform.machine(),
        },
        "device": {
            "path": resolved_path,
            **attached_identity,
        },
        "controller": controller_identity,
        "execution_policy": {
            "read_only_tests_only": True,
            "shell_used": False,
            "target_must_be_whole_usb_block_device": True,
            "profile_bundle_modified": False,
            "capability_semantics_inferred": False,
        },
        "summary": {
            "total": total,
            "command_ok": statuses.count("COMMAND_OK"),
            "nonzero_exit": statuses.count("NONZERO_EXIT"),
            "timeout": statuses.count("TIMEOUT"),
            "not_available": statuses.count("NOT_AVAILABLE"),
            "execution_error": statuses.count("EXECUTION_ERROR"),
        },
        "tests": test_results,
    }

    directory = (
        Path(session_directory)
        if session_directory is not None
        else default_session_directory()
    )
    session_file = _write_session_atomic(session, directory)
    session["session_file"] = str(session_file)

    return session


from PySide6.QtCore import QThread, Signal


class BridgeDiagnosticsWorker(QThread):
    """Runs bridge diagnostics outside the GUI thread."""

    progress = Signal(dict)
    completed = Signal(dict)
    failed = Signal(str)

    def __init__(
        self,
        device_path: str,
        device_identity: dict[str, Any] | None = None,
        *,
        session_directory: str | os.PathLike[str] | None = None,
        timeout_seconds: int = COMMAND_TIMEOUT_SECONDS,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.device_path = device_path
        self.device_identity = dict(device_identity or {})
        self.session_directory = session_directory
        self.timeout_seconds = timeout_seconds

    def run(self) -> None:
        try:
            result = run_bridge_diagnostics(
                self.device_path,
                self.device_identity,
                session_directory=self.session_directory,
                timeout_seconds=self.timeout_seconds,
                progress_callback=self.progress.emit,
            )
            self.completed.emit(result)
        except Exception as exc:
            self.failed.emit(str(exc))
