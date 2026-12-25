import os
import shutil
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

import winbridge
from winbridge import WinbridgeError
from winbridge._run import command

# Writes its process number to the first file, then waits until there is a second one.
WAITS = """
import os, pathlib, sys, time
pathlib.Path(sys.argv[1]).write_text(str(os.getpid()))
end = time.time() + 60
while time.time() < end and not os.path.exists(sys.argv[2]):
    time.sleep(0.1)
"""


def waits(folder, name, **options):
    """Run WAITS on Windows."""
    files = [winbridge.to_windows(folder / f"{name}.{what}") for what in ("pid", "stop")]
    return winbridge.run_python(WAITS, files, **options)


def started(folder, name):
    """The process number of a running WAITS."""
    file, end = folder / f"{name}.pid", time.monotonic() + 60
    while not (file.exists() and file.read_text()) and time.monotonic() < end:
        time.sleep(0.1)
    return file.read_text()


def running(pid):
    """Whether Windows has a process with this number."""
    asked = f"@(Get-Process -Id {int(pid)} -ErrorAction SilentlyContinue).Count"
    return winbridge.powershell(asked).output.strip() != "0"


@pytest.mark.wsl
def test_which_arguments_become_windows_paths(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "in.docx").touch()
    (tmp_path / "My Notes").mkdir()
    args = ["in.docx", f"{tmp_path}/new.pdf", "./out.pdf", "My Notes"]
    names = [arg.rpartition("\\")[2] for arg in command("x.py", args)[-4:]]
    assert names == ["in.docx", "new.pdf", "out.pdf", "My Notes"]
    assert command("x.py", args, raw=True)[-4:] == args
    others = ["--width", "1600", "plain", "nowhere/x.pdf", "-in.docx", "/S", "C:\\x", "y" * 5000]
    others += ["https://example.org/x"]
    assert command("x.py", others)[-len(others) :] == others


@pytest.mark.wsl
def test_command():
    got = command("x.py", packages=["pillow", "lxml"], python="3.13")
    assert got[:-1] == [
        *("uv.exe", "run", "--quiet", "--no-project"),
        *("--with", "pillow", "--with", "lxml", "--python", "3.13"),
    ]
    assert command("x.PS1")[:2] == ["powershell.exe", "-NoProfile"]
    with pytest.raises(ValueError, match="for uv"):
        command("x.ps1", packages=["pillow"])


def test_errors(tmp_path, monkeypatch):
    with pytest.raises(FileNotFoundError, match="no such script"):
        winbridge.run_script(tmp_path / "nope.py")
    with pytest.raises(FileNotFoundError, match="no such file"):
        winbridge.open_file(tmp_path / "nope.png")
    with pytest.raises(ValueError, match="timeout"):
        winbridge.run(["uv.exe"], timeout=0)
    with pytest.raises(WinbridgeError, match="not on PATH; this needs Windows"):
        winbridge.run(["no-such-program.exe"])
    find = shutil.which
    monkeypatch.setattr("shutil.which", lambda name: None if name == "uv.exe" else find(name))
    for needs_uv in (lambda: winbridge.run_python("1"), winbridge.clipboard.get_text):
        with pytest.raises(WinbridgeError, match=r"^uv\.exe is not on PATH; install uv on Windows"):
            needs_uv()


@pytest.mark.wsl
@pytest.mark.parametrize("select", [False, True])
def test_open_file(tmp_path, monkeypatch, select):
    ran = []
    monkeypatch.setattr("winbridge._run.program", lambda name: name)
    monkeypatch.setattr("winbridge._run.to_windows", lambda path: "C:\\graph.png")
    monkeypatch.setattr("winbridge._run.subprocess.run", lambda cmd, **options: ran.append(cmd))
    winbridge.open_file(tmp_path, select=select)
    assert ran == [["explorer.exe", "/select,C:\\graph.png" if select else "C:\\graph.png"]]


@pytest.mark.windows
def test_powershell_script(tmp_path, capfd):
    script = tmp_path / "echo args.ps1"
    script.write_text("foreach ($a in $args) { Write-Output $a }\nexit 3\n")
    (tmp_path / "in.docx").touch()
    code, output = winbridge.run_script(script, [f"{tmp_path}/in.docx", "-W", "16"], echo=True)
    lines = output.splitlines()
    assert code == 3
    assert lines[0].endswith("\\in.docx")
    assert lines[1:] == ["-W", "16"]
    assert capfd.readouterr().out == output  # echo prints it as well


