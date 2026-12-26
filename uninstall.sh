#!/usr/bin/env bash
# Remove the current user's gnome-auto-scanner install. Config, logs, and scans are kept.
set -euo pipefail

BIN="$HOME/.local/bin/gnome-auto-scanner"
APP_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
AUTOSTART_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/autostart"
SYSTEMD_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"
PREFIX="${XDG_DATA_HOME:-$HOME/.local/share}/gnome-auto-scanner"

if command -v systemctl >/dev/null 2>&1; then
  systemctl --user disable --now gnome-auto-scanner.service >/dev/null 2>&1 || true
fi

if pgrep -f "gnome-auto-scanner" >/dev/null 2>&1; then
  pkill -f "gnome-auto-scanner" || true
fi

if command -v uv >/dev/null 2>&1; then
  uv tool uninstall gnome-auto-scanner >/dev/null 2>&1 || true
fi

rm -f "$BIN"
rm -f "$APP_DIR/gnome-auto-scanner.desktop"
rm -f "$AUTOSTART_DIR/gnome-auto-scanner.desktop"
rm -f "$SYSTEMD_DIR/gnome-auto-scanner.service"
rm -rf "$PREFIX"

if command -v systemctl >/dev/null 2>&1; then
  systemctl --user daemon-reload || true
fi

echo "Uninstalled gnome-auto-scanner."
echo "Kept config, logs, and scanned PDFs."
echo "To remove those too:"
echo "  rm -rf ${XDG_CONFIG_HOME:-$HOME/.config}/gnome-auto-scanner"
echo "  rm -rf ${XDG_STATE_HOME:-$HOME/.local/state}/gnome-auto-scanner"
echo "  rm -rf ${XDG_CACHE_HOME:-$HOME/.cache}/gnome-auto-scanner"
