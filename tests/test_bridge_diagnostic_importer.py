import importlib.util
from pathlib import Path


MODULE_PATH = (
    Path(__file__).resolve().parents[1]
    / "tools/import_bridge_diagnostic_session.py"
)

spec = importlib.util.spec_from_file_location(
    "bridge_diagnostic_importer",
    MODULE_PATH,
)
importer = importlib.util.module_from_spec(spec)
assert spec.loader is not None
spec.loader.exec_module(importer)


def test_aggregate_preserves_scope_basis_and_note_from_latest_observation():
    observations = [
        {
            "session_id": "session-1",
            "tester_version": "1.0",
            "observed_at_utc": "2026-12-18T03:30:00+00:00",
            "tests": {
                "scsi_inquiry": {
                    "status": "SUPPORTED",
                    "scope": "OLD_SCOPE",
                    "basis": "old basis",
                    "note": "old note",
                }
            },
        },
        {
            "session_id": "session-2",
            "tester_version": "1.0",
            "observed_at_utc": "2026-12-18T03:40:00+00:00",
            "tests": {
                "scsi_inquiry": {
                    "status": "SUPPORTED",
                    "scope": "BRIDGE_AND_ATTACHED_DEVICE",
                    "basis": "sg_inq standard INQUIRY",
                    "note": "latest note",
                }
            },
        },
    ]

    result = importer.aggregate_tests(observations)["scsi_inquiry"]

    assert result["aggregate_status"] == "SUPPORTED"
    assert result["scope"] == "BRIDGE_AND_ATTACHED_DEVICE"
    assert result["basis"] == "sg_inq standard INQUIRY"
    assert result["note"] == "latest note"
    assert result["latest_observed_session_id"] == "session-2"


def test_execution_test_keeps_not_attempted_distinct_from_latest_not_tested():
    observations = [
        {
            "session_id": "session-1",
            "tester_version": "1.0",
            "observed_at_utc": "2026-12-18T03:30:00+00:00",
            "tests": {
                "functional_write_read": {
                    "status": "NOT_TESTED",
                    "scope": "BRIDGE_AND_ATTACHED_DEVICE",
                    "basis": "read-only session",
                }
            },
        },
    ]

    result = importer.aggregate_tests(observations)["functional_write_read"]

    assert result["aggregate_status"] == "NOT_ATTEMPTED"
    assert result["latest_observed_status"] == "NOT_TESTED"
    assert result["scope"] == "BRIDGE_AND_ATTACHED_DEVICE"
    assert result["basis"] == "read-only session"
    assert result["attempted_observation_count"] == 0


def test_aggregate_marks_different_observed_statuses_as_mixed_evidence():
    observations = [
        {
            "session_id": "session-1",
            "observed_at_utc": "2026-12-18T03:30:00+00:00",
            "tests": {"scsi_inquiry": {"status": "SUPPORTED"}},
        },
        {
            "session_id": "session-2",
            "observed_at_utc": "2026-12-18T03:40:00+00:00",
            "tests": {"scsi_inquiry": {"status": "INCONCLUSIVE"}},
        },
    ]

    result = importer.aggregate_tests(observations)["scsi_inquiry"]

    assert result["aggregate_status"] == "MIXED_EVIDENCE"
    assert result["latest_observed_status"] == "INCONCLUSIVE"
