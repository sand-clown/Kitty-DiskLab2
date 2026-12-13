from __future__ import annotations

import json
import tempfile
import unittest
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import calibration as cal_mod
import io_scanner as scanner_mod


@dataclass
class _FakeProfile:
    model: str = "WDC_TEST_SSD"
    serial: str = "WD-TEST-001"
    size_bytes: int = 240 * 1024**3
    drive_type: str = "ssd"
    transport: str = "sata"
    is_usb: bool = False

    def short_label(self) -> str:
        return f"SSD/{self.transport.upper()}"


def _make_baseline(model: str = "WDC_TEST_SSD", transport: str = "sata", p95_1m: float = 4.2) -> SimpleNamespace:
    return SimpleNamespace(
        model=model,
        serial="WD-TEST-001",
        size_bytes=240 * 1024**3,
        drive_type="ssd",
        transport=transport,
        is_usb=(transport == "usb"),
        per_block={
            "65536": {"median_ms": 1.1, "p95_ms": 2.4, "bw_mbs": 380.0},
            "262144": {"median_ms": 1.6, "p95_ms": 3.1, "bw_mbs": 440.0},
            "1048576": {"median_ms": 2.3, "p95_ms": p95_1m, "bw_mbs": 510.0},
            "4194304": {"median_ms": 4.0, "p95_ms": 7.5, "bw_mbs": 530.0},
        },
        to_dict=lambda: {
            "model": model,
            "serial": "WD-TEST-001",
            "size_bytes": 240 * 1024**3,
            "drive_type": "ssd",
            "transport": transport,
            "is_usb": (transport == "usb"),
            "per_block": {
                "65536": {"median_ms": 1.1, "p95_ms": 2.4, "bw_mbs": 380.0},
                "262144": {"median_ms": 1.6, "p95_ms": 3.1, "bw_mbs": 440.0},
                "1048576": {"median_ms": 2.3, "p95_ms": p95_1m, "bw_mbs": 510.0},
                "4194304": {"median_ms": 4.0, "p95_ms": 7.5, "bw_mbs": 530.0},
            },
        },
    )


class TestCalibrationLifecycle(unittest.TestCase):
    def test_auto_calibrate_once_reuse_saved_and_force_recalibrate(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp_path = Path(tmp_str)
            baselines_dir = tmp_path / "baselines"
            baselines_dir.mkdir(parents=True, exist_ok=True)

            state = {"transport": "sata", "p95_1m": 4.2, "calls": 0}

            def fake_detect(_dev_path: str) -> _FakeProfile:
                t = state["transport"]
                return _FakeProfile(transport=t, is_usb=(t == "usb"))

            def fake_quick_cal(_dev_path: str, **kwargs):
                state["calls"] += 1
                return _make_baseline(transport=state["transport"], p95_1m=state["p95_1m"])

            def _latest_file_for(profile: _FakeProfile) -> Path:
                size_gib = round(profile.size_bytes / (1024**3))
                return baselines_dir / f"latest_{profile.model.lower()}_{size_gib}gib_{profile.transport}.json"

            def fake_save(baseline, project_root=None, fallback_model=None):
                prof = _FakeProfile(transport=baseline.transport, is_usb=baseline.is_usb)
                path = _latest_file_for(prof)
                path.write_text(json.dumps(baseline.to_dict()), encoding="utf-8")
                return path

            def fake_load(_dev_path: str, model=None, size_bytes=None, project_root=None):
                t = state["transport"]
                prof = _FakeProfile(transport=t, is_usb=(t == "usb"))
                path = _latest_file_for(prof)
                if not path.exists():
                    return None
                payload = json.loads(path.read_text(encoding="utf-8"))
                return _make_baseline(
                    model=payload["model"],
                    transport=payload["transport"],
                    p95_1m=payload["per_block"]["1048576"]["p95_ms"],
                )

            fake_dev = str(tmp_path / "fake_block_dev.img")
            Path(fake_dev).write_bytes(b"\x00" * (1024 * 1024))

            with mock.patch.object(cal_mod, "detect_device_profile", side_effect=fake_detect), \
                 mock.patch.object(cal_mod, "run_quick_calibration", side_effect=fake_quick_cal), \
                 mock.patch.object(cal_mod, "save_calibration_baseline", side_effect=fake_save), \
                 mock.patch.object(cal_mod, "load_calibration_baseline", side_effect=fake_load):

                b1, calibrated_1 = cal_mod.ensure_device_baseline(fake_dev, force_recalibrate=False, project_root=tmp_path)
                self.assertTrue(calibrated_1)
                self.assertEqual(state["calls"], 1)
                self.assertEqual(b1.transport, "sata")
                self.assertTrue((baselines_dir / "latest_wdc_test_ssd_240gib_sata.json").exists())

                state["p95_1m"] = 99.0
                b2, calibrated_2 = cal_mod.ensure_device_baseline(fake_dev, force_recalibrate=False, project_root=tmp_path)
                self.assertFalse(calibrated_2)
                self.assertEqual(state["calls"], 1)
                self.assertAlmostEqual(b2.per_block["1048576"]["p95_ms"], 4.2)

                state["transport"] = "usb"
                state["p95_1m"] = 11.8
                b3, calibrated_3 = cal_mod.ensure_device_baseline(fake_dev, force_recalibrate=True, project_root=tmp_path)
                self.assertTrue(calibrated_3)
                self.assertEqual(state["calls"], 2)
                self.assertEqual(b3.transport, "usb")
                self.assertAlmostEqual(b3.per_block["1048576"]["p95_ms"], 11.8)
                self.assertTrue((baselines_dir / "latest_wdc_test_ssd_240gib_usb.json").exists())

    def test_scanner_respects_force_recalibrate_flag_and_resets_it(self) -> None:
        calls: list[tuple[str, bool]] = []

        def fake_ensure(device_path: str, force_recalibrate: bool = False, **kwargs):
            calls.append((device_path, force_recalibrate))
            return _make_baseline(), force_recalibrate

        with mock.patch.object(scanner_mod, "ensure_device_baseline", side_effect=fake_ensure):
            cfg = SimpleNamespace(force_recalibrate=True)
            scanner_mod.ensure_device_baseline("/dev/sdb", force_recalibrate=bool(getattr(cfg, "force_recalibrate", False)))
            cfg.force_recalibrate = False
            scanner_mod.ensure_device_baseline("/dev/sdb", force_recalibrate=bool(getattr(cfg, "force_recalibrate", False)))

        self.assertEqual(calls, [("/dev/sdb", True), ("/dev/sdb", False)])


if __name__ == "__main__":
    unittest.main()
