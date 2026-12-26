#!/usr/bin/env bash
# Install gnome-auto-scanner for the current Ubuntu GNOME user.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PREFIX="${XDG_DATA_HOME:-$HOME/.local/share}/gnome-auto-scanner"
VENV="$PREFIX/venv"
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
echo "Required Ubuntu packages:"
echo "  sudo apt install sane-utils python3-gi python3-gi-cairo python3-pil python3-img2pdf \\"
echo "    gir1.2-gtk-3.0 gir1.2-ayatanaappindicator3-0.1 libnotify-bin python3-venv"
echo

missing=0
for pkg_cmd in scanimage python3; do
  if ! need_cmd "$pkg_cmd"; then
    echo "Missing command: $pkg_cmd"
    missing=1
  fi
done
if ! python3 -c "import gi" >/dev/null 2>&1; then
  echo "Missing python3-gi"
  missing=1
fi
if [[ "$missing" -eq 1 ]]; then
  echo "Install the apt packages above, then re-run ./install.sh"
  exit 1
fi

mkdir -p "$PREFIX" "$BIN_DIR" "$APP_DIR" "$AUTOSTART_DIR" "$SYSTEMD_DIR" "$CONFIG_DIR"

python3 -m venv --system-site-packages "$VENV"
"$VENV/bin/pip" install --upgrade pip >/dev/null
"$VENV/bin/pip" install "$ROOT"

ln -sfn "$VENV/bin/gnome-auto-scanner" "$BIN_DIR/gnome-auto-scanner"

install -m 644 "$ROOT/packaging/gnome-auto-scanner.desktop" "$APP_DIR/gnome-auto-scanner.desktop"
install -m 644 "$ROOT/packaging/gnome-auto-scanner.desktop" "$AUTOSTART_DIR/gnome-auto-scanner.desktop"
install -m 644 "$ROOT/packaging/gnome-auto-scanner.service" "$SYSTEMD_DIR/gnome-auto-scanner.service"

# Point desktop entries at the installed binary.
sed -i "s|^Exec=.*|Exec=$BIN_DIR/gnome-auto-scanner|" "$APP_DIR/gnome-auto-scanner.desktop"
sed -i "s|^Exec=.*|Exec=$BIN_DIR/gnome-auto-scanner|" "$AUTOSTART_DIR/gnome-auto-scanner.desktop"
sed -i "s|^ExecStart=.*|ExecStart=$BIN_DIR/gnome-auto-scanner|" "$SYSTEMD_DIR/gnome-auto-scanner.service"

if [[ ! -f "$CONFIG_DIR/config.toml" ]]; then
  "$VENV/bin/python" - <<'PY'
from gnome_auto_scanner.config import AppConfig, save_config
save_config(AppConfig())
print("Wrote default config")
PY
fi

if command -v systemctl >/dev/null 2>&1; then
  systemctl --user daemon-reload || true
fi

echo
echo "Installed gnome-auto-scanner."
echo "  Binary:     $BIN_DIR/gnome-auto-scanner"
echo "  Config:     $CONFIG_DIR/config.toml"
echo "  Logs:       ${XDG_STATE_HOME:-$HOME/.local/state}/gnome-auto-scanner/scanner.log"
echo "  Autostart:  $AUTOSTART_DIR/gnome-auto-scanner.desktop"
echo
echo "Start now with:  $BIN_DIR/gnome-auto-scanner"
echo "Optional systemd user service:"
echo "  systemctl --user enable --now gnome-auto-scanner.service"
echo
echo "Make sure $BIN_DIR is on your PATH."
