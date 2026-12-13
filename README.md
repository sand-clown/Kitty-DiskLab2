<p align="center">
  <img src="assets/logo.svg" alt="Kitty-DiskLab2 Logo" width="96" height="96"/>
</p>

# Kitty-DiskLab2 (v1.0.2)

*Podejrzany sektor? Najpierw obwąchać, potem dotknąć łapką.* 🐱💾

Narzędzie diagnostyczne do skanowania powierzchni dysków (**NVMe**, **SSD SATA**, **mSATA**, **HDD**, **USB**) w **Python + PySide6** z obsługą **PL / EN**, dynamiczną kalibracją, wykresem **0%–100%**, **S.M.A.R.T.** oraz siatką sektorów na żywo.

## Funkcje
- **Wykrywanie profilu nośnika**: rozróżnia NVMe, mSATA, SSD SATA oraz HDD (z odczytem RPM i oznaczeniem transportu USB).
- **Wykres na żywo (0% – 100%)**: mediana przepustowości (MB/s), czasy dostępu (ms), lokalna analiza anomalii oraz legenda i pomoc (`?`).
- **Siatka sektorów**: podgląd bloków na żywo, płynne autoprzejawianie bez zatrzymywania skanu, inspektor wybranego bloku i odkliknięcie wyboru.
- **Okno „O programie”**: zawiera logo, opis, informację o licencji oraz dane kontaktowe i repozytorium.

## Zakres funkcjonalny i bezpieczeństwo

**Aktualna wersja 1.0.2 obsługuje wyłącznie operacje odczytu.**

Program umożliwia diagnostykę dysków, odczyt danych S.M.A.R.T., skanowanie powierzchni oraz analizę parametrów odczytu. Nie wykonuje operacji modyfikujących zawartość nośników.

W kolejnych wersjach planowane jest stopniowe rozszerzanie funkcjonalności o operacje serwisowe, między innymi:

- zapis danych na nośnikach,
- zerowanie dysków,
- testy zapisu i odczytu,
- dodatkowe operacje diagnostyczne i serwisowe.

Operacje ingerujące w zawartość dysku będą wprowadzane stopniowo, z odpowiednimi zabezpieczeniami i wyraźnym potwierdzeniem użytkownika.

**Priorytetem projektu jest bezpieczeństwo danych oraz świadoma kontrola nad wykonywanymi operacjami.**

## Kontakt i projekt
- **GitHub**: [sand-clown](https://github.com/sand-clown)
- **E-mail**: `sand-clown@niebieskiekran.pl`
- **Powiązany projekt**: [kicia-graf-local](https://github.com/sand-clown/kicia-graf-local)

## Licencja
Udostępniane na licencji **GNU General Public License v3.0 (GPLv3)** — zobacz [LICENSE](LICENSE).

## Instalacja

Pakiet binarny jest przygotowany dla systemów Linux x86_64 (amd64).

1. Pobierz plik `kitty-disklab2_1.0.2_amd64.deb` z sekcji Releases repozytorium GitHub.
2. Otwórz terminal w katalogu pobranego pliku.
3. Zainstaluj aplikację:

   ```bash
   sudo apt install ./kitty-disklab2_1.0.2_amd64.deb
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
- **Live performance chart** — read throughput and access time measurements during scanning.
- **Anomaly analysis** — local analysis of read measurements.
- **Sector grid** — live visualization of scanned blocks, automatic scrolling and selected block inspection.
- **PL / EN interface** — Polish and English language support.

### Functional scope and safety

**Version 1.0.2 currently supports read-only operations.**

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
2. Download `kitty-disklab2_1.0.2_amd64.deb`.
3. Install the package using:

```bash
sudo apt install ./kitty-disklab2_1.0.2_amd64.deb
```

Launch the application from your desktop application menu.

Access to storage devices for diagnostics is handled through Polkit authentication.

### Technologies

- Python
- PySide6 / Qt
- Linux
- S.M.A.R.T. / smartmontools
- Direct block device reading

### License

Distributed under the **GNU General Public License v3.0 (GPLv3)**. See [LICENSE](LICENSE).

### Contact and project

- **GitHub:** [Kitty-DiskLab2](https://github.com/sand-clown/Kitty-DiskLab2)
- **Author:** [sand-clown](https://github.com/sand-clown)
- **E-mail:** sand-clown@niebieskiekran.pl
- **Related project:** [Kicia Graf Local](https://github.com/sand-clown/kicia-graf-local)
