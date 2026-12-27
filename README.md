# gnome-auto-scanner

GNOME system tray app and background service for hands-free continuous scanning on a Brother DS-940DWe.

It watches the sheet-fed scanner, writes one timestamped PDF per sheet into `~/Nextcloud/scans/`, and recovers from empty feeders, sleep/unplug, hung `scanimage` processes, paper jams, cover-open errors, and transient SANE/USB errors without needing a terminal restart.

## Defaults

- Duplex (two-sided)
- 300 DPI
- Color
- One PDF per sheet
- Blank-page stripping **off** (downstream processing can drop blanks)
- Output: `~/Nextcloud/scans/`

The SANE quirks from the original `ds-scan` CLI are preserved: prefer `brother5:` / `brscan5` over `airscan:`, use the exact duplex/simplex source strings, and publish PDFs atomically so Nextcloud never sees a partial file.

## Ubuntu install

This app installs with [uv](https://docs.astral.sh/uv/). Python libraries come from PyPI wheels (`dbus-next`, `Pillow`, `img2pdf`). The tray icon and desktop notifications speak StatusNotifierItem, DBusMenu, and `org.freedesktop.Notifications` directly on the session bus, so **no** `python3-gi`, GTK, GIR, Ayatana, `python3-pil`, `python3-img2pdf`, `libnotify-bin`, or `python3-venv` packages are required.

You need:

- `uv`
- `scanimage` from the SANE / Brother `brscan5` setup you already use
- GNOME AppIndicators / StatusNotifier support (Ubuntu ships `gnome-shell-extension-appindicator`)

```bash
git clone <this-repo>
cd gnome-auto-scanner
chmod +x install.sh uninstall.sh
./install.sh
```

`install.sh` runs `uv tool install`, writes a default config, and enables **one** login startup method. The default is the systemd user service when `systemctl --user` is available, otherwise GNOME XDG autostart. Re-running the installer, or passing `--startup`, disables the other method so two copies cannot launch at login.

```bash
./install.sh --startup systemd
./install.sh --startup autostart
./install.sh --startup none
```

You can also set `GNOME_AUTO_SCANNER_STARTUP=systemd|autostart|none`.

Only one `gnome-auto-scanner` process can run per user. A second launch exits with a clear message instead of competing for `scanimage`. The lock lives in `$XDG_RUNTIME_DIR` and is released automatically if the process crashes.

From a checkout you can also run:

```bash
uv run gnome-auto-scanner
```

Start the installed tool with:

```bash
~/.local/bin/gnome-auto-scanner
```

If startup is set to systemd:

```bash
systemctl --user enable --now gnome-auto-scanner.service
journalctl --user -u gnome-auto-scanner.service -f
```

Uninstall (keeps config, logs, and scans):

```bash
./uninstall.sh
```

## Tray controls

The icon and menu header show one of: Watching/Ready, Scanning, Paused, Waiting for Scanner, Jam / Cover Open, Error. The tray icon uses a GNOME-symbolic scanner with a short green check flash after each successful save.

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
- Preferences…
- Quit

Left-clicking the tray icon scans immediately by default. Right-click still opens the menu. Turn that off in Preferences or with `click_to_scan = false`.

Empty-feeder polling stays quiet. After the scanner is found, later polls reuse that device instead of running `scanimage -L` every cycle. For a USB `airscan:` device, the app asks local `ipp-usb` for eSCL `ScannerStatus` and starts `scanimage` only when the ADF reports paper. Notifications fire for saved scans, disconnects, reconnects, jam/cover-open, and errors. A jam or cover-open condition produces a single desktop notification, not a stream of repeats while you clear the feeder.

## Preferences

Choose **Preferences…** in the tray menu. The app starts a local page on `127.0.0.1` and opens it in your browser. Saving validates the form, writes `config.toml`, and hot-reloads the running scanner.

Primary settings:

- Default storage location (`~` is expanded; the folder is created on save if needed)
- Filename pattern, with a live preview
- Left-click tray icon to scan

The filename pattern supports `{timestamp}`, `{date}`, `{time}`, `{seq}`, and strftime tokens such as `%Y%m%d`. Names are sanitized, always end in `.pdf`, and never overwrite an existing file.

## Configuration

Settings live in `~/.config/gnome-auto-scanner/config.toml` and are updated from the tray or Preferences page.

```toml
[scan]
duplex = true
dpi = 300
mode = "color"
skip_blank = false
combine = false
output_dir = "~/Nextcloud/scans"
device = ""
backend = "auto"
filename_pattern = "scan_{timestamp}"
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
click_to_scan = true
```

Logs rotate at `~/.local/state/gnome-auto-scanner/scanner.log` and also go to stderr for journald.

## Error recovery

| Condition | Behavior |
| --- | --- |
| Feeder empty | Idle Watching state, quiet polling. USB `airscan:` devices are checked with eSCL `ScannerStatus` instead of a full scan |
| Scanner off, asleep, or unplugged | Waiting for Scanner, periodic `scanimage -L`, auto-resume on return. A refused local eSCL connection also enters Waiting |
| Hung `scanimage` | Per-sheet timeout, terminate/kill the process group, clean temp files, Retry Now |
| Transient SANE/USB/IO or corrupt pages | Log stderr and exit code, never write a partial PDF, bounded backoff, Retry Now |
| Paper jam or cover open | Jam / Cover Open state, one notification, backoff until the scanner responds normally, Retry Now, auto-resume after the jam is cleared |

## Development

```bash
uv sync --extra dev
uv run pytest
```

Headless engine (no tray):

```bash
uv run gnome-auto-scanner --headless
```

Simulated scanner for UI work without hardware:

```bash
uv run gnome-auto-scanner --simulate
```

List devices:

```bash
uv run gnome-auto-scanner --list
```

## Scanner backend plugins

Scanning is isolated behind a backend plugin interface. The engine talks to `list_devices`, `detect`, and `scan_sheet`, and may call optional `probe_feeder` when a backend can report ADF state without starting a scan. A future eSCL/AirScan client, vendor CLI, or other SANE wrapper can be added without changing the tray or recovery loop.

Built-in plugins:

- `sane` — default. Uses `scanimage`, prefers Brother `brother5:` over `airscan:`, and classifies empty feeder, jam/cover-open, disconnect, timeout, and transient errors.
- `simulate` — synthetic DS-940DWe for UI work without hardware.

Select a backend in `~/.config/gnome-auto-scanner/config.toml`:

```toml
[scan]
backend = "auto"   # or "sane", "simulate", or a third-party plugin name
```

`auto` prefers `sane` when `scanimage` is available, then any other installed plugin except `simulate`. Override on the command line with `--backend sane` or `--simulate`. List plugins with `gnome-auto-scanner --list-backends`.

To add a backend, implement the same methods as the built-in plugins and publish an entry point:

```python
class EsclBackend:
    name = "escl"

    def available(self) -> bool:
        return True

    def list_devices(self, timeout, cancel_event=None):
        ...

    def detect(self, explicit, timeout, cancel_event=None):
        ...

    def scan_sheet(self, device, duplex, dpi, mode, work, timeout, cancel_event=None):
        ...

    def probe_feeder(self, device, timeout=2.0):
        # Optional. Return "empty", "loaded", "disconnected", or None to fall back to scan_sheet.
        return None
```

```toml
[project.entry-points."gnome_auto_scanner.backends"]
escl = "my_scanner_plugin:EsclBackend"
```

Install that package into the same uv tool environment, then set `backend = "escl"`.

## Brother driver notes

Install Brother's `brscan5` package so `scanimage -L` shows a `brother5:` device. The app falls back to `airscan:` if that is the only DS-940DWe entry, but duplex is more reliable on `brother5`.
