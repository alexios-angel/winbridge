import os
import shutil
import subprocess

import pytest

from winbridge import WinbridgeError, _paths, is_windows_path, to_linux, to_windows

pytestmark = pytest.mark.wsl


def real(path, to="-w"):
    """What wslpath itself says; nothing where there is no wslpath."""
    if shutil.which("wslpath") is None:
        return ""
    asked = ["wslpath", "-a", to, path]
    return subprocess.run(asked, capture_output=True, text=True, check=True).stdout.rstrip("\n")


DISTRO = os.environ.get("WSL_DISTRO_NAME", "Ubuntu")
ROOT = real("/").rstrip("\\")  # \\wsl.localhost\Ubuntu, or \\wsl$\Ubuntu on an older Windows
C = real("C:\\", "-u").rstrip("/")  # /mnt/c, or what /etc/wsl.conf makes of it


def test_to_windows(tmp_path, monkeypatch):
    assert to_windows(f"{C}/Users/Public/x y.txt") == "C:\\Users\\Public\\x y.txt"
    assert to_windows(C) == "C:\\"
    assert to_windows(f"{C}/Users", mixed=True) == "C:/Users"
    assert to_windows("/home/me/a b/café.md") == f"{ROOT}\\home\\me\\a b\\café.md"  # not there
    assert to_windows("/") == f"{ROOT}\\"
    assert to_windows(tmp_path / "p.docx") == real(str(tmp_path / "p.docx"))
    assert to_windows(os.fsencode(tmp_path)) == real(str(tmp_path))
    assert to_windows("-x.txt").endswith("\\-x.txt")  # not read as an option
    (tmp_path / "link").symlink_to(f"{C}/Users/Public")
    assert to_windows(tmp_path / "link") == "C:\\Users\\Public"


def test_relative_paths(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "there.txt").touch()
    assert to_windows("new.pdf") == real(str(tmp_path / "new.pdf"))
    assert to_linux("sub\\dir\\f.txt") == f"{tmp_path}/sub/dir/f.txt"
    for path in ("there.txt", "out/new.pdf", "../x", "a/../b"):
        windows = path.replace("/", "\\")
        assert to_windows(path, absolute=False) == windows
        assert to_windows(path, absolute=False, mixed=True) == path
        assert to_linux(windows, absolute=False) == path
    assert to_windows(f"{C}/Users", absolute=False) == "C:\\Users"
    assert to_linux("C:\\Users", absolute=False) == f"{C}/Users"


def test_a_windows_path_stays_one():
    assert to_windows("C:\\Users\\x") == "C:\\Users\\x"
    assert to_windows("c:/Users/x") == "c:\\Users\\x"
    assert to_windows("C:\\Users\\x", mixed=True) == "C:/Users/x"
    assert to_windows("D:") == "D:"
    assert to_windows("\\\\server\\share\\f") == "\\\\server\\share\\f"
    assert to_windows(f"//wsl.localhost/{DISTRO}/home") == f"\\\\wsl.localhost\\{DISTRO}\\home"


def test_to_linux():
    assert to_linux("C:\\Users\\Public\\x y.txt") == f"{C}/Users/Public/x y.txt"
    assert to_linux("c:/Users") == f"{C}/Users"
    assert to_linux("C:\\") == to_linux("C:") == f"{C}/"
    assert to_linux(f"{ROOT}\\home\\me\\a.md") == "/home/me/a.md"
    assert to_linux(f"\\\\wsl$\\{DISTRO}\\home") == "/home"
    assert to_linux(f"//WSL.LOCALHOST/{DISTRO.lower()}/home") == "/home"
    assert to_linux("/home/me/x") == "/home/me/x"


@pytest.mark.parametrize("path", [f"{C}/Users/Public", f"{C}/nope/x.txt", "/home/me/a b.md"])
def test_there_and_back(path):
    assert to_windows(path) == real(path)
    assert to_linux(to_windows(path)) == to_linux(to_windows(path, mixed=True)) == path


def test_is_windows_path():
    for path in ("C:\\x", "c:/x", "C:", "\\\\server\\share", "//wsl$/Ubuntu"):
        assert is_windows_path(path)
    for path in ("/mnt/c", "notes.md", "a:b", "//server/share", ""):
        assert not is_windows_path(path)


@pytest.mark.parametrize("bad", ["", b"", "a\nb", "a\rb", "a\0b"])
def test_refuses_empty_and_broken_paths(bad):
    for translate in (to_windows, to_linux):
        with pytest.raises(ValueError, match=r"empty path|line break"):
            translate(bad)


def test_failures_say_why(monkeypatch):
    unmounted = next(d for d in "QXYZ" if not os.path.isdir(f"{C[:-1]}{d.lower()}"))
    with pytest.raises(WinbridgeError, match=f"drive {unmounted}: is not mounted in WSL"):
        to_linux(f"{unmounted}:\\x")
    with pytest.raises(WinbridgeError, match=r"on another computer \(fileserver\)"):
        to_linux("\\\\fileserver\\share\\x")
    with pytest.raises(WinbridgeError, match=r"another WSL distribution \(NoSuchDistro\)"):
        to_linux("\\\\wsl.localhost\\NoSuchDistro\\home")
    monkeypatch.setattr(_paths.shutil, "which", lambda name: None)
    with pytest.raises(WinbridgeError, match="only inside WSL"):
        to_windows("/home")
    assert to_windows("C:\\x") == "C:\\x"  # this needs no wslpath


def test_wslpath_that_hangs_or_says_nothing(monkeypatch):
    def hangs(*args, **options):
        raise subprocess.TimeoutExpired("wslpath", 30)

    monkeypatch.setattr(_paths.subprocess, "run", hangs)
    with pytest.raises(WinbridgeError, match="did not answer"):
        to_windows("/home")
    silent = subprocess.CompletedProcess([], 0, "", "")
    monkeypatch.setattr(_paths.subprocess, "run", lambda *args, **options: silent)
    with pytest.raises(WinbridgeError, match="could not translate"):
        to_windows("/home")
