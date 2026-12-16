"""Testy integracji KAT z RWA — KDL2-RWA-008."""
import unittest
from core.rwa_adapter import snap_to_rwa, analyze_kat
from core.rwa_record import RWA_SCHEMA_VERSION

def _make_legacy_snap(**overrides):
    """Buduje minimalny legacy snapshot."""
    snap = {
        "model": "TESTDISK123",
        "serial": "SN-001",
        "samples": [],
        "errors": [],
        "scan_mode": "sequential",
    }
    snap.update(overrides)
    return snap


def _make_schema_v1_snap(**overrides):
    """Buduje minimalny snapshot Schema v1."""
    snap = {
        "schema_version": 1,
        "device": {"model": "TESTDISK", "connection": "sata"},
        "measurements": {"samples": [], "smart": {}, "errors": []},
        "metrics": {},
        "analyses": {},
        "scan": {"mode": "sequential"},
    }
    snap.update(overrides)
    return snap


class TestKatRwaIntegration(unittest.TestCase):
    """Testy integracyjne snap_to_rwa z run_kat."""

    def test_run_kat_true_creates_kat_analysis(self):
        """Przypadek 1: run_kat=True tworzy analyses.kat."""
        snap = _make_legacy_snap()
        result = snap_to_rwa(snap, run_kat=True)
        self.assertIsInstance(result, dict)
        self.assertIn("analyses", result)
        self.assertIn("kat", result["analyses"])
        self.assertIsInstance(result["analyses"]["kat"], dict)

    def test_run_kat_false_no_kat_analysis(self):
        """Przypadek 2: run_kat=False nie tworzy analyses.kat."""
        snap = _make_legacy_snap()
        result = snap_to_rwa(snap, run_kat=False)
        self.assertIsInstance(result, dict)
        self.assertNotIn("kat", result.get("analyses", {}))

    def test_existing_kat_analysis_preserved(self):
        """Przypadek 3: istniejacy analyses.kat jest zachowany."""
        snap = _make_schema_v1_snap()
        snap["analyses"] = {"kat": {"status": "CUSTOM", "classification": "manual"}}
        result = snap_to_rwa(snap, run_kat=True)
        self.assertIn("kat", result["analyses"])
        self.assertEqual(result["analyses"]["kat"]["classification"], "manual")

    def test_invalid_input_no_uncontrolled_exception(self):
        """Przypadek 4: brak lub nieprawidlowe dane - kontrolowany wynik."""
        for bad_input in [None, {}, {"model": "X"}, {"schema_version": 1}]:
            try:
                result = snap_to_rwa(bad_input, run_kat=True)
                self.assertIsNotNone(result)
                self.assertIsInstance(result, dict)
            except Exception as exc:
                self.fail(f"Unhandled exception for {bad_input!r}: {exc}")

    def test_kat_result_matches_rwa_contract(self):
        """Przypadek 5: wynik KAT ma strukture zgodna z kontraktem."""
        snap = _make_legacy_snap()
        result = snap_to_rwa(snap, run_kat=True)
        kat = result["analyses"]["kat"]
        self.assertIsInstance(kat, dict)
        required = {"module", "version", "status", "classification",
                    "confidence", "severity", "evidence", "limitations"}
        self.assertTrue(required.issubset(kat.keys()),
                        f"Brak kluczy: {required - set(kat.keys())}")
        self.assertIsInstance(kat["evidence"], dict)
        self.assertIsInstance(kat["limitations"], list)

    def test_multiple_calls_no_unintended_overwrite(self):
        """Przypadek 6: wielokrotne wywolanie adaptera nie nadpisuje innych analiz."""
        snap = _make_schema_v1_snap()
        snap["analyses"] = {"custom": {"note": "keep"}}
        r2 = snap_to_rwa(snap, run_kat=True)
        self.assertIn("custom", r2["analyses"])
        self.assertEqual(r2["analyses"]["custom"]["note"], "keep")
        self.assertIn("kat", r2["analyses"])


if __name__ == "__main__":
    unittest.main()
