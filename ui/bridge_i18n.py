from __future__ import annotations

from typing import Any


CAPABILITY_LABELS = {
    "smart": ("S.M.A.R.T.", "S.M.A.R.T."),
    "trim": ("ATA DSM TRIM", "ATA DSM TRIM"),
    "ata_dsm_trim": ("ATA DSM TRIM", "ATA DSM TRIM"),
    "unmap": ("SCSI UNMAP", "SCSI UNMAP"),
    "scsi_unmap": ("SCSI UNMAP", "SCSI UNMAP"),
    "geometry": ("Geometria", "Geometry"),
    "device_geometry": ("Geometria", "Geometry"),
    "functional_write_read": ("Test zapisu i odczytu", "Functional write/read test"),
    "write_read": ("Test zapisu i odczytu", "Functional write/read test"),
    "ata_dsm_trim_execution": ("Wykonanie ATA DSM TRIM", "ATA DSM TRIM execution"),
    "ata_smart_attributes": ("Atrybuty S.M.A.R.T.", "S.M.A.R.T. attributes"),
    "ata_smart_health": ("Stan S.M.A.R.T.", "S.M.A.R.T. health status"),
    "ata_smart_info": ("Informacje S.M.A.R.T.", "S.M.A.R.T. information"),
    "ata_trim_advertisement": ("Deklaracja obsługi TRIM", "TRIM support advertisement"),
    "device_geometry_consistency": ("Spójność geometrii nośnika", "Device geometry consistency"),
    "hdparm_ata_identify": ("ATA IDENTIFY (hdparm)", "ATA IDENTIFY (hdparm)"),
    "sat_ata_pass_through_identify": ("SAT ATA PASS-THROUGH / IDENTIFY", "SAT ATA PASS-THROUGH / IDENTIFY"),
    "scsi_block_limits_page_read": ("SCSI BLOCK LIMITS", "SCSI BLOCK LIMITS"),
    "scsi_inquiry": ("SCSI INQUIRY", "SCSI INQUIRY"),
    "scsi_read_capacity": ("SCSI READ CAPACITY", "SCSI READ CAPACITY"),
    "scsi_unmap_advertisement": ("Deklaracja obsługi UNMAP", "UNMAP support advertisement"),
    "scsi_unmap_execution": ("Wykonanie SCSI UNMAP", "SCSI UNMAP execution"),
    "scsi_unmap_limits": ("Limity SCSI UNMAP", "SCSI UNMAP limits"),
    "usb_mass_storage_transport": ("Transport USB Mass Storage", "USB Mass Storage transport"),
}


DIAGNOSTIC_LABELS = {
    "scsi_inquiry": ("SCSI INQUIRY", "SCSI INQUIRY"),
    "scsi_read_capacity": ("SCSI READ CAPACITY (16)", "SCSI READ CAPACITY (16)"),
    "scsi_vpd": (
        "SCSI VPD — wszystkie deklarowane strony",
        "SCSI VPD — all advertised pages",
    ),
    "ata_identify": ("ATA IDENTIFY", "ATA IDENTIFY"),
    "smart_read": (
        "S.M.A.R.T. — odczyt informacji i atrybutów",
        "S.M.A.R.T. — information and attributes",
    ),
}


def diagnostic_label(test_name: Any, lang: Any, fallback: Any = None) -> str:
    pair = DIAGNOSTIC_LABELS.get(str(test_name or "").lower())
    if pair:
        return pair[0] if is_polish(lang) else pair[1]
    return str(fallback or test_name or "Test")


