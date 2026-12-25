"""The command line: winbridge path | run | clip | robocopy | chrome"""

import argparse
import signal
import sys
from pathlib import Path

from winbridge import chrome, clipboard
from winbridge._paths import WinbridgeError, to_linux, to_windows
from winbridge._robocopy import robocopy
from winbridge._run import run_script


def path(args: argparse.Namespace) -> int:
    failed = 0
    for text in args.paths:
        try:
            if args.to == "linux":
                print(to_linux(text, absolute=not args.relative))
            else:
                print(to_windows(text, mixed=args.to == "mixed", absolute=not args.relative))
        except (WinbridgeError, ValueError) as error:
            print(f"winbridge: {error}", file=sys.stderr)
            failed = 1
    return failed


def run(args: argparse.Namespace) -> int:
    return run_script(args.script, args.args, raw=args.raw, echo=True).code


def clip(args: argparse.Namespace) -> int:
    if args.what == "get-text":
        sys.stdout.write(clipboard.get_text())
    elif args.what == "set-text":
        clipboard.set_text(sys.stdin.read() if args.text is None else args.text)
    elif args.what == "set-html":
        clipboard.set_html(args.file.read_text(encoding="utf-8"))
    else:
        saved = clipboard.save_image(args.folder)
        if not saved:
            print("winbridge: the clipboard holds no image", file=sys.stderr)
            return 1
        print(*saved, sep="\n")
    return 0


def copy(args: argparse.Namespace) -> int:
    done = robocopy(
        args.src,
        args.dst,
        args.files,
        mirror=args.mirror,
        empty_subdirs=args.subdirs,
        exclude_dirs=args.exclude_dirs,
        exclude_files=args.exclude_files,
        threads=args.threads,
        list_only=args.list_only,
        quiet=not args.list_only,
        extra=args.extra,
    )
    print(done.output.strip())
    return 0


def browser(args: argparse.Namespace) -> int:
    if args.status:
        info = chrome.debugger(args.port)
        print(info["Browser"] if info else f"no Chrome on port {args.port}")
        return 0 if info else 1
    chrome.launch(
        *args.urls,
        profile_folder=args.profile_folder,
        port=args.port,
        headless=args.headless,
        incognito=args.incognito,
        new_window=args.new_window,
        extra=args.extra,
        browser=args.browser,
    )
    if args.port is not None:
        print(chrome.wait_for_debugger(args.port)["Browser"])
    return 0


def parser() -> argparse.ArgumentParser:
    top = argparse.ArgumentParser(prog="winbridge", description="Use Windows from WSL.")
    commands = top.add_subparsers(required=True, metavar="command")

    p = commands.add_parser("path", help="turn WSL paths into Windows paths, or back")
    way = p.add_mutually_exclusive_group()
    for flag, to, text in (
        ("-w", "windows", "to a Windows path (the default)"),
        ("-m", "mixed", "to a Windows path with forward slashes"),
        ("-u", "linux", "to a WSL path"),
    ):
        way.add_argument(flag, dest="to", action="store_const", const=to, help=text)
    p.add_argument("--relative", action="store_true", help="keep a relative path relative")
    p.add_argument("paths", nargs="+", metavar="path")
    p.set_defaults(do=path)

    p = commands.add_parser("run", help="run a .py or .ps1 script on Windows")
    p.add_argument("--raw", action="store_true", help="turn no argument into a Windows path")
    p.add_argument("script", type=Path)
    p.add_argument("args", nargs=argparse.REMAINDER, help="for the script; put options before it")
    p.set_defaults(do=run)

    p = commands.add_parser("clip", help="use the Windows clipboard")
    p.set_defaults(do=clip)
    whats = p.add_subparsers(dest="what", required=True, metavar="what")
    whats.add_parser("get-text", help="print its plain text")
    p = whats.add_parser("set-text", help="replace it with plain text")
    p.add_argument("text", nargs="?", help="when left out, the text is read from standard input")
    p = whats.add_parser("set-html", help="replace it with an HTML file, as rich text")
    p.add_argument("file", type=Path)
    p = whats.add_parser("save-image", help="save its image, or the image files copied in Explorer")
    p.add_argument("folder", type=Path, nargs="?", default=Path())

    p = commands.add_parser("robocopy", help="copy or mirror a folder")
    p.add_argument("src", type=Path)
    p.add_argument("dst", type=Path)
    p.add_argument("files", nargs="*", help="names or patterns; without any, every file")
    p.add_argument(
        "--mirror", action="store_true", help="make an exact copy: DELETES what src lacks"
    )
    p.add_argument("--subdirs", action="store_true", help="include subfolders")
    p.add_argument("--exclude-dirs", nargs="+", default=[], metavar="NAME")
    p.add_argument("--exclude-files", nargs="+", default=[], metavar="NAME")
    p.add_argument("--threads", type=int, help="how many files to copy at once")
    p.add_argument(
        "--list-only", action="store_true", help="change nothing, list what would happen"
    )
    p.add_argument(
        "--extra",
        action="append",
        default=[],
        metavar="OPTION",
        help="another option of robocopy's, as in --extra=/FFT; can be given again",
    )
    p.set_defaults(do=copy)

    p = commands.add_parser("chrome", help="start Chrome or a browser like it on Windows")
    p.add_argument("urls", nargs="*", metavar="url")
    p.add_argument(
        "--browser", default="chrome", help="chrome, msedge, brave, vivaldi, or the path to one"
    )
    p.add_argument("--profile-folder", type=Path, help="a folder on a Windows drive")
    p.add_argument("--port", type=int, help="open this debugging port; needs --profile-folder")
    p.add_argument("--headless", action="store_true")
    p.add_argument("--incognito", action="store_true")
    p.add_argument("--new-window", action="store_true")
    p.add_argument(
        "--extra",
        action="append",
        default=[],
        metavar="SWITCH",
        help="another switch of the browser's, as in --extra=--mute-audio; can be given again",
    )
    p.add_argument("--status", action="store_true", help="only say whether a Chrome is on --port")
    p.set_defaults(do=browser)
    return top


def main(argv: list[str] | None = None) -> int:
    top = parser()
    args = top.parse_args(argv)
    if args.do is browser and args.status and args.port is None:
        top.error("--status needs --port")
    try:
        return args.do(args)
    except (WinbridgeError, OSError, ValueError) as error:
        print(f"winbridge: {error}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130


def start() -> int:
    """main(), where `kill` and a closed terminal also stop the script, as Ctrl+C does."""
    for name in ("SIGTERM", "SIGHUP"):
        number = getattr(signal, name, None)  # Windows has no SIGHUP
        if number and signal.getsignal(number) is signal.SIG_DFL:  # nohup turns SIGHUP off
            signal.signal(number, end)
    return main()


def end(number: int, _frame: object) -> None:
    signal.signal(number, signal.SIG_IGN)  # the `timeout` command sends it twice
    sys.exit(128 + number)


if __name__ == "__main__":
    sys.exit(start())
