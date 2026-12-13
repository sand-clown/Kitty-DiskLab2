from __future__ import annotations

import re
from typing import Any


SMART_DESCRIPTIONS: dict[str, dict[str, dict[str, str]]] = {
    # --- ATA / SATA / SSD ---
    "raw_read_error_rate": {
        "pl": {
            "title": "01 Raw Read Error Rate (Współczynnik błędów odczytu surowego)",
            "desc": (
                "Częstotliwość sprzętowych błędów odczytu z nośnika przed korekcją ECC/LDPC. "
                "W wielu dyskach (np. Seagate, niektórych SSD) wartość RAW jest licznikiem wewnętrznym i nie oznacza utraty danych, "
                "o ile wartość znormalizowana nie spada poniżej progu, a liczba błędów nie rośnie gwałtownie."
            ),
        },
        "en": {
            "title": "01 Raw Read Error Rate",
            "desc": (
                "Rate of hardware read errors from media prior to ECC/LDPC correction. "
                "On many drives (e.g., Seagate or certain SSDs) the raw value is an internal counter and does not imply data loss "
                "unless normalized health drops toward threshold or error counts rise sharply."
            ),
        },
    },
    "reallocated_sector_ct": {
        "pl": {
            "title": "05 Reallocated Sectors Count (Relokowane sektory)",
            "desc": (
                "Liczba uszkodzonych sektorów logicznych przeniesionych na zapasowy obszar nośnika. "
                "Każdy wzrost wartości RAW oznacza fizyczne zużycie lub defekt powierzchni/komórek pamięci — "
                "wartość różna od 0 wymaga obserwacji, a szybki wzrost sygnalizuje degradację dysku."
            ),
        },
        "en": {
            "title": "05 Reallocated Sectors Count",
            "desc": (
                "Count of bad sectors remapped to the spare area. "
                "Any non-zero raw value indicates media or NAND wear/defects; steady or rapid growth signals drive degradation."
            ),
        },
    },
    "power_on_hours": {
        "pl": {
            "title": "09 Power-On Hours (Czas pracy pod napięciem)",
            "desc": (
                "Łączny czas pracy dysku w godzinach od opuszczenia fabryki. "
                "Pomaga ocenić wiek eksploatacyjny nośnika w zestawieniu z liczbą cykli włączeń oraz zużyciem komórek."
            ),
        },
        "en": {
            "title": "09 Power-On Hours",
            "desc": (
                "Total cumulative hours the drive has been powered on. "
                "Useful context alongside power cycles and wear indicators to judge operational age."
            ),
        },
    },
    "power_cycle_count": {
        "pl": {
            "title": "12 Power Cycle Count (Liczba cykli zasilania)",
            "desc": (
                "Liczba pełnych włączeń i wyłączeń zasilania dysku. "
                "Częste cykle zasilania zwiększają obciążenie mechaniczne (w HDD) oraz licznik zdarzeń zapisu metadanych."
            ),
        },
        "en": {
            "title": "12 Power Cycle Count",
            "desc": (
                "Total number of full power-on/power-off cycles. "
                "Frequent power cycling adds mechanical stress on HDDs and increases metadata state transitions."
            ),
        },
    },
    "reported_uncorrect": {
        "pl": {
            "title": "187 Reported Uncorrectable Errors (Zgłoszone błędy niepoprawialne)",
            "desc": (
                "Liczba operacji odczytu lub zapisu, których nie udało się naprawić sprzętowym kodem ECC. "
                "Wartość większa od zera jest silnym sygnałem problemów z nośnikiem, okablowaniem lub kontrolerem."
            ),
        },
        "en": {
            "title": "187 Reported Uncorrectable Errors",
            "desc": (
                "Count of I/O operations that could not be recovered by hardware ECC. "
                "Values above zero indicate media, cable, or controller reliability issues."
            ),
        },
    },
    "command_timeout": {
        "pl": {
            "title": "188 Command Timeout (Przekroczenia czasu poleceń)",
            "desc": (
                "Liczba poleceń przerwanych z powodu przekroczenia limitu czasu odpowiedzi dysku. "
                "Wartości powyżej zera mogą wskazywać na problemy z kablem SATA, zasilaniem, zawieszanie kontrolera lub błędy nośnika."
            ),
        },
        "en": {
            "title": "188 Command Timeout",
            "desc": (
                "Count of commands aborted due to drive response timeout. "
                "Non-zero values can point to SATA cable/power faults, controller stalls, or media issues."
            ),
        },
    },
    "temperature_celsius": {
        "pl": {
            "title": "194 Temperature Celsius (Temperatura dysku)",
            "desc": (
                "Aktualna temperatura nośnika w stopniach Celsjusza (często wraz z maksimum historycznym). "
                "Długotrwała praca w wysokich temperaturach przyspiesza starzenie komórek NAND, smarów i elektroniki."
            ),
        },
        "en": {
            "title": "194 Temperature Celsius",
            "desc": (
                "Current drive temperature in degrees Celsius (often alongside historical peak values). "
                "Sustained high temperatures accelerate NAND retention loss, lubricant aging, and electronics wear."
            ),
        },
    },
    "current_pending_sector": {
        "pl": {
            "title": "197 Current Pending Sector Count (Oczekujące sektory niestabilne)",
            "desc": (
                "Liczba sektorów oczekujących na ponowny odczyt i ewentualną relokację z powodu błędów odczytu. "
                "Każda wartość różna od 0 oznacza niepewne sektory — warto sprawdzić SMART i wykonać skan powierzchni."
            ),
        },
        "en": {
            "title": "197 Current Pending Sector Count",
            "desc": (
                "Count of unstable sectors waiting to be re-read or remapped due to read errors. "
                "Any non-zero value indicates suspect sectors; inspect SMART trends and run a surface scan."
            ),
        },
    },
    "offline_uncorrectable": {
        "pl": {
            "title": "198 Offline Uncorrectable (Błędy niepoprawialne offline)",
            "desc": (
                "Liczba sektorów z trwałymi błędami wykrytymi podczas testów/skanów w tle (offline). "
                "Wzrost tego licznika świadczy o uszkodzeniu nośnika i ryzyku utraty danych z dotkniętych bloków."
            ),
        },
        "en": {
            "title": "198 Offline Uncorrectable",
            "desc": (
                "Count of uncorrectable sector errors detected during background/offline scans. "
                "Increasing values indicate physical media damage and potential data loss in affected blocks."
            ),
        },
    },
    "udma_crc_error_count": {
        "pl": {
            "title": "199 UDMA CRC Error Count (Błędy CRC interfejsu UDMA)",
            "desc": (
                "Liczba błędów sumy kontrolnej CRC wykrytych na magistrali danych (kabel sygnałowy, port, złącze). "
                "Zwykle wynika z luźnego/uszkodzonego kabla SATA lub złącza, a nie ze zużycia samego dysku; "
                "po wymianie kabla licznik przestaje rosnąć."
            ),
        },
        "en": {
            "title": "199 UDMA CRC Error Count",
            "desc": (
                "Count of interface CRC checksum errors across the data link. "
                "Usually caused by a loose or faulty cable, port, or enclosure rather than disk wear; "
                "stops increasing once the connection is fixed."
            ),
        },
    },
    "wear_leveling_count": {
        "pl": {
            "title": "Wear Leveling / Media Wearout Indicator (Zużycie komórek SSD)",
            "desc": (
                "Wskaźnik równomiernego równoważenia zapisów i stopnia zużycia pamięci Flash NAND w dyskach SSD. "
                "Monitoruje pozostały zapas cykli programowania/kasowania (P/E)."
            ),
        },
        "en": {
            "title": "Wear Leveling / Media Wearout Indicator",
            "desc": (
                "Tracks NAND flash wear leveling and endurance consumption on SSDs. "
                "Helps monitor remaining program/erase (P/E) endurance margin."
            ),
        },
    },

    # --- NVMe Health Log ---
    "nvme_critical_warning": {
        "pl": {
            "title": "NVMe Critical Warning (Krytyczne ostrzeżenia kontrolera)",
            "desc": (
                "Bitowa maska stanów krytycznych NVMe: brak zapasowych bloków, temperatura powyżej limitu, "
                "awaria podsystemu pamięci, tryb tylko do odczytu lub awaria baterii/zasilania bufora zapisu. "
                "Wartość różna od 0 wymaga natychmiastowej uwagi."
            ),
        },
        "en": {
            "title": "NVMe Critical Warning",
            "desc": (
                "Bitmask of critical NVMe states: spare capacity below threshold, over-temperature, "
                "NVM subsystem reliability degradation, read-only mode, or volatile memory backup failure. "
                "Any non-zero value requires immediate attention."
            ),
        },
    },
    "nvme_temperature": {
        "pl": {
            "title": "NVMe Composite Temperature (Temperatura kompozytowa NVMe)",
            "desc": (
                "Bieżąca temperatura zgłaszana przez kontroler NVMe w stopniach Celsjusza. "
                "Kontrolery NVMe potrafią szybko się nagrzewać pod ciągłym obciążeniem i stosować thermal throttling."
            ),
        },
        "en": {
            "title": "NVMe Composite Temperature",
            "desc": (
                "Current composite temperature reported by the NVMe controller in Celsius. "
                "NVMe controllers can heat up rapidly under sustained load and trigger thermal throttling."
            ),
        },
    },
    "nvme_available_spare": {
        "pl": {
            "title": "NVMe Available Spare (Dostępne bloki zapasowe)",
            "desc": (
                "Procent dostępnych rezerwowych bloków pamięci Flash pozostałych do relokacji uszkodzonych obszarów. "
                "Spadek poniżej progu `Available Spare Threshold` oznacza wyczerpywanie rezerwy naprawczej."
            ),
        },
        "en": {
            "title": "NVMe Available Spare",
            "desc": (
                "Percentage of remaining spare NAND blocks available for bad-block remapping. "
                "Dropping below Available Spare Threshold indicates shrinking replacement margin."
            ),
        },
    },
    "nvme_percentage_used": {
        "pl": {
            "title": "NVMe Percentage Used (Szacowane zużycie żywotności)",
            "desc": (
                "Szacowany procent zużycia żywotności dysku NVMe na podstawie zapisanych danych i profilu producenta. "
                "Wartość 100% oznacza osiągnięcie nominalnego limitu zapisów, choć dysk może działać dalej."
            ),
        },
        "en": {
            "title": "NVMe Percentage Used",
            "desc": (
                "Vendor-estimated percentage of NVMe endurance consumed based on writes and wear model. "
                "Reaching 100% indicates nominal endurance reached, though the drive may still operate."
            ),
        },
    },
    "nvme_data_units_read": {
        "pl": {
            "title": "NVMe Data Units Read (Odczytane jednostki danych)",
            "desc": (
                "Łączny wolumen danych odczytanych przez hosta z przestrzeni nazw kontrolera NVMe "
                "(zwykle w jednostkach po 512 bajtów × 1000)."
            ),
        },
        "en": {
            "title": "NVMe Data Units Read",
            "desc": (
                "Cumulative volume of data read by the host from the NVMe controller "
                "(typically reported in units of 512 bytes × 1,000)."
            ),
        },
    },
    "nvme_data_units_written": {
        "pl": {
            "title": "NVMe Data Units Written (Zapisane jednostki danych)",
            "desc": (
                "Łączny wolumen danych zapisanych przez hosta do dysku NVMe. "
                "W zestawieniu z czasem pracy i `Percentage Used` pozwala ocenić dzienne obciążenie zapisem."
            ),
        },
        "en": {
            "title": "NVMe Data Units Written",
            "desc": (
                "Cumulative volume of data written by the host to the NVMe drive. "
                "Combined with power-on hours and Percentage Used, it helps gauge daily write workload."
            ),
        },
    },
    "nvme_media_errors": {
        "pl": {
            "title": "NVMe Media and Data Integrity Errors (Błędy nośnika i integralności)",
            "desc": (
                "Liczba wystąpień błędów integralności danych lub nośnika wykrytych przez kontroler "
                "(np. niezgodność sum kontrolnych/ECC bez podania konkretnego LBA). "
                "Każdy wzrost powyżej zera należy traktować poważnie."
            ),
        },
        "en": {
            "title": "NVMe Media and Data Integrity Errors",
            "desc": (
                "Count of unrecovered media and data integrity errors logged by the controller "
                "(such as checksum/ECC errors without a specific LBA). Any increase above zero warrants attention."
            ),
        },
    },
    "nvme_error_log_entries": {
        "pl": {
            "title": "NVMe Error Information Log Entries (Wpisy dziennika błędów)",
            "desc": (
                "Łączna liczba wpisów zapisanych w dzienniku błędów kontrolera NVMe od początku jego pracy."
            ),
        },
        "en": {
            "title": "NVMe Error Information Log Entries",
            "desc": (
                "Total number of error entries logged in the NVMe error information log over the drive's lifetime."
            ),
        },
    },
}


