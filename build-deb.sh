#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ARCH="$(dpkg --print-architecture)"
VERSION="$(sed -n 's/^Version: //p' "$ROOT/debian/control" | head -n1)"
PACKAGE="kitty-disklab2"

if [ "$ARCH" != "amd64" ]; then
    echo "Błąd: ta konfiguracja pakietu jest przygotowana dla amd64."
    exit 1
fi

for cmd in dpkg-deb rsync; do
    if ! command -v "$cmd" >/dev/null 2>&1; then
        echo "Brak wymaganego narzędzia: $cmd"
        exit 1
    fi
done

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

PKGROOT="$WORK/package"

mkdir -p \
    "$PKGROOT/opt/kitty-disklab2" \
    "$PKGROOT/DEBIAN"

# Kod aplikacji. Dane użytkownika, testy i środowiska lokalne
# nie są kopiowane do pakietu.
rsync -a \
    --exclude='.git/' \
    --exclude='/assert' \
    --exclude='.venv/' \
    --exclude='__pycache__/' \
    --exclude='*.pyc' \
    --exclude='*.bak-*' \
    --exclude='.pytest_cache/' \
    --exclude='.mypy_cache/' \
    --exclude='.ruff_cache/' \
    --exclude='reports/' \
    --exclude='baselines/' \
    --exclude='archive/' \
    --exclude='tests/' \
    --exclude='install_rwa_kat_gr.py' \
    --exclude='tools/import_bridge_diagnostic_session.py' \
    --exclude='dist/' \
    --exclude='kitty-disklab2.desktop' \
    --exclude='pkg-build/' \
    --exclude='debian/' \
    --exclude='packaging/' \
    --exclude='install.sh' \
    --exclude='build-deb.sh' \
    --exclude='.gitignore' \
    --exclude='*.deb' \
    "$ROOT/" "$PKGROOT/opt/kitty-disklab2/"

# Bezpieczne uprawnienia plików aplikacji:
# katalogi 0755, zwykłe pliki 0644, wykonywalne 0755.
find "$PKGROOT/opt/kitty-disklab2" -type d -exec chmod 0755 {} +
find "$PKGROOT/opt/kitty-disklab2" -type f -perm /111 -exec chmod 0755 {} +
find "$PKGROOT/opt/kitty-disklab2" -type f ! -perm /111 -exec chmod 0644 {} +


install -D -m 0644 "$ROOT/debian/control" \
    "$PKGROOT/DEBIAN/control"

install -D -m 0755 "$ROOT/debian/postinst" \
    "$PKGROOT/DEBIAN/postinst"

install -D -m 0755 "$ROOT/debian/postrm" \
    "$PKGROOT/DEBIAN/postrm"

install -D -m 0755 "$ROOT/packaging/kitty-disklab2" \
    "$PKGROOT/usr/bin/kitty-disklab2"

install -D -m 0644 "$ROOT/kitty-disklab2.desktop" \
    "$PKGROOT/usr/share/applications/kitty-disklab2.desktop"

install -D -m 0644 "$ROOT/assets/logo.svg" \
    "$PKGROOT/usr/share/icons/hicolor/scalable/apps/kitty-disklab2.svg"

install -D -m 0644 "$ROOT/debian/org.kiciadisklab.kitty-disklab2-package.policy" \
    "$PKGROOT/usr/share/polkit-1/actions/org.kiciadisklab.kitty-disklab2-package.policy"

mkdir -p "$ROOT/dist"

OUTPUT="$ROOT/dist/${PACKAGE}_${VERSION}_${ARCH}.deb"

chmod 0755 "$PKGROOT"

dpkg-deb --build --root-owner-group "$PKGROOT" "$OUTPUT"

# Kontrola zawartości — dane testowe nie mogą być w pakiecie.
if dpkg-deb --contents "$OUTPUT" |
    grep -E '/(reports|baselines|archive|tests|\.venv|__pycache__)/|/install_rwa_kat_gr\.py$' ; then
    echo "BŁĄD: wykryto niedozwolone dane w pakiecie."
    rm -f "$OUTPUT"
    exit 1
fi

echo

# Nowy loader musi być obecny, a importer jednorazowej sesji nie może
# trafiać do produkcyjnego pakietu.
if ! dpkg-deb --contents "$OUTPUT" |
    grep -F '/core/bridge_profile_paths.py' ; then
    echo "BŁĄD: brak core/bridge_profile_paths.py w pakiecie."
    rm -f "$OUTPUT"
    exit 1
fi

if ! dpkg-deb --contents "$OUTPUT" |
    grep -F '/ui/bridge_i18n.py' ; then
    echo "BŁĄD: brak ui/bridge_i18n.py w pakiecie."
    rm -f "$OUTPUT"
    exit 1
fi

if dpkg-deb --contents "$OUTPUT" |
    grep -F '/tools/import_bridge_diagnostic_session.py' ; then
    echo "BŁĄD: importer sesji diagnostycznej nie powinien być w pakiecie."
    rm -f "$OUTPUT"
    exit 1
fi

echo "========== ZBUDOWANO PAKIET =========="
dpkg-deb --info "$OUTPUT"
echo
echo "Plik: $OUTPUT"
echo "Rozmiar: $(du -h "$OUTPUT" | cut -f1)"
