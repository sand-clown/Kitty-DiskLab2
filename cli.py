from __future__ import annotations
import dataclasses
from pathlib import Path

import argparse
import json
import sys
from typing import Any, Sequence

import macacz
from device_profile import detect_device_profile
from devices import list_block_devices
from version import APP_VERSION

CLI_SUBCOMMANDS = frozenset({"version", "devices", "inspect"})


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="kitty-disklab2",
        description="Kitty-DiskLab2 CLI - diagnostyka nosnikow, profilowanie i inspekcja macacz.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_ver = sub.add_parser("version", help="Wyswietla wersje aplikacji.")
    p_ver.add_argument("--json", action="store_true", help="Wynik w formacie JSON.")

    p_dev = sub.add_parser("devices", help="Listuje wykryte urzadzenia blokowe.")
    p_dev.add_argument("--all", action="store_true", help="Uwzglednij urzadzenia wirtualne.")
    p_dev.add_argument("--json", action="store_true", help="Wynik w formacie JSON.")

    p_ins = sub.add_parser("inspect", help="Inspekcja wskazanego napedu przez macacz i profil urzadzenia.")
    p_ins.add_argument("device", help="Sciezka lub nazwa urzadzenia (np. /dev/sda, /dev/sdb, /dev/sr0).")
    p_ins.add_argument("--no-lsblk", action="store_true", help="Wylacz zapytania do lsblk.")
    p_ins.add_argument("--json", action="store_true", help="Wynik w formacie JSON.")

    return parser


def _cmd_version(as_json: bool) -> int:
    if as_json:
        print(json.dumps({"version": APP_VERSION}, ensure_ascii=False, indent=2))
    else:
        print(APP_VERSION)
    return 0


def _cmd_devices(include_virtual: bool, as_json: bool) -> int:
    disks = list_block_devices(include_virtual=include_virtual)
    items: list[dict[str, Any]] = []
    for d in disks:
        mac_dict = macacz.inspect_device(d.path, use_lsblk=True).to_dict()
        items.append(
            {
                "path": d.path,
                "name": getattr(d, "name", "") or Path(str(getattr(d, "path", ""))).name,
                "model": d.model,
                "size_gb": d.size_gb,
                "bus": d.bus,
                "drive_type": mac_dict.get("drive_type"),
                "connection": mac_dict.get("connection"),
                "mountpoints": [str(m) for m in (getattr(d, "mountpoints", None) or ([getattr(d, "mountpoint")] if getattr(d, "mountpoint", None) else [])) if m],
            }
        )
    if as_json:
        print(json.dumps({"devices": items}, ensure_ascii=False, indent=2))
    else:
        if not items:
            print("Brak wykrytych urzadzen.")
        for it in items:
            mps = ", ".join(it["mountpoints"]) if it["mountpoints"] else "-"
            print(
                f"{it['path']} | {it['drive_type']} | {it['connection']} | "
                f"{it['size_gb']} GB | {it['model'] or '-'} | mounts: {mps}"
            )
    return 0


def _cmd_inspect(device_path: str, *, use_lsblk: bool, as_json: bool) -> int:
    mac_info = macacz.inspect_device(device_path, use_lsblk=use_lsblk)
    mac_dict = mac_info.to_dict()
    profile = detect_device_profile(device_path)
    payload: dict[str, Any] = {
        "device": device_path,
        "macacz": mac_dict,
        "profile": dataclasses.asdict(profile) if dataclasses.is_dataclass(profile) and not isinstance(profile, type) else vars(profile),
    }
    if as_json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(f"Device:     {device_path}")
        print(f"Base dev:   {mac_dict.get('base_device')}")
        print(f"Drive type: {mac_dict.get('drive_type')} (is_ssd={mac_dict.get('is_ssd')})")
        print(f"Connection: {mac_dict.get('connection')} (is_usb={mac_dict.get('is_usb')})")
        print(f"Bus detail: {mac_dict.get('bus_detail') or '-'}")
        print(f"Rotational: {mac_dict.get('rotational')}")
        print(f"WWN:        {mac_dict.get('wwn') or '-'}")
        print(f"Confidence: {mac_dict.get('confidence')}")
        print(f"Profile:    drive_type={getattr(profile, 'drive_type', '-')} transport={getattr(profile, 'transport', '-')} model={getattr(profile, 'model', None) or '-'}")
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(list(argv) if argv is not None else sys.argv[1:])
    if args.command == "version":
        return _cmd_version(bool(args.json))
    if args.command == "devices":
        return _cmd_devices(include_virtual=bool(args.all), as_json=bool(args.json))
    if args.command == "inspect":
        return _cmd_inspect(
            str(args.device),
            use_lsblk=not bool(args.no_lsblk),
            as_json=bool(args.json),
        )
    parser.print_help()
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
