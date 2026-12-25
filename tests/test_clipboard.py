from pathlib import Path

import pytest

import winbridge
from winbridge import WinbridgeError, clipboard

# Stands in for the Windows half: keeps the text in a file beside it, and "saves" two images.
FAKE = """
import pathlib, sys
what, path = sys.argv[1], pathlib.Path(sys.argv[2])
held = pathlib.Path(sys.argv[0]).with_name("held")
if what == "get-text":
    path.write_bytes(held.read_bytes())
elif what == "save-image":
    print("café.png")
    print("graph.png")
else:
    held.write_bytes(what.encode() + b" " + path.read_bytes())
"""


@pytest.fixture
def fake(tmp_path, monkeypatch):
    script = tmp_path / "fake.py"
    script.write_text(FAKE, encoding="utf-8")
    monkeypatch.setattr(clipboard, "HALF", script)
    return tmp_path / "held"


@pytest.mark.windows
def test_the_windows_half(tmp_path):
    script = Path(__file__).with_name("private_clipboard.py")
    package = Path(clipboard.__file__).parent
    done = winbridge.run_script(script, [str(package), str(tmp_path)], timeout=100)
    assert done == (0, "untouched\n")


@pytest.mark.windows
def test_text_goes_across_unchanged(fake):
    text = "café ≤ 🙂\r\n" + "long " * 50_000
    clipboard.set_text(text)
    assert fake.read_bytes().decode() == f"set-text {text}"
    assert clipboard.get_text() == f"set-text {text}".replace("\r\n", "\n")
    clipboard.set_html("<b>é</b>")
    assert fake.read_bytes().decode() == "set-html <b>é</b>"


@pytest.mark.windows
def test_images_are_named_with_their_folder(fake, tmp_path):
    assert clipboard.save_image(tmp_path) == [tmp_path / "café.png", tmp_path / "graph.png"]


@pytest.mark.windows
def test_the_real_clipboard_can_be_read():
    assert isinstance(clipboard.get_text(), str)  # what it holds is nobody's business


@pytest.mark.windows
def test_errors(fake, tmp_path):
    with pytest.raises(NotADirectoryError, match="no such folder"):
        clipboard.save_image(tmp_path / "nope")
    (tmp_path / "fake.py").write_text("raise SystemExit(3)")
    with pytest.raises(WinbridgeError, match=r"set-text, exit code 3"):
        clipboard.set_text("x")
