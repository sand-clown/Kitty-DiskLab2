from pathlib import Path


def bridge_profile_bundle_candidates(
    profile_home: str | Path,
    override: str | Path | None = None,
) -> tuple[Path, ...]:
    """Return profile bundle candidates in loading priority order.

    An explicit override is authoritative and disables automatic fallback.
    """
    if override:
        return (Path(override).expanduser(),)

    profile_dir = (
        Path(profile_home).expanduser()
        / ".local/share/kitty-disklab2/controller-profiles"
    )

    return (
        profile_dir / "usb_sata_profiles_local.zip",
        profile_dir / "usb_sata_profiles_1_0.zip",
    )
