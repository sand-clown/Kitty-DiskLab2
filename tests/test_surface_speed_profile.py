import dataclasses
import unittest
from PySide6.QtWidgets import QApplication

from data_layer.models import ScanSample
from i18n import Translator
from ui.tab_chart import ChartTab, compute_surface_speed_profile


class SurfaceSpeedProfileTests(unittest.TestCase):
    def test_profile_and_over_20pct_degraded_notice(self) -> None:
        # ~15% próbek w strefie szczytowej (~430 MB/s), ~85% w strefie niskiej (~110 MB/s)
        speeds = [430.0] * 3 + [110.0] * 17
        prof = compute_surface_speed_profile(speeds)
        self.assertGreater(prof["high_pct"], 0.0)
        self.assertGreater(prof["low_pct"], 20.0)
        self.assertTrue(prof["degraded_over_20pct"])

        app = QApplication.instance() or QApplication([])
        _ = app
        tr = Translator("pl")
        tab = ChartTab(tr)
        def _make_sample(idx: int, spd: float) -> ScanSample:
            kwargs: dict[str, object] = {}
            for name, fld in ScanSample.__dataclass_fields__.items():
                if name == "index":
                    kwargs[name] = idx
                elif name in ("offset_bytes", "offset", "lba_offset"):
                    kwargs[name] = idx * 65536
                elif name in ("latency_ms", "latency"):
                    kwargs[name] = 1.0
                elif name in ("throughput_mbs", "speed_mbs", "throughput"):
                    kwargs[name] = spd
                elif name == "status":
                    kwargs[name] = "OK"
                elif fld.default is not dataclasses.MISSING:
                    kwargs[name] = fld.default
                elif fld.default_factory is not dataclasses.MISSING:
                    kwargs[name] = fld.default_factory()
                else:
                    kwargs[name] = 0 if fld.type is int else (0.0 if fld.type is float else "")
            return ScanSample(**kwargs)

        samples = [_make_sample(i, v) for i, v in enumerate(speeds)]
        tab.render({"samples": samples, "progress_pct": 100.0, "lang": "pl"})
        txt = tab.lbl_surface_summary.text()
        self.assertIn("Strefy powierzchni:", txt)
        self.assertNotIn("KAT:", txt)
        self.assertNotIn("odświeżenie", txt.lower())

        # Gdy przebieg nie jest sklasyfikowany jako bufor/konstrukcja (np. mieszany/naprzemienny),
        # po zakończeniu skanu pojawia się uwaga o obniżonej wydajności.
        mixed_speeds = [430.0, 110.0, 420.0, 115.0] * 5
        mixed_samples = [_make_sample(i, v) for i, v in enumerate(mixed_speeds)]
        tab.render({"samples": mixed_samples, "progress_pct": 100.0, "lang": "pl"})
        mixed_txt = tab.lbl_surface_summary.text()
        self.assertIn("20%", mixed_txt)
