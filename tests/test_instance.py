from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

from gnome_auto_scanner.instance import InstanceLock, InstanceLockError, lock_path


def test_second_lock_is_rejected_and_release_allows_restart(tmp_path: Path):
    path = tmp_path / "gnome-auto-scanner.lock"
    first = InstanceLock(path)
    first.acquire()
    second = InstanceLock(path)
    try:
        second.acquire()
    except InstanceLockError as exc:
        assert "already running" in str(exc)
    else:
        raise AssertionError("expected second lock to fail")
    first.release()
    second.acquire()
    second.release()


def test_lock_is_released_when_holder_process_exits(tmp_path: Path):
    path = tmp_path / "gnome-auto-scanner.lock"
    root = Path(__file__).resolve().parents[1]
    holder = subprocess.Popen(
        [
            sys.executable,
            "-c",
            (
                "import time\n"
                "from pathlib import Path\n"
                "from gnome_auto_scanner.instance import InstanceLock\n"
                f"lock = InstanceLock(Path({str(path)!r}))\n"
                "lock.acquire()\n"
                "print('locked', flush=True)\n"
                "time.sleep(30)\n"
            ),
        ],
        stdout=subprocess.PIPE,
        text=True,
        cwd=root,
        env={**os.environ, "PYTHONPATH": str(root / "src")},
    )
    try:
        assert holder.stdout is not None
        assert holder.stdout.readline().strip() == "locked"
        blocked = InstanceLock(path)
        try:
            blocked.acquire()
        except InstanceLockError:
            pass
        else:
            raise AssertionError("expected lock to be held by child")
        holder.kill()
        holder.wait(timeout=5)
        recovered = InstanceLock(path)
        recovered.acquire()
        recovered.release()
    finally:
        if holder.poll() is None:
            holder.kill()
            holder.wait(timeout=5)


def test_lock_path_falls_back_when_runtime_dir_unset(monkeypatch, tmp_path: Path):
    monkeypatch.delenv("XDG_RUNTIME_DIR", raising=False)
    monkeypatch.setattr("gnome_auto_scanner.instance.tempfile.gettempdir", lambda: str(tmp_path))
    path = lock_path()
    assert path.parent == tmp_path / f"gnome-auto-scanner-{os.getuid()}"
    assert path.name == "gnome-auto-scanner.lock"


def test_second_cli_instance_exits_cleanly(tmp_path: Path, monkeypatch):
    runtime = tmp_path / "runtime"
    runtime.mkdir()
    env = {
        **os.environ,
        "XDG_RUNTIME_DIR": str(runtime),
        "XDG_CONFIG_HOME": str(tmp_path / "config"),
        "XDG_STATE_HOME": str(tmp_path / "state"),
        "XDG_CACHE_HOME": str(tmp_path / "cache"),
        "HOME": str(tmp_path / "home"),
        "PYTHONPATH": str(Path(__file__).resolve().parents[1] / "src"),
    }
    (tmp_path / "home").mkdir()
    first = subprocess.Popen(
        [sys.executable, "-m", "gnome_auto_scanner", "--simulate", "--headless"],
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        lock = runtime / "gnome-auto-scanner.lock"
        deadline = time.time() + 5
        while time.time() < deadline and not lock.exists():
            time.sleep(0.05)
        second = subprocess.run(
            [sys.executable, "-m", "gnome_auto_scanner", "--simulate", "--headless"],
            env=env,
            capture_output=True,
            text=True,
            timeout=8,
        )
        assert second.returncode == 1
        assert "already running" in second.stderr
    finally:
        first.terminate()
        try:
            first.wait(timeout=5)
        except subprocess.TimeoutExpired:
            first.kill()
            first.wait(timeout=5)
