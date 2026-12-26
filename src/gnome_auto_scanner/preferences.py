"""Localhost Preferences page with CSRF protection and live filename preview."""

from __future__ import annotations

import html
import json
import secrets
import threading
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from gnome_auto_scanner.config import AppConfig, save_config
from gnome_auto_scanner.filename import FilenamePatternError, preview_filename, validate_pattern
from gnome_auto_scanner.logutil import get_logger
from gnome_auto_scanner.registry import list_backend_names

log = get_logger()

SaveHandler = Callable[[AppConfig], AppConfig]


class PreferencesError(ValueError):
    pass


def validate_output_dir(raw: str, *, create: bool = True) -> Path:
    text = (raw or "").strip()
    if not text:
        raise PreferencesError("Storage location is required")
    path = Path(text).expanduser()
    if not path.is_absolute():
        raise PreferencesError("Storage location must be an absolute path or start with ~")
    if path.exists() and not path.is_dir():
        raise PreferencesError(f"Storage location is not a directory: {path}")
    if create:
        path.mkdir(parents=True, exist_ok=True)
    return path


def config_from_form(form: dict[str, str], current: AppConfig) -> AppConfig:
    output = validate_output_dir(form.get("output_dir", current.output_dir), create=True)
    try:
        pattern = validate_pattern(form.get("filename_pattern", current.filename_pattern))
    except FilenamePatternError as exc:
        raise PreferencesError(str(exc)) from exc
    backend = (form.get("backend") or current.backend).strip().lower() or "auto"
    known = set(list_backend_names()) | {"auto"}
    if backend not in known:
        raise PreferencesError(f"Unknown backend {backend!r}")
    dpi = int(form.get("dpi") or current.dpi)
    mode = (form.get("mode") or current.mode).strip().lower()
    poll = float(form.get("poll_interval") or current.poll_interval)
    return AppConfig(
        duplex=_checked(form, "duplex", current.duplex),
        dpi=dpi,
        mode=mode,
        skip_blank=_checked(form, "skip_blank", False),
        combine=_checked(form, "combine", False),
        output_dir=str(output),
        device=form.get("device", current.device),
        backend=backend,
        filename_pattern=pattern,
        click_to_scan=_checked(form, "click_to_scan", False),
        poll_interval=poll,
        sheet_timeout=current.sheet_timeout,
        list_timeout=current.list_timeout,
        reconnect_interval=current.reconnect_interval,
        retry_backoff_max=current.retry_backoff_max,
        max_retries=current.max_retries,
        notifications=_checked(form, "notifications", False),
        paused=current.paused,
        blank_coverage=current.blank_coverage,
    ).normalized()


def _checked(form: dict[str, str], name: str, default: bool) -> bool:
    if name not in form and f"{name}_present" not in form:
        return default
    return form.get(name, "") in ("1", "true", "on", "yes")


class PreferencesServer:
    def __init__(
        self,
        *,
        get_config: Callable[[], AppConfig],
        on_save: SaveHandler,
        config_path: Path | None = None,
    ) -> None:
        self.get_config = get_config
        self.on_save = on_save
        self.config_path = config_path
        self.token = secrets.token_urlsafe(24)
        self._httpd: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None
        self.url = ""

    def start(self) -> str:
        handler = _make_handler(self)
        self._httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        host, port = self._httpd.server_address[:2]
        self.url = f"http://{host}:{port}/"
        self._thread = threading.Thread(target=self._httpd.serve_forever, name="prefs-http", daemon=True)
        self._thread.start()
        log.info("preferences server listening on %s", self.url)
        return self.url

    def stop(self) -> None:
        if self._httpd is not None:
            self._httpd.shutdown()
            self._httpd.server_close()
            self._httpd = None

    def save_form(self, form: dict[str, str]) -> AppConfig:
        if not secrets.compare_digest(form.get("csrf", ""), self.token):
            raise PreferencesError("Invalid or missing CSRF token")
        config = config_from_form(form, self.get_config())
        save_config(config, self.config_path)
        return self.on_save(config)


