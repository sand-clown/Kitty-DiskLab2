from core.rwa_adapter import snap_to_rwa


class FakeResolution:
    def __init__(self, status="MATCHED"):
        self.status = status

    def to_rwa_context(self, *, include_evidence=False):
        return {
            "lookup_status": self.status,
            "capabilities": {
                "TRIM": {"status": "ACCEPTED"}
            } if self.status == "MATCHED" else None,
            "evidence_included": include_evidence,
        }


class FakeBridgeProfileService:
    def __init__(self, fail_path_lookup=False):
        self.fail_path_lookup = fail_path_lookup
        self.path_calls = []
        self.resolve_calls = []
        self.resolution = FakeResolution()

    def resolve_for_device_path(
        self, path, *, device_identity, include_evidence=False
    ):
        self.path_calls.append((path, device_identity, include_evidence))
        if self.fail_path_lookup:
            raise ValueError("Urządzenie nie udostępnia tożsamości USB.")
        return self.resolution

    def resolve(
        self, *, controller_identity, device_identity, include_evidence=False
    ):
        self.resolve_calls.append(
            (controller_identity, device_identity, include_evidence)
        )
        self.resolution = FakeResolution("CONTROLLER_IDENTITY_INCOMPLETE")
        return self.resolution


def test_legacy_snapshot_attaches_bridge_profile():
    service = FakeBridgeProfileService()
    snap = {
        "device": "/dev/sdb",
        "model": "TEAM T253LE240G",
        "serial": "TPBF2006290020300431",
        "firmware": "SBFM61.3",
        "samples": [],
    }

    result = snap_to_rwa(
        snap, run_kat=False, bridge_profile_service=service
    )

    assert result["device"]["bridge_profile"]["lookup_status"] == "MATCHED"
    assert result["device"]["bridge_profile"]["capabilities"]["TRIM"]["status"] == "ACCEPTED"
    assert service.path_calls[0][0] == "/dev/sdb"
    assert service.path_calls[0][1]["firmware"] == "SBFM61.3"


def test_schema_v1_attaches_bridge_profile():
    service = FakeBridgeProfileService()
    snap = {
        "schema_version": 1,
        "device": {
            "path": "/dev/sdc",
            "model": "TEAM T253LE240G",
            "serial": "TPBF2006290020300431",
            "firmware": "SBFM61.3",
        },
        "measurements": {
            "samples": [],
            "smart": {},
            "errors": [],
        },
        "metrics": {},
        "analyses": {},
    }

    result = snap_to_rwa(
        snap, run_kat=False, bridge_profile_service=service
    )

    assert result["device"]["bridge_profile"]["lookup_status"] == "MATCHED"
    assert service.path_calls[0][0] == "/dev/sdc"
    assert service.path_calls[0][1]["firmware"] == "SBFM61.3"


def test_existing_bridge_profile_is_not_overwritten():
    service = FakeBridgeProfileService()
    original_context = {
        "lookup_status": "MATCHED",
        "source": "PREVIOUS_SCAN",
    }
    snap = {
        "schema_version": 1,
        "device": {
            "path": "/dev/sdb",
            "model": "TEAM T253LE240G",
            "bridge_profile": original_context,
        },
        "measurements": {"samples": [], "smart": {}, "errors": []},
        "metrics": {},
        "analyses": {},
    }

    result = snap_to_rwa(
        snap, run_kat=False, bridge_profile_service=service
    )

    assert result["device"]["bridge_profile"] == original_context
    assert service.path_calls == []
    assert service.resolve_calls == []


def test_non_usb_or_unavailable_sysfs_records_incomplete_identity():
    service = FakeBridgeProfileService(fail_path_lookup=True)
    snap = {
        "device": "/dev/sda",
        "model": "LOCAL SATA DISK",
        "samples": [],
    }

    result = snap_to_rwa(
        snap, run_kat=False, bridge_profile_service=service
    )

    assert service.resolve_calls
    assert (
        result["device"]["bridge_profile"]["lookup_status"]
        == "CONTROLLER_IDENTITY_INCOMPLETE"
    )
    assert result["device"]["bridge_profile"]["capabilities"] is None


def test_without_service_legacy_rwa_remains_unchanged():
    snap = {
        "device": "/dev/sdb",
        "model": "TEST DISK",
        "serial": "TEST123",
        "samples": [],
    }

    result = snap_to_rwa(snap, run_kat=False)

    assert "bridge_profile" not in result["device"]
    assert result["device"]["model"] == "TEST DISK"
