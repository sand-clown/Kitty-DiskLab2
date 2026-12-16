import unittest
from data_layer.models import ScanSample, SmartReportData
from core.rwa_adapter import snap_to_rwa, build_rwa_from_scan, _normalize_sample, _normalize_samples
from core.rwa_record import build_rwa, compute_metrics

class TestSampleNormalization(unittest.TestCase):

    def test_scan_sample_object(self):
        s = ScanSample(index=3, lba=1024, latency_ms=2.5, throughput_mbs=150.0, status="OK")
        n = _normalize_sample(s)
        self.assertEqual(n["index"], 3)
        self.assertEqual(n["lba"], 1024)
        self.assertEqual(n["speed_mbs"], 150.0)
        self.assertEqual(n["latency_ms"], 2.5)
        self.assertEqual(n["status"], "OK")

    def test_scan_sample_unc(self):
        s = ScanSample(index=7, lba=9999, latency_ms=500.0, throughput_mbs=0.0, status="UNC")
        n = _normalize_sample(s)
        self.assertEqual(n["status"], "UNC")

    def test_dict_sample_speed_mbs(self):
        s = {"index": 0, "lba": 50, "speed_mbs": 200.0, "latency_ms": 1.0, "status": "ok"}
        n = _normalize_sample(s)
        self.assertEqual(n["speed_mbs"], 200.0)
        self.assertEqual(n["status"], "OK")

    def test_dict_throughput_mbs_alias(self):
        s = {"index": 1, "lba": 60, "throughput_mbs": 100.0, "latency_ms": 3.0, "status": "slow"}
        n = _normalize_sample(s)
        self.assertEqual(n["speed_mbs"], 100.0)
        self.assertEqual(n["status"], "SLOW")

    def test_dict_mb_s_alias(self):
        s = {"index": 2, "lba": 70, "mb_s": 80.0, "latency_ms": 4.0}
        n = _normalize_sample(s)
        self.assertEqual(n["speed_mbs"], 80.0)

    def test_dict_preserves_extra_fields(self):
        s = {"index": 0, "lba": 5, "speed_mbs": 100.0, "latency_ms": 2.0, "status": "OK", "error_log": "x"}
        n = _normalize_sample(s)
        self.assertEqual(n["error_log"], "x")

    def test_dict_state_alias(self):
        s = {"index": 0, "lba": 1, "speed_mbs": 50.0, "latency_ms": 5.0, "state": "unc"}
        n = _normalize_sample(s)
        self.assertEqual(n["status"], "UNC")

    def test_normalize_samples_mixed(self):
        items = [
            ScanSample(index=0, lba=0, latency_ms=1.0, throughput_mbs=100.0, status="OK"),
            {"index": 1, "lba": 100, "speed_mbs": 90.0, "latency_ms": 2.0, "status": "SLOW"},
        ]
        result = _normalize_samples(items)
        self.assertEqual(len(result), 2)
        self.assertEqual(result[0]["speed_mbs"], 100.0)

    def test_non_dict_returns_empty(self):
        self.assertEqual(_normalize_sample("bad"), {})
        self.assertEqual(_normalize_sample(None), {})



class TestMetricsFromCounts(unittest.TestCase):

    def test_no_samples_fallback_to_counts(self):
        meas = {"samples": [], "smart": {}, "errors": []}
        scan = {"counts": {"OK": 40, "SLOW": 5, "UNC": 2}, "samples_total": 47}
        m = compute_metrics(meas, scan)
        self.assertEqual(m["coverage"]["counts"]["OK"], 40)
        self.assertEqual(m["coverage"]["counts"]["SLOW"], 5)
        self.assertEqual(m["coverage"]["counts"]["UNC"], 2)

    def test_no_samples_throughput_from_scan_meta(self):
        meas = {"samples": [], "smart": {}, "errors": []}
        scan = {"counts": {"OK": 10}, "throughput_mbs": {"min": 50.0, "avg": 100.0, "max": 200.0},
                "latency_ms": {"min": 1.0, "avg": 5.0, "max": 10.0}}
        m = compute_metrics(meas, scan)
        self.assertEqual(m["throughput"]["avg_mbs"], 100.0)
        self.assertEqual(m["latency"]["max_ms"], 10.0)

    def test_metrics_from_scan_sample_list(self):
        samples = [
            {"speed_mbs": 200.0, "latency_ms": 1.0, "status": "OK"},
            {"speed_mbs": 150.0, "latency_ms": 2.0, "status": "OK"},
            {"speed_mbs": 0.0, "latency_ms": 500.0, "status": "UNC"},
        ]
        meas = {"samples": samples, "smart": {}, "errors": []}
        m = compute_metrics(meas)
        self.assertEqual(m["throughput"]["min_mbs"], 0.0)
        self.assertEqual(m["coverage"]["counts"]["UNC"], 1)
        self.assertEqual(m["coverage"]["counts"]["OK"], 2)



