"""Standalone desktop window launcher for DataGuard Excel.

On Windows 10/11 (and desktop Linux/macOS when Edge/Chromium is installed), launches a chromeless
application-mode window (``--app=<url>``) backed by an isolated profile directory inside
``settings.data_dir / "ui-window"``. This gives the user a native-feel desktop program window with:

- No browser address bar, tabs, or extension toolbars;
- No black console window (paired with ``console=False`` in ``packaging/DataGuardExcel.spec``);
- Automatic backend shutdown as soon as the desktop window is closed, and automatic window closure
  when the user stops the server from inside the UI.
"""

from __future__ import annotations

import contextlib
import os
import shutil
import subprocess
import sys
import threading
from dataclasses import dataclass
from pathlib import Path

import psutil
import structlog

log = structlog.get_logger("dataguard.desktop")

DESKTOP_BROWSER_ENV = "DG_DESKTOP_BROWSER"
WINDOW_PROFILE_DIRNAME = "ui-window"
DEFAULT_WINDOW_SIZE = "1400,900"

_WINDOWS_CANDIDATES: tuple[tuple[str, tuple[tuple[str, str], ...]], ...] = (
    (
        "msedge.exe",
        (
            ("ProgramFiles(x86)", "Microsoft/Edge/Application/msedge.exe"),
            ("ProgramFiles", "Microsoft/Edge/Application/msedge.exe"),
            ("LOCALAPPDATA", "Microsoft/Edge/Application/msedge.exe"),
        ),
    ),
    (
        "chrome.exe",
        (
            ("ProgramFiles", "Google/Chrome/Application/chrome.exe"),
            ("ProgramFiles(x86)", "Google/Chrome/Application/chrome.exe"),
            ("LOCALAPPDATA", "Google/Chrome/Application/chrome.exe"),
        ),
    ),
    (
        "brave.exe",
        (
            ("ProgramFiles", "BraveSoftware/Brave-Browser/Application/brave.exe"),
            ("ProgramFiles(x86)", "BraveSoftware/Brave-Browser/Application/brave.exe"),
            ("LOCALAPPDATA", "BraveSoftware/Brave-Browser/Application/brave.exe"),
        ),
    ),
)

_POSIX_CANDIDATES: tuple[str, ...] = (
    "microsoft-edge",
    "microsoft-edge-stable",
    "google-chrome",
    "google-chrome-stable",
    "chromium",
    "chromium-browser",
)

_MACOS_CANDIDATES: tuple[str, ...] = (
    "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Chromium.app/Contents/MacOS/Chromium",
)


def _winreg_app_path(exe_name: str) -> Path | None:  # pragma: no cover - Windows registry
    if sys.platform == "win32":
        import winreg

        subkey = rf"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\{exe_name}"
        for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
            with contextlib.suppress(OSError), winreg.OpenKey(hive, subkey) as key:
                val, _ = winreg.QueryValueEx(key, "")
                if isinstance(val, str) and val.strip():
                    candidate = Path(val.strip().strip('"'))
                    if candidate.is_file():
                        return candidate
    return None


def find_desktop_browser() -> Path | None:
    """Return an Edge/Chromium executable suitable for ``--app=<url>``, or ``None``."""
    override = os.environ.get(DESKTOP_BROWSER_ENV, "").strip()
    if override:
        if override.lower() in {"none", "0", "false", "off"}:
            return None
        custom = Path(override)
        return custom if custom.is_file() else None

    if sys.platform == "win32":
        for exe_name, env_rel_paths in _WINDOWS_CANDIDATES:
            reg = _winreg_app_path(exe_name)
            if reg is not None:
                return reg
            for env_var, rel in env_rel_paths:
                root = os.environ.get(env_var)
                if root:
                    candidate = Path(root) / rel
                    if candidate.is_file():
                        return candidate
            found = shutil.which(exe_name)
            if found:
                return Path(found)
        return None
    else:  # explicit else: mypy on Windows must not see the POSIX search as unreachable code
        for name in _POSIX_CANDIDATES:
            found = shutil.which(name)
            if found:
                return Path(found)
        if sys.platform == "darwin":  # pragma: no cover - macOS paths
            for mac_path in _MACOS_CANDIDATES:
                candidate = Path(mac_path)
                if candidate.is_file():
                    return candidate
        return None