_ALIASES: dict[str, str] = {
    "1": "raw_read_error_rate",
    "01": "raw_read_error_rate",
    "read_error_rate": "raw_read_error_rate",
    "raw_read_error_rate": "raw_read_error_rate",
    "5": "reallocated_sector_ct",
    "05": "reallocated_sector_ct",
    "reallocated_sector_ct": "reallocated_sector_ct",
    "reallocated_sectors_count": "reallocated_sector_ct",
    "9": "power_on_hours",
    "09": "power_on_hours",
    "power_on_hours": "power_on_hours",
    "power_on_time": "power_on_hours",
    "12": "power_cycle_count",
    "power_cycle_count": "power_cycle_count",
    "187": "reported_uncorrect",
    "reported_uncorrect": "reported_uncorrect",
    "reported_uncorrectable_errors": "reported_uncorrect",
    "188": "command_timeout",
    "command_timeout": "command_timeout",
    "194": "temperature_celsius",
    "temperature_celsius": "temperature_celsius",
    "airflow_temperature_cel": "temperature_celsius",
    "197": "current_pending_sector",
    "current_pending_sector": "current_pending_sector",
    "current_pending_sector_count": "current_pending_sector",
    "198": "offline_uncorrectable",
    "offline_uncorrectable": "offline_uncorrectable",
    "offline_unc呆": "offline_uncorrectable",
    "199": "udma_crc_error_count",
    "udma_crc_error_count": "udma_crc_error_count",
    "231": "wear_leveling_count",
    "233": "wear_leveling_count",
    "wear_leveling_count": "wear_leveling_count",
    "media_wearout_indicator": "wear_leveling_count",
    "critical_warning": "nvme_critical_warning",
    "nvme_critical_warning": "nvme_critical_warning",
    "temperature": "nvme_temperature",
    "nvme_temperature": "nvme_temperature",
    "available_spare": "nvme_available_spare",
    "nvme_available_spare": "nvme_available_spare",
    "percentage_used": "nvme_percentage_used",
    "nvme_percentage_used": "nvme_percentage_used",
    "data_units_read": "nvme_data_units_read",
    "nvme_data_units_read": "nvme_data_units_read",
    "data_units_written": "nvme_data_units_written",
    "nvme_data_units_written": "nvme_data_units_written",
    "media_errors": "nvme_media_errors",
    "media_and_data_integrity_errors": "nvme_media_errors",
    "nvme_media_errors": "nvme_media_errors",
    "num_err_log_entries": "nvme_error_log_entries",
    "error_information_log_entries": "nvme_error_log_entries",
    "nvme_error_log_entries": "nvme_error_log_entries",
}