class TestSmartSources(unittest.TestCase):

    def test_smart_field(self):
        snap = {"device": "/dev/sda", "smart": {"reallocated_sectors": 5}, "samples": []}
        r = snap_to_rwa(snap, run_kat=False)
        self.assertEqual(r["measurements"]["smart"]["reallocated_sectors"], 5)

    def test_smart_highlights_field(self):
        snap = {"device": "/dev/sda", "smart_highlights": {"pending_sectors": 3}, "samples": []}
        r = snap_to_rwa(snap, run_kat=False)
        self.assertEqual(r["measurements"]["smart"]["pending_sectors"], 3)

    def test_smart_report_field_dict(self):
        snap = {"device": "/dev/sda", "smart_report": {"reallocated_sectors": 10}, "samples": []}
        r = snap_to_rwa(snap, run_kat=False)
        self.assertEqual(r["measurements"]["smart"]["reallocated_sectors"], 10)

    def test_smart_report_as_smartreportdata_object(self):
        srd = SmartReportData(device_path="/dev/sdb", model="TestDisk", score=50)
        snap = {"device": "/dev/sdb", "smart_report": srd, "samples": []}
        r = snap_to_rwa(snap, run_kat=False)
        self.assertEqual(r["measurements"]["smart"]["model"], "TestDisk")

    def test_no_smart_gives_empty_dict(self):
        snap = {"device": "/dev/sda", "samples": []}
        r = snap_to_rwa(snap, run_kat=False)
        self.assertIsInstance(r["measurements"]["smart"], dict)



class TestExistingAnalysisPreserved(unittest.TestCase):

    def test_schema_v1_preserves_existing_kat(self):
        rwa = {
            "schema_version": 1,
            "measurements": {"samples": [], "smart": {}, "errors": []},
            "metrics": {},
            "analyses": {"kat": {"classification": "buffer_drop", "confidence": "high"}}
        }
        r = snap_to_rwa(rwa, run_kat=True)
        self.assertEqual(r["analyses"]["kat"]["classification"], "buffer_drop")

    def test_schema_v1_does_not_overwrite_kat(self):
        rwa = {
            "schema_version": 1,
            "measurements": {"samples": [], "smart": {}, "errors": []},
            "metrics": {},
            "analyses": {"kat": {"classification": "media_errors", "confidence": "critical"}}
        }
        r = snap_to_rwa(rwa, run_kat=True)
        self.assertEqual(r["analyses"]["kat"]["classification"], "media_errors")

    def test_legacy_snapshot_preserves_analyses(self):
        snap = {
            "device": "/dev/sda",
            "samples": [],
            "analyses": {"kat": {"classification": "normal", "confidence": "high"}}
        }
        r = snap_to_rwa(snap, run_kat=True)
        self.assertEqual(r["analyses"]["kat"]["classification"], "normal")


class TestOldSnapshotPreservation(unittest.TestCase):

    def test_legacy_snapshot_keeps_device_and_model(self):
        snap = {
            "device": "/dev/sdb",
            "model": "WD10EZEX",
            "serial": "ABC123",
            "drive_type": "hdd",
            "samples": [{"index": 0, "lba": 1, "speed_mbs": 120.0, "latency_ms": 3.0, "status": "OK"}]
        }
        r = snap_to_rwa(snap, run_kat=False)
        self.assertEqual(r["device"]["path"], "/dev/sdb")
        self.assertEqual(r["device"]["model"], "WD10EZEX")
        self.assertEqual(r["device"]["serial"], "ABC123")
        self.assertEqual(len(r["measurements"]["samples"]), 1)

    def test_legacy_snapshot_keeps_extra_scan_fields(self):
        snap = {
            "device": "/dev/sda",
            "block_size": 128,
            "samples_total": 100,
            "counts": {"OK": 90, "SLOW": 10},
            "samples": []
        }
        r = snap_to_rwa(snap, run_kat=False)
        self.assertEqual(r["scan"]["samples_total"], 100)
        self.assertEqual(r["scan"]["counts"]["OK"], 90)

    def test_legacy_errors_preserved(self):
        snap = {
            "device": "/dev/sda",
            "errors": [{"lba": 500, "msg": "UNC"}],
            "samples": []
        }
        r = snap_to_rwa(snap, run_kat=False)
        self.assertEqual(len(r["measurements"]["errors"]), 1)

    def test_none_snapshot_gives_valid_rwa(self):
        r = snap_to_rwa(None, run_kat=False)
        self.assertIn("schema_version", r)
        self.assertIn("measurements", r)
        self.assertIn("metrics", r)



