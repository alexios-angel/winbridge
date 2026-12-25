"""Copy or mirror a folder with robocopy.

    done = robocopy("notes", "/mnt/c/backup/notes", mirror=True, exclude_dirs=[".git"])
    print(done.copied, done.summary)

robocopy's exit code is a set of flags, not zero or an error: 1 = files were copied, 2 = the
destination has files that the source lacks, 4 = a file and a folder share a name, 8 = some copies
failed, 16 = nothing could be done. Copied names each flag, and a code of 8 or more raises
RobocopyError unless check=False.
"""

import re
import subprocess
import tempfile
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

from winbridge._paths import WinbridgeError, program, to_windows

COPY_FLAGS = set("DATSOUX")
# robocopy speaks the language of Windows. Numbers and order are the same in all of them.
ROW = re.compile(r"^[^:\n]*:((?:\s+[\d.]+(?: [kmgt])?){6})\s*$", re.MULTILINE)
ROWS = ("Dirs", "Files", "Bytes")
COLUMNS = ("Total", "Copied", "Skipped", "Mismatch", "FAILED", "Extras")
ERROR = re.compile(r"^.*(?:\(0x[0-9A-F]{8}\).*\n.*|#\d+ *:.*)$", re.MULTILINE)


@dataclass(frozen=True)
class Copied:
    """What one run of robocopy did."""

    code: int
    output: str

    @property
    def copied(self) -> bool:
        """At least one file was copied."""
        return bool(self.code & 1)

    @property
    def extras(self) -> bool:
        """The destination had files that the source lacks."""
        return bool(self.code & 2)

    @property
    def mismatched(self) -> bool:
        """A file and a folder share a name."""
        return bool(self.code & 4)

    @property
    def failed(self) -> bool:
        """Some files could not be copied: they were locked, or access was refused."""
        return bool(self.code & 8)

    @property
    def fatal(self) -> bool:
        """Nothing was copied: a bad path, no access, or a bad option."""
        return bool(self.code & 16)

    @property
    def ok(self) -> bool:
        return 0 <= self.code < 8

    @property
    def summary(self) -> dict[str, dict[str, int | str]]:
        """robocopy's closing table: {"Files": {"Total": 3, "Copied": 1, ...}, "Dirs": ...}.

        The names are these in every language of Windows. Bytes can carry a unit, as in "1.2 m".
        Empty when robocopy stopped early.
        """
        table: dict[str, dict[str, int | str]] = {}
        for name, row in zip(ROWS, ROW.findall(self.output), strict=False):
            cells = re.findall(r"[\d.]+(?: [kmgt])?", row)
            numbers = (int(cell) if cell.isdigit() else cell for cell in cells)
            table[name] = dict(zip(COLUMNS, numbers, strict=True))
        return table


class RobocopyError(WinbridgeError):
    """robocopy could not copy everything. When it ran, .result is what it did."""

    def __init__(self, message: str, result: Copied | None = None) -> None:
        super().__init__(message)
        self.result = result


