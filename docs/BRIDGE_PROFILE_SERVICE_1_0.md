# Bridge Profile Service 1.0.0 — Kitty-DiskLab2

## Cel i odpowiedzialność

`core.bridge_profile_service` jest warstwą tylko do odczytu pomiędzy aktualną
identyfikacją USB/nośnika a pakietem profili USB-SATA. Nie wykonuje poleceń
sprzętowych, nie skanuje sektorów, nie zapisuje profili i nie modyfikuje dysków.

Usługa nie zastępuje `device_profile.py`. `DeviceProfile` opisuje nośnik i jego
połączenie; `BridgeProfileService` rozpoznaje osobno nadrzędny mostek USB.

## Pliki

- `core/usb_sata_profile_reader.py` — zamrożony, wewnętrzny moduł odczytu
  pakietu Profile Bundle 1.0.0 (API 1.0.1).
- `core/bridge_profile_service.py` — dopasowanie kontrolera i kombinacji
  mostek–nośnik oraz przygotowanie kontekstu dla RWA v2.
- `tests/test_bridge_profile_service.py` — testy regresyjne bez dysków.

## Użycie

```python
from core.bridge_profile_service import BridgeProfileService, attach_bridge_profile_to_rwa

service = BridgeProfileService.load("/path/to/usb_sata_profiles_1_0.zip")
resolution = service.resolve(
    controller_identity={
        "vid": "174c", "pid": "55aa", "bcd_device": "0100",
        "usb_serial": "123456789156",
    },
    device_identity={
        "model": "TEAM T253LE240G",
        "serial": "TPBF2006290020300431",
        "firmware": "SBFM61.3",
    },
)

if resolution.status == "MATCHED":
    rwa = attach_bridge_profile_to_rwa(rwa, resolution)
```

Można użyć `resolve_for_device_path()` do odczytu VID/PID/BCD/USB serial,
producenta, produktu, szybkości i sterownika z sysfs. Numer seryjny mostka
(`usb_serial`) jest odrębny od numeru seryjnego dysku (`device_identity.serial`).

## Statusy dopasowania

- `MATCHED` — dopasowano mostek i dokładną kombinację mostek–nośnik.
- `CONTROLLER_PROFILE_NOT_FOUND` — brak profilu kontrolera; nie oznacza braku obsługi.
- `DEVICE_COMBINATION_NOT_FOUND` — profil kontrolera istnieje, ale nie ma danych dla tego nośnika; nie wolno pożyczać możliwości innego HDD/SSD.
- `DEVICE_IDENTITY_INCOMPLETE` — dopasowano kontroler, ale brakuje modelu nośnika.
- `AMBIGUOUS_CONTROLLER_PROFILE` / `AMBIGUOUS_DEVICE_COMBINATION` — dane identyfikacyjne nie wystarczają do jednoznacznego dopasowania.
- `CONTROLLER_IDENTITY_INCOMPLETE` / `CONTROLLER_IDENTITY_INVALID` — nieprawidłowa lub niepełna tożsamość USB.

## Kontrakt RWA

`attach_bridge_profile_to_rwa()` zwraca kopię RWA, zachowując istniejące pola,
i dodaje `device.bridge_profile`. Domyślnie nie nadpisuje istniejącego
`device.bridge_profile`; wymaga jawnego `overwrite=True`.

Wewnątrz kontekstu:

- `lookup_status` opisuje dopasowanie profilu;
- `controller_profile` zawiera przenośną tożsamość mostka i obserwacje interfejsu;
- `device_combination` zawiera wyniki dla tej konkretnej kombinacji;
- `capabilities.*.status` pozostaje tekstowym statusem, nigdy booleanem;
- `raw_aggregate_status`, `latest_observation_status`, `scope`, podstawa i
  referencje dowodów są zachowane osobno;
- `limitations` opisuje statusy niepełne/niepotwierdzone; brak profilu nie jest
  interpretowany jako `UNSUPPORTED`.

Pole jest dodatkowym pod-obiektem w `device`, więc nie zmienia listy głównych
sekcji RWA v2. W tej iteracji nie zmieniamy `rwa_v2.py`, KAT ani GR. Kolejny
etap integracji powinien jawnie przekazywać tę informację przez adapter RWA,
wykorzystać ograniczenia w KAT i przedstawić je w GR.

## Odczyt tożsamości z sysfs

`discover_usb_bridge_identity()` rozwiązuje urządzenie blokowe (również
partycję) do nadrzędnego urządzenia USB i odczytuje identyfikatory oraz
obserwacje interfejsu. Ścieżki sysfs są oznaczane jako `host_observation` i
nie są używane jako klucz profilu. Sterownik i speed są obserwacjami aktualnego
połączenia, nie gwarancją możliwości kontrolera.

## Testy

```bash
pytest -q tests/test_bridge_profile_service.py
```

Testy używają atrap i tymczasowego sysfs. Nie wymagają `sudo` ani dostępu do
rzeczywistych dysków. Jeden test integracyjny odczytuje przykładowy pakiet,
jeżeli jest dostępny w środowisku testowym.