def _make_handler(server: PreferencesServer):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:
            log.debug("preferences " + format, *args)

        def do_GET(self) -> None:
            parsed = urlparse(self.path)
            if parsed.path == "/preview":
                self._preview(parsed.query)
                return
            if parsed.path not in ("/", "/index.html"):
                self._send(404, "text/plain; charset=utf-8", b"Not found")
                return
            page = render_page(server.get_config(), server.token)
            self._send(200, "text/html; charset=utf-8", page.encode("utf-8"))

        def do_POST(self) -> None:
            parsed = urlparse(self.path)
            if parsed.path != "/save":
                self._send(404, "text/plain; charset=utf-8", b"Not found")
                return
            length = int(self.headers.get("Content-Length", "0") or 0)
            raw = self.rfile.read(length).decode("utf-8")
            form = {key: values[-1] for key, values in parse_qs(raw, keep_blank_values=True).items()}
            try:
                saved = server.save_form(form)
            except PreferencesError as exc:
                page = render_page(server.get_config(), server.token, error=str(exc))
                self._send(400, "text/html; charset=utf-8", page.encode("utf-8"))
                return
            page = render_page(saved, server.token, saved=True)
            self._send(200, "text/html; charset=utf-8", page.encode("utf-8"))

        def _preview(self, query: str) -> None:
            params = parse_qs(query)
            pattern = (params.get("pattern") or [""])[0]
            try:
                name = preview_filename(pattern)
                payload = {"ok": True, "filename": name}
                status = 200
            except FilenamePatternError as exc:
                payload = {"ok": False, "error": str(exc)}
                status = 400
            body = json.dumps(payload).encode("utf-8")
            self._send(status, "application/json; charset=utf-8", body)

        def _send(self, status: int, content_type: str, body: bytes) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

    return Handler


def render_page(config: AppConfig, token: str, *, error: str = "", saved: bool = False) -> str:
    cfg = config.normalized()
    backends = ["auto", *list_backend_names()]
    backend_options = "\n".join(
        f'<option value="{html.escape(name)}"{" selected" if name == cfg.backend else ""}>{html.escape(name)}</option>'
        for name in backends
    )
    notice = ""
    if error:
        notice = f'<p class="error">{html.escape(error)}</p>'
    elif saved:
        notice = '<p class="ok">Saved. The running scanner picked up the new settings.</p>'
    preview = preview_filename(cfg.filename_pattern)
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>GNOME Auto Scanner Preferences</title>
  <style>
    :root {{
      color-scheme: light dark;
      --bg: #f6f5f4; --fg: #1c1c1c; --card: #ffffff; --muted: #5e5c64;
      --accent: #1c71d8; --border: #cdc7c2; --ok: #2ec27e; --err: #c01c28;
    }}
    @media (prefers-color-scheme: dark) {{
      :root {{
        --bg: #1e1e1e; --fg: #f6f5f4; --card: #2b2b2b; --muted: #c0bfbc;
        --accent: #62a0ea; --border: #3d3d3d; --ok: #57e389; --err: #f66151;
      }}
    }}
    body {{ margin: 0; font: 16px/1.45 system-ui, sans-serif; background: var(--bg); color: var(--fg); }}
    main {{ max-width: 720px; margin: 2rem auto; padding: 0 1rem 3rem; }}
    h1 {{ font-size: 1.5rem; }}
    form {{ background: var(--card); border: 1px solid var(--border); border-radius: 12px; padding: 1.25rem; }}
    label {{ display: block; margin: 0.9rem 0 0.3rem; font-weight: 600; }}
    input[type=text], input[type=number], select {{
      width: 100%; box-sizing: border-box; padding: 0.5rem 0.6rem;
      border: 1px solid var(--border); border-radius: 8px; background: var(--bg); color: var(--fg);
    }}
    .row {{ display: flex; gap: 1rem; flex-wrap: wrap; }}
    .row > div {{ flex: 1 1 180px; }}
    .check {{ display: flex; align-items: center; gap: 0.5rem; margin-top: 0.8rem; font-weight: 500; }}
    .hint, .preview {{ color: var(--muted); font-size: 0.92rem; }}
    .preview {{ margin-top: 0.35rem; }}
    button {{ margin-top: 1.2rem; background: var(--accent); color: white; border: 0; border-radius: 8px; padding: 0.6rem 1rem; font-weight: 600; }}
    .ok {{ color: var(--ok); }}
    .error {{ color: var(--err); }}
    details {{ margin-top: 1.2rem; }}
  </style>
