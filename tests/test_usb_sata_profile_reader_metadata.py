from types import SimpleNamespace

from core.bridge_profile_service import BridgeProfileResolution
from core.usb_sata_profile_reader import DeviceCombination


def _combination_with_historical_attempt():
    refs = [
        {
            "session_id": "functional-session",
            "status": "ACCEPTED",
            "attempted": True,
            "tester_version": "0.2.1",
        },
        {
            "session_id": "readonly-session",
            "status": "NOT_TESTED",
            "attempted": False,
            "tester_version": "0.2.2",
        },
    ]

    observations = [
        {
            "session_id": "functional-session",
            "device_fingerprint": "team-ssd-fingerprint",
            "tester_version": "0.2.1",
            "interpretation_rules_version": "1.0",
            "tests": {
                "ata_dsm_trim_execution": {
                    "status": "ACCEPTED",
                    "scope": "BRIDGE_AND_ATTACHED_DEVICE",
                    "basis": "ATA DSM TRIM command acceptance plus pre/post logical readback",
                    "note": "Historyczna próba funkcjonalna została zaakceptowana.",
                }
            },
        },
        {
            "session_id": "readonly-session",
            "device_fingerprint": "team-ssd-fingerprint",
            "tester_version": "0.2.2",
            "interpretation_rules_version": "1.0",
            "tests": {
                "ata_dsm_trim_execution": {
                    "status": "NOT_TESTED",
                    "scope": "BRIDGE_AND_ATTACHED_DEVICE",
                    "basis": "not run by read-only build",
                    "note": "Test funkcjonalny wymaga osobnego, jawnego potwierdzenia.",
                }
            },
        },
    ]

    profile = SimpleNamespace(observations=observations, summary={})
    aggregate = {
        "aggregate_status": "ACCEPTED",
        "status_counts": {"ACCEPTED": 1, "NOT_TESTED": 1},
        "observed_statuses": ["ACCEPTED", "NOT_TESTED"],
        "observation_count": 2,
        "latest_observed_status": "NOT_TESTED",
        "latest_observed_session_id": "readonly-session",
        "latest_attempted_status": "ACCEPTED",
        "latest_attempted_session_id": "functional-session",
        "evidence_refs": refs,
    }
    data = {
        "device_fingerprint": "team-ssd-fingerprint",
        "device_identity": {
            "model": "TEAM T253LE240G",
            "serial": "TPBF2006290020300431",
            "firmware": "SBFM61.3",
        },
        "media_type": "SSD",
        "observation_count": 2,
        "tests": {"ata_dsm_trim_execution": aggregate},
    }
    return DeviceCombination(profile=profile, data=data)


def test_test_metadata_preserves_latest_observation_and_attempt_separately():
    combo = _combination_with_historical_attempt()

    result = combo.test_assessment("ata_dsm_trim_execution")

    assert result["raw_aggregate_status"] == "ACCEPTED"
    assert result["assessment_status"] == "ACCEPTED"
    assert result["latest_observation_status"] == "NOT_TESTED"

    assert result["scope"] == "BRIDGE_AND_ATTACHED_DEVICE"
    assert result["basis"] == (
        "ATA DSM TRIM command acceptance plus pre/post logical readback"
    )
    assert result["source_note"] == (
        "Test funkcjonalny wymaga osobnego, jawnego potwierdzenia."
    )

    assert result["latest_observation_basis"] == "not run by read-only build"
    assert result["latest_attempt_basis"] == (
        "ATA DSM TRIM command acceptance plus pre/post logical readback"
    )
    assert result["latest_observation_session_id"] == "readonly-session"
    assert result["latest_attempted_session_id"] == "functional-session"


def test_rwa_context_receives_profile_metadata_without_changing_status_history():
    combo = _combination_with_historical_attempt()
    resolution = BridgeProfileResolution(
        status="MATCHED",
        controller_identity={"vid": "174c", "pid": "55aa"},
        device_identity={
            "model": "TEAM T253LE240G",
            "serial": "TPBF2006290020300431",
            "firmware": "SBFM61.3",
        },
        device_combination=combo,
    )

    context = resolution.to_rwa_context()
    capability = context["capabilities"]["ata_dsm_trim_execution"]

    assert capability["status"] == "ACCEPTED"
    assert capability["latest_observation_status"] == "NOT_TESTED"
    assert capability["scope"] == "BRIDGE_AND_ATTACHED_DEVICE"
    assert capability["basis"] == (
        "ATA DSM TRIM command acceptance plus pre/post logical readback"
    )
    assert capability["latest_observation_basis"] == "not run by read-only build"
    assert capability["latest_attempted_session_id"] == "functional-session"
    assert "osobnego, jawnego potwierdzenia" in capability["note"]


def test_metadata_lookup_does_not_modify_the_stored_aggregate():
    combo = _combination_with_historical_attempt()
    before = combo.test_result("ata_dsm_trim_execution")

    combo.test_metadata("ata_dsm_trim_execution")
    combo.test_assessment("ata_dsm_trim_execution")

    after = combo.test_result("ata_dsm_trim_execution")
    assert after == before
    assert "basis" not in after
    assert "scope" not in after