class TestBuildRwaFromScan(unittest.TestCase):

    def test_build_from_scan_samples_list(self):
        samples = [
            ScanSample(index=0, lba=0, latency_ms=1.0, throughput_mbs=100.0, status="OK"),
            ScanSample(index=1, lba=100, latency_ms=50.0, throughput_mbs=10.0, status="SLOW"),
        ]
        r = build_rwa_from_scan(samples, device={"path": "/dev/sda", "model": "Test"})
        self.assertEqual(r["device"]["path"], "/dev/sda")
        self.assertEqual(len(r["measurements"]["samples"]), 2)
        self.assertEqual(r["metrics"]["coverage"]["counts"]["SLOW"], 1)

    def test_build_with_smart_and_errors(self):
        samples = [{"index": 0, "lba": 1, "speed_mbs": 50.0, "latency_ms": 10.0, "status": "OK"}]
        r = build_rwa_from_scan(
            samples,
            smart={"reallocated_sectors": 2},
            errors=[{"lba": 1, "msg": "retry"}]
        )
        self.assertEqual(r["measurements"]["smart"]["reallocated_sectors"], 2)
        self.assertEqual(len(r["measurements"]["errors"]), 1)

    def test_build_with_empty_samples(self):
        r = build_rwa_from_scan([])
        self.assertEqual(len(r["measurements"]["samples"]), 0)




class TestBuildRwaScanMetricsSync(unittest.TestCase):
    """Synchronizacja danych scan i metrics w build_rwa()."""

    def test_scan_sync_from_samples_no_counters(self):
        samples = [
            {"speed_mbs": 200.0, "latency_ms": 1.0, "status": "OK"},
            {"speed_mbs": 150.0, "latency_ms": 2.0, "status": "OK"},
            {"speed_mbs": 0.0, "latency_ms": 500.0, "status": "UNC"},
        ]
        r = build_rwa(
            measurements={"samples": samples, "errors": []},
            scan={"mode": "read", "block_size_bytes": 4096, "device_bytes": 1048576},
        )
        self.assertEqual(r["scan"]["samples_total"], 3)
        self.assertEqual(r["scan"]["counts"]["OK"], 2)
        self.assertEqual(r["scan"]["counts"]["UNC"], 1)
        self.assertEqual(r["scan"]["scanned_bytes"], 3 * 4096)

    def test_scan_sync_from_counters_no_samples(self):
        r = build_rwa(
            measurements={"samples": [], "errors": []},
            scan={
                "mode": "read",
                "block_size_bytes": 4096,
                "device_bytes": 1048576,
                "counts": {"OK": 40, "SLOW": 5, "UNC": 2},
                "samples_total": 47,
            },
        )
        self.assertEqual(r["scan"]["samples_total"], 47)
        self.assertEqual(r["scan"]["counts"]["OK"], 40)
        self.assertEqual(r["scan"]["counts"]["SLOW"], 5)
        self.assertEqual(r["scan"]["counts"]["UNC"], 2)
        self.assertEqual(r["scan"]["scanned_bytes"], 47 * 4096)

    def test_scan_sync_throughput_latency_from_scan(self):
        r = build_rwa(
            measurements={"samples": [], "errors": []},
            scan={
                "counts": {"OK": 10},
                "throughput_mbs": {"min": 50.0, "avg": 100.0, "max": 200.0},
                "latency_ms": {"min": 1.0, "avg": 5.0, "max": 10.0},
            },
        )
        self.assertEqual(r["scan"]["throughput_mbs"]["min"], 50.0)
        self.assertEqual(r["scan"]["throughput_mbs"]["avg"], 100.0)
        self.assertEqual(r["scan"]["throughput_mbs"]["max"], 200.0)
        self.assertEqual(r["scan"]["latency_ms"]["min"], 1.0)
        self.assertEqual(r["scan"]["latency_ms"]["avg"], 5.0)
        self.assertEqual(r["scan"]["latency_ms"]["max"], 10.0)

    def test_scan_metrics_consistency(self):
        samples = [
            {"speed_mbs": 100.0, "latency_ms": 2.0, "status": "OK"},
            {"speed_mbs": 200.0, "latency_ms": 1.0, "status": "SLOW"},
        ]
        r = build_rwa(
            measurements={"samples": samples, "errors": []},
            scan={"mode": "read", "block_size_bytes": 4096, "device_bytes": 8192},
        )
        s = r["scan"]
        m = r["metrics"]
        self.assertEqual(s["samples_total"], m["coverage"]["samples_total"])
        self.assertEqual(s["scanned_bytes"], m["coverage"]["scanned_bytes"])
        self.assertEqual(s["counts"]["OK"], m["coverage"]["counts"]["OK"])
        self.assertEqual(s["counts"]["SLOW"], m["coverage"]["counts"]["SLOW"])
        self.assertEqual(s["throughput_mbs"]["min"], m["throughput"]["min_mbs"])
        self.assertEqual(s["throughput_mbs"]["avg"], m["throughput"]["avg_mbs"])
        self.assertEqual(s["throughput_mbs"]["max"], m["throughput"]["max_mbs"])
        self.assertEqual(s["latency_ms"]["min"], m["latency"]["min_ms"])
        self.assertEqual(s["latency_ms"]["avg"], m["latency"]["avg_ms"])
        self.assertEqual(s["latency_ms"]["max"], m["latency"]["max_ms"])

    def test_scan_non_stat_fields_preserved(self):
        r = build_rwa(
            measurements={"samples": [], "errors": []},
            scan={
                "mode": "verify",
                "block_size_bytes": 4096,
                "duration_seconds": 12.5,
                "device_bytes": 1048576,
                "counts": {"OK": 5},
            },
        )
        self.assertEqual(r["scan"]["mode"], "verify")
        self.assertEqual(r["scan"]["block_size_bytes"], 4096)
        self.assertEqual(r["scan"]["duration_seconds"], 12.5)
        self.assertEqual(r["scan"]["device_bytes"], 1048576)



