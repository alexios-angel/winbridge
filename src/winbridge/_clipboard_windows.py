"""The Windows half of clipboard.py, which runs this file there with pillow and pywin32."""

import argparse
import re
import shutil
import sys
import time
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

IMAGE_FILE = re.compile(r"(?:[a-z]:|\\\\).*\.(?:png|jpe?g|gif|bmp|webp)", re.IGNORECASE)


@contextmanager
def opened() -> Generator[Any]:
    """The clipboard, opened. This tries for a second, as another program can hold it a moment."""
    import pywintypes
    import win32clipboard

    for left in range(20, -1, -1):
        try:
            win32clipboard.OpenClipboard()
            break
        except pywintypes.error:
            if not left:
                raise
            time.sleep(0.05)
    try:
        yield win32clipboard
    finally:
        win32clipboard.CloseClipboard()


def get_text() -> str:
    with opened() as clipboard:
        if clipboard.IsClipboardFormatAvailable(clipboard.CF_UNICODETEXT):
            return clipboard.GetClipboardData(clipboard.CF_UNICODETEXT)
        return ""


def set_text(text: str) -> None:
    with opened() as clipboard:
        clipboard.EmptyClipboard()
        clipboard.SetClipboardData(clipboard.CF_UNICODETEXT, text)


def set_html(fragment: str) -> None:
    with opened() as clipboard:
        clipboard.EmptyClipboard()
        kind = clipboard.RegisterClipboardFormat("HTML Format")
        # The NUL ends the data. Without it a reader runs on into leftover memory.
        clipboard.SetClipboardData(kind, html_format(fragment) + b"\0")


def html_format(fragment: str) -> bytes:
    """What Windows calls "HTML Format": a header of byte offsets, then a page, the part marked."""
    head = "Version:0.9\r\nStartHTML:{:010d}\r\nEndHTML:{:010d}\r\n"
    head += "StartFragment:{:010d}\r\nEndFragment:{:010d}\r\n"
    before, after = b"<html><body><!--StartFragment-->", b"<!--EndFragment--></body></html>"
    body = fragment.encode("utf-8")
    page = len(head.format(0, 0, 0, 0))
    start = page + len(before)
    end = start + len(body)
    offsets = head.format(page, end + len(after), start, end).encode("ascii")
    return offsets + before + body + after


def save_image(folder: Path) -> list[str]:
    """Save the clipboard's image or image files into a folder; the names they got."""
    from PIL import Image, ImageGrab

    held = ImageGrab.grabclipboard()  # an image, a list of copied files, or None
    if isinstance(held, Image.Image):
        target = free(folder / time.strftime("clip_%Y-%m-%d_%H%M%S.png"))
        held.save(target, "PNG")
        return [target.name]
    lines = held if isinstance(held, list) else get_text().splitlines()
    saved = []
    for line in (str(line).strip().strip('"') for line in lines):
        if not IMAGE_FILE.fullmatch(line):
            continue
        if not Path(line).is_file():
            print(f"missing: {line}", file=sys.stderr)
            continue
        target = free(folder / Path(line).name)
        shutil.copyfile(line, target)
        saved.append(target.name)
    return saved


def free(path: Path) -> Path:
    """The path, or the same with -2, -3, ... in its name when a file is there."""
    wanted, number = path, 1
    while path.exists():
        number += 1
        path = wanted.with_stem(f"{wanted.stem}-{number}")
    return path


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("what", choices=["get-text", "set-text", "set-html", "save-image"])
    parser.add_argument("path", type=Path)
    args = parser.parse_args()
    if args.what == "get-text":
        args.path.write_bytes(get_text().encode("utf-8", "replace"))
    elif args.what == "save-image":
        for name in save_image(args.path):
            print(name)
    else:
        text = args.path.read_bytes().decode("utf-8")
        (set_text if args.what == "set-text" else set_html)(text)


if __name__ == "__main__":
    main()
