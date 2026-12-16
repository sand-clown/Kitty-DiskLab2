<p align="center">
  <img src="assets/logo.svg" alt="Kitty-DiskLab2 Logo" width="96" height="96"/>
</p>

# Kitty-DiskLab2 (v1.1.10)

*Podejrzany sektor? Najpierw obwąchać, potem dotknąć łapką.* 🐱💾

Narzędzie diagnostyczne do skanowania powierzchni dysków (**NVMe**, **SSD SATA**, **mSATA**, **HDD**, **USB**) w **Python + PySide6** z obsługą **PL / EN**, dynamiczną kalibracją, wykresem **0%–100%**, **S.M.A.R.T.** oraz siatką sektorów na żywo.

## Funkcje
- **Wykrywanie profilu nośnika**: rozróżnia NVMe, mSATA, SSD SATA oraz HDD (z odczytem RPM i oznaczeniem transportu USB).
- **Wykres na żywo (0% – 100%)**: rozkład transferu (minimum, średnia, maksimum) w czasie skanowania oraz legenda i pomoc (`?`).
- **Siatka sektorów**: podgląd bloków na żywo, płynne autoprzejawianie bez zatrzymywania skanu, inspektor wybranego bloku i odkliknięcie wyboru.
- **Okno „O programie”**: zawiera logo, opis, informację o licencji oraz dane kontaktowe i repozytorium.

## Zakres funkcjonalny i bezpieczeństwo

**Aktualna wersja 1.1.10 obsługuje wyłącznie operacje odczytu.**

Program umożliwia diagnostykę dysków, odczyt danych S.M.A.R.T., skanowanie powierzchni oraz analizę parametrów odczytu. Nie wykonuje operacji modyfikujących zawartość nośników.

W kolejnych wersjach planowane jest stopniowe rozszerzanie funkcjonalności o operacje serwisowe, między innymi:

- zapis danych na nośnikach,
- zerowanie dysków,
- testy zapisu i odczytu,
- dodatkowe operacje diagnostyczne i serwisowe.

Operacje ingerujące w zawartość dysku będą wprowadzane stopniowo, z odpowiednimi zabezpieczeniami i wyraźnym potwierdzeniem użytkownika.

**Priorytetem projektu jest bezpieczeństwo danych oraz świadoma kontrola nad wykonywanymi operacjami.**

## Jak działa aplikacja

Kitty-DiskLab2 jest aplikacją graficzną integrującą własną logikę diagnostyczną z narzędziami i mechanizmami systemu Linux.

Nie implementuje od podstaw wszystkich funkcji komunikacji z urządzeniami. Wykorzystuje istniejące narzędzia systemowe do identyfikacji dysków i pobierania danych diagnostycznych, a następnie przetwarza, analizuje i prezentuje uzyskane informacje we własnym interfejsie.

Własna warstwa aplikacji odpowiada między innymi za kalibrację pomiarów, skanowanie powierzchni, analizę parametrów odczytu, wykrywanie anomalii, interpretację danych S.M.A.R.T. oraz wizualizację wyników.

## Technologie i zależności

**Główne technologie:**
- **Python 3** — logika aplikacji, obsługa urządzeń, pomiary i analiza danych.
- **PySide6 / Qt** — interfejs graficzny, obsługa zdarzeń i wizualizacja wyników.

**Zewnętrzne narzędzia i mechanizmy systemowe:**
- **smartmontools (`smartctl`)** — odczyt danych S.M.A.R.T. i informacji diagnostycznych. Wyniki są pobierane również w formacie JSON.
- **util-linux (`lsblk`)** — wykrywanie urządzeń blokowych, ich parametrów, modeli i punktów montowania.
- **udev (`udevadm`)** — odczyt właściwości urządzeń i informacji o ich identyfikacji.
- **Polkit (`pkexec`)** — kontrolowane uzyskiwanie uprawnień wymaganych do dostępu do urządzeń.
- **Linux** — systemowe interfejsy dostępu do urządzeń blokowych, operacje wejścia/wyjścia i mechanizmy niskopoziomowe.

Wymienione narzędzia dostarczają funkcje systemowe i dane, natomiast logika diagnostyczna, kalibracja, analiza oraz interfejs użytkownika są częścią Kitty-DiskLab2.

## Wykorzystanie modeli językowych AI

Podczas projektowania i rozwoju Kitty-DiskLab2 wykorzystywano modele językowe (LLM) jako narzędzia wspomagające pracę programistyczną.

Modele były wykorzystywane między innymi do:
- analizy problemów technicznych i błędów,
- konsultowania projektu i sposobów implementacji,
- przygotowywania oraz modyfikowania fragmentów kodu,
- tworzenia i rozwijania testów,
- analizy wyników testów i proponowania poprawek,
- przygotowywania dokumentacji.

Wykorzystanie modeli LLM stanowiło wsparcie procesu rozwoju. Proponowane rozwiązania i wygenerowany kod podlegały weryfikacji, a działanie aplikacji było sprawdzane za pomocą testów oraz praktycznych prób.

