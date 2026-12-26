#!/usr/bin/env bash
# Install gnome-auto-scanner for the current Ubuntu GNOME user via uv.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BIN_DIR="$HOME/.local/bin"
APP_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
AUTOSTART_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/autostart"
SYSTEMD_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"
CONFIG_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/gnome-auto-scanner"

need_cmd() {
  command -v "$1" >/dev/null 2>&1
}

echo "gnome-auto-scanner installer"
echo
echo "Required tools already expected on this machine:"
echo "  uv"
echo "  scanimage   (from sane-utils / Brother brscan5)"
echo
echo "No apt Python, GTK, GIR, or libnotify packages are required."
echo

missing=0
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
if [[ "$missing" -eq 1 ]]; then
  exit 1
fi

mkdir -p "$BIN_DIR" "$APP_DIR" "$AUTOSTART_DIR" "$SYSTEMD_DIR" "$CONFIG_DIR"

uv tool install --force "$ROOT"

install -m 644 "$ROOT/packaging/gnome-auto-scanner.desktop" "$APP_DIR/gnome-auto-scanner.desktop"
install -m 644 "$ROOT/packaging/gnome-auto-scanner.desktop" "$AUTOSTART_DIR/gnome-auto-scanner.desktop"
install -m 644 "$ROOT/packaging/gnome-auto-scanner.service" "$SYSTEMD_DIR/gnome-auto-scanner.service"

sed -i "s|^Exec=.*|Exec=$BIN_DIR/gnome-auto-scanner|" "$APP_DIR/gnome-auto-scanner.desktop"
sed -i "s|^Exec=.*|Exec=$BIN_DIR/gnome-auto-scanner|" "$AUTOSTART_DIR/gnome-auto-scanner.desktop"
sed -i "s|^ExecStart=.*|ExecStart=$BIN_DIR/gnome-auto-scanner|" "$SYSTEMD_DIR/gnome-auto-scanner.service"

if [[ ! -f "$CONFIG_DIR/config.toml" ]]; then
  uv run --directory "$ROOT" python - <<'PY'
from gnome_auto_scanner.config import AppConfig, save_config
save_config(AppConfig())
print("Wrote default config")
PY
fi

if command -v systemctl >/dev/null 2>&1; then
  systemctl --user daemon-reload || true
fi

echo
echo "Installed gnome-auto-scanner with uv."
echo "  Binary:     $BIN_DIR/gnome-auto-scanner"
echo "  Config:     $CONFIG_DIR/config.toml"
echo "  Logs:       ${XDG_STATE_HOME:-$HOME/.local/state}/gnome-auto-scanner/scanner.log"
echo "  Autostart:  $AUTOSTART_DIR/gnome-auto-scanner.desktop"
echo
echo "Start now with:  $BIN_DIR/gnome-auto-scanner"
echo "Or from a checkout:  uv run gnome-auto-scanner"
echo "Optional systemd user service:"
echo "  systemctl --user enable --now gnome-auto-scanner.service"
echo
echo "Make sure $BIN_DIR is on your PATH."