def _normalize_key(raw_key: str) -> str:
    cleaned = re.sub(r"[^a-z0-9]+", "_", raw_key.strip().lower()).strip("_")
    return cleaned


def get_smart_description(
    attribute_key: str | int,
    *,
    lang: str = "pl",
    fallback_label: str | None = None,
) -> dict[str, str]:
    """Zwraca {'title': ..., 'desc': ...} dla zadanego klucza S.M.A.R.T. w języku 'pl' lub 'en'."""
    use_lang = "en" if str(lang).lower().startswith("en") else "pl"
    raw_str = str(attribute_key).strip()
    norm = _normalize_key(raw_str)

    # Spróbuj dopasować prefiks liczbowy (np. "05 Reallocated Sectors" -> "05")
    prefix_match = re.match(r"^0*(\d+)", raw_str)
    canonical = (
        _ALIASES.get(norm)
        or (
            _ALIASES.get(prefix_match.group(1))
            if prefix_match and prefix_match.group(1) in _ALIASES
            else None
        )
        or norm
    )

    entry = SMART_DESCRIPTIONS.get(canonical)
    if entry and use_lang in entry:
        return dict(entry[use_lang])

    title = fallback_label or raw_str or canonical
    if use_lang == "en":
        desc = (
            f"S.M.A.R.T. / health attribute '{title}'. "
            "Compare raw and normalized values against drive vendor thresholds and monitor changes over time."
        )
    else:
        desc = (
            f"Atrybut S.M.A.R.T. / diagnostyczny „{title}”. "
            "Porównuj wartość surową i znormalizowaną względem progów producenta oraz obserwuj zmiany w czasie."
        )
    return {"title": title, "desc": desc}


def format_smart_tooltip(
    attribute_key: str | int,
    *,
    lang: str = "pl",
    fallback_label: str | None = None,
    extra: dict[str, Any] | None = None,
) -> str:
    """Buduje tekst tooltipa (po najechaniu myszką) wraz ze wskazówką o kliknięciu przycisku '?'."""
    use_lang = "en" if str(lang).lower().startswith("en") else "pl"
    info = get_smart_description(attribute_key, lang=use_lang, fallback_label=fallback_label)
    hint = (
        "(Click '?' for full details in a pop-up bubble)"
        if use_lang == "en"
        else "(Kliknij „?${” aby otworzyć pełny opis w chmurce)"
    ).replace("${", "")
    lines = [info["title"], info["desc"]]
    if extra:
        extras_txt = ", ".join(f"{k}: {v}" for k, v in extra.items() if v is not None and v != "")
        if extras_txt:
            lines.append(extras_txt)
    lines.append(hint)
    return "\n".join(lines)