</head>
<body>
  <main>
    <h1>Scanner Preferences</h1>
    {notice}
    <form method="post" action="/save">
      <input type="hidden" name="csrf" value="{html.escape(token)}">
      <input type="hidden" name="duplex_present" value="1">
      <input type="hidden" name="skip_blank_present" value="1">
      <input type="hidden" name="combine_present" value="1">
      <input type="hidden" name="click_to_scan_present" value="1">
      <input type="hidden" name="notifications_present" value="1">

      <label for="output_dir">Default storage location</label>
      <input id="output_dir" name="output_dir" type="text" value="{html.escape(cfg.output_dir)}" required>
      <p class="hint">Supports <code>~</code>. The folder is created on save if needed.</p>

      <label for="filename_pattern">Filename pattern</label>
      <input id="filename_pattern" name="filename_pattern" type="text" value="{html.escape(cfg.filename_pattern)}" required>
      <p class="hint">Placeholders: <code>{{timestamp}}</code>, <code>{{date}}</code>, <code>{{time}}</code>, <code>{{seq}}</code>, or strftime tokens such as <code>%Y%m%d</code>.</p>
      <p class="preview">Preview: <strong id="preview">{html.escape(preview)}</strong></p>

      <label class="check"><input type="checkbox" name="click_to_scan" value="1"{" checked" if cfg.click_to_scan else ""}> Left-click tray icon to scan</label>

      <details open>
        <summary>Scan settings</summary>
        <label for="backend">Backend</label>
        <select id="backend" name="backend">{backend_options}</select>
        <div class="row">
          <div>
            <label for="dpi">DPI</label>
            <select id="dpi" name="dpi">
              <option value="200"{" selected" if cfg.dpi == 200 else ""}>200</option>
              <option value="300"{" selected" if cfg.dpi == 300 else ""}>300</option>
              <option value="600"{" selected" if cfg.dpi == 600 else ""}>600</option>
            </select>
          </div>
          <div>
            <label for="mode">Color mode</label>
            <select id="mode" name="mode">
              <option value="color"{" selected" if cfg.mode == "color" else ""}>Color</option>
              <option value="gray"{" selected" if cfg.mode == "gray" else ""}>Gray</option>
            </select>
          </div>
          <div>
            <label for="poll_interval">Poll interval (seconds)</label>
            <input id="poll_interval" name="poll_interval" type="number" min="0.2" step="0.1" value="{cfg.poll_interval}">
          </div>
        </div>
        <label class="check"><input type="checkbox" name="duplex" value="1"{" checked" if cfg.duplex else ""}> Duplex (two-sided)</label>
        <label class="check"><input type="checkbox" name="skip_blank" value="1"{" checked" if cfg.skip_blank else ""}> Skip blank pages</label>
        <label class="check"><input type="checkbox" name="combine" value="1"{" checked" if cfg.combine else ""}> Combine stack into one PDF</label>
        <label class="check"><input type="checkbox" name="notifications" value="1"{" checked" if cfg.notifications else ""}> Desktop notifications</label>
      </details>
      <button type="submit">Save</button>
    </form>
  </main>
  <script>
    const input = document.getElementById('filename_pattern');
    const preview = document.getElementById('preview');
    async function refresh() {{
      const response = await fetch('/preview?pattern=' + encodeURIComponent(input.value));
      const data = await response.json();
      preview.textContent = data.ok ? data.filename : data.error;
    }}
    input.addEventListener('input', refresh);
  </script>
</body>
</html>
"""
