from data_layer.store import DataStore


def test_snapshot_contains_raw_smart_for_selected_device():
    store = DataStore()
    raw = {
        "model_name": "Test Disk",
        "serial_number": "TEST-001",
        "smartctl": {"version": [7, 4]},
    }

    store.set_raw_smart_result(
        device_path="/dev/sda",
        data=raw,
        returncode=2,
        stderr="test warning",
    )
    store.select_device("/dev/sda")

    snapshot = store.snapshot_for_ui()

    assert snapshot["smart_raw"] == raw
    assert snapshot["smart_raw_returncode"] == 2
    assert snapshot["smart_raw_stderr"] == "test warning"
    assert snapshot["smart"] is not None


def test_snapshot_returns_independent_copy_of_raw_smart():
    store = DataStore()
    raw = {"model_name": "Original Disk"}

    store.set_raw_smart_result(
        device_path="/dev/sda",
        data=raw,
        returncode=0,
    )
    store.select_device("/dev/sda")

    snapshot = store.snapshot_for_ui()
    snapshot["smart_raw"]["model_name"] = "Modified Snapshot"

    next_snapshot = store.snapshot_for_ui()

    assert next_snapshot["smart_raw"]["model_name"] == "Original Disk"


def test_snapshot_does_not_mix_raw_smart_between_devices():
    store = DataStore()

    store.set_raw_smart_result(
        device_path="/dev/sda",
        data={"model_name": "Disk A"},
        returncode=0,
    )
    store.set_raw_smart_result(
        device_path="/dev/sdb",
        data={"model_name": "Disk B"},
        returncode=0,
    )

    store.select_device("/dev/sda")
    assert store.snapshot_for_ui()["smart_raw"]["model_name"] == "Disk A"

    store.select_device("/dev/sdb")
    assert store.snapshot_for_ui()["smart_raw"]["model_name"] == "Disk B"
