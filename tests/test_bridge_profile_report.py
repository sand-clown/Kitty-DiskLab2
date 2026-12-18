from core.report_generator import ReportGenerator


def _rwa_with_bridge_profile():
    return {
        "schema_version": 1,
        "meta": {"source": "test"},
        "device": {
            "path": "/dev/sdb",
            "model": "TEAM T253LE240G",
            "serial": "TPBF2006290020300431",
            "drive_type": "ssd",
            "connection": "usb",
            "profile": "USB UAS",
            "bridge_profile": {
                "lookup_status": "MATCHED",
                "match": {
                    "match_quality": "EXACT_USB_IDENTITY",
                    "profile_key": "174c-55aa-test",
                },
                "controller_identity_observed": {
                    "vid": "174c",
                    "pid": "55aa",
                    "bcd_device": "0100",
                    "manufacturer": "ASMedia",
                    "product": "ASMT1153e",
                    "usb_serial": "123456789156",
                    "speed_mbps": "5000",
                    "driver": "uas",
                },
                "attached_device_identity_observed": {
                    "model": "TEAM T253LE240G",
                    "serial": "TPBF2006290020300431",
                    "firmware": "SBFM61.3",
                },
                "controller_profile": {
                    "profile_key": "174c-55aa-test",
                    "controller_identity": {
                        "vid": "174c",
                        "pid": "55aa",
                    },
                },
                "device_combination": {
                    "media_type": "SSD",
                    "device_identity": {
                        "model": "TEAM T253LE240G",
                    },
                },
                "capabilities": {
                    "TRIM": {
                        "status": "ACCEPTED",
                        "scope": "ATTACHED_DEVICE_AS_REPORTED_THROUGH_SAT",
                        "basis": "functional_test",
                        "evidence_refs": ["session-test-trim"],
                        "note": "Komenda przyjęta; readback unchanged nie stanowi dowodu fizycznego wymazania.",
                    },
                    "UNMAP": {
                        "status": "ACCEPTED",
                        "scope": "BRIDGE_AND_ATTACHED_DEVICE",
                        "basis": "functional_test",
                        "evidence_refs": ["session-test-unmap"],
                    },
                    "SMART": {
                        "status": "SUPPORTED",
                        "scope": "ATTACHED_DEVICE_AS_REPORTED_THROUGH_SAT",
                    },
                },
                "limitations": [
                    {
                        "code": "BRIDGE_CAPABILITY_TRIM",
                        "status": "INCONCLUSIVE",
                        "message": "Readback unchanged; brak gwarancji LBPRZ.",
                    }
                ],
                "warnings": ["Wyniki dotyczą wyłącznie badanej kombinacji."],
                "recommendations": ["Zweryfikować zachowanie na innym nośniku."],
                "bundle": {
                    "format_version": "1.0.0",
                },
            },
        },
        "scan": {
            "mode": "sequential",
            "duration_seconds": 10,
            "device_bytes": 1000000,
            "samples_total": 1,
            "scanned_bytes": 4096,
        },
        "measurements": {
            "samples": [],
            "smart": {"health_status": "PASSED"},
            "errors": [],
        },
        "metrics": {
            "throughput": {
                "min_mbs": 100,
                "avg_mbs": 100,
                "max_mbs": 100,
            },
            "latency": {
                "min_ms": 1,
                "avg_ms": 1,
                "max_ms": 1,
            },
            "coverage": {
                "scanned_mib": 0.004,
                "sectors_512": 8,
                "sectors_4096": 1,
                "counts": {"OK": 1, "SLOW": 0, "UNC": 0},
            },
        },
        "analyses": {},
    }


def test_bridge_profile_is_rendered_in_polish():
    result = ReportGenerator().generate(
        _rwa_with_bridge_profile(), language="pl", mode="basic"
    )
    markdown = result["markdown"]

    assert "## Kontroler USB–SATA" in markdown
    assert "ASMedia ASMT1153e" in markdown
    assert "`174c:55aa`" in markdown
    assert "5000 Mbps" in markdown
    assert "Dopasowano kontroler" in markdown
    assert "ATA DSM TRIM" in markdown
    assert "ACCEPTED" in markdown
    assert "SUPPORTED" in markdown
    assert "Readback unchanged" in markdown


def test_bridge_profile_is_rendered_in_english_advanced_mode():
    result = ReportGenerator().generate(
        _rwa_with_bridge_profile(), language="en", mode="advanced"
    )
    markdown = result["markdown"]

    assert "## USB–SATA Controller" in markdown
    assert "Controller and bridge–device combination matched" in markdown
    assert "command accepted by the tested path" in markdown
    assert "session-test-trim" in markdown
    assert "Profile bundle version" in markdown
    assert "1.0.0" in markdown


def test_not_tested_is_not_rendered_as_unsupported():
    rwa = _rwa_with_bridge_profile()
    rwa["device"]["bridge_profile"]["capabilities"] = {
        "TRIM": {"status": "NOT_TESTED"}
    }

    markdown = ReportGenerator().generate(rwa)["markdown"]

    assert "NOT_TESTED" in markdown
    assert "UNSUPPORTED" not in markdown
    assert "NOT_TESTED" in markdown


def test_missing_bridge_profile_does_not_add_empty_section():
    rwa = _rwa_with_bridge_profile()
    del rwa["device"]["bridge_profile"]

    markdown = ReportGenerator().generate(rwa)["markdown"]

    assert "USB–SATA Controller" not in markdown
    assert "Kontroler USB–SATA" not in markdown


def test_unmatched_profile_explains_missing_capability_assessment():
    rwa = _rwa_with_bridge_profile()
    bridge = rwa["device"]["bridge_profile"]
    bridge["lookup_status"] = "DEVICE_COMBINATION_NOT_FOUND"
    bridge["capabilities"] = None
    bridge["limitations"] = [{
        "code": "BRIDGE_PROFILE_UNAVAILABLE",
        "status": "DEVICE_COMBINATION_NOT_FOUND",
        "message": "Nie znaleziono profilu dla tej kombinacji.",
    }]

    markdown = ReportGenerator().generate(rwa)["markdown"]

    assert "Brak profilu tej kombinacji" in markdown
    assert "Brak dopasowania nie oznacza braku obsługi funkcji" in markdown
    assert "UNSUPPORTED" not in markdown