@pytest.mark.windows
def test_python_script_with_a_package(tmp_path):
    script = tmp_path / "café.py"
    script.write_text(
        "# /// script\n# dependencies = ['idna']\n# ///\n"
        "import sys, idna\nprint(sys.platform, idna.encode('café').decode(), 'café', input)\n"
        "print(repr(sys.stdin.read()))\n",
        encoding="utf-8",
    )
    code, output = winbridge.run_script(script)
    assert code == 0
    assert output.startswith("win32 xn--caf-dma café")
    assert output.endswith("\n''\n")  # it cannot read this program's input


@pytest.mark.windows
def test_source_text():
    assert winbridge.powershell("Write-Output ('caf' + [char]233); exit 4") == (4, "café\n")
    show = "import sys, idna; print(sys.platform, sys.argv[1])"
    assert winbridge.run_python(show, ["x y"], packages=["idna"]) == (0, "win32 x y\n")
    assert winbridge.home().is_dir()


@pytest.mark.windows
def test_a_late_script_is_stopped_with_what_it_started(tmp_path):
    with pytest.raises(WinbridgeError, match="still running after 6 seconds"):
        waits(tmp_path, "late", timeout=6)
    assert not running(started(tmp_path, "late"))


@pytest.mark.wsl
@pytest.mark.windows
def test_ctrl_c_stops_the_script_and_no_other(tmp_path):
    def press_ctrl_c():
        started(tmp_path, "mine")
        os.kill(os.getpid(), signal.SIGINT)

    ended = []
    other = threading.Thread(target=lambda: ended.append(waits(tmp_path, "other")))
    other.start()
    pid = started(tmp_path, "other")
    presser = threading.Thread(target=press_ctrl_c)
    presser.start()
    with pytest.raises(KeyboardInterrupt):
        waits(tmp_path, "mine")
    presser.join()
    assert not running(started(tmp_path, "mine"))
    assert running(pid)
    (tmp_path / "other.stop").touch()
    other.join()
    assert ended == [(0, "")]


@pytest.mark.wsl
@pytest.mark.windows
def test_a_signal_stops_the_script(tmp_path):
    script = tmp_path / "waits.py"
    script.write_text(WAITS)
    runs = {}
    for name, code in (("SIGTERM", 143), ("SIGHUP", 129), ("SIGINT", 130)):
        files = [str(tmp_path / f"{name}.{what}") for what in ("pid", "stop")]
        command = [sys.executable, "-m", "winbridge", "run", str(script), *files]
        runs[name] = subprocess.Popen(command, start_new_session=True), code
    for name, (proc, code) in runs.items():
        pid = started(tmp_path, name)
        for _ in range(2):  # `timeout` sends its signal twice, and so do people in a hurry
            os.killpg(proc.pid, getattr(signal, name))
            time.sleep(0.2)
        assert proc.wait(60) == code
        end = time.monotonic() + 20
        while running(pid):
            assert time.monotonic() < end, f"{name} left the script running"


@pytest.mark.wsl
def test_signals_that_are_ignored(tmp_path):
    code = """
import signal, sys
from winbridge.__main__ import start
sys.argv[1:] = ["path", "C:/x"]
start()
print(signal.getsignal(signal.SIGHUP) is signal.SIG_IGN)
try:
    signal.raise_signal(signal.SIGTERM)
except SystemExit as ended:
    print(ended.code, signal.getsignal(signal.SIGTERM) is signal.SIG_IGN)
"""
    command = ["nohup", sys.executable, "-c", code]
    done = subprocess.run(command, capture_output=True, text=True, check=False, cwd=tmp_path)
    assert done.stdout == "C:\\x\nTrue\n143 True\n"


@pytest.mark.skipif(sys.platform != "win32", reason="about Windows itself")
def test_on_windows_itself(tmp_path):
    assert winbridge.to_windows(tmp_path / "a b.docx") == str(tmp_path / "a b.docx")
    assert winbridge.to_windows("C:/Users/Public", mixed=True) == "C:/Users/Public"
    assert winbridge.to_windows("a/../b", absolute=False) == "a\\..\\b"
    assert winbridge.to_linux("C:\\x") == "C:\\x"
    assert winbridge.home() == Path.home()
