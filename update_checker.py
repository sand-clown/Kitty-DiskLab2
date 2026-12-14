from __future__ import annotations

import json
import re
import threading
import urllib.error
import urllib.request
from typing import Callable

from version import APP_VERSION

GITHUB_LATEST_RELEASE_API = "https://api.github.com/repos/sand-clown/Kitty-DiskLab2/releases/latest"
DEFAULT_RELEASES_URL = "https://github.com/sand-clown/Kitty-DiskLab2/releases"


def _parse_version_tuple(raw: str) -> tuple[int, ...] | None:
cleaned = str(raw or "").strip()
if cleaned.lower().startswith("v"):
    cleaned = cleaned[1:]
cleaned = re.split(r"[-+]", cleaned, maxsplit=1)[0]
parts = [p for p in cleaned.split(".") if p.isdigit()]
if not parts:
    return None
return tuple(int(p) for p in parts)


def is_newer_version(latest_tag: str, current_version: str = APP_VERSION) -> bool:
latest_tpl = _parse_version_tuple(latest_tag)
current_tpl = _parse_version_tuple(current_version)
if not latest_tpl or not current_tpl:
    return False
width = max(len(latest_tpl), len(current_tpl))
latest_norm = latest_tpl + (0,) * (width - len(latest_tpl))
current_norm = current_tpl + (0,) * (width - len(current_tpl))
return latest_norm > current_norm


def check_latest_release(timeout_sec: float = 3.5) -> tuple[str, str] | None:
req = urllib.request.Request(
    GITHUB_LATEST_RELEASE_API,
    headers={
        "Accept": "application/vnd.github+json",
        "User-Agent": f"Kitty-DiskLab2/{APP_VERSION}",
    },
)
try:
    with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
        payload = json.loads(resp.read().decode("utf-8"))
except (urllib.error.URLError, TimeoutError, ValueError, OSError):
    return None

if not isinstance(payload, dict):
    return None

tag_name = str(payload.get("tag_name") or "").strip()
html_url = str(payload.get("html_url") or DEFAULT_RELEASES_URL).strip() or DEFAULT_RELEASES_URL
if tag_name and is_newer_version(tag_name, APP_VERSION):
    return tag_name, html_url
return None


def start_background_update_check(
on_update_available: Callable[[str, str], None],
*,
timeout_sec: float = 3.5,
) -> threading.Thread:
def _worker() -> None:
    result = check_latest_release(timeout_sec=timeout_sec)
    if result is not None:
        tag_name, html_url = result
        on_update_available(tag_name, html_url)

th = threading.Thread(target=_worker, name="update-checker", daemon=True)
th.start()
return th
