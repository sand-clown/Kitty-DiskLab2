from pathlib import Path

from core.bridge_profile_paths import bridge_profile_bundle_candidates


def test_local_bundle_has_priority_over_original():
    home = Path("/home/test-user")

    candidates = bridge_profile_bundle_candidates(home)

    assert candidates == (
        home / ".local/share/kitty-disklab2/controller-profiles/usb_sata_profiles_local.zip",
        home / ".local/share/kitty-disklab2/controller-profiles/usb_sata_profiles_1_0.zip",
    )


def test_explicit_override_is_the_only_candidate(tmp_path):
    override = tmp_path / "custom-profiles.zip"

    candidates = bridge_profile_bundle_candidates(
        tmp_path,
        override=override,
    )

    assert candidates == (override,)


def test_override_expands_home_directory(monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path))

    candidates = bridge_profile_bundle_candidates(
        tmp_path,
        override="~/profiles/custom.zip",
    )

    assert candidates == (tmp_path / "profiles/custom.zip",)


def test_without_override_candidates_are_independent_of_existence(tmp_path):
    candidates = bridge_profile_bundle_candidates(tmp_path)

    assert len(candidates) == 2
    assert candidates[0].name == "usb_sata_profiles_local.zip"
    assert candidates[1].name == "usb_sata_profiles_1_0.zip"