# Dokładne teksty profilu: klucz = tekst źródłowy, wartość = angielski.
# Nieznane teksty pozostają bez zmian. Dane profilu nie są modyfikowane.
PROFILE_EN = {
    "ATA IDENTIFY nośnika nie deklaruje DATA SET MANAGEMENT/TRIM.":
        "The drive's ATA IDENTIFY data does not advertise DATA SET MANAGEMENT/TRIM.",
    "Nie uruchamiano ATA DSM TRIM w sesji read-only.":
        "ATA DSM TRIM was not run during the read-only session.",
    "Nie uruchamiano komendy UNMAP w sesji read-only.":
        "The UNMAP command was not run during the read-only session.",
    "Nie wykonywano zapisu ani odczytu testowego w trybie read-only.":
        "No functional test write or read was performed in read-only mode.",
    "Nośnik/ścieżka nie deklaruje LBPU=1.":
        "The device/path does not advertise LBPU=1.",
    "Porównanie geometrii SCSI READ CAPACITY z ATA IDENTIFY/SMART":
        "Comparison of SCSI READ CAPACITY geometry with ATA IDENTIFY/SMART.",
    "SCSI VPD Block Limits i Logical Block Provisioning":
        "SCSI VPD Block Limits and Logical Block Provisioning.",
    "SCSI VPD Block Limits page (B0h) read":
        "SCSI VPD Block Limits page (B0h) read.",
    "USB interface driver from sysfs":
        "USB interface driver from sysfs.",
    "USB sysfs interface observation":
        "USB sysfs interface observation.",
    "comparison of Linux sysfs, SCSI READ CAPACITY and ATA IDENTIFY/hdparm":
        "Comparison of Linux sysfs, SCSI READ CAPACITY and ATA IDENTIFY/hdparm.",
    "comparison of primary SCSI READ CAPACITY(16) and ATA IDENTIFY via SAT paths":
        "Comparison of primary SCSI READ CAPACITY(16) and ATA IDENTIFY via SAT paths.",
    "hdparm -I: ATA IDENTIFY, zgodny model/serial/firmware i checksum":
        "hdparm -I: ATA IDENTIFY, matching model/serial/firmware and checksum.",
    "not run by read-only build":
        "Not run by the read-only build.",
    "sg_inq: odczyt standard INQUIRY i identyfikacji urządzenia":
        "sg_inq: standard INQUIRY and device identification read.",
    "sg_sat_identify --raw; ATA PASS-THROUGH IDENTIFY DEVICE":
        "sg_sat_identify --raw; ATA PASS-THROUGH IDENTIFY DEVICE read.",
    "sg_sat_identify nie był wykonywany w tej sesji.":
        "sg_sat_identify was not run during this session.",
    "sg_vpd --all: odczyt strony Block Limits VPD":
        "sg_vpd --all: Block Limits VPD page read.",
    "smartctl trim.supported oraz hdparm ATA IDENTIFY":
        "smartctl trim.supported and hdparm ATA IDENTIFY.",
    "64 KiB random-pattern write, synchronize-cache, readback and SHA256 comparison":
        "64 KiB random-pattern write, synchronize-cache, readback and SHA256 comparison.",
    "ATA DSM TRIM command acceptance plus pre/post logical readback":
        "ATA DSM TRIM command acceptance plus pre/post logical readback.",
    "SCSI UNMAP command acceptance plus pre/post logical readback":
        "SCSI UNMAP command acceptance plus pre/post logical readback.",
    "ATA DSM TRIM jest uruchamiany tylko wtedy, gdy adresowanie LBA SCSI i ATA ma potwierdzony ten sam rozmiar bloku logicznego.":
        "ATA DSM TRIM is run only when SCSI and ATA LBA addressing are confirmed to use the same logical block size.",
    "ATA DSM TRIM może unieważnić dane i wymaga osobnej zgody.":
        "ATA DSM TRIM may invalidate data and requires separate approval.",
    "ATA DSM TRIM może unieważnić dane; wymaga osobnego, jawnie zatwierdzonego testu funkcjonalnego.":
        "ATA DSM TRIM may invalidate data; a separate, explicitly approved functional test is required.",
    "Akceptacja dotyczy wymienionych kombinacji kontroler+nośnik.":
        "Acceptance applies only to the listed controller/device combinations.",
    "Bity IDENTIFY są deklaracją nośnika; nie potwierdzają wykonania TRIM przez mostek.":
        "IDENTIFY bits are device declarations; they do not confirm TRIM execution through the bridge.",
    "Brak deklaracji TRIM nie jest próbą wykonania ATA DSM TRIM.":
        "The absence of a TRIM advertisement does not mean ATA DSM TRIM was attempted.",
    "Deklaracja LBPU nie jest testem skuteczności UNMAP.":
        "The LBPU advertisement is not a test of UNMAP effectiveness.",
    "Deklaracja UNMAP nie jest próbą wykonania komendy.":
        "The UNMAP advertisement does not mean the command was attempted.",
    "Deklaracja pochodzi z IDENTIFY nośnika, nie z mostka.":
        "The advertisement comes from the device IDENTIFY data, not from the bridge.",
    "Dostępne podstawowe ścieżki SCSI i ATA zgadzają się co do rozmiaru fizycznego bloku/sektora.":
        "The available primary SCSI and ATA paths agree on the physical block/sector size.",
    "Korekta metadanych klasyfikacji; nie zmienia zapisów, odczytów, komend UNMAP/TRIM ani surowych dowodów testu.":
        "Classification metadata correction; it does not change writes, reads, UNMAP/TRIM commands or raw test evidence.",
    "Nie można potwierdzić zgodności geometrii: dostępna jest tylko jedna wiarygodna podstawowa ścieżka albo brakuje obu. Brak drugiego pomiaru nie jest traktowany jako zgodność.":
        "Geometry consistency cannot be confirmed: only one reliable primary path is available, or neither is available. The absence of a second measurement is not treated as agreement.",
    "Niezależne ścieżki SCSI READ CAPACITY(16) i ATA IDENTIFY przez SAT zgłaszają różne rozmiary fizycznego bloku/sektora. sysfs i hdparm są widokami pochodnymi tych ścieżek, a nie dodatkowymi niezależnymi pomiarami.":
        "The independent SCSI READ CAPACITY(16) and ATA IDENTIFY through SAT paths report different physical block/sector sizes. sysfs and hdparm are derived views of these paths, not additional independent measurements.",
    "Obie wiarygodne podstawowe ścieżki SCSI i ATA zgadzają się co do rozmiaru fizycznego bloku/sektora.":
        "Both reliable primary SCSI and ATA paths agree on the physical block/sector size.",
    "Odczyt tabeli atrybutów SMART; nie oznacza wykonania SMART self-test.":
        "Reading the SMART attribute table does not mean a SMART self-test was run.",
    "Odczytano niezerowe limity UNMAP; nie jest to test wykonania komendy UNMAP.":
        "Non-zero UNMAP limits were read; this is not a test of UNMAP command execution.",
    "Potwierdza tylko odczyt IDENTIFY tą ścieżką SAT; nie dowodzi obsługi wszystkich komend ATA.":
        "This confirms only IDENTIFY read access through this SAT path; it does not prove support for all ATA commands.",
    "Rozbieżność geometrii jest zachowywana jako fakt diagnostyczny; tester nie wybiera automatycznie jednej wartości.":
        "The geometry discrepancy is retained as a diagnostic fact; the tester does not automatically choose one value.",
    "Rozmiar logiczny wynosi 512 B po obu stronach. SCSI raportuje blok fizyczny 4096 B, a ATA/SMART 512 B.":
        "The logical block size is 512 B on both sides. SCSI reports a 4096 B physical block, while ATA/SMART reports 512 B.",
    "SUPPORTED oznacza, że status SMART został odczytany; pole passed przechowuje wynik urządzenia.":
        "SUPPORTED means the SMART status was read; the passed field stores the device-reported result.",
    "SUPPORTED oznacza, że stronę VPD udało się odczytać; samo w sobie nie oznacza obsługi UNMAP.":
        "SUPPORTED means the VPD page was successfully read; by itself, it does not mean UNMAP is supported.",
    "Status SMART jest odrębny od kompletności odczytu rejestrów ATA.":
        "SMART status is separate from the completeness of ATA register reading.",
    "Sterownik i szybkość USB nie są pomiarem przepustowości.":
        "The USB driver and link speed are not a throughput measurement.",
    "Stronę VPD B0h odczytano, ale limity UNMAP są zerowe, a VPD B2h deklaruje LBPU=0.":
        "VPD page B0h was read, but UNMAP limits are zero and VPD B2h advertises LBPU=0.",
    "Test funkcjonalny zapisu/odczytu nie był częścią tej sesji.":
        "The functional write/read test was not part of this session.",
    "Tester 0.2.2 wykonał wyłącznie testy odczytowe i odczyt deklaracji urządzeń.":
        "Tester 0.2.2 performed read-only tests and read device capability declarations only.",
    "UAS i szybkość łącza są obserwacjami interfejsu; nie stanowią testu przepustowości.":
        "UAS and link speed are interface observations; they are not a throughput test.",
    "UNMAP wymaga osobnego, jawnie zatwierdzonego testu funkcjonalnego.":
        "UNMAP requires a separate, explicitly approved functional test.",
    "UNMAP zmienia mapowanie bloków; wymaga osobnego, jawnie zatwierdzonego testu funkcjonalnego.":
        "UNMAP changes block mapping; a separate, explicitly approved functional test is required.",
    "Wartość hdparm jest widokiem narzędzia; nie zastępuje walidacji word 106.":
        "The hdparm value is a tool-generated view; it does not replace word 106 validation.",
    "Zapis dotyczył wyłącznie wskazanych obszarów testowych poza wykrytymi partycjami. Akceptacja komendy UNMAP/TRIM nie dowodzi fizycznego wymazania NAND.":
        "Writes were limited to the specified test areas outside detected partitions. Acceptance of an UNMAP/TRIM command does not prove physical NAND erasure.",
    "sysfs i hdparm są zapisywane jako widoki pochodne odpowiednio ścieżki SCSI i ATA, a nie jako niezależne potwierdzenia.":
        "sysfs and hdparm are recorded as derived views of the SCSI and ATA paths respectively, not as independent confirmations.",
    "uas oznacza USB Attached SCSI; usb-storage zwykle oznacza BOT. To identyfikacja sterownika, nie test przepustowości.":
        "uas means USB Attached SCSI; usb-storage usually means BOT. This identifies the driver, not throughput.",
    "Źródła zgłaszają różne rozmiary sektorów fizycznych. Zachowano wszystkie wartości; nie wybrano jednej jako prawdy.":
        "The sources report different physical sector sizes. All values were retained; none was selected as the sole truth.",
    "Komenda przyjęta przez testowaną ścieżkę.":
        "The command was accepted by the tested path.",
    "Test funkcjonalny nie był wykonywany.":
        "The functional write/read test has not been performed.",
    "Wykonano wyłącznie diagnostykę read-only. Funkcjonalny zapis/odczyt nie był testowany.":
        "Only read-only diagnostics were performed. Functional write/read behavior was not tested.",
    "ATA IDENTIFY deklaruje DATA SET MANAGEMENT/TRIM i hdparm jest dostępny.":
        "ATA IDENTIFY advertises DATA SET MANAGEMENT/TRIM and hdparm is available.",
    "Funkcja jest zadeklarowana dla tego nośnika, ale nie ma rzeczywistej próby wykonania.":
        "The capability is advertised by this device, but no actual execution attempt has been made.",
    "LBPU=1, limity UNMAP są niezerowe i sg_unmap jest dostępne.":
        "LBPU=1, UNMAP limits are non-zero and sg_unmap is available.",
    "Wykonano wyłącznie diagnostykę read-only. Funkcjonalny zapis/odczyt nie był testowany.":
        "Only read-only diagnostics were performed. Functional write/read behavior was not tested.",
    "Status funkcji sat_ata_pass_through_identify: NOT_TESTED.":
        "Capability status sat_ata_pass_through_identify: NOT_TESTED.",
    "Status funkcji scsi_unmap_limits: NOT_DECLARED.":
        "Capability status scsi_unmap_limits: NOT_DECLARED.",
    "Wynik dotyczy badanej kombinacji.":
        "The result applies to the tested combination.",

    "ATA IDENTIFY word 169 bit 0":
        "ATA IDENTIFY word 169 bit 0",
    "SCSI VPD Block Limits (B0h)":
        "SCSI VPD Block Limits (B0h)",
    "SCSI VPD Block Limits (B0h) interpreted with LBPU from B2h":
        "SCSI VPD Block Limits (B0h) interpreted with LBPU from B2h",
    "SCSI VPD Logical Block Provisioning (B2h)":
        "SCSI VPD Logical Block Provisioning (B2h)",
    "SCSI VPD Logical Block Provisioning: LBPU":
        "SCSI VPD Logical Block Provisioning: LBPU",
    "hdparm -I": "hdparm -I",
    "sg_inq": "sg_inq",
    "sg_readcap --readonly --16": "sg_readcap --readonly --16",
    "sg_readcap -l": "sg_readcap -l",
    "smartctl -A -d sat": "smartctl -A -d sat",
    "smartctl -H -d sat": "smartctl -H -d sat",
    "smartctl -i -d sat": "smartctl -i -d sat",
    "smartctl -a -j: ATA SMART attributes table":
        "smartctl -a -j: ATA SMART attributes table",
    "smartctl -a -j: ATA identity and SMART support":
        "smartctl -a -j: ATA identity and SMART support",
    "smartctl -a -j: SMART health status":
        "smartctl -a -j: SMART health status",
    "smartctl -a -j: odczyt danych SMART":
        "smartctl -a -j: SMART data read.",
    "Brak jednoznacznego, potwierdzonego wyniku funkcjonalnego zapisu/odczytu dla tej kombinacji.":
        "No unambiguous, confirmed functional write/read result is available for this combination.",

}


def is_polish(lang: Any) -> bool:
    return str(lang or "pl").lower().startswith("pl")


def translate(lang: Any, polish: str, english: str) -> str:
    return polish if is_polish(lang) else english


def capability_label(key: str, lang: Any, fallback: str | None = None) -> str:
    pair = CAPABILITY_LABELS.get(str(key).lower())
    if pair:
        return pair[0] if is_polish(lang) else pair[1]
    return fallback if fallback is not None else str(key)


def localize_profile_text(value: Any, lang: Any) -> str:
    if value is None:
        return "-"
    text = str(value)
    if is_polish(lang):
        return text
    return PROFILE_EN.get(text, text)
