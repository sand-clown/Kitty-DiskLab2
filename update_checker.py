from __future__ import annotations
import json, re, threading, urllib.error, urllib.request
from typing import Callable
from version import APP_VERSION

API_URL = "https://api.github.com/repos/sand-clown/Kitty-DiskLab2/releases/latest"
REL_URL = "https://github.com/sand-clown/Kitty-DiskLab2/releases"

def _parse_version_tuple(raw: str):
    c = str(raw or "").strip()
    if c.lower().startswith("v"):
        c = c[1:]
    c = re.split(r"[-+]", c, maxsplit=1)[0]
    parts = [int(p) for p in c.split(".") if p.isdigit()]
    return tuple(parts) if parts else None

def is_newer_version(latest_tag: str, current_version: str = APP_VERSION) -> bool:
    a, b = _parse_version_tuple(latest_tag), _parse_version_tuple(current_version)
    if not a or not b:
        return False
    w = max(len(a), len(b))
    return (a + (0,) * (w - len(a))) > (b + (0,) * (w - len(b)))

def check_latest_release(timeout_sec: float = 3.5):
    req = urllib.request.Request(
        API_URL,
        headers={"Accept": "application/vnd.github+json", "User-Agent": f"Kitty-DiskLab2/{APP_VERSION}"},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, ValueError, OSError):
        return None
    if not isinstance(data, dict):
        return None
    tag = str(data.get("tag_name") or "").strip()
    url = str(data.get("html_url") or REL_URL).strip() or REL_URL
    return (tag, url) if (tag and is_newer_version(tag, APP_VERSION)) else None

def start_background_update_check(on_update_available: Callable[[str, str], None], *, timeout_sec: float = 3.5):
    def _worker() -> None:
        res = check_latest_release(timeout_sec=timeout_sec)
        if res is not None:
            on_update_available(res[0], res[1])
    th = threading.Thread(target=_worker, name="update-checker", daemon=True)
    th.start()
    return th
