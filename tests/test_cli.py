from __future__ import annotations

import io
import json
import unittest
from contextlib import redirect_stdout
from types import SimpleNamespace
from unittest.mock import patch

import cli
from version import APP_VERSION


class TestCli(unittest.TestCase):
    def test_version_plain_and_json(self) -> None:
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = cli.main(["version"])
        self.assertEqual(rc, 0)
        self.assertEqual(buf.getvalue().strip(), APP_VERSION)

        buf_json = io.StringIO()
        with redirect_stdout(buf_json):
            rc_json = cli.main(["version", "--json"])
        self.assertEqual(rc_json, 0)
        parsed = json.loads(buf_json.getvalue())
        self.assertEqual(parsed, {"version": APP_VERSION})

    def test_devices_json(self) -> None:
        fake_disk = SimpleNamespace(
            path="/dev/sda",
            name="sda",
            model="WDC WDS240G2G0A-00JH30",
            size_gb=223.6,
            bus="SATA",
            mountpoints=["/"],
        )
        fake_mac = SimpleNamespace(
            to_dict=lambda: {
                "drive_type": "ssd",
                "connection": "sata",
                "is_ssd": True,
                "is_usb": False,
            }
        )
        buf = io.StringIO()
        with (
            patch("cli.list_block_devices", return_value=[fake_disk]),
            patch("cli.macacz.inspect_device", return_value=fake_mac),
            redirect_stdout(buf),
        ):
            rc = cli.main(["devices", "--json"])
        self.assertEqual(rc, 0)
        data = json.loads(buf.getvalue())
        self.assertEqual(len(data["devices"]), 1)
        self.assertEqual(data["devices"][0]["path"], "/dev/sda")
        self.assertEqual(data["devices"][0]["drive_type"], "ssd")
        self.assertEqual(data["devices"][0]["connection"], "sata")

    def test_inspect_json(self) -> None:
        fake_mac = SimpleNamespace(
            to_dict=lambda: {
                "base_device": "/dev/sdb",
                "drive_type": "ssd",
                "connection": "usb",
                "bus_detail": "uas",
                "rotational": False,
                "wwn": "0x5001b44000000001",
                "confidence": "high",
                "is_ssd": True,
                "is_usb": True,
            }
        )
        fake_prof = SimpleNamespace(
            kind="ssd",
            label_pl="SSD na USB",
            label_en="USB SSD",
            bus="USB",
            rotational=False,
            wwn="0x5001b44000000001",
            confidence="high",
        )
        buf = io.StringIO()
        with (
            patch("cli.macacz.inspect_device", return_value=fake_mac),
            patch("cli.detect_device_profile", return_value=fake_prof),
            redirect_stdout(buf),
        ):
            rc = cli.main(["inspect", "/dev/sdb1", "--json"])
        self.assertEqual(rc, 0)
        payload = json.loads(buf.getvalue())
        self.assertEqual(payload["device"], "/dev/sdb1")
        self.assertEqual(payload["macacz"]["connection"], "usb")
        self.assertEqual(payload["profile"]["kind"], "ssd")


if __name__ == "__main__":
    unittest.main()
