"""Run programs and scripts on Windows from WSL.

    run_script("report.py", ["in.docx", "./out.pdf"])   with Windows uv
    run_script("report.ps1", ["-Width", "1600"])        with Windows PowerShell
    run_python("import sys; print(sys.platform)")
    powershell("Get-Date")

Each returns Result(code, output). The output is what the program prints; its error messages go
straight to this program's. With echo=True the output is also printed as it arrives. With timeout=
(seconds) a script that runs longer is stopped, and WinbridgeError is raised. Ctrl+C stops it too,
and so does any other exception. Both also stop what a Python script started, but not what a .ps1
started. The program never reads this one's input, so it is safe inside a loop that does.
"""

import os
import shutil
import subprocess
import sys
import threading
import uuid
from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import NamedTuple

from winbridge._paths import WinbridgeError, program, to_linux, to_windows


class Result(NamedTuple):
    code: int
    output: str


def run_script(
    script: str | Path,
    args: Iterable[str] = (),
    *,
    raw: bool = False,
    packages: Iterable[str] = (),
    python: str | None = None,
    echo: bool = False,
    timeout: float | None = None,
) -> Result:
    """Run a script on Windows: a .ps1 with PowerShell, a .py with uv.exe.

    uv installs the packages that the script lists in its header (# /// script). `packages` adds
    some, and `python` asks for a version.

    An argument becomes a Windows path when that file exists, or when it has a / in it and its
    folder exists, so a file that the script will create works as "./out.pdf". raw=True passes every
    argument as it is.
    """
    if not Path(script).is_file():
        raise FileNotFoundError(f"no such script: {script}")
    return run(command(script, args, raw=raw, packages=packages, python=python), echo, timeout)


def run_python(
    code: str,
    args: Iterable[str] = (),
    *,
    packages: Iterable[str] = (),
    python: str | None = None,
    echo: bool = False,
    timeout: float | None = None,
) -> Result:
    """Run Python source text with uv.exe."""
    return run([*uv(packages, python), "python", "-c", code, *args], echo, timeout)


def powershell(code: str, *, echo: bool = False, timeout: float | None = None) -> Result:
    """Run PowerShell source text, with its output in UTF-8."""
    code = f"[Console]::OutputEncoding = [Text.Encoding]::UTF8; {code}"
    exe = ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", code]
    return run(exe, echo, timeout)


def command(
    script: str | Path,
    args: Iterable[str] = (),
    *,
    raw: bool = False,
    packages: Iterable[str] = (),
    python: str | None = None,
) -> list[str]:
    """The Windows command line that run_script runs."""
    script = Path(script)
    args = [to_windows(a) if not raw and _is_path(a) else a for a in args]
    if script.suffix.lower() != ".ps1":
        return [*uv(packages, python), to_windows(script), *args]
    if list(packages) or python:
        raise ValueError("packages and python are for uv; a .ps1 script takes neither")
    flags = ["-NoProfile", "-ExecutionPolicy", "Bypass", "-File"]
    return ["powershell.exe", *flags, to_windows(script), *args]


def _is_path(arg: str) -> bool:
    # A new file right under / is no path here, because /S and /Q are switches to a Windows program.
    folder = os.path.dirname(arg)
    new = folder not in ("", "/") and os.path.isdir(folder)
    return not arg.startswith("-") and (new or os.path.exists(arg))


def uv(packages: Iterable[str] = (), python: str | None = None) -> list[str]:
    """The start of a command line that runs something with Windows uv."""
    # --no-project: in a folder with a pyproject.toml, Windows uv would write a Windows environment
    # into the .venv that WSL uses.
    options = ["uv.exe", "run", "--quiet", "--no-project"]
    for package in packages:
        options += ["--with", package]
    return options + (["--python", python] if python else [])


def run(cmd: Sequence[str], echo: bool = False, timeout: float | None = None) -> Result:
    """Run one Windows command line."""
    if timeout is not None and timeout <= 0:
        raise ValueError(f"timeout must be more than 0, not {timeout}")
    program(cmd[0])
    tag = ""
    if list(cmd[:2]) == ["uv.exe", "run"]:
        # Ending uv.exe leaves its Python running, so _stop has to find uv.exe on the Windows side.
        # An option about a package that does not exist changes nothing, and marks this one run.
        tag = f"winbridge-{uuid.uuid4().hex}"
        cmd = [*cmd[:2], "--no-build-package", tag, *cmd[2:]]
    # WSLENV names the variables that cross into Windows. This one makes Python's output UTF-8.
    crossing = [v for v in (os.environ.get("WSLENV"), "PYTHONUTF8") if v]
    proc = subprocess.Popen(
        cmd,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        env=os.environ | {"PYTHONUTF8": "1", "WSLENV": ":".join(crossing)},
        encoding="utf-8",
        errors="replace",  # and text mode turns \r\n into \n
        start_new_session=True,  # Ctrl+C reaches only this program, which then stops that one
    )
    late = threading.Event()

    def give_up() -> None:
        late.set()
        _stop(proc, tag)

    timer = threading.Timer(timeout, give_up) if timeout else None
    if timer:
        timer.start()
    lines = []
    try:
        for line in proc.stdout or ():
            lines.append(line)
            if echo:
                print(line, end="", flush=True)
        code = proc.wait()
    except BaseException:
        _stop(proc, tag)
        raise
    finally:
        if timer:
            timer.cancel()
        if proc.stdout:
            proc.stdout.close()
    if late.is_set():
        raise WinbridgeError(
            f"{cmd[0]} was still running after {timeout:g} seconds, so it was stopped"
        )
    return Result(code, "".join(lines))


def _stop(proc: subprocess.Popen[str], tag: str) -> None:
    exe = shutil.which("powershell.exe")
    if tag and exe:
        find = "Get-CimInstance Win32_Process -Filter \"Name='uv.exe'\""
        mine = f"Where-Object CommandLine -like '*{tag}*'"
        end = "ForEach-Object { taskkill.exe /T /F /PID $_.ProcessId }"
        quiet = subprocess.DEVNULL
        # A second Ctrl+C ends this program and the wait, but not PowerShell in its own session. It
        # still has to find uv.exe, so nothing may end that before.
        subprocess.Popen(
            [exe, "-NoProfile", "-NonInteractive", "-Command", f"{find} | {mine} | {end}"],
            stdin=quiet,
            stdout=quiet,
            stderr=quiet,
            start_new_session=True,
        ).wait()
    proc.kill()


def open_file(path: str | Path, *, select: bool = False) -> None:
    """Open a file or folder as a double click does. select=True shows it in its folder instead."""
    if not Path(path).exists():
        raise FileNotFoundError(f"no such file or folder: {path}")
    target = to_windows(path)
    # Explorer's exit code is 1 even when it works.
    subprocess.run(
        [program("explorer.exe"), f"/select,{target}" if select else target],
        check=False,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def home() -> Path:
    r"""The Windows user's home folder, as a path that this Python can open."""
    if sys.platform == "win32":
        return Path.home()
    code, out = powershell("Write-Output $env:USERPROFILE", timeout=60)
    if code or not out.strip():
        raise WinbridgeError("could not ask Windows for the user's home folder")
    return Path(to_linux(out.strip()))
