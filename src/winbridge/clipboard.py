"""The Windows clipboard: plain text, rich text and images.

The clipboard belongs to Windows, so each call runs _clipboard_windows.py there with uv.exe. Text
goes through a temporary file, so its length and its characters do not matter.
"""

import tempfile
from pathlib import Path

from winbridge._paths import WinbridgeError, to_windows
from winbridge._run import run, uv

HALF = Path(__file__).with_name("_clipboard_windows.py")
PACKAGES = ["pillow>=10", "pywin32>=306"]


def get_text() -> str:
    """The clipboard's plain text; "" when it holds none."""
    with tempfile.TemporaryDirectory() as folder:
        file = Path(folder) / "text"
        _on_windows("get-text", file)
        return file.read_bytes().decode("utf-8").replace("\r\n", "\n")


def set_text(text: str) -> None:
    """Replace the clipboard with plain text."""
    _send("set-text", text)


def set_html(fragment: str) -> None:
    """Replace the clipboard with rich text, which pastes with its formatting, as from a browser.

    `fragment` is the HTML of what was "copied", such as "<p>One <b>word</b></p>".
    """
    _send("set-html", fragment)


def save_image(folder: str | Path = ".") -> list[Path]:
    """Save the clipboard's image, or the image files copied in Explorer, into a folder.

    An image becomes clip_<date>_<time>.png. A copied file, or a path that "Copy as path" put there
    as text, keeps its name. No file is written over: a number is added to the name instead. Returns
    the new files; none when the clipboard holds no image.
    """
    folder = Path(folder)
    if not folder.is_dir():
        raise NotADirectoryError(f"no such folder: {folder}")
    return [folder / name for name in _on_windows("save-image", folder).splitlines()]


def _send(what: str, text: str) -> None:
    with tempfile.TemporaryDirectory() as folder:
        file = Path(folder) / "text"
        file.write_bytes(text.encode("utf-8"))
        _on_windows(what, file)


def _on_windows(what: str, path: Path) -> str:
    # Not as a script of uv's own: it runs none from its cache, and that is where uvx keeps this.
    half = ["python", to_windows(HALF), what, to_windows(path)]
    code, output = run([*uv(PACKAGES), *half], timeout=120)
    if code:
        raise WinbridgeError(f"the Windows clipboard could not be used ({what}, exit code {code})")
    return output
