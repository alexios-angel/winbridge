import subprocess
import sys
from pathlib import Path

import pytest

from winbridge import Copied, RobocopyError, WinbridgeError, _robocopy, robocopy

ENGLISH = """
               Total    Copied   Skipped  Mismatch    FAILED    Extras
    Dirs :         3         1         2         0         0         0
   Files :        12         5         7         0         0         1
   Bytes :    1.20 m   500.0 k       700         0         0         0
   Times :   0:00:01   0:00:00                       0:00:00   0:00:01
"""
GERMAN = """
           Insgesamt   KopiertÜbersprungenKeine Übereinstimmung    FEHLER    Extras
Verzeich.:         3         1         2         0         0         0
  Dateien:        12         5         7         0         0         1
    Bytes:    1.20 m   500.0 k       700         0         0         0
   Zeiten:   0:00:01   0:00:00                       0:00:00   0:00:01
"""
FRENCH = """
               Total     Copié    IgnoréDiscordance     ÉCHEC    Extras
     Rép\N{NO-BREAK SPACE}:         3         1         2         0         0         0
Fichiers\N{NO-BREAK SPACE}:        12         5         7         0         0         1
  Octets\N{NO-BREAK SPACE}:    1.20 m   500.0 k       700         0         0         0
  Heures\N{NO-BREAK SPACE}:   0:00:01   0:00:00                       0:00:00   0:00:01
"""


@pytest.fixture
def options(tmp_path, monkeypatch):
    """The options that robocopy would be started with."""

    def started_with(files=(), **options):
        ran = []

        def record(cmd, **_):
            ran.extend(cmd)
            return subprocess.CompletedProcess(cmd, 0, "", "")

        with monkeypatch.context() as patch:
            patch.setattr(_robocopy, "program", lambda name: name)
            patch.setattr(_robocopy, "to_windows", lambda path: Path(path).name)
            patch.setattr(_robocopy, "_screen", lambda said: "")
            patch.setattr(_robocopy.subprocess, "run", record)
            robocopy(tmp_path, tmp_path / "dst", files, **options)
        assert ran[:3] == ["robocopy.exe", tmp_path.name, "dst"]
        assert ran[-1] == "/UNILOG:log"
        return ran[3:-1]

    return started_with


def test_options(options):
    quiet = ["/NP", "/NFL", "/NDL", "/NJH"]
    assert options() == ["/R:1", "/W:1", *quiet]
    got = options(
        ["*.png", "My Notes"],
        mirror=True,
        exclude_dirs=["Cache", "Code Cache"],
        exclude_files=["*.tmp"],
        threads=8,
        retries=0,
        wait=0,
        copy="dat",
        list_only=True,
        quiet=False,
        extra=["/FFT"],
        depth=2,
        max_age=7,
    )
    assert got == [
        *("*.png", "My Notes", "/MIR", "/L", "/R:0", "/W:0", "/MAXAGE:7", "/LEV:2", "/MT:8"),
        *("/COPY:DAT", "/NP", "/XF", "*.tmp", "/XD", "Cache", "Code Cache", "/FFT"),
    ]
    for wanted, flags in (
        ({"subdirs": True}, ["/S"]),
        ({"empty_subdirs": True}, ["/E"]),
        ({"move": True}, ["/MOV"]),
        ({"move": True, "subdirs": True}, ["/S", "/MOVE"]),
        ({"purge": True}, ["/PURGE"]),
        ({"purge": True, "mirror": True}, ["/MIR"]),
        ({"exclude_older": True, "exclude_newer": True, "restartable": True}, ["/XO", "/XN", "/Z"]),
    ):
        assert options(**wanted) == [*flags, "/R:1", "/W:1", *quiet]


@pytest.mark.parametrize(
    ("wrong", "message"),
    [
        ({"mirror": True, "move": True}, "pick one"),
        ({"retries": -1}, "/R takes"),
        ({"max_size": -5}, "/MAX takes"),
        ({"threads": 0}, "1 to 128"),
        ({"threads": 500}, "1 to 128"),
        ({"copy": "DQ"}, "DATSOUX"),
        ({"copy": ""}, "DATSOUX"),
        ({"files": ["/MIR"]}, "extra"),
    ],
)
def test_wrong_options(options, wrong, message):
    with pytest.raises(ValueError, match=message):
        options(**wrong)


def test_what_the_exit_code_means():
    done = Copied(3, "")
    assert (done.copied, done.extras, done.ok) == (True, True, True)
    assert not (done.mismatched or done.failed or done.fatal)
    assert Copied(4, "").mismatched
    assert Copied(9, "").failed and not Copied(9, "").ok
    assert Copied(16, "").fatal and not Copied(16, "").ok
    assert not Copied(-1, "").ok


@pytest.mark.parametrize("report", [ENGLISH, GERMAN, FRENCH])
def test_the_summary_is_the_same_in_every_language(report):
    listing = "\t    New File  \t\t      12\t1 2 3 4 5 6\n"
    names = ("Total", "Copied", "Skipped", "Mismatch", "FAILED", "Extras")
    assert Copied(1, listing + report).summary == {
        "Dirs": dict(zip(names, (3, 1, 2, 0, 0, 0), strict=True)),
        "Files": dict(zip(names, (12, 5, 7, 0, 0, 1), strict=True)),
        "Bytes": dict(zip(names, ("1.20 m", "500.0 k", 700, 0, 0, 0), strict=True)),
    }
    assert Copied(16, "").summary == {}