class TestSmartDataSources(unittest.TestCase):
    """Testy rozszerzonej obslugi zrodel SMART: smart_data, smart_summary."""

    def test_smart_data_as_dict(self):
        snap = {"device": "/dev/sda", "smart_data": {"reallocated_sectors": 7}, "samples": []}
        r = snap_to_rwa(snap, run_kat=False)
        self.assertEqual(r["measurements"]["smart"]["reallocated_sectors"], 7)

    def test_smart_summary_as_dict(self):
        snap = {"device": "/dev/sda", "smart_summary": {"pending_sectors": 4}, "samples": []}
        r = snap_to_rwa(snap, run_kat=False)
        self.assertEqual(r["measurements"]["smart"]["pending_sectors"], 4)

    def test_smart_data_as_object(self):
        srd = SmartReportData(device_path="/dev/sdc", model="DataDisk", score=80)
        snap = {"device": "/dev/sdc", "smart_data": srd, "samples": []}
        r = snap_to_rwa(snap, run_kat=False)
        self.assertEqual(r["measurements"]["smart"]["model"], "DataDisk")

    def test_smart_summary_as_object(self):
        srd = SmartReportData(device_path="/dev/sdd", model="SummaryDisk", score=60)
        snap = {"device": "/dev/sdd", "smart_summary": srd, "samples": []}
        r = snap_to_rwa(snap, run_kat=False)
        self.assertEqual(r["measurements"]["smart"]["model"], "SummaryDisk")

    def test_priority_highlights_before_all(self):
        """smart_highlights ma najwyzsze pierwszenstwo."""
        snap = {
            "device": "/dev/sda",
            "smart_highlights": {"pending_sectors": 3},
            "smart": {"reallocated_sectors": 5},
            "smart_report": {"temperature": 40},
            "smart_data": {"current_sector": 1},
            "smart_summary": {"summary_field": "x"},
            "samples": [],
        }
        r = snap_to_rwa(snap, run_kat=False)
        self.assertEqual(r["measurements"]["smart"]["pending_sectors"], 3)
        self.assertNotIn("reallocated_sectors", r["measurements"]["smart"])

    def test_priority_smart_before_smart_data(self):
        """smart ma pierwszenstwo nad smart_data i smart_summary."""
        snap = {
            "device": "/dev/sda",
            "smart": {"reallocated_sectors": 5},
            "smart_data": {"current_sector": 1},
            "smart_summary": {"summary_field": "x"},
            "samples": [],
        }
        r = snap_to_rwa(snap, run_kat=False)
        self.assertEqual(r["measurements"]["smart"]["reallocated_sectors"], 5)
        self.assertNotIn("current_sector", r["measurements"]["smart"])

    def test_priority_smart_data_before_smart_summary(self):
        """smart_data ma pierwszenstwo nad smart_summary."""
        snap = {
            "device": "/dev/sda",
            "smart_data": {"current_sector": 1},
            "smart_summary": {"summary_field": "x"},
            "samples": [],
        }
        r = snap_to_rwa(snap, run_kat=False)
        self.assertEqual(r["measurements"]["smart"]["current_sector"], 1)
        self.assertNotIn("summary_field", r["measurements"]["smart"])



