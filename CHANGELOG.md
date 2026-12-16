# Changelog

All notable changes to Kitty-DiskLab2 are documented in this file.

Wszystkie istotne zmiany w projekcie Kitty-DiskLab2 są dokumentowane w tym pliku.


## [1.1.10] - 2026-12-16

### Polski

- Rozbudowano obsługę wyników skanowania o inkrementalne statystyki i agregację wizualną próbek.
- Zoptymalizowano odświeżanie wykresu na żywo, oddzielając dane wizualizacyjne od pełnego zapisu próbek.
- Wykres transferu prezentuje wartości minimalne, średnie i maksymalne w przestrzennych przedziałach skanowania.
- Rozdzielono obsługę danych RWA, analizy KAT i generowania raportów GR.
- Rozszerzono zestaw testów dotyczących statystyk skanowania, agregacji wykresu oraz przepływu danych RWA/KAT.
- Poprawiono obsługę końcowego stanu skanowania i przypadków UNC.

### English

- Extended scan result handling with incremental statistics and visual sample aggregation.
- Optimized live chart refresh by separating visualization data from the complete sample record.
- The throughput chart presents minimum, average and maximum values across spatial scan buckets.
- Separated RWA data handling, KAT analysis and GR report generation.
- Extended tests for scan statistics, chart aggregation and the RWA/KAT data pipeline.
- Improved final scan state handling and UNC-related behavior.

## [1.1.3] - 2026-12-15
- Dodano moduł `macacz.py` jako wspólne źródło informacji o typie nośnika i warstwie połączenia.
- Zintegrowano `macacz` z `device_profile.py`, `assessment.py` oraz `ui/summary_dialog.py`.
- Przeniesiono testy raportu i przycisku podsumowania na `unittest` oraz dodano testy `macacz`.

## 1.1.2 (2026-12-14)
- Uporządkowano układ raportu podsumowania w oknie `ScanSummaryDialog` przy zachowaniu sekcji `[1.]`–`[5.]` i przeliczeń sektorów `512 B` / `4096 B`.
- Poprawiono podświetlanie liczników zerowych (`SLOW=0`, `UNC=0`) oraz eksport raportów TXT/JSON.

## [1.1.1] - 2026-12-14

### Polski

- Dodano automatyczny przeskok po błędach odczytu/UNC w trybie sekwencyjnym na kolejną wyrównaną granicę `1 MiB` (z przycięciem do końca zakresu) bez przerywania skanu.
- Rozdzielono postęp adresowy (`done_bytes`) od faktycznie odczytanych bajtów (`measured_bytes`), dzięki czemu prędkość i `ETA` nie zawyżają się po skokach `UNC`.
- Zoptymalizowano siatkę sektorów (`ui/tab_grid.py`), okno podsumowania (`ui/summary_dialog.py`), ocenę dysku (`assessment.py`) oraz odczyt S.M.A.R.T. (`smart_reader.py`).
- Dodano testy jednostkowe dla skoków `UNC`, `ETA` oraz wznowienia skanu (`resume=True`) i zaktualizowano okno `About`.

### English

- Added sequential skip-on-error (`UNC` / `OSError`) to the next aligned `1 MiB` boundary (clamped to `end_offset`) without aborting the scan.
- Separated address progress (`done_bytes`) from actually read bytes (`measured_bytes`) so throughput and `ETA` stay accurate across `UNC` skips.
- Optimized sector grid rendering (`ui/tab_grid.py`), summary dialog (`ui/summary_dialog.py`), drive assessment (`assessment.py`), and S.M.A.R.T. reading (`smart_reader.py`).
- Added unit tests for `UNC` skipping, `ETA`, and scan resumption (`resume=True`), and updated the `About` dialog.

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
