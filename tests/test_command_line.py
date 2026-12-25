import io
import subprocess
import sys

import pytest

from winbridge import Copied, WinbridgeError, __main__, chrome, clipboard, to_linux
from winbridge.__main__ import main


@pytest.mark.wsl
def test_path(capsys):
    c = to_linux("C:\\").rstrip("/")  # /mnt/c, or what /etc/wsl.conf makes of it
    assert main(["path", f"{c}/Users", c]) == 0
    assert capsys.readouterr().out == "C:\\Users\nC:\\\n"
    assert main(["path", "-m", f"{c}/Users"]) == 0
    assert capsys.readouterr().out == "C:/Users\n"
    assert main(["path", "--relative", "a/b"]) == 0
    assert capsys.readouterr().out == "a\\b\n"
    assert main(["path", "-u", "\\\\fileserver\\s", "C:\\Users"]) == 1  # the good one still prints
    shown = capsys.readouterr()
    assert shown.out == f"{c}/Users\n"
    assert "another computer" in shown.err


@pytest.mark.windows
def test_run_passes_options_and_the_exit_code_on(tmp_path):
    script = tmp_path / "x.ps1"
    script.write_text('Write-Output "$args"\nexit 7\n')
    command = [sys.executable, "-m", "winbridge", "run", "--raw", str(script), "--raw", "-w", "a b"]
    done = subprocess.run(command, capture_output=True, text=True, check=False, input="")
    assert (done.returncode, done.stdout, done.stderr) == (7, "--raw -w a b\n", "")


def test_clip(tmp_path, monkeypatch, capsys):
    held = []
    monkeypatch.setattr(clipboard, "set_text", held.append)
    monkeypatch.setattr(clipboard, "set_html", lambda html: held.append(f"html {html}"))
    monkeypatch.setattr(clipboard, "get_text", lambda: "no line end")
    monkeypatch.setattr(
        clipboard, "save_image", lambda folder: [folder / "a.png", folder / "b.png"]
    )
    monkeypatch.setattr("sys.stdin", io.StringIO("piped\n"))
    (tmp_path / "page.html").write_text("<b>é</b>", encoding="utf-8")
    assert main(["clip", "set-text", "typed"]) == main(["clip", "set-text"]) == 0
    assert main(["clip", "set-text", ""]) == 0
    assert main(["clip", "set-html", str(tmp_path / "page.html")]) == 0
    assert held == ["typed", "piped\n", "", "html <b>é</b>"]
    assert main(["clip", "get-text"]) == 0
    assert capsys.readouterr().out == "no line end"
    assert main(["clip", "save-image", str(tmp_path)]) == 0
    assert capsys.readouterr().out == f"{tmp_path / 'a.png'}\n{tmp_path / 'b.png'}\n"
    monkeypatch.setattr(clipboard, "save_image", lambda folder: [])
    assert main(["clip", "save-image"]) == 1
    assert "holds no image" in capsys.readouterr().err


def test_robocopy(tmp_path, monkeypatch, capsys):
    asked = []

    def record(*places, **options):
        asked.append((places, options))
        return Copied(1, "\n  report  \n")

    monkeypatch.setattr(__main__, "robocopy", record)
    command = ["robocopy", "a", "b", "*.png", "--mirror", "--exclude-dirs", ".git", "x"]
    assert main([*command, "--threads", "8", "--extra=/FFT", "--extra", "/Z"]) == 0
    assert capsys.readouterr().out == "report\n"
    (places, options), *_ = asked
    assert [str(place) for place in places[:2]] == ["a", "b"] and places[2] == ["*.png"]
    assert (
        options["mirror"] and options["exclude_dirs"] == [".git", "x"] and options["threads"] == 8
    )
    assert options["extra"] == ["/FFT", "/Z"]
    assert not options["empty_subdirs"] and not options["list_only"] and options["quiet"]
    assert main(["robocopy", "a", "b", "--subdirs", "--list-only"]) == 0
    _, options = asked[1]
    assert options["empty_subdirs"] and options["list_only"] and not options["quiet"]
    assert not options["mirror"] and options["extra"] == []


def test_chrome(monkeypatch, capsys):
    asked = []
    monkeypatch.setattr(chrome, "launch", lambda *urls, **options: asked.append((urls, options)))
    monkeypatch.setattr(chrome, "wait_for_debugger", lambda port: {"Browser": f"Chrome on {port}"})
    monkeypatch.setattr(chrome, "debugger", lambda port: None)
    assert main(["chrome", "https://example.org", "--incognito", "--extra=--mute-audio"]) == 0
    assert asked[0][0] == ("https://example.org",)
    assert asked[0][1]["extra"] == ["--mute-audio"]
    assert asked[0][1]["incognito"] and not asked[0][1]["headless"]
    assert asked[0][1]["browser"] == "chrome"
    assert capsys.readouterr().out == ""
    assert main(["chrome", "--browser", "msedge", "--profile-folder", "p", "--port", "9333"]) == 0
    assert asked[1][1]["browser"] == "msedge"
    assert capsys.readouterr().out == "Chrome on 9333\n"
    assert main(["chrome", "--status", "--port", "9333"]) == 1
    assert capsys.readouterr().out == "no Chrome on port 9333\n"
    with pytest.raises(SystemExit):
        main(["chrome", "--status"])


def test_an_error_is_one_line(monkeypatch, capsys):
    assert main(["run", "nope.py"]) == 1
    assert capsys.readouterr().err == "winbridge: no such script: nope.py\n"
    for error, code in ((WinbridgeError("no Windows"), 1), (KeyboardInterrupt(), 130)):

        def fail(error=error):
            raise error

        monkeypatch.setattr(clipboard, "get_text", fail)
        assert main(["clip", "get-text"]) == code
    assert capsys.readouterr().err == "winbridge: no Windows\n"