class TestSmartObjectConversion(unittest.TestCase):
    """Testy bezpieczniejszej konwersji obiektow SMART (KDL2-RWA-003)."""

    def test_to_dict_returns_empty_dict_falls_through(self):
        """to_dict() zwraca {} - adapter przechodzi do nastepnego zrodla."""
        class EmptyObj:
            def to_dict(self):
                return {}
        obj = EmptyObj()
        snap = {
            "device": "/dev/sda",
            "smart_data": obj,
            "smart_summary": {"summary_val": 42},
            "samples": [],
        }
        r = snap_to_rwa(snap, run_kat=False)
        self.assertEqual(r["measurements"]["smart"]["summary_val"], 42)

    def test_to_dict_returns_none_falls_through(self):
        """to_dict() zwraca None - adapter przechodzi do nastepnego zrodla."""
        class NoneObj:
            def to_dict(self):
                return None
        obj = NoneObj()
        snap = {
            "device": "/dev/sda",
            "smart_data": obj,
            "smart_summary": {"fallback_key": "ok"},
            "samples": [],
        }
        r = snap_to_rwa(snap, run_kat=False)
        self.assertEqual(r["measurements"]["smart"]["fallback_key"], "ok")

    def test_to_dict_returns_list_falls_through(self):
        """to_dict() zwraca liste - adapter przechodzi do nastepnego zrodla."""
        class ListObj:
            def to_dict(self):
                return [1, 2, 3]
        obj = ListObj()
        snap = {
            "device": "/dev/sda",
            "smart_data": obj,
            "smart_summary": {"from_summary": True},
            "samples": [],
        }
        r = snap_to_rwa(snap, run_kat=False)
        self.assertEqual(r["measurements"]["smart"]["from_summary"], True)

    def test_to_dict_raises_exception_falls_through(self):
        """to_dict() zgłasza wyjatek - adapter nie przerywa i przechodzi dalej."""
        class BadObj:
            def to_dict(self):
                raise RuntimeError("boom")
        obj = BadObj()
        snap = {
            "device": "/dev/sda",
            "smart_data": obj,
            "smart_summary": {"recovered": "yes"},
            "samples": [],
        }
        r = snap_to_rwa(snap, run_kat=False)
        self.assertEqual(r["measurements"]["smart"]["recovered"], "yes")

    def test_to_dict_returns_valid_dict_is_used(self):
        """Poprawny wynik to_dict() zostaje wykorzystany."""
        class GoodObj:
            def to_dict(self):
                return {"temp": 35, "health": "good"}
        obj = GoodObj()
        snap = {
            "device": "/dev/sda",
            "smart_data": obj,
            "smart_summary": {"unused": 1},
            "samples": [],
        }
        r = snap_to_rwa(snap, run_kat=False)
        self.assertEqual(r["measurements"]["smart"]["temp"], 35)
        self.assertEqual(r["measurements"]["smart"]["health"], "good")

    def test_empty_dict_attr_falls_through(self):
        """Pusty __dict__ nie blokuje kolejnego zrodla."""
        class EmptyDictObj:
            pass
        obj = EmptyDictObj()
        snap = {
            "device": "/dev/sda",
            "smart_data": obj,
            "smart_summary": {"last_resort": "data"},
            "samples": [],
        }
        r = snap_to_rwa(snap, run_kat=False)
        self.assertEqual(r["measurements"]["smart"]["last_resort"], "data")



