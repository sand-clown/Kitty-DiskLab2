# Changelog

All notable changes to Kitty-DiskLab2 are documented in this file.

Wszystkie istotne zmiany w projekcie Kitty-DiskLab2 są dokumentowane w tym pliku.

## [1.1.0] - 2026-12-14

### Polski

- Dodano automatyczne i wymuszone odświeżanie listy urządzeń blokowych z zachowaniem danych S.M.A.R.T. dla znanych dysków oraz odczytem S.M.A.R.T. dla nowo podłączonych nośników (przy uprawnieniach root).
- Zoptymalizowano rysowanie wykresu skanowania poprzez agregację próbek po kubełkach (`bin_stats`) i wyróżnianie anomalii (`unc`, `suspect_run`, `access_issue`, `local_drop`) zamiast rysowania każdego surowego punktu.
- Ujednolicono numer wersji `1.1.0` w oparciu o `version.py` jako centralne źródło prawdy.

### English

- Added automatic and forced refresh of block devices while preserving existing S.M.A.R.T. data for known drives and querying S.M.A.R.T. for newly attached devices (when running as root).
- Improved scan chart rendering performance by aggregating samples into buckets (`bin_stats`) and highlighting anomalies (`unc`, `suspect_run`, `access_issue`, `local_drop`) instead of plotting every raw sample.
- Unified version `1.1.0` around `version.py` as the single source of truth.

## [1.0.2] - 2026-12-13

### Polski

- Naprawiono bezpośredni odczyt danych podczas skanowania powierzchni dysku.
- Poprawiono obsługę odczytu w mechanizmach skanowania i kalibracji.
- Rozszerzono dokumentację projektu o opis działania aplikacji, technologii i zależności.
- Dodano zrzuty ekranu prezentujące główne okno, siatkę sektorów i wykres skanowania.
- Doprecyzowano zakres funkcjonalny: wersja 1.0.2 obsługuje wyłącznie operacje odczytu.

### English

- Fixed direct data reading during disk surface scanning.
- Improved read handling in scanning and calibration mechanisms.
- Expanded project documentation with details about application architecture, technologies and dependencies.
- Added screenshots showing the main window, sector grid and scan chart.
- Clarified the functional scope: version 1.0.2 supports read-only operations.

---

## Historia zmian

Kolejne wydania będą dokumentowane poniżej, od najnowszego do najstarszego.