def robocopy(
    src: str | Path,
    dst: str | Path,
    files: Iterable[str] = (),
    *,
    mirror: bool = False,
    subdirs: bool = False,
    empty_subdirs: bool = False,
    purge: bool = False,
    move: bool = False,
    exclude_files: Iterable[str] = (),
    exclude_dirs: Iterable[str] = (),
    exclude_older: bool = False,
    exclude_newer: bool = False,
    max_age: int | None = None,
    min_age: int | None = None,
    max_size: int | None = None,
    min_size: int | None = None,
    depth: int | None = None,
    retries: int = 1,
    wait: int = 1,
    threads: int | None = None,
    restartable: bool = False,
    copy: str | None = None,
    list_only: bool = False,
    quiet: bool = True,
    log: str | Path | None = None,
    extra: Iterable[str] = (),
    check: bool = True,
    timeout: float | None = None,
) -> Copied:
    """Copy the folder src to dst. `files` are names or patterns; without any, every file is copied.

    mirror=True                     make dst an exact copy, with subfolders. DELETES what src lacks.
    subdirs, empty_subdirs          include subfolders, without or with the empty ones
    purge=True                      delete what src lacks, in the folders that are copied
    move=True                       delete from src after copying
    exclude_files, exclude_dirs     names or patterns to leave out
    exclude_older, exclude_newer    leave out a file that is older or newer than the copy in dst
    max_age, min_age                in days
    max_size, min_size              in bytes
    depth                           how many levels of folders
    retries, wait                   for each file that fails; wait is in seconds
    threads                         how many files to copy at once, 1 to 128
    restartable=True                survive a network share that drops out
    copy                            what to copy of a file: letters from DATSOUX, as for /COPY
    list_only=True                  change nothing, only report
    quiet=False                     list every file in the output
    log                             also write the output to this file, as UTF-16
    extra                           other robocopy options, such as ["/FFT"]
    """
    src, dst = Path(src), Path(dst)
    if not src.is_dir():
        raise RobocopyError(f"the source is not a folder: {src}")
    if src.resolve() == dst.resolve():
        raise RobocopyError(f"the source and the destination are the same folder: {src}")
    if (mirror or purge) and src.resolve().is_relative_to(dst.resolve()):
        raise RobocopyError(
            f"copying {src} over its own parent {dst} this way would delete the source"
        )
    if mirror and move:
        raise ValueError("mirror and move together would delete files on both sides; pick one")
    if threads is not None and not 1 <= threads <= 128:
        raise ValueError(f"threads must be 1 to 128, not {threads}")
    if copy is not None and (not copy or set(copy.upper()) - COPY_FLAGS):
        raise ValueError(f"copy takes letters from DATSOUX, not {copy!r}")
    files = list(files)
    if any(name.startswith("/") for name in files):
        raise ValueError("files are names or patterns such as *.png; options go in extra")
    numbers = {
        "R": retries,
        "W": wait,
        "MAXAGE": max_age,
        "MINAGE": min_age,
        "MAX": max_size,
        "MIN": min_size,
        "LEV": depth,
        "MT": threads,
    }
    for flag, value in numbers.items():
        if value is not None and value < 0:
            raise ValueError(f"/{flag} takes a number of 0 or more, not {value}")

    exe = program("robocopy.exe")
    deep = mirror or subdirs or empty_subdirs
    options = {
        "/MIR": mirror,
        "/S": subdirs and not mirror,
        "/E": empty_subdirs and not mirror,
        "/PURGE": purge and not mirror,
        "/MOVE": move and deep,
        "/MOV": move and not deep,
        "/XO": exclude_older,
        "/XN": exclude_newer,
        "/Z": restartable,
        "/L": list_only,
    }
    command = [to_windows(src), to_windows(dst), *files]
    command += [flag for flag, on in options.items() if on]
    command += [f"/{flag}:{value}" for flag, value in numbers.items() if value is not None]
    command += [f"/COPY:{copy.upper()}"] if copy else []
    command += ["/NP", *(["/NFL", "/NDL", "/NJH"] if quiet else [])]
    for flag, names in (("/XF", list(exclude_files)), ("/XD", list(exclude_dirs))):
        command += [flag, *names] if names else []
    command += extra

    with tempfile.TemporaryDirectory() as folder:
        # What robocopy prints has only the letters of one code page. Its log can have all.
        report = Path(log) if log else Path(folder) / "log"
        report.unlink(missing_ok=True)
        try:
            done = subprocess.run(
                [exe, *command, f"/UNILOG:{to_windows(report)}"],
                capture_output=True,
                stdin=subprocess.DEVNULL,
                timeout=timeout,
                check=False,
            )
        except subprocess.TimeoutExpired:
            raise RobocopyError(
                f"robocopy was still running after {timeout:g} s, so it was stopped"
            ) from None
        # An option that robocopy does not know is told on the screen, and there is no log.
        output = report.read_text(encoding="utf-16") if report.exists() else _screen(done.stdout)
    result = Copied(done.returncode, output)
    if check and not result.ok:
        what = "nothing could be copied" if result.fatal else "some files could not be copied"
        error = ERROR.search(output)
        reason = f": {' '.join(error[0].split())}" if error else ""
        raise RobocopyError(f"robocopy {src} -> {dst}: {what}{reason}", result)
    return result


def _screen(said: bytes) -> str:
    """What robocopy printed. It uses the code page of the terminal, which chcp.com tells."""
    told = subprocess.run(
        [program("chcp.com")], capture_output=True, stdin=subprocess.DEVNULL, check=False
    )
    page = re.search(r"\d+", told.stdout.decode("ascii", "ignore"))
    text = said.decode(f"cp{page[0]}" if page else "cp437", "replace")
    return text.replace("\r\n", "\n")
