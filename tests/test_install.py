from __future__ import annotations

import os
import stat
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _install(tmp_path: Path, startup: str, path_prefix: Path | None = None) -> Path:
    home = tmp_path / "home"
    home.mkdir()
    env = {
        **os.environ,
        "HOME": str(home),
        "XDG_CONFIG_HOME": str(home / ".config"),
        "XDG_DATA_HOME": str(home / ".local" / "share"),
        "GNOME_AUTO_SCANNER_SKIP_TOOL_INSTALL": "1",
        "GNOME_AUTO_SCANNER_STARTUP": startup,
    }
    if path_prefix is not None:
        env["PATH"] = f"{path_prefix}:{env.get('PATH', '')}"
    subprocess.run(["bash", str(ROOT / "install.sh")], check=True, env=env, cwd=ROOT)
    return home


def _write_fake_systemctl(directory: Path) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    script = directory / "systemctl"
    script.write_text(
        "#!/usr/bin/env bash\n"
        "log=\"${SYSTEMCTL_LOG:?}\"\n"
        "printf '%s\\n' \"$*\" >> \"$log\"\n"
        "if [[ \"$*\" == *show-environment* ]]; then exit 0; fi\n"
        "exit 0\n",
        encoding="utf-8",
    )
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    return directory


def test_autostart_install_does_not_enable_systemd(tmp_path: Path):
    home = _install(tmp_path, "autostart")
    assert (home / ".config" / "autostart" / "gnome-auto-scanner.desktop").exists()
    assert (home / ".local" / "share" / "applications" / "gnome-auto-scanner.desktop").exists()


def test_systemd_install_removes_autostart(tmp_path: Path):
    fake_bin = _write_fake_systemctl(tmp_path / "bin")
    log = tmp_path / "systemctl.log"
    home = tmp_path / "home"
    home.mkdir()
    autostart = home / ".config" / "autostart"
    autostart.mkdir(parents=True)
    (autostart / "gnome-auto-scanner.desktop").write_text("old\n", encoding="utf-8")
    env = {
        **os.environ,
        "HOME": str(home),
        "XDG_CONFIG_HOME": str(home / ".config"),
        "XDG_DATA_HOME": str(home / ".local" / "share"),
        "GNOME_AUTO_SCANNER_SKIP_TOOL_INSTALL": "1",
        "PATH": f"{fake_bin}:{os.environ.get('PATH', '')}",
        "SYSTEMCTL_LOG": str(log),
    }
    subprocess.run(
        ["bash", str(ROOT / "install.sh"), "--startup", "systemd"],
        check=True,
        env=env,
        cwd=ROOT,
    )
    assert not (autostart / "gnome-auto-scanner.desktop").exists()
    assert (home / ".config" / "systemd" / "user" / "gnome-auto-scanner.service").exists()
    logged = log.read_text(encoding="utf-8")
    assert "enable gnome-auto-scanner.service" in logged


def test_switching_startup_methods_leaves_only_one_active(tmp_path: Path):
    fake_bin = _write_fake_systemctl(tmp_path / "bin")
    home = _install(tmp_path, "autostart", path_prefix=fake_bin)
    env = {
        **os.environ,
        "HOME": str(home),
        "XDG_CONFIG_HOME": str(home / ".config"),
        "XDG_DATA_HOME": str(home / ".local" / "share"),
        "GNOME_AUTO_SCANNER_SKIP_TOOL_INSTALL": "1",
        "PATH": f"{fake_bin}:{os.environ.get('PATH', '')}",
        "SYSTEMCTL_LOG": str(tmp_path / "systemctl.log"),
    }
    subprocess.run(
        ["bash", str(ROOT / "install.sh"), "--startup", "systemd"],
        check=True,
        env=env,
        cwd=ROOT,
    )
    assert not (home / ".config" / "autostart" / "gnome-auto-scanner.desktop").exists()
    subprocess.run(
        ["bash", str(ROOT / "install.sh"), "--startup", "none"],
        check=True,
        env=env,
        cwd=ROOT,
    )
    assert not (home / ".config" / "autostart" / "gnome-auto-scanner.desktop").exists()
    logged = (tmp_path / "systemctl.log").read_text(encoding="utf-8")
    assert "disable --now gnome-auto-scanner.service" in logged
