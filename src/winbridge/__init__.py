r"""Use Windows from Python in WSL: paths, scripts, the clipboard, robocopy and Chrome.

    import winbridge

    winbridge.to_windows("notes.md")                   # \\wsl.localhost\Ubuntu\home\me\notes.md
    winbridge.run_script("report.ps1", ["./out.pdf"])  # on Windows, with a Windows path
    winbridge.robocopy("src", "/mnt/c/backup", mirror=True)
    winbridge.clipboard.set_html("<b>Hello</b>")       # rich text on the Windows clipboard
    winbridge.chrome.launch("https://example.org")     # Windows Chrome

The same calls work in Python on Windows itself, where there are no paths to translate.
"""

from winbridge import chrome, clipboard
from winbridge._paths import WinbridgeError, is_windows_path, to_linux, to_windows
from winbridge._robocopy import Copied, RobocopyError, robocopy
from winbridge._run import Result, home, open_file, powershell, run, run_python, run_script

__all__ = [
    "Copied",
    "Result",
    "RobocopyError",
    "WinbridgeError",
    "chrome",
    "clipboard",
    "home",
    "is_windows_path",
    "open_file",
    "powershell",
    "robocopy",
    "run",
    "run_python",
    "run_script",
    "to_linux",
    "to_windows",
]
