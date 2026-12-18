from copy import deepcopy

from data_layer.models import DiskTileData, ScanSample
from data_layer.store import DataStore
from core.rwa_adapter import snap_to_rwa_v2
from core.rwa_v2 import validate_rwa_v2


def make_store_snapshot():
    store = DataStore()
    store.set_disks([
        DiskTileData(
            path="/dev/sda",
            model="Example Disk",
            bus="USB",
            size_gb=500,
        )
    ])
    store.set_raw_smart_result(
        device_path="/dev/sda",
        data={
            "model_name": "Example Disk",
            "serial_number": "EXAMPLE-001",
            "firmware_version": "1.0",
            "smartctl": {"version": [7, 4]},
        },
        returncode=0,
        stderr="",
    )
    store.select_device("/dev/sda")
    store.set_active_block_size(1048576)
    store.append_scan_batch(
        [
            ScanSample(
                index=0,
                lba=100,
                latency_ms=1.25,
                throughput_mbs=250.0,
                status="OK",
            ),
            ScanSample(
                index=1,
                lba=200,
                latency_ms=15.0,
                throughput_mbs=0.0,
                status="SLOW",
            ),
        ],
        progress_pct=100,
        eta_text="00:00",
        running=False,
    )
    return store.snapshot_for_ui()


def test_snapshot_adapter_builds_valid_rwa_v2():
    snapshot = make_store_snapshot()

    rwa = snap_to_rwa_v2(snapshot)

    assert rwa["schema_version"] == 2
    assert validate_rwa_v2(rwa) == []
    assert rwa["device"]["path"] == "/dev/sda"
    assert rwa["device"]["model"] == "Example Disk"
    assert rwa["device"]["connection"] == "usb"
    assert rwa["scan"]["mode"] == "sequential"
    assert rwa["scan"]["block_size_bytes"] == 1048576


def test_adapter_preserves_raw_and_parsed_smart_separately():
    rwa = snap_to_rwa_v2(make_store_snapshot())
    smart = rwa["measurements"]["smart"]

    assert smart["status"] == "captured"
    assert smart["source"] == "smartctl"
    assert smart["raw"]["smartctl"]["version"] == [7, 4]
    assert smart["parsed"]["model"] == "Example Disk"
    assert smart["capture"]["returncode"] == 0


def test_adapter_does_not_invent_sample_range():
    rwa = snap_to_rwa_v2(make_store_snapshot())
    samples = rwa["measurements"]["samples"]

    assert len(samples) == 2
    assert samples[0]["lba_start"] == 100
    assert samples[0]["throughput_mbs"] == 250.0
    assert samples[0]["lba_count"] is None
    assert samples[0]["length_bytes"] is None
    assert samples[0]["offset_bytes"] is None


def test_adapter_does_not_infer_device_geometry_from_tile_size():
    rwa = snap_to_rwa_v2(make_store_snapshot())
    geometry = rwa["spatial"]["device_geometry"]

    assert geometry["capacity_bytes"] is None
    assert geometry["logical_sector_size"] is None
    assert geometry["physical_sector_size"] is None
    assert geometry["total_lba_count"] is None


def test_adapter_marks_uncollected_visual_data_explicitly():
    rwa = snap_to_rwa_v2(make_store_snapshot())

    assert rwa["measurements"]["visual"]["status"] == "not_collected"
    assert rwa["measurements"]["visual"]["buckets"] is None
    assert (
        rwa["measurements"]["data_quality"]["visual"]["availability"]
        == "not_collected"
    )


def test_adapter_does_not_mutate_snapshot():
    snapshot = make_store_snapshot()
    before = deepcopy(snapshot)

    snap_to_rwa_v2(snapshot)

    assert snapshot == before


def test_adapter_accepts_empty_snapshot_as_valid_unknown_record():
    rwa = snap_to_rwa_v2(None)

    assert validate_rwa_v2(rwa) == []
    assert rwa["measurements"]["samples"] == []
    assert rwa["measurements"]["smart"]["status"] == "not_available"
    assert rwa["spatial"]["localization"] == "unknown"



def test_adapter_calculates_v2_metrics_from_samples():
    rwa = snap_to_rwa_v2(make_store_snapshot())
    metrics = rwa["metrics"]

    assert metrics["version"] == 2
    assert metrics["calculator"] == "rwa_metrics_v2"
    assert metrics["status"] == "computed"
    assert metrics["throughput"]["avg_mbs"] == 125.0
    assert metrics["latency"]["avg_ms"] == 8.125
    assert metrics["coverage"]["counts"]["OK"] == 1
    assert metrics["coverage"]["counts"]["SLOW"] == 1


def test_adapter_does_not_invent_scan_coverage():
    rwa = snap_to_rwa_v2(make_store_snapshot())
    coverage = rwa["metrics"]["coverage"]

    assert coverage["scanned_bytes"] is None
    assert coverage["coverage_ratio"] is None
    assert coverage["device_bytes"] is None


def test_adapter_without_samples_keeps_metrics_not_computed():
    rwa = snap_to_rwa_v2({})

    assert rwa["metrics"]["status"] == "not_computed"
    assert rwa["metrics"]["throughput"]["avg_mbs"] is None
    assert rwa["metrics"]["latency"]["avg_ms"] is None
    assert rwa["metrics"]["coverage"]["samples_total"] is None



def test_adapter_runs_kat_v2_by_default():
    rwa = snap_to_rwa_v2(make_store_snapshot())

    kat = rwa["analyses"]["kat"]

    assert kat["analyzer"] == "kat_analyzer_v2"
    assert kat["input_schema_version"] == 2
    assert kat["status"] == "completed"
    assert validate_rwa_v2(rwa) == []


def test_adapter_can_disable_kat_v2_explicitly():
    rwa = snap_to_rwa_v2(make_store_snapshot(), run_kat=False)

    assert "kat" not in rwa["analyses"]
    assert validate_rwa_v2(rwa) == []
