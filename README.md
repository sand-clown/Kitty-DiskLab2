<p align="center">
  <img src="assets/logo.svg" alt="Kitty-DiskLab2 Logo" width="96" height="96"/>
</p>

# Kitty-DiskLab2 (v1.0.2)

*Bo każdy podejrzany sektor trzeba najpierw porządnie obwąchać łapką.* 🐱💾

Narzędzie diagnostyczne do skanowania powierzchni dysków (**NVMe**, **SSD SATA**, **mSATA**, **HDD**, **USB**) w **Python + PySide6** z obsługą **PL / EN**, dynamiczną kalibracją, wykresem **0%–100%**, **S.M.A.R.T.** oraz siatką sektorów na żywo.

## Funkcje
- **Wykrywanie profilu nośnika**: rozróżnia NVMe, mSATA, SSD SATA oraz HDD (z odczytem RPM i oznaczeniem transportu USB).
- **Wykres na żywo (0% – 100%)**: mediana przepustowości (MB/s), czasy dostępu (ms), lokalna analiza anomalii oraz legenda i pomoc (`?`).
- **Siatka sektorów**: podgląd bloków na żywo, płynne autoprzejawianie bez zatrzymywania skanu, inspektor wybranego bloku i odkliknięcie wyboru.
- **Okno „O programie”**: zawiera logo, opis, informację o licencji oraz dane kontaktowe i repozytorium.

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
