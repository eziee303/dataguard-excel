"""Unit and integration tests for standalone desktop window mode (``app.desktop`` + ``app.launcher``)."""

from __future__ import annotations

import os
import stat
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from app.desktop import (
    DESKTOP_BROWSER_ENV,
    WINDOW_PROFILE_DIRNAME,
    build_window_args,
    find_desktop_browser,
    open_desktop_window,
    prepare_window_profile,
)
from app.launcher import _emit

BACKEND = Path(__file__).resolve().parents[2]


def test_find_desktop_browser_env_override_and_disable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake = tmp_path / "fake-browser"
    fake.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    fake.chmod(fake.stat().st_mode | stat.S_IEXEC)

    monkeypatch.setenv(DESKTOP_BROWSER_ENV, str(fake))
    assert find_desktop_browser() == fake

    monkeypatch.setenv(DESKTOP_BROWSER_ENV, "none")
    assert find_desktop_browser() is None

    monkeypatch.setenv(DESKTOP_BROWSER_ENV, str(tmp_path / "missing"))
    assert find_desktop_browser() is None


def test_find_desktop_browser_windows_program_files_branch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv(DESKTOP_BROWSER_ENV, raising=False)
    monkeypatch.setattr("app.desktop.sys.platform", "win32")
    monkeypatch.setattr("app.desktop._winreg_app_path", lambda _name: None)
    edge = tmp_path / "Microsoft" / "Edge" / "Application" / "msedge.exe"
    edge.parent.mkdir(parents=True)
    edge.write_bytes(b"MZ")
    monkeypatch.setenv("ProgramFiles(x86)", str(tmp_path))
    assert find_desktop_browser() == edge


def test_prepare_window_profile_creates_first_run_sentinel(tmp_path: Path) -> None:
    profile = prepare_window_profile(tmp_path / WINDOW_PROFILE_DIRNAME)
    assert profile.is_dir()
    assert (profile / "First Run").is_file()


def test_build_window_args_isolated_offline_flags(tmp_path: Path) -> None:
    exe = tmp_path / "msedge.exe"
    profile = tmp_path / "ui-window"
    args = build_window_args(exe, "http://127.0.0.1:8765/auth/bootstrap?otp=abc", profile)
    assert args[0] == str(exe)
    assert "--app=http://127.0.0.1:8765/auth/bootstrap?otp=abc" in args
    assert f"--user-data-dir={profile}" in args
    assert "--no-first-run" in args
    assert "--disable-background-networking" in args
    assert "--disable-pinch" in args


def test_emit_handles_none_streams_in_gui_subsystem(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "stdout", None)
    monkeypatch.setattr(sys, "stderr", None)
    _emit("رسالة اختبار بدون طرفية")
    _emit("رسالة خطأ بدون طرفية", err=True)


@pytest.mark.skipif(os.name != "posix", reason="POSIX shell stub for desktop browser process")
def test_desktop_window_open_wait_and_close(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    args_file = tmp_path / "launched_args.txt"
    fake_browser = tmp_path / "fake-edge.sh"
    fake_browser.write_text(
        f'#!/bin/sh\nprintf "%s\\n" "$@" > "{args_file}"\nsleep 30\n',
        encoding="utf-8",
    )
    fake_browser.chmod(0o755)
    monkeypatch.setenv(DESKTOP_BROWSER_ENV, str(fake_browser))

    win = open_desktop_window("http://127.0.0.1:9999/auth/bootstrap?otp=xyz", tmp_path / "data")
    assert win is not None
    try:
        deadline = time.monotonic() + 5
        while not args_file.is_file() and time.monotonic() < deadline:
            time.sleep(0.05)
        recorded = args_file.read_text(encoding="utf-8")
        assert "--app=http://127.0.0.1:9999/auth/bootstrap?otp=xyz" in recorded
        assert f"--user-data-dir={tmp_path / 'data' / WINDOW_PROFILE_DIRNAME}" in recorded

        # Closing from server side terminates the window process
        win.close(timeout_s=2.0)
        assert win.proc.poll() is not None
        stop_ev = threading.Event()
        assert win.wait_until_closed(stop_ev, poll_s=0.05) is True
    finally:
        win.close()


@pytest.mark.skipif(os.name != "posix", reason="POSIX shell stub for full launcher desktop lifecycle")
def test_closing_desktop_window_stops_launcher_automatically(tmp_path: Path) -> None:
    """When launched in default desktop mode, closing the window stops the server cleanly."""
    url_file = tmp_path / "opened_url.txt"
    gate_file = tmp_path / "keep_open"
    gate_file.write_text("1", encoding="utf-8")
    fake_browser = tmp_path / "fake-edge.sh"
    fake_browser.write_text(
        f'#!/bin/sh\nprintf "%s\\n" "$1" > "{url_file}"\nwhile [ -f "{gate_file}" ]; do sleep 0.1; done\n',
        encoding="utf-8",
    )
    fake_browser.chmod(0o755)

    env = {
        **os.environ,
        "DG_DATA_DIR": str(tmp_path / "data"),
        "DG_WEB_DIST_DIR": "",
        DESKTOP_BROWSER_ENV: str(fake_browser),
    }
    env.pop("DG_PORT", None)

    # Launch WITHOUT --no-browser (default desktop window mode!)
    proc = subprocess.Popen(
        [sys.executable, "-m", "app"],
        cwd=BACKEND,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        deadline = time.monotonic() + 30
        while not url_file.is_file() and time.monotonic() < deadline:
            assert proc.poll() is None
            time.sleep(0.1)
        assert url_file.is_file(), proc.stderr.read() if proc.stderr else ""
        arg0 = url_file.read_text(encoding="utf-8").strip()
        assert arg0.startswith("--app=http://127.0.0.1:") and "/auth/bootstrap?otp=" in arg0

        # Simulate user clicking 'X' on the desktop window -> window process exits -> server stops!
        gate_file.unlink()
        assert proc.wait(timeout=15) == 0
        assert not (tmp_path / "data" / "run" / "instance.json").exists()
    finally:
        if gate_file.exists():
            gate_file.unlink()
        if proc.poll() is None:
            proc.kill()
            proc.wait()
