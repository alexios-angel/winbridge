r"""Turn WSL paths into Windows paths and back, with the wslpath command.

    to_windows("/mnt/c/Users/me/a.docx")          C:\Users\me\a.docx
    to_windows("notes.md")                        \\wsl.localhost\Ubuntu\home\me\notes.md
    to_windows("/mnt/c/Users", mixed=True)        C:/Users
    to_linux(r"C:\Users\me\a.docx")               /mnt/c/Users/me/a.docx
    to_linux(r"\\wsl.localhost\Ubuntu\home\me")   /home/me

What this adds to the bare command:

- A path that is already in the wanted form comes back unchanged. (wslpath: C:\Users is CUsers.)
- A failure says why: a drive that WSL has not mounted, a share on another computer, or the files of
  another distribution. (wslpath prints only the path back.)
- An empty path is refused. (wslpath answers "." for it.)

The path does not have to exist. Symlinks are followed, as wslpath does.
"""

import os
import re
import shutil
import subprocess
import sys

DRIVE = re.compile(r"([A-Za-z]):(?:[\\/].*)?")
SHARE = re.compile(
    r"\\\\([^\\/]+)[\\/]*([^\\/]*).*|//(wsl\.localhost|wsl\$)/?([^/]*).*", re.IGNORECASE
)

AnyPath = str | bytes | os.PathLike[str] | os.PathLike[bytes]


class WinbridgeError(RuntimeError):
    """Something on the Windows side is missing or went wrong; the message says what in one line."""


def program(name: str) -> str:
    """Where a Windows program is, such as "robocopy.exe"."""
    if exe := shutil.which(name):
        return exe
    if name == "uv.exe":
        how = "install uv on Windows (winget install astral-sh.uv) and open a new terminal"
    else:
        how = "this needs Windows, or a WSL that has the Windows programs on its PATH"
    raise WinbridgeError(f"{name} is not on PATH; {how}")


def is_windows_path(path: AnyPath) -> bool:
    r"""True for a path on a drive (C:\x, c:/x, C:) or on a share (\\server\share)."""
    text = os.fsdecode(path)
    return bool(DRIVE.fullmatch(text) or SHARE.fullmatch(text))


def to_windows(path: AnyPath, *, mixed: bool = False, absolute: bool = True) -> str:
    """A WSL path as a Windows path.

    mixed=True writes it with forward slashes. absolute=False keeps a relative path relative: only
    its slashes change. On Windows itself the path is only made absolute.
    """
    text = _checked(path)
    if sys.platform == "win32" and absolute and not is_windows_path(text):
        text = os.path.abspath(text)
    relative = not absolute and not text.startswith("/")
    if sys.platform == "win32" or is_windows_path(text) or relative:
        return text.replace("\\", "/") if mixed else text.replace("/", "\\")
    return _wslpath("-m" if mixed else "-w", text)


def to_linux(path: AnyPath, *, absolute: bool = True) -> str:
    """A Windows path as a WSL path; absolute=False as for to_windows().

    On Windows itself the path is only made absolute.
    """
    text = _checked(path)
    if sys.platform == "win32":
        return os.path.abspath(text) if absolute else text
    if text.startswith("/") and not is_windows_path(text):
        return text
    if not absolute and not is_windows_path(text):
        return text.replace("\\", "/")
    if len(text) == 2 and is_windows_path(text):
        text += "\\"  # wslpath reads a bare "C:" as a file of that name in the current folder
    return _wslpath("-u", text)


def _checked(path: AnyPath) -> str:
    text = os.fsdecode(path)
    if not text:
        raise ValueError("empty path")
    if re.search(r"[\n\r\0]", text):
        raise ValueError(f"a path cannot hold a line break or a NUL character: {text!r}")
    return text


def _wslpath(way: str, text: str) -> str:
    exe = shutil.which("wslpath")
    if exe is None:
        raise WinbridgeError("wslpath is not on PATH; paths can be translated only inside WSL")
    try:
        done = subprocess.run(
            [exe, "-a", way, "--", text],
            capture_output=True,
            encoding="utf-8",
            errors="surrogateescape",
            stdin=subprocess.DEVNULL,
            timeout=30,
            check=False,
        )
    except subprocess.TimeoutExpired:
        raise WinbridgeError(f"wslpath did not answer within 30 seconds for {text}") from None
    out = done.stdout.rstrip("\n")
    if done.returncode or not out:
        raise WinbridgeError(_why(text))
    return out


def _why(text: str) -> str:
    """The reason that wslpath refuses a Windows path."""
    if m := DRIVE.fullmatch(text):
        return f"drive {m[1].upper()}: is not mounted in WSL: {text}"
    if m := SHARE.fullmatch(text):
        host, distro = m[1] or m[3], m[2] or m[4]
        if host.lower() in ("wsl.localhost", "wsl$"):
            here = os.environ.get("WSL_DISTRO_NAME", "unknown")
            return f"{text} belongs to another WSL distribution ({distro or 'none'}), not {here}"
        return f"{text} is on another computer ({host}), so it has no WSL path"
    return f"wslpath could not translate {text}"