def prepare_window_profile(profile_dir: Path) -> Path:
    """Create the isolated app-window profile folder and suppress first-run welcome prompts."""
    profile_dir.mkdir(parents=True, exist_ok=True)
    first_run = profile_dir / "First Run"
    if not first_run.exists():
        with contextlib.suppress(OSError):
            first_run.write_bytes(b"")
    return profile_dir


def build_window_args(browser_exe: Path, url: str, profile_dir: Path) -> list[str]:
    return [
        str(browser_exe),
        f"--app={url}",
        f"--user-data-dir={profile_dir}",
        f"--window-size={DEFAULT_WINDOW_SIZE}",
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-sync",
        "--disable-extensions",
        "--disable-background-networking",
        "--disable-component-update",
        "--disable-pinch",
        "--disable-features=Translate,msEdgeSidebarV2,msImplicitSignin,EdgeCollections",
    ]


def _profile_processes(profile_dir: Path) -> list[psutil.Process]:
    marker = f"--user-data-dir={profile_dir}"
    me = os.getpid()
    alive: list[psutil.Process] = []
    for proc in psutil.process_iter(["pid", "cmdline"]):
        with contextlib.suppress(psutil.Error, OSError):
            if proc.pid == me:
                continue
            cmdline = proc.info.get("cmdline") or []
            if any(marker in part for part in cmdline) and proc.is_running():
                alive.append(proc)
    return alive


@dataclass(slots=True)
class DesktopWindow:
    proc: subprocess.Popen[bytes]
    profile_dir: Path
    browser_exe: Path

    def wait_until_closed(self, stop_event: threading.Event, poll_s: float = 0.4) -> bool:
        """Block until the user closes the desktop window, or ``stop_event`` is set.

        Returns ``True`` when the window was closed by the user (caller should stop the server),
        or ``False`` if ``stop_event`` ended the wait first.
        """
        while not stop_event.is_set():
            if self.proc.poll() is not None and not _profile_processes(self.profile_dir):
                return not stop_event.is_set()
            stop_event.wait(poll_s)
        return False

    def close(self, timeout_s: float = 2.0) -> None:
        """Terminate the desktop window if the server shuts down first (e.g. in-app Stop button)."""
        procs = _profile_processes(self.profile_dir)
        if self.proc.poll() is None and all(p.pid != self.proc.pid for p in procs):
            with contextlib.suppress(psutil.Error, OSError):
                procs.append(psutil.Process(self.proc.pid))
        for p in procs:
            with contextlib.suppress(psutil.Error, OSError):
                p.terminate()
        if procs:
            _, alive = psutil.wait_procs(procs, timeout=timeout_s)
            for p in alive:
                with contextlib.suppress(psutil.Error, OSError):
                    p.kill()
        if self.proc.poll() is None:
            with contextlib.suppress(OSError, subprocess.TimeoutExpired):
                self.proc.wait(timeout=0.5)


def open_desktop_window(url: str, data_dir: Path) -> DesktopWindow | None:
    """Launch ``url`` in a standalone app-mode desktop window. Returns ``None`` if unavailable."""
    browser_exe = find_desktop_browser()
    if browser_exe is None:
        return None
    profile_dir = prepare_window_profile(data_dir / WINDOW_PROFILE_DIRNAME)
    args = build_window_args(browser_exe, url, profile_dir)
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0
    try:
        proc = subprocess.Popen(  # noqa: S603 - validated local browser executable + loopback URL
            args,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=flags,
        )
    except OSError as exc:
        log.warning("desktop.launch_failed", browser=str(browser_exe), error=str(exc))
        return None
    log.info("desktop.window_opened", browser=browser_exe.name, pid=proc.pid)
    return DesktopWindow(proc=proc, profile_dir=profile_dir, browser_exe=browser_exe)
