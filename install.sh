#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ARCH="$(dpkg --print-architecture)"
DEB="$ROOT/dist/kitty-disklab2_1.0.1_${ARCH}.deb"

if [ ! -f "$DEB" ]; then
    echo "Nie znaleziono pakietu:"
    echo "$DEB"
    echo
    echo "Najpierw uruchom: ./build-deb.sh"
    exit 1
fi

if [ "${EUID:-$(id -u)}" -ne 0 ]; then
    exec sudo apt install "$DEB"
fi

exec apt install "$DEB"
