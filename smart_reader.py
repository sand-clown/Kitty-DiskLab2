from dataclasses import dataclass
import json
import subprocess
from typing import Any

from assessment import ParsedSmartResult, parse_and_assess_smart
from data_layer.models import SmartReportData
from data_layer.store import DataStore
from i18n import Translator


@dataclass
class SmartFetchOutput:
    parsed: ParsedSmartResult
    raw_data: dict[str, Any] | None = None
    returncode: int = 0
    stderr: str = ""


def _tr_or_default(tr: Translator | None, key: str, default: str, **kwargs: Any) -> str:
    if tr is None:
        return default.format(**kwargs) if kwargs else default
    text = tr.t(key, **kwargs)
    if text == key:
        return default.format(**kwargs) if kwargs else default
    return text


def fetch_smart_output(
    device_path: str,
    use_sudo: bool = False,
    timeout: int = 15,
    tr: Translator | None = None,
) -> SmartFetchOutput:
    import shutil, os
    _smartctl_bin = shutil.which("smartctl") or next((c for c in ("/usr/sbin/smartctl", "/sbin/smartctl") if os.path.isfile(c) and os.access(c, os.X_OK)), "smartctl")
    cmd = [_smartctl_bin, "-a", "-j", device_path]
    if use_sudo:
        cmd = ["sudo", "-n", *cmd]

    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except FileNotFoundError:
        msg = _tr_or_default(
            tr,
            "smart_not_found",
            "Nie znaleziono polecenia smartctl (zainstaluj pakiet smartmontools)",
        )
        return SmartFetchOutput(
            parsed=ParsedSmartResult(
                report=SmartReportData(
                    device_path=device_path,
                    status="UNKNOWN",
                    score=0,
                    reasons=[msg],
                ),
                error_message=msg,
            ),
            returncode=-1,
            stderr=msg,
        )
    except subprocess.TimeoutExpired:
        msg = _tr_or_default(
            tr,
            "smart_timeout",
            "Przekroczono limit czasu ({timeout}s) podczas odczytu SMART dla {device_path}",
            timeout=timeout,
            device_path=device_path,
        )
        return SmartFetchOutput(
            parsed=ParsedSmartResult(
                report=SmartReportData(
                    device_path=device_path,
                    status="UNKNOWN",
                    score=0,
                    reasons=[msg],
                ),
                error_message=msg,
            ),
            returncode=-1,
            stderr=msg,
        )

    stderr_text = (proc.stderr or "").strip()
    raw_text = (proc.stdout or "").strip()
    if not raw_text:
        err_msg = stderr_text or _tr_or_default(
            tr,
            "smart_no_json",
            "Brak wyjścia JSON ze smartctl (kod {code})",
            code=proc.returncode,
        )
        return SmartFetchOutput(
            parsed=ParsedSmartResult(
                report=SmartReportData(
                    device_path=device_path,
                    status="UNKNOWN",
                    score=0,
                    reasons=[err_msg],
                ),
                permission_denied="Permission denied" in err_msg,
                error_message=err_msg,
            ),
            returncode=proc.returncode,
            stderr=stderr_text,
        )

    try:
        data = json.loads(raw_text)
    except json.JSONDecodeError as exc:
        err_msg = _tr_or_default(
            tr,
            "smart_json_error",
            "Błąd parsowania JSON ze smartctl: {error}",
            error=exc,
        )
        return SmartFetchOutput(
            parsed=ParsedSmartResult(
                report=SmartReportData(
                    device_path=device_path,
                    status="UNKNOWN",
                    score=0,
                    reasons=[err_msg],
                ),
                error_message=err_msg,
            ),
            returncode=proc.returncode,
            stderr=stderr_text,
        )

    parsed = parse_and_assess_smart(
        device_path=device_path,
        data=data,
        returncode=proc.returncode,
        stderr_fallback=stderr_text,
        tr=tr,
    )
    return SmartFetchOutput(
        parsed=parsed,
        raw_data=data if isinstance(data, dict) else {},
        returncode=proc.returncode,
        stderr=stderr_text,
    )


def fetch_smart_result(
    device_path: str,
    use_sudo: bool = False,
    timeout: int = 15,
    tr: Translator | None = None,
) -> ParsedSmartResult:
    return fetch_smart_output(
        device_path=device_path,
        use_sudo=use_sudo,
        timeout=timeout,
        tr=tr,
    ).parsed


def refresh_device_smart_into_store(
    store: DataStore,
    device_path: str,
    use_sudo: bool = False,
) -> ParsedSmartResult:
    output = fetch_smart_output(
        device_path=device_path,
        use_sudo=use_sudo,
        tr=store.tr,
    )

    if output.raw_data is not None:
        store.set_raw_smart_result(
            device_path=device_path,
            data=output.raw_data,
            returncode=output.returncode,
            stderr=output.stderr,
        )
    else:
        store.set_smart_report(output.parsed.report)
        if output.parsed.temp_c is not None:
            with store._lock:
                for disk in store.disks:
                    if disk.path == device_path:
                        disk.temp_c = output.parsed.temp_c
                store.revision += 1

    return output.parsed
