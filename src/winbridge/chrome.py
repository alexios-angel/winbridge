r"""Start Chrome on Windows, or a browser that is made from it, and find out whether its debugging
port answers.

    launch("https://example.org", profile_folder="/mnt/c/Temp/chrome", port=9333)
    wait_for_debugger(9333)     # {"Browser": "Chrome/140...", "webSocketDebuggerUrl": ..., ...}
    launch("https://example.org", browser="msedge")

Chrome 136 and later open a debugging port only for a profile folder of their own, so port needs
profile_folder.

Under WSL's usual network setup (NAT) a port that Windows Chrome opens is not on WSL's localhost.
debugger() asks from the Windows side then, but a library that attaches to the port, such as
Playwright, has to run on Windows: put that part in a script and use run_script.
"""

import json
import re
import shutil
import subprocess
import sys
import time
import urllib.request
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from winbridge._paths import WinbridgeError, to_linux, to_windows
from winbridge._run import powershell

# Where installers write down their program, for this user or for everyone. Win+R looks there too.
LIST = r"Software\Microsoft\Windows\CurrentVersion\App Paths"


def find(browser: str | Path = "chrome") -> Path:
    """The program of a browser: chrome, msedge, brave, vivaldi, or a path to another one."""
    paths = [str(browser)]
    if re.fullmatch(r"\w+", paths[0]):
        key = rf"$_\{LIST}\{browser}.exe"
        listed = f"(Get-ItemProperty \"{key}\" -ErrorAction Ignore).'(default)'"
        asked = f"'HKCU:', 'HKLM:' | ForEach-Object {{ {listed} }}"
        paths = powershell(asked, timeout=60).output.splitlines()
    for path in paths:
        if path and (exe := Path(to_linux(path.strip('"')))).is_file():
            return exe
    raise WinbridgeError(
        f"there is no {browser} on Windows; name another browser, such as msedge, or give its path"
    )


def launch(
    *urls: str,
    profile_folder: str | Path | None = None,
    port: int | None = None,
    headless: bool = False,
    incognito: bool = False,
    new_window: bool = False,
    extra: Iterable[str] = (),
    browser: str | Path = "chrome",
) -> subprocess.Popen[bytes]:
    """Start Chrome with these addresses, and return its process without waiting for it.

    `browser` takes another one that is made from Chrome, by name or by path, as find() does.

    Chrome keeps running after this Python ends. `profile_folder` holds the profile, and is made
    when it is not there; from WSL it must be on a Windows drive. `port` is the debugging port.
    `extra` is for any other switch, such as "--window-size=1600,900".

    When a Chrome is already open on the same profile folder, it gets the addresses and the new
    process ends. That is how Chrome works, and not an error.
    """
    if any(url.startswith("-") for url in urls):
        raise ValueError("urls are addresses; put Chrome's switches in extra")
    if port is not None and not 1 <= port <= 65535:
        raise ValueError(f"port must be 1 to 65535, not {port}")
    if port is not None and profile_folder is None:
        raise ValueError("port needs profile_folder: Chrome opens no port on its main profile")
    switches = ["--no-first-run", "--no-default-browser-check"]
    if profile_folder is not None:
        folder = to_windows(profile_folder)
        if folder.startswith("\\\\"):
            raise WinbridgeError(
                f"Chrome needs its profile on a Windows drive, such as /mnt/c/Temp/chrome: {folder}"
            )
        switches.append(f"--user-data-dir={folder}")
    if port is not None:
        if taken := debugger(port):
            raise WinbridgeError(f"port {port} is already taken by {taken['Browser']}")
        switches.append(f"--remote-debugging-port={port}")
    switches += ["--headless=new"] if headless else []
    switches += ["--incognito"] if incognito else []
    switches += ["--new-window"] if new_window else []

    exe = find(browser)
    if profile_folder is not None:
        Path(to_linux(profile_folder)).mkdir(parents=True, exist_ok=True)
    try:
        proc = subprocess.Popen(
            [str(exe), *switches, *extra, *urls],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
            creationflags=getattr(subprocess, "DETACHED_PROCESS", 0),
        )
    except OSError as error:
        raise WinbridgeError(f"could not start {exe}: {error}") from None
    time.sleep(0.5)
    if proc.poll():
        raise WinbridgeError(f"Chrome ended at once with exit code {proc.returncode}")
    return proc


def debugger(port: int) -> dict[str, Any] | None:
    """What the Chrome that listens on this port says about itself, or None when there is none."""
    url = f"http://127.0.0.1:{port}/json/version"  # "localhost" costs Windows 2 seconds: IPv6 first
    for ask in (_from_here, _from_windows):
        try:
            info = json.loads(ask(url))
        except (OSError, ValueError):
            continue
        if isinstance(info, dict) and "Browser" in info:
            return info
    return None


def wait_for_debugger(port: int, timeout: float = 20) -> dict[str, Any]:
    """Wait until Chrome's debugging port answers, and return what debugger() returns."""
    end = time.monotonic() + timeout
    while (info := debugger(port)) is None:
        if time.monotonic() >= end:
            raise WinbridgeError(f"no Chrome answered on port {port} within {timeout:g} seconds")
        time.sleep(0.25)
    return info


def _from_here(url: str) -> bytes:
    # No proxy: this is about the port on this computer.
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(url, timeout=2) as reply:
        return reply.read()


def _from_windows(url: str) -> bytes:
    if sys.platform == "win32" or shutil.which("curl.exe") is None:
        return b""
    asked = ["curl.exe", "--silent", "--noproxy", "*", "--max-time", "2", url]
    return subprocess.run(asked, capture_output=True, stdin=subprocess.DEVNULL, check=False).stdout
