from typing import Literal

from i18n import Translator

AttrSeverity = Literal["OK", "WARN", "CRIT"]

KNOWN_ATA_IDS: tuple[int, ...] = (
    1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13,
    184, 187, 188, 189, 190, 191, 192, 193, 194, 195, 196, 197, 198, 199,
    200, 201, 202, 203, 204, 205, 206, 207, 208, 209,
    211, 212, 220, 221, 222, 223, 224, 226, 227, 228, 230, 231, 240, 250, 254,
)


def get_ata_attr_texts(tr: Translator, attr_id: int, fallback_name: str = "") -> tuple[str, str]:
    """Zwraca (nazwa, opis) atrybutu ATA pobrane z plików lokalizacyjnych."""
    name_key = f"ata_attr_{attr_id}_name"
    desc_key = f"ata_attr_{attr_id}_desc"

    name = tr.t(name_key)
    if name == name_key:
        name = fallback_name or str(attr_id)

    desc = tr.t(desc_key)
    if desc == desc_key:
        desc = ""

    return name, desc


def get_nvme_attr_texts(tr: Translator, attr_key: str, fallback_name: str = "") -> tuple[str, str]:
    """Zwraca (nazwa, opis) parametru NVMe pobrane z plików lokalizacyjnych."""
    name_key = f"nvme_attr_{attr_key}_name"
    desc_key = f"nvme_attr_{attr_key}_desc"

    name = tr.t(name_key)
    if name == name_key:
        name = fallback_name or attr_key

    desc = tr.t(desc_key)
    if desc == desc_key:
        desc = ""

    return name, desc


def classify_ata_attribute(
    tr: Translator,
    attr_id: int,
    raw_val: int | float | None,
    model_name: str = "",
) -> tuple[AttrSeverity, str]:
    """Zwraca (stan, komunikat_diagnostyczny) z lokalizacją i fallbackiem na EN."""
    is_seagate = "seagate" in model_name.lower() or model_name.strip()[:2].lower() == "st"
    val = int(raw_val) if isinstance(raw_val, (int, float)) else 0

    if attr_id in (5, 196, 197, 198, 187):
        if val > 0:
            return "CRIT", tr.t("ata_cls_sector_crit")
        return "OK", tr.t("ata_cls_sector_ok")

    if attr_id in (188, 199):
        if val >= 50:
            return "WARN", tr.t("ata_cls_bus_warn")
        if val > 0:
            return "WARN", tr.t("ata_cls_bus_single")
        return "OK", tr.t("ata_cls_bus_ok")

    if attr_id == 1:
        if is_seagate:
            return "OK", tr.t("ata_cls_seagate_raw")
        if val > 0:
            return "WARN", tr.t("ata_cls_raw_nonzero")
        return "OK", tr.t("ata_cls_raw_ok")

    if attr_id == 189:
        if val > 0:
            return "WARN", tr.t("ata_cls_high_fly_warn")
        return "OK", tr.t("ata_cls_high_fly_ok")

    if attr_id in (191, 212, 220, 221, 254):
        if val > 0:
            return "WARN", tr.t("ata_cls_shock_warn")
        return "OK", tr.t("ata_cls_shock_ok")

    if attr_id in (10, 11, 207, 208, 223, 227):
        if val > 0:
            return "WARN", tr.t("ata_cls_spin_warn")
        return "OK", tr.t("ata_cls_spin_ok")

    return "OK", tr.t("ata_cls_default_ok")