class TestBuildRwaMeasurementsTypeValidation(unittest.TestCase):
    """Type validation for measurements in build_rwa() (KDL2-RWA-004)."""

    def test_valid_samples_list_preserved(self):
        samples = [{'index': 0, 'speed_mbs': 100.0, 'latency_ms': 1.0, 'status': 'OK'}]
        r = build_rwa(measurements={'samples': samples, 'smart': {'temp': 35}, 'errors': [{'msg': 'x'}]})
        self.assertIsInstance(r['measurements']['samples'], list)
        self.assertEqual(len(r['measurements']['samples']), 1)
        self.assertEqual(r['measurements']['samples'][0]['speed_mbs'], 100.0)

    def test_valid_smart_dict_preserved(self):
        smart = {'reallocated_sectors': 5, 'temperature': 40}
        r = build_rwa(measurements={'samples': [], 'smart': smart, 'errors': []})
        self.assertIsInstance(r['measurements']['smart'], dict)
        self.assertEqual(r['measurements']['smart']['reallocated_sectors'], 5)

    def test_valid_errors_list_preserved(self):
        errors = [{'lba': 100, 'msg': 'UNC'}]
        r = build_rwa(measurements={'samples': [], 'smart': {}, 'errors': errors})
        self.assertIsInstance(r['measurements']['errors'], list)
        self.assertEqual(len(r['measurements']['errors']), 1)

    def test_samples_as_string_gives_empty_list(self):
        r = build_rwa(measurements={'samples': 'not_a_list', 'smart': {}, 'errors': []})
        self.assertIsInstance(r['measurements']['samples'], list)
        self.assertEqual(r['measurements']['samples'], [])

    def test_samples_as_dict_gives_empty_list(self):
        r = build_rwa(measurements={'samples': {'key': 'value'}, 'smart': {}, 'errors': []})
        self.assertIsInstance(r['measurements']['samples'], list)
        self.assertEqual(r['measurements']['samples'], [])

    def test_smart_as_list_gives_empty_dict(self):
        r = build_rwa(measurements={'samples': [], 'smart': [1, 2, 3], 'errors': []})
        self.assertIsInstance(r['measurements']['smart'], dict)
        self.assertEqual(r['measurements']['smart'], {})

    def test_smart_as_string_gives_empty_dict(self):
        r = build_rwa(measurements={'samples': [], 'smart': 'bad', 'errors': []})
        self.assertIsInstance(r['measurements']['smart'], dict)
        self.assertEqual(r['measurements']['smart'], {})

    def test_errors_as_string_gives_empty_list(self):
        r = build_rwa(measurements={'samples': [], 'smart': {}, 'errors': 'not_a_list'})
        self.assertIsInstance(r['measurements']['errors'], list)
        self.assertEqual(r['measurements']['errors'], [])

    def test_errors_as_dict_gives_empty_list(self):
        r = build_rwa(measurements={'samples': [], 'smart': {}, 'errors': {'k': 'v'}})
        self.assertIsInstance(r['measurements']['errors'], list)
        self.assertEqual(r['measurements']['errors'], [])

    def test_all_invalid_types_no_exception_valid_rwa(self):
        r = build_rwa(measurements={'samples': 'bad', 'smart': [1], 'errors': 42})
        self.assertIsInstance(r['measurements']['samples'], list)
        self.assertEqual(r['measurements']['samples'], [])
        self.assertIsInstance(r['measurements']['smart'], dict)
        self.assertEqual(r['measurements']['smart'], {})
        self.assertIsInstance(r['measurements']['errors'], list)
        self.assertEqual(r['measurements']['errors'], [])
        self.assertIn('schema_version', r)
        self.assertIn('metrics', r)
        self.assertIn('device', r)
        self.assertIn('scan', r)



