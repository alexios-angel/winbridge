# /// script
# requires-python = ">=3.11"
# dependencies = ["pillow>=10", "pywin32>=306"]
# ///
"""Check _clipboard_windows.py on Windows, with a clipboard of its own.

A process on another window station has another clipboard, so the one in use is not touched. Other
programs can be on that station too (Chrome is), so this clears its clipboard first and last.
"""

import argparse
import io
import struct
import sys
from pathlib import Path

import win32clipboard
import win32service
from PIL import Image

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("package", type=Path, help="the folder with _clipboard_windows.py")
parser.add_argument("folder", type=Path, help="an empty folder")
args = parser.parse_args()
sys.path.insert(0, str(args.package))
import _clipboard_windows as half  # noqa: E402

before = win32clipboard.GetClipboardSequenceNumber()
home = win32service.GetProcessWindowStation()
station = win32service.CreateWindowStation(None, 0, 0x37F, None)
station.SetProcessWindowStation()
assert win32service.GetUserObjectInformation(station, 2) != "WinSta0"  # 2: its name


def clear():
    with half.opened() as clipboard:
        clipboard.EmptyClipboard()


def put(kind, data):
    with half.opened() as clipboard:
        clipboard.EmptyClipboard()
        clipboard.SetClipboardData(kind, data)


def save():
    names = half.save_image(args.folder)
    assert all((args.folder / name).is_file() for name in names)
    return names


clear()
assert half.get_text() == ""
assert save() == []

for text in ("café ≤ 🙂", "two\r\nlines", "", "long " * 100_000):
    half.set_text(text)
    assert half.get_text() == text
assert save() == []  # text that is no path to an image

html = "<p>Café <b>bold</b> &amp; x≤y</p>"
half.set_html(html)
with half.opened() as clipboard:
    data = clipboard.GetClipboardData(clipboard.RegisterClipboardFormat("HTML Format"))
data = data.rstrip(b"\0")
head = dict(line.split(":") for line in data.decode().split("\r\n")[:5])
assert head["Version"] == "0.9"
assert data[int(head["StartHTML"]) : int(head["EndHTML"])].startswith(b"<html>")
assert int(head["EndHTML"]) == len(data)
assert data[int(head["StartFragment"]) : int(head["EndFragment"])].decode() == html
assert half.get_text() == ""  # the old text is gone

# A picture, as a screenshot tool leaves it: a bitmap without its file header.
picture = io.BytesIO()
Image.new("RGB", (30, 20), "red").save(picture, "BMP")
put(win32clipboard.CF_DIB, picture.getvalue()[14:])
half.time.strftime = lambda form: "clip_2026-01-02_030405.png"
assert save() == ["clip_2026-01-02_030405.png"]
assert save() == ["clip_2026-01-02_030405-2.png"]  # the same second: not written over
with Image.open(args.folder / "clip_2026-01-02_030405-2.png") as saved:
    assert (saved.size, saved.getpixel((5, 5))) == ((30, 20), (255, 0, 0))

# Files, as Explorer copies them: a list of names, each ended by a NUL.
source = args.folder / "from"
source.mkdir()
(source / "graph.PNG").write_bytes(b"first")
(source / "notes.txt").write_bytes(b"no image")
names = "".join(f"{source / name}\0" for name in ("graph.PNG", "notes.txt", "gone.png")) + "\0"
put(win32clipboard.CF_HDROP, struct.pack("<IiiII", 20, 0, 0, 0, 1) + names.encode("utf-16-le"))
assert save() == ["graph.PNG"]
assert (args.folder / "graph.PNG").read_bytes() == b"first"

half.set_text(f'"{source / "graph.PNG"}"')  # "Copy as path"
assert save() == ["graph-2.PNG"]

clear()
home.SetProcessWindowStation()
print("untouched" if win32clipboard.GetClipboardSequenceNumber() == before else "changed")
