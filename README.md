# gnome-auto-scanner

GNOME system tray app and background service for hands-free continuous scanning on a Brother DS-940DWe.

It watches the sheet-fed scanner, writes one timestamped PDF per sheet into `~/Nextcloud/scans/`, and recovers from empty feeders, sleep/unplug, hung `scanimage` processes, and transient SANE/USB errors without needing a terminal restart.

## Defaults

- Duplex (two-sided)
- 300 DPI
- Color
- One PDF per sheet
- Blank-page stripping **off** (downstream processing can drop blanks)
- Output: `~/Nextcloud/scans/`

The SANE quirks from the original `ds-scan` CLI are preserved: prefer `brother5:` / `brscan5` over `airscan:`, use the exact duplex/simplex source strings, and publish PDFs atomically so Nextcloud never sees a partial file.

## Ubuntu install

```bash
sudo apt update
sudo apt install sane-utils python3-gi python3-gi-cairo python3-pil python3-img2pdf \
  python3-venv gir1.2-gtk-3.0 gir1.2-ayatanaappindicator3-0.1 libnotify-bin
```

GNOME needs the AppIndicators extension (Ubuntu ships `gnome-shell-extension-appindicator`). Then:

```bash
git clone <this-repo>
cd gnome-auto-scanner
chmod +x install.sh uninstall.sh
./install.sh
```

`install.sh` creates a user virtualenv with system site packages (so PyGObject stays available), installs the tray app, writes a default config, and enables XDG autostart.

Start it immediately:

```bash
~/.local/bin/gnome-auto-scanner
```

Optional systemd user service:

```bash
systemctl --user enable --now gnome-auto-scanner.service
journalctl --user -u gnome-auto-scanner.service -f
```

Uninstall (keeps config, logs, and scans):

```bash
./uninstall.sh
```

## Tray controls

The icon and menu header show one of: Watching/Ready, Scanning, Paused, Waiting for Scanner, Jam / Cover Open, Error.

Menu actions:

- Status summary: state, scanner name, session count, last saved file
- Pause / Resume continuous watching
- Scan Once (works while paused)
- Duplex vs Simplex, blank-page skip, combine-stack mode
- Finalize Combined PDF / Discard Stack
- Color / Gray, DPI 200 / 300 / 600
- Open Scans Folder
- Reconnect / Rescan Devices
- Retry Now (after a recoverable error)
- View Log
- Desktop notifications toggle
- Quit

Empty-feeder polling stays quiet. Notifications fire for saved scans, disconnects, reconnects, jam/cover-open, and errors. A jam or cover-open condition produces a single desktop notification, not a stream of repeats while you clear the feeder.

## Configuration

Settings live in `~/.config/gnome-auto-scanner/config.toml` and are updated from the tray.

```toml
[scan]
duplex = true
dpi = 300
mode = "color"
skip_blank = false
combine = false
output_dir = "~/Nextcloud/scans"
device = ""
poll_interval = 1.5
sheet_timeout = 120.0
list_timeout = 20.0
reconnect_interval = 8.0
retry_backoff_max = 30.0
max_retries = 5
blank_coverage = 0.004

[ui]
notifications = true
paused = false
```

Logs rotate at `~/.local/state/gnome-auto-scanner/scanner.log` and also go to stderr for journald.

## Error recovery

| Condition | Behavior |
| --- | --- |
| Feeder empty | Idle Watching state, quiet polling |
| Scanner off, asleep, or unplugged | Waiting for Scanner, periodic `scanimage -L`, auto-resume on return |
| Hung `scanimage` | Per-sheet timeout, terminate/kill the process group, clean temp files, Retry Now |
| Transient SANE/USB/IO or corrupt pages | Log stderr and exit code, never write a partial PDF, bounded backoff, Retry Now |
| Paper jam or cover open | Jam / Cover Open state, one notification, backoff until the scanner responds normally, Retry Now, auto-resume after the jam is cleared |

## Development

```bash
python3 -m pip install -e ".[dev]"
pytest
```

Headless engine (no tray):

```bash
gnome-auto-scanner --headless
```

Simulated scanner for UI work without hardware:

```bash
gnome-auto-scanner --simulate
```

List devices:

```bash
gnome-auto-scanner --list
```

## Brother driver notes

Install Brother's `brscan5` package so `scanimage -L` shows a `brother5:` device. The app falls back to `airscan:` if that is the only DS-940DWe entry, but duplex is more reliable on `brother5`.
