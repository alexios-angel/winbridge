# winbridge

Use Windows from WSL: run Windows scripts, put rich text on the clipboard, save a screenshot from it,
copy with robocopy, start a Windows browser, and translate paths. It is a command and a Python
package.

```sh
winbridge run report.ps1 ./out.pdf      # runs on Windows, which gets a Windows path for ./out.pdf
winbridge clip save-image pictures      # the screenshot you just took, as a PNG
winbridge clip set-html page.html       # pastes into Word or an email with its formatting
winbridge robocopy notes /mnt/c/backup/notes --mirror
winbridge chrome https://example.org
winbridge path notes.md                 # \\wsl.localhost\Ubuntu\home\me\notes.md
```

## Why not the plain commands?

WSL can start Windows programs by itself. winbridge takes care of what goes wrong next:

| The plain command | winbridge |
| --- | --- |
| `wslpath -w 'C:\Users'` answers `CUsers` | A path that is already a Windows path stays as it is, and an error says why: the drive is not mounted, or the file is on another computer |
| `uv.exe run` in a project folder writes a Windows environment into the `.venv` that WSL uses | Leaves your project alone |
| Stopping `uv.exe` leaves the Python that it started running on Windows | Ctrl+C, `kill`, a closed terminal and `timeout=` in Python stop both, and no other run |
| `robocopy.exe` ends with exit code 1 after a good copy | Exit code 0 when all went well, and an error only when files could not be copied |
| `powershell.exe report.ps1 /home/me/in.docx` hands over a path that Windows cannot find | Arguments that are files or folders become Windows paths |

## Install

You need Python 3.11 or newer and [uv](https://docs.astral.sh/uv/) in WSL. For Python scripts and the
clipboard you also need uv on Windows (`winget install astral-sh.uv`). Download this repository, and
in its folder run:

```sh
uv tool install .
```

winbridge has no dependencies of its own. `pip install .` works too.

## Commands

| Command | What it does |
| --- | --- |
| `path PATH...` | Prints Windows paths. `-m` writes them with forward slashes, `-u` turns Windows paths into WSL paths. |
| `run SCRIPT ARGS...` | Runs a `.ps1` with PowerShell or a `.py` with uv, and ends with the script's exit code. Put `--raw` before the script to pass every argument as it is. |
| `clip get-text`, `clip set-text TEXT` | Reads or replaces the clipboard's text. Without `TEXT` it reads standard input. |
| `clip set-html FILE` | Puts an HTML file on the clipboard as rich text |
| `clip save-image FOLDER` | Saves the clipboard's image, or the image files you copied in Explorer, and prints their names |
| `robocopy FROM TO` | Copies a folder. `--subdirs` includes its subfolders. `--mirror` makes an exact copy, so it **deletes** what `FROM` does not have. `--list-only` shows what would happen. `--extra=/FFT` adds any other option that robocopy has. |
| `chrome URL...` | Starts Windows Chrome, or with `--browser msedge` Edge. `brave`, `vivaldi` and the path of any browser made from Chrome work too. `--port` opens its debugging port, which needs a `--profile-folder` on a Windows drive. `--extra=--mute-audio` adds any other switch. |

`winbridge COMMAND --help` lists the rest.

A Python script can list the packages it needs at its top, and uv installs them on Windows:

```python
# /// script
# dependencies = ["pywin32"]
# ///
import win32com.client

print(win32com.client.Dispatch("WScript.Shell").SpecialFolders("Desktop"))
```

## From Python

```python
import winbridge

winbridge.to_windows("notes.md")
winbridge.to_linux(r"C:\Users\me\a.docx")  # /mnt/c/Users/me/a.docx

code, output = winbridge.run_script("report.py", ["in.docx", "./out.pdf"], timeout=60)
code, output = winbridge.powershell("Get-Date")

winbridge.clipboard.set_html("<p>One <b>bold</b> word</p>")
winbridge.clipboard.save_image("pictures")

done = winbridge.robocopy("notes", "/mnt/c/backup/notes", mirror=True, exclude_dirs=[".git"])
print(done.copied, done.summary)

winbridge.chrome.launch("https://example.org", profile_folder="/mnt/c/Temp/chrome", port=9333)
print(winbridge.chrome.wait_for_debugger(9333)["Browser"])
```

What goes wrong on the Windows side raises `winbridge.WinbridgeError`, with one line that says what.
The same calls work in Python on Windows itself.

## Good to know

- **Playwright and other tools that attach to Chrome have to run on Windows.** In WSL's usual network
  mode (NAT), WSL cannot reach a port that a Windows program opens on localhost. Put that part in a
  script and start it with `winbridge run`.
- **A `.ps1` runs in Windows PowerShell 5.1.** If it has letters such as é in it, save it as UTF-8
  with a BOM. If it prints them, it needs `[Console]::OutputEncoding = [Text.Encoding]::UTF8` as its
  first line.
- **A script gets no input, and what it prints is read as text.** `run_script` returns that text. Its
  error messages go straight to your terminal.
- **robocopy cannot copy WSL's symbolic links.** Each one is an error and leaves an empty file. And of
  two names that differ only in capitals, such as `Makefile` and `makefile`, it copies one and does not
  mention the other.
- **winbridge finds Windows programs on WSL's `PATH`.** They are missing there if `/etc/wsl.conf` says
  `appendWindowsPath = false`.
- **robocopy's report is in the language of your Windows.** `summary` has the same English names
  everywhere, and an error gives robocopy's own words.

## Develop

```sh
uv run pytest
uv run ruff check . && uv run ruff format --check . && uv run ty check
```

The tests start real Windows programs, and are skipped where there is no Windows. They read your
clipboard once and never change it: what they copy goes to a clipboard of their own.

## License

[MIT](LICENSE)