class TestBuildRwaMeasurementsIsolation(unittest.TestCase):
    """Measurements containers are shallow-copied (KDL2-RWA-007)."""

    def test_samples_clear_does_not_affect_rwa(self):
        samples = [{"index": 0, "speed_mbs": 50.0}]
        r = build_rwa(measurements={"samples": samples, "smart": {}, "errors": []})
        samples.clear()
        self.assertEqual(len(r["measurements"]["samples"]), 1)

    def test_errors_clear_does_not_affect_rwa(self):
        errors = [{"msg": "test"}]
        r = build_rwa(measurements={"samples": [], "smart": {}, "errors": errors})
        errors.clear()
        self.assertEqual(len(r["measurements"]["errors"]), 1)

    def test_smart_key_change_does_not_affect_rwa(self):
        smart = {"temp": 35}
        r = build_rwa(measurements={"samples": [], "smart": smart, "errors": []})
        smart["temp"] = 99
        smart["new_key"] = 1
        self.assertEqual(r["measurements"]["smart"]["temp"], 35)
        self.assertNotIn("new_key", r["measurements"]["smart"])

    def test_smart_key_removal_does_not_affect_rwa(self):
        smart = {"temp": 35, "sector": 0}
        r = build_rwa(measurements={"samples": [], "smart": smart, "errors": []})
        del smart["temp"]
        self.assertIn("temp", r["measurements"]["smart"])
        self.assertEqual(r["measurements"]["smart"]["temp"], 35)

    def test_samples_append_does_not_affect_rwa(self):
        samples = [{"index": 0, "speed_mbs": 10.0}]
        r = build_rwa(measurements={"samples": samples, "smart": {}, "errors": []})
        samples.append({"index": 1, "speed_mbs": 20.0})
        self.assertEqual(len(r["measurements"]["samples"]), 1)
        self.assertEqual(r["measurements"]["samples"][0]["speed_mbs"], 10.0)

    def test_errors_append_does_not_affect_rwa(self):
        errors = [{"msg": "first"}]
        r = build_rwa(measurements={"samples": [], "smart": {}, "errors": errors})
        errors.append({"msg": "second"})
        self.assertEqual(len(r["measurements"]["errors"]), 1)
        self.assertEqual(r["measurements"]["errors"][0]["msg"], "first")

    def test_smart_new_key_does_not_affect_rwa(self):
        smart = {"temp": 40}
        r = build_rwa(measurements={"samples": [], "smart": smart, "errors": []})
        smart["humidity"] = 80
        self.assertNotIn("humidity", r["measurements"]["smart"])
        self.assertEqual(r["measurements"]["smart"]["temp"], 40)


if __name__ == "__main__":
    unittest.main()


class TestDataStoreSnapshotCompatibility(unittest.TestCase):

    def test_datastore_snapshot_with_nested_smart_attributes(self):
        import json
        from data_layer.models import DiskTileData, SmartAttributeRow

        smart = SmartReportData(
            device_path="/dev/sdb",
            model="Hitachi Test",
            serial="TEST123",
            protocol="USB",
            status="HEALTHY",
            score=95,
            attributes=[
                SmartAttributeRow(
                    key="05",
                    name="Reallocated sectors",
                    value="0",
                    normalized="100",
                    flag="OK",
                    description="No reallocated sectors",
                )
            ],
        )

        snap = {
            "selected_device": "/dev/sdb",
            "disks": [
                DiskTileData(
                    path="/dev/sda",
                    model="Other disk",
                    bus="SATA",
                    size_gb=500.0,
                ),
                DiskTileData(
                    path="/dev/sdb",
                    model="Hitachi Test",
                    bus="USB",
                    size_gb=500.0,
                ),
            ],
            "smart": smart,
            "samples": [
                ScanSample(
                    index=0, lba=100, latency_ms=3.0,
                    throughput_mbs=120.0, status="OK"
                ),
                ScanSample(
                    index=1, lba=200, latency_ms=5.0,
                    throughput_mbs=100.0, status="SLOW"
                ),
            ],
            "scan_duration_sec": 12.5,
            "block_size": 1048576,
            "profile_label": "SSD · USB",
            "random_sample_count": 2,
        }

        rwa = snap_to_rwa(snap, run_kat=False)

        self.assertEqual(rwa["device"]["path"], "/dev/sdb")
        self.assertEqual(rwa["device"]["model"], "Hitachi Test")
        self.assertEqual(rwa["device"]["connection"], "usb")
        self.assertEqual(rwa["device"]["profile"], "SSD · USB")
        self.assertEqual(rwa["scan"]["duration_seconds"], 12.5)
        self.assertEqual(rwa["scan"]["block_size_bytes"], 1048576)
        self.assertEqual(rwa["scan"]["samples_total"], 2)

        attributes = rwa["measurements"]["smart"]["attributes"]
        self.assertIsInstance(attributes[0], dict)
        self.assertEqual(attributes[0]["key"], "05")

        # Cały rekord musi nadawać się do serializacji JSON.
        json.dumps(rwa)
