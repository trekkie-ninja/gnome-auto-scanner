#!/usr/bin/env bash
# Install gnome-auto-scanner for the current Ubuntu GNOME user via uv.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BIN_DIR="$HOME/.local/bin"
APP_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
AUTOSTART_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/autostart"
SYSTEMD_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"
CONFIG_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/gnome-auto-scanner"
STARTUP="${GNOME_AUTO_SCANNER_STARTUP:-}"
SKIP_TOOL_INSTALL="${GNOME_AUTO_SCANNER_SKIP_TOOL_INSTALL:-0}"

need_cmd() {
  command -v "$1" >/dev/null 2>&1
}

usage() {
  cat <<'EOF'
Usage: ./install.sh [--startup systemd|autostart|none]

Enables only one login startup method. Default: systemd when a systemd
user session is available, otherwise GNOME XDG autostart.
EOF
}

systemd_user_available() {
  command -v systemctl >/dev/null 2>&1 && systemctl --user show-environment >/dev/null 2>&1
}

choose_startup() {
  if [[ -n "$STARTUP" ]]; then
    return
  fi
  if systemd_user_available; then
    STARTUP="systemd"
  else
    STARTUP="autostart"
  fi
}

disable_systemd() {
  if command -v systemctl >/dev/null 2>&1; then
    systemctl --user disable --now gnome-auto-scanner.service >/dev/null 2>&1 || true
    systemctl --user daemon-reload >/dev/null 2>&1 || true
  fi
}

remove_autostart() {
  rm -f "$AUTOSTART_DIR/gnome-auto-scanner.desktop"
}

install_desktop() {
  local dest="$1"
  install -m 644 "$ROOT/packaging/gnome-auto-scanner.desktop" "$dest"
  sed -i "s|^Exec=.*|Exec=$BIN_DIR/gnome-auto-scanner|" "$dest"
}

install_service() {
  mkdir -p "$SYSTEMD_DIR"
  install -m 644 "$ROOT/packaging/gnome-auto-scanner.service" "$SYSTEMD_DIR/gnome-auto-scanner.service"
  sed -i "s|^ExecStart=.*|ExecStart=$BIN_DIR/gnome-auto-scanner|" "$SYSTEMD_DIR/gnome-auto-scanner.service"
}

configure_startup() {
  mkdir -p "$AUTOSTART_DIR" "$SYSTEMD_DIR"
  case "$STARTUP" in
    systemd)
      remove_autostart
      install_service
      if command -v systemctl >/dev/null 2>&1; then
        systemctl --user daemon-reload >/dev/null 2>&1 || true
        systemctl --user enable gnome-auto-scanner.service >/dev/null 2>&1 || true
      fi
      ;;
    autostart)
      disable_systemd
      install_desktop "$AUTOSTART_DIR/gnome-auto-scanner.desktop"
      ;;
    none)
      disable_systemd
      remove_autostart
      ;;
    *)
      echo "Unknown startup method: $STARTUP" >&2
      usage >&2
      exit 2
      ;;
  esac
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --startup)
      STARTUP="${2:-}"
      shift 2
      ;;
    --startup=*)
      STARTUP="${1#--startup=}"
      shift
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      echo "Unknown argument: $1" >&2
      usage >&2
      exit 2
      ;;
  esac
done

echo "gnome-auto-scanner installer"
echo
echo "Required tools already expected on this machine:"
echo "  uv"
echo "  scanimage   (from sane-utils / Brother brscan5)"
echo
echo "No apt Python, GTK, GIR, or libnotify packages are required."
echo

missing=0
if [[ "$SKIP_TOOL_INSTALL" != "1" ]]; then
  if ! need_cmd uv; then
    echo "Missing command: uv"
    echo "Install uv from https://docs.astral.sh/uv/getting-started/installation/"
    missing=1
  fi
  if ! need_cmd scanimage; then
    echo "Missing command: scanimage"
    echo "This app talks to the Brother DS-940DWe through the SANE scanimage tool you already use."
    missing=1
  fi
fi
if [[ "$missing" -eq 1 ]]; then
  exit 1
fi

choose_startup

mkdir -p "$BIN_DIR" "$APP_DIR" "$CONFIG_DIR"

if [[ "$SKIP_TOOL_INSTALL" != "1" ]]; then
  uv tool install --force "$ROOT"
fi

install_desktop "$APP_DIR/gnome-auto-scanner.desktop"
configure_startup

if [[ "$SKIP_TOOL_INSTALL" != "1" && ! -f "$CONFIG_DIR/config.toml" ]]; then
  uv run --directory "$ROOT" python - <<'PY'
from gnome_auto_scanner.config import AppConfig, save_config
save_config(AppConfig())
print("Wrote default config")
PY
fi

echo
echo "Installed gnome-auto-scanner with uv."
echo "  Binary:     $BIN_DIR/gnome-auto-scanner"
echo "  Config:     $CONFIG_DIR/config.toml"
echo "  Logs:       ${XDG_STATE_HOME:-$HOME/.local/state}/gnome-auto-scanner/scanner.log"
echo "  Startup:    $STARTUP"
echo
echo "Start now with:  $BIN_DIR/gnome-auto-scanner"
echo "Or from a checkout:  uv run gnome-auto-scanner"
echo "Switch startup later with:"
echo "  ./install.sh --startup systemd"
echo "  ./install.sh --startup autostart"
echo "  ./install.sh --startup none"
echo
echo "Make sure $BIN_DIR is on your PATH."