@pytest.mark.parametrize(
    ("log", "screen", "reason", "terminal", "encoding"),
    [
        (
            "\n2030/01/01 12:00:00 FEHLER 5 (0x00000005) Quellverzeichnis C:\\a\\\nZugriff"
            " verweigert.\n\n2030/01/01 12:00:01 FEHLER 32 (0x00000020) C:\\b\nIn Benutzung.\n",
            "\n Protokolldatei : C:\\log\n",
            "12:00:00 FEHLER 5 (0x00000005) Quellverzeichnis C:\\a\\ Zugriff verweigert.",
            "",
            "cp850",
        ),
        (
            "",
            '\nFEHLER: Ungültiger Parameter #3 : "/Ø"\n\n',
            "/Ø",
            "Aktive Codepage: 850.",
            "cp850",
        ),
        ("", 'エラー: #3 : "/テスト"\n', "/テスト", "現在のコード ページ: 932", "cp932"),
        ("", 'ERROR: #3 : "/≤é"\n', "/≤é", "Active code page: 65001", "utf-8"),
        ("", 'ERROR: #3 : "/≤"\n', "/≤", "", "cp437"),
        ("", "Something else", "nothing could be copied", "", "cp437"),
    ],
)
def test_a_failure_says_why_in_every_language(
    tmp_path, monkeypatch, log, screen, reason, terminal, encoding
):
    def run(cmd, **_):
        if cmd == ["chcp.com"]:
            return subprocess.CompletedProcess(cmd, 0, f"{terminal}\r\n".encode(encoding), b"")
        if log:
            Path(cmd[-1].removeprefix("/UNILOG:")).write_text(log, encoding="utf-16")
        printed = screen.replace("\n", "\r\n").encode(encoding)
        return subprocess.CompletedProcess(cmd, 16, printed, b"")

    monkeypatch.setattr(_robocopy, "program", lambda name: name)
    monkeypatch.setattr(_robocopy, "to_windows", str)
    monkeypatch.setattr(_robocopy.subprocess, "run", run)
    old = tmp_path / "log.txt"
    old.write_text("ERROR 1 (0x00000001) of an earlier run\n", encoding="utf-16")
    for options in ({}, {"log": old}):
        with pytest.raises(RobocopyError) as failure:
            robocopy(tmp_path, tmp_path / "dst", **options)
        assert str(failure.value).strip('"').endswith(reason)
        assert failure.value.result == Copied(16, log or screen)


def test_refuses_what_would_delete_the_source(tmp_path, monkeypatch):
    source = tmp_path / "parent" / "source"
    source.mkdir(parents=True)
    parents = [tmp_path / "parent"]
    if sys.platform != "win32":  # which wants a right to make a link
        (tmp_path / "link").symlink_to(tmp_path / "parent")
        parents.append(tmp_path / "link")
    with pytest.raises(RobocopyError, match="not a folder"):
        robocopy(tmp_path / "nope", tmp_path / "dst")
    with pytest.raises(RobocopyError, match="same folder"):
        robocopy(source, source / ".")
    for parent in parents:
        for mirror in (True, False):
            with pytest.raises(RobocopyError, match="would delete the source"):
                robocopy(source, parent, mirror=mirror, purge=not mirror)
    monkeypatch.setattr("shutil.which", lambda name: None)
    with pytest.raises(WinbridgeError, match=r"robocopy\.exe is not on PATH"):
        robocopy(source, tmp_path / "dst")


@pytest.mark.windows
def test_mirror(tmp_path):
    source, target = tmp_path / "my source", tmp_path / "target"
    for name in ("a.txt", "café.md", "Cache/big.bin", "keep/b.txt", "skip.tmp"):
        (source / name).parent.mkdir(parents=True, exist_ok=True)
        (source / name).write_text(name, encoding="utf-8")

    def mirror():
        return robocopy(
            source, target, mirror=True, exclude_dirs=["Cache"], exclude_files=["*.tmp"]
        )

    def files(folder):
        return sorted(p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file())

    assert robocopy(source, target, mirror=True, list_only=True).copied
    assert not target.exists()
    done = mirror()
    assert done.copied and done.summary["Files"]["Copied"] == 3
    assert files(target) == ["a.txt", "café.md", "keep/b.txt"]
    assert (target / "café.md").read_text(encoding="utf-8") == "café.md"
    assert not mirror().copied
    (source / "a.txt").unlink()
    (target / "stray.txt").touch()
    assert mirror().extras
    assert files(target) == ["café.md", "keep/b.txt"]
    (source / "日本 Ω.txt").touch()
    log = tmp_path / "my log.txt"
    done = robocopy(source, tmp_path / "one", ["*.txt"], log=log, quiet=False)
    assert files(tmp_path / "one") == ["日本 Ω.txt"]
    assert "日本 Ω.txt" in done.output == log.read_text(encoding="utf-16")


@pytest.mark.windows
def test_a_failure_carries_the_result(tmp_path):
    source, target, wrong = tmp_path / "source", tmp_path / "target", ["/NOSUCHOPTION"]
    source.mkdir()
    with pytest.raises(RobocopyError, match=r'nothing could be copied: .*"/NOSUCH') as failure:
        robocopy(source, target, extra=wrong)
    assert failure.value.result is not None and failure.value.result.fatal
    assert robocopy(source, target, extra=wrong, check=False).code == 16
    target.touch()  # a file where the folder has to go
    with pytest.raises(RobocopyError, match=r"\(0x[0-9A-F]{8}\) .+"):
        robocopy(source, target)