## Kontakt i projekt
- **GitHub**: [sand-clown](https://github.com/sand-clown)
- **E-mail**: `sand-clown@niebieskiekran.pl`
- **Powiązany projekt**: [kicia-graf-local](https://github.com/sand-clown/kicia-graf-local)

## Licencja
Udostępniane na licencji **GNU General Public License v3.0 (GPLv3)** — zobacz [LICENSE](LICENSE).

## Instalacja

Pakiet binarny jest przygotowany dla systemów Linux x86_64 (amd64).

1. Pobierz plik `kitty-disklab2_1.1.10-6_amd64.deb` z sekcji Releases repozytorium GitHub.
2. Otwórz terminal w katalogu pobranego pliku.
3. Zainstaluj aplikację:

   ```bash
   sudo apt install ./kitty-disklab2_1.1.10-6_amd64.deb
   ```

Po instalacji uruchom Kitty-DiskLab2 z menu aplikacji.
Diagnostyka urządzeń wymaga uwierzytelnienia przez Polkit.

## Zrzuty ekranu

### Główne okno i diagnostyka S.M.A.R.T.

![Główne okno Kitty-DiskLab2](screenshots/01-main-window-smart.png)

### Siatka sektorów podczas skanowania

![Siatka sektorów](screenshots/02-sector-grid.png)

### Wykres parametrów odczytu

![Wykres skanowania](screenshots/03-scan-chart.png)

---

## 🇬🇧 English

### About

**Kitty-DiskLab2** is a Linux desktop application for storage device diagnostics. It provides disk surface scanning, real-time read performance monitoring and S.M.A.R.T. diagnostics.

Supported devices include HDD, SATA SSD, mSATA, NVMe and USB-connected drives.

The application is written in Python using PySide6 and supports both Polish and English interfaces.

### Main features

- **Device detection** — identification of storage devices and their profiles.
- **S.M.A.R.T. diagnostics** — reading and displaying disk diagnostic attributes.
- **Surface scanning** — reading blocks from storage devices.
- **Dynamic calibration** — adapting measurements to the characteristics of the tested device.
- **Live performance chart** — minimum, average and maximum read throughput during scanning.
- **Anomaly analysis** — local analysis of read measurements.
- **Sector grid** — live visualization of scanned blocks, automatic scrolling and selected block inspection.
- **PL / EN interface** — Polish and English language support.

### Functional scope and safety

**Version 1.1.10 currently supports read-only operations.**

The application provides disk diagnostics, S.M.A.R.T. data reading, surface scanning and read performance analysis. It does not modify the contents of storage devices.

Future versions are planned to gradually introduce additional service operations, including:

- writing data to storage devices,
- disk zero-filling,
- write and read testing,
- additional diagnostic and maintenance operations.

Operations that modify disk contents will be introduced gradually, with appropriate safeguards and explicit user confirmation.

**Data safety and user control over all operations are key project priorities.**

### Installation

The Debian package is prepared for Linux systems with **amd64 (x86_64)** architecture.

1. Visit the [GitHub Releases](https://github.com/sand-clown/Kitty-DiskLab2/releases) page.
2. Download `kitty-disklab2_1.1.10-6_amd64.deb`.
3. Install the package using:

```bash
sudo apt install ./kitty-disklab2_1.1.10-6_amd64.deb
```

Launch the application from your desktop application menu.

Access to storage devices for diagnostics is handled through Polkit authentication.

### How the application works

Kitty-DiskLab2 is a graphical application that combines its own diagnostic logic with existing Linux system tools and interfaces.

It does not reimplement every low-level device communication function from scratch. Instead, it uses system utilities to identify storage devices and retrieve diagnostic information. The application then processes, analyzes and presents this information through its own interface.

The application implements its own measurement calibration, surface scanning, read performance analysis, anomaly detection, S.M.A.R.T. interpretation and result visualization.

### Technologies and dependencies

**Core technologies:**
- **Python 3** — application logic, device handling, measurements and data analysis.
- **PySide6 / Qt** — graphical interface, event handling and result visualization.

**External tools and system components:**
- **smartmontools (`smartctl`)** — retrieving S.M.A.R.T. data and diagnostic information, including JSON output.
- **util-linux (`lsblk`)** — discovering block devices, their properties, models and mount points.
- **udev (`udevadm`)** — retrieving device properties and identification information.
- **Polkit (`pkexec`)** — controlled privilege elevation required for device access.
- **Linux** — system interfaces for block device access and low-level input/output operations.

These tools provide system-level functionality and diagnostic data. The application’s diagnostic logic, calibration, analysis and user interface are implemented within Kitty-DiskLab2.

### AI-assisted development

Large Language Models (LLMs) were used as development-support tools during the design and implementation of Kitty-DiskLab2.

Their use included:
- analyzing technical problems and software errors,
- discussing architecture and implementation approaches,
- preparing and modifying code,
- creating and extending tests,
- analyzing test results and proposing improvements,
- preparing project documentation.

LLMs supported the development process but did not replace verification. Proposed solutions and generated code were reviewed, while application behavior was checked through tests and practical use.

### License

Distributed under the **GNU General Public License v3.0 (GPLv3)**. See [LICENSE](LICENSE).

### Contact and project

- **GitHub:** [Kitty-DiskLab2](https://github.com/sand-clown/Kitty-DiskLab2)
- **Author:** [sand-clown](https://github.com/sand-clown)
- **E-mail:** sand-clown@niebieskiekran.pl
- **Related project:** [Kicia Graf Local](https://github.com/sand-clown/kicia-graf-local)
