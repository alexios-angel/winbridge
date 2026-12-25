import http.server
import json
import shutil
import threading
import time
import uuid

import pytest

import winbridge
from winbridge import WinbridgeError, chrome


@pytest.fixture
def server():
    """Something that listens on a port and answers with reply["body"]."""
    reply = {"body": json.dumps({"Browser": "Chrome/140.0.0.0"})}

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.end_headers()
            self.wfile.write(reply["body"].encode())

        def log_message(self, format, *args):
            pass

    with http.server.HTTPServer(("127.0.0.1", 0), Handler) as listening:
        thread = threading.Thread(target=listening.serve_forever)
        thread.start()
        yield listening.server_port, reply
        listening.shutdown()
        thread.join()


@pytest.fixture
def switches(monkeypatch):
    """What Chrome would be started with."""
    started = []

    class Started:
        def __init__(self, command, **options):
            started.append(command)

        def poll(self):
            return None

    def launch(*urls, **options):
        chrome.launch(*urls, browser=__file__, **options)
        return started[-1][1:]

    monkeypatch.setattr(chrome.subprocess, "Popen", Started)
    monkeypatch.setattr(chrome, "debugger", lambda port: None)
    monkeypatch.setattr(chrome.time, "sleep", lambda seconds: None)
    return launch


@pytest.mark.wsl
def test_switches(switches, tmp_path, monkeypatch):
    usual = ["--no-first-run", "--no-default-browser-check"]
    assert switches() == usual
    monkeypatch.setattr(chrome, "to_windows", lambda path: "C:\\p")
    got = switches(
        "https://a.example",
        "https://b.example",
        profile_folder=tmp_path / "new",
        port=9333,
        headless=True,
        incognito=True,
        new_window=True,
        extra=["--mute-audio"],
    )
    assert got == [
        *usual,
        *("--user-data-dir=C:\\p", "--remote-debugging-port=9333", "--headless=new"),
        *("--incognito", "--new-window", "--mute-audio", "https://a.example", "https://b.example"),
    ]
    assert (tmp_path / "new").is_dir()


@pytest.mark.parametrize(
    ("urls", "wrong", "message"),
    [
        ([], {"port": 9333}, "needs profile_folder"),
        ([], {"port": 0, "profile_folder": "p"}, "1 to 65535"),
        ([], {"port": 70000, "profile_folder": "p"}, "1 to 65535"),
        (["--incognito"], {}, "in extra"),
    ],
)
def test_wrong_options(urls, wrong, message):
    with pytest.raises(ValueError, match=message):
        chrome.launch(*urls, **wrong)


def test_debugger(server):
    port, reply = server
    assert chrome.debugger(port) == {"Browser": "Chrome/140.0.0.0"}
    assert chrome.wait_for_debugger(port, timeout=1)
    for other in ("<html>some other server</html>", "[1, 2]", '{"no": "browser"}'):
        reply["body"] = other
        assert chrome.debugger(port) is None
    with pytest.raises(WinbridgeError, match=r"within 0\.5 seconds"):
        chrome.wait_for_debugger(port, timeout=0.5)


@pytest.mark.wsl
def test_errors(server, tmp_path, monkeypatch):
    port, _ = server
    exe = tmp_path / "chrome.exe"
    with pytest.raises(WinbridgeError, match=r"no .*chrome\.exe on Windows"):
        chrome.launch(browser=exe)
    exe.write_text("not a program")
    with pytest.raises(WinbridgeError, match="could not start"):
        chrome.launch(browser=exe)
    with pytest.raises(WinbridgeError, match="on a Windows drive"):
        chrome.launch(browser=exe, profile_folder=tmp_path / "profile")
    assert not (tmp_path / "profile").exists()
    monkeypatch.setattr(chrome, "to_windows", lambda path: "C:\\p")
    with pytest.raises(WinbridgeError, match="already taken by Chrome/140"):
        chrome.launch(browser=exe, profile_folder=tmp_path, port=port)


@pytest.mark.wsl
def test_find(tmp_path, monkeypatch):
    """Windows lists Chrome for this user, for everyone, for both or not at all."""
    listed, asked = [], []

    def powershell(code, timeout):
        asked.append(code)
        return winbridge.Result(0, "\n".join(listed))

    monkeypatch.setattr(chrome, "powershell", powershell)
    gone, mine, all_users = (tmp_path / name for name in ("gone.exe", "my chrome.exe", "all.exe"))
    mine.touch()
    all_users.touch()
    for listed[:], found in (
        (["", str(all_users)], all_users),
        ([f'"{winbridge.to_windows(mine)}"', str(all_users)], mine),
        ([str(gone), str(all_users)], all_users),
    ):
        assert chrome.find() == found
    listed[:] = [""]
    with pytest.raises(WinbridgeError, match="no vivaldi on Windows; name another browser"):
        chrome.find("vivaldi")
    assert "chrome.exe" in asked[0] and "vivaldi.exe" in asked[-1]
    asked.clear()
    assert chrome.find(mine) == chrome.find(winbridge.to_windows(mine)) == mine
    assert not asked


@pytest.mark.windows
@pytest.mark.parametrize("browser", ["chrome", "msedge"])
def test_a_real_headless_browser(browser):
    try:
        chrome.find(browser)
    except WinbridgeError as why:
        pytest.skip(str(why))
    name = f"winbridge-test-{uuid.uuid4().hex}"
    folder = winbridge.home() / "AppData" / "Local" / "Temp" / name
    port = 9400 + uuid.uuid4().int % 500
    where = f"Name='{browser}.exe' AND CommandLine LIKE '%{name}%'"
    mine = f'Get-CimInstance Win32_Process -Filter "{where}"'

    def launch():
        return chrome.launch(
            "about:blank", browser=browser, profile_folder=folder, port=port, headless=True
        )

    proc = launch()
    try:
        assert "Chrome/" in chrome.wait_for_debugger(port, timeout=60)["User-Agent"]
        with pytest.raises(WinbridgeError, match="already taken"):
            launch()
    finally:
        # Only the browser of this test: its command line names the folder.
        winbridge.powershell(f"{mine} | ForEach-Object {{ taskkill /T /F /PID $_.ProcessId }}")
        proc.kill()
        proc.wait(timeout=30)
        for _ in range(20):
            shutil.rmtree(folder, ignore_errors=True)
            if not folder.exists():
                break
            time.sleep(0.5)
    assert not folder.exists()
    assert winbridge.powershell(f"@({mine}).Count").output.strip() == "0"
