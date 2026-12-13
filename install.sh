#!/usr/bin/env bash
set -euo pipefail

APP_NAME="kitty-disklab2"
APP_DIR="/opt/${APP_NAME}"
DESKTOP_FILE="/usr/share/applications/${APP_NAME}.desktop"
ICON_TARGET="/usr/share/icons/hicolor/256x256/apps/${APP_NAME}.png"
SRC_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

need_root() {
  if [ "${EUID:-$(id -u)}" -ne 0 ]; then
    echo "Uruchom instalator przez sudo: sudo ./install.sh"
    exit 1
  fi
}

find_apt_pkg() {
  local pattern="$1"
  apt-cache pkgnames 2>/dev/null | grep -E "$pattern" | head -n 1 || true
}

ensure_system_tools() {
  local missing_pkgs=()

  if ! command -v lsblk >/dev/null 2>&1; then
    pkg="$(find_apt_pkg '^util-linux$')"
    [ -n "$pkg" ] && missing_pkgs+=("$pkg")
  fi

  if ! command -v smartctl >/dev/null 2>&1; then
    pkg="$(find_apt_pkg '^smartmontools$')"
    [ -n "$pkg" ] && missing_pkgs+=("$pkg")
  fi

  if ! command -v python3 >/dev/null 2>&1; then
    pkg="$(find_apt_pkg '^python3$')"
    [ -n "$pkg" ] && missing_pkgs+=("$pkg")
  fi

  if ! python3 -m venv --help >/dev/null 2>&1; then
    pkg="$(find_apt_pkg '^python3([0-9]+\.[0-9]+)?-venv$')"
    [ -n "$pkg" ] && missing_pkgs+=("$pkg")
  fi

  if ! command -v pip3 >/dev/null 2>&1 && ! python3 -m pip --version >/dev/null 2>&1; then
    pkg="$(find_apt_pkg '^python3-pip$')"
    [ -n "$pkg" ] && missing_pkgs+=("$pkg")
  fi

  if [ "${#missing_pkgs[@]}" -gt 0 ]; then
    echo "Instaluję brakujące pakiety systemowe: ${missing_pkgs[*]}"
    apt-get update -qq
    apt-get install -y "${missing_pkgs[@]}"
  fi
}

install_app_files() {
  mkdir -p "$APP_DIR"
  rsync -a --delete \
    --exclude=".git" \
    --exclude=".venv" \
    --exclude="__pycache__" \
    --exclude="*.pyc" \
    --exclude="reports" \
    --exclude="baselines" \
    --exclude="pkg-build" \
    --exclude="*.deb" \
    "$SRC_DIR/" "$APP_DIR/"
}

setup_venv() {
  if [ ! -x "${APP_DIR}/.venv/bin/python" ]; then
    python3 -m venv "${APP_DIR}/.venv"
  fi
  "${APP_DIR}/.venv/bin/pip" install --upgrade pip -q
  if [ -f "${APP_DIR}/requirements.txt" ]; then
    "${APP_DIR}/.venv/bin/pip" install -r "${APP_DIR}/requirements.txt"
  else
    "${APP_DIR}/.venv/bin/pip" install "PySide6>=6.6"
  fi
}

install_launcher() {
  cat <<'EOF' > /usr/local/bin/kitty-disklab2
#!/usr/bin/env bash
set -u

APP_DIR="/opt/kitty-disklab2"
PY_BIN="${APP_DIR}/.venv/bin/python"
MAIN_PY="${APP_DIR}/main.py"

UID_NUM="$(id -u)"
RUNTIME_DIR="${XDG_RUNTIME_DIR:-/run/user/${UID_NUM}}"
DISP_VAL="${DISPLAY:-:0}"
WAYLAND_VAL="${WAYLAND_DISPLAY:-}"
XAUTH_VAL="${XAUTHORITY:-${HOME}/.Xauthority}"

if [ "${EUID:-0}" -eq 0 ]; then
  exec env \
    APP_DIR="$APP_DIR" \
    DISPLAY="$DISP_VAL" \
    WAYLAND_DISPLAY="$WAYLAND_VAL" \
    XDG_RUNTIME_DIR="$RUNTIME_DIR" \
    XAUTHORITY="$XAUTH_VAL" \
    "$PY_BIN" "$MAIN_PY" "$@"
fi

exec sudo -k env \
  APP_DIR="$APP_DIR" \
  DISPLAY="$DISP_VAL" \
  WAYLAND_DISPLAY="$WAYLAND_VAL" \
  XDG_RUNTIME_DIR="$RUNTIME_DIR" \
  XAUTHORITY="$XAUTH_VAL" \
  "$PY_BIN" "$MAIN_PY" "$@"
EOF
  chmod +x /usr/local/bin/kitty-disklab2
}

install_desktop_and_icon() {
  mkdir -p "$(dirname "$ICON_TARGET")" "$(dirname "$DESKTOP_FILE")"

  local found_icon=""
  for candidate in \
    "${SRC_DIR}/assets/kitty-disklab2.png" \
    "${SRC_DIR}/assets/icon.png" \
    "${SRC_DIR}/kitty-disklab2.png"
  do
    if [ -f "$candidate" ]; then
      found_icon="$candidate"
      break
    fi
  done

  if [ -n "$found_icon" ]; then
    cp "$found_icon" "$ICON_TARGET"
  elif [ ! -f "$ICON_TARGET" ]; then
    "${APP_DIR}/.venv/bin/python" - "$ICON_TARGET" <<'PY'
import sys
from PySide6.QtGui import QColor, QFont, QGuiApplication, QImage, QPainter

_app = QGuiApplication(sys.argv)
out_path = sys.argv[1]
img = QImage(256, 256, QImage.Format.Format_ARGB32)
img.fill(QColor("#1e2430"))
painter = QPainter(img)
painter.setRenderHint(QPainter.RenderHint.Antialiasing)
painter.setBrush(QColor("#3b82f6"))
painter.setPen(QColor("#93c5fd"))
painter.drawRoundedRect(18, 18, 220, 220, 36, 36)
painter.setPen(QColor("#ffffff"))
font = QFont("Sans", 64, QFont.Weight.Bold)
painter.setFont(font)
painter.drawText(img.rect(), 0x0084, "KD2")
painter.end()
img.save(out_path, "PNG")
PY
  fi

  if [ -f "${SRC_DIR}/kitty-disklab2.desktop" ]; then
    cp "${SRC_DIR}/kitty-disklab2.desktop" "$DESKTOP_FILE"
  fi

  command -v update-desktop-database >/dev/null 2>&1 && update-desktop-database /usr/share/applications >/dev/null 2>&1 || true
  command -v gtk-update-icon-cache >/dev/null 2>&1 && gtk-update-icon-cache -f -t /usr/share/icons/hicolor >/dev/null 2>&1 || true
}

need_root
ensure_system_tools
install_app_files
setup_venv
install_launcher
install_desktop_and_icon
echo "Zainstalowano ${APP_NAME} w ${APP_DIR} oraz dodano aktywator ${DESKTOP_FILE}."
