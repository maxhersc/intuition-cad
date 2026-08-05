"""The reference photo the user attaches, and the OS dialog that chooses it.

`pipeline.run_pipeline` has taken a `reference_image` since the reference photo
landed, and `llm.REFERENCE_PATH` has named the file it belongs in — but nothing
ever put one there. `handle_input` called `run_pipeline(brief)` with no photo,
so on a "make me this" request the WANTED cell of the reviewers' contact sheet
was empty, `_photo_origin` never said "the user attached it", and the whole
reference-photo apparatus was reachable only by calling `run_pipeline` from
Python. `/image` is the missing half: it opens the file dialog the desktop
already has, and hands what comes back to that parameter.

Two rules shape everything here.

**THE PICKER IS AN ENHANCEMENT, NEVER A DEPENDENCY** — the same bargain
`prompt_toolkit` and Pillow already make in this project. There is no dialog on
a machine with no display, and over SSH there is no display by definition,
which is a normal way to run this. So `available()` answers honestly, `/image
<path>` works with no dialog at all, and every failure ends with a typed path
still being accepted rather than the command being unusable.

**AN EXTENSION IS A CLAIM; DECODING IS THE PROOF.** `research.fetch_image`
already says this about bytes off the internet, and a file off the disk is the
same problem one step closer: `photo.png` may be a screenshot of a spreadsheet,
a HEIC with the wrong suffix, or 40 MB. So `attach()` sniffs the magic bytes,
re-encodes through Pillow when it is installed, and downscales to the same
`IMAGE_MAX_EDGE` the fetched photo uses — a 12 MP phone photo is ~4 MB of
base64 into a free-tier gateway this project's own notes describe as timing out
on ordinary requests.

Without Pillow the file is passed through as it is, which is why
`llm.image_data_url` sniffs the type rather than asserting PNG: the vision call
hardcoded `data:image/png;base64,` and was only ever right because every image
reaching it until now was written by Pillow or by the add-in. The first JPEG a
user picks is the first one that is mislabelled.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

import llm
from research import IMAGE_MAX_EDGE

#: Shown as the dialog's title. One string, so every backend asks the same
#: question and the user sees the same words whichever one is installed.
PROMPT = "Choose a reference photo"

#: Extension globs for the backends that filter by pattern rather than by UTI.
#: Deliberately the set `llm.image_mime` can identify — offering a filter that
#: admits a file the harness then rejects is worse than no filter.
PATTERNS = ("*.png", "*.jpg", "*.jpeg", "*.gif", "*.webp", "*.bmp")


@dataclass
class Picked:
    """What the dialog returned. `cancelled` is a normal outcome, not an error."""
    path: Path | None = None
    cancelled: bool = False
    error: str = ""
    picker: str = ""


@dataclass
class Attached:
    """A validated, model-ready photo — or why the file could not be one."""
    path: Path | None = None
    error: str = ""
    #: Human-readable "what happened to it", e.g. "1024×768". Empty on error.
    note: str = ""
    #: False when Pillow was absent and the original file is being used as-is.
    normalised: bool = False
    #: The name the USER chose. `path` is usually the normalised copy at
    #: llm.REFERENCE_PATH, so reporting `path.name` would answer "attached
    #: what?" with `reference_photo.png` on every attachment ever made.
    source: str = ""


# ═══════════════════════════════════════════════════════════════════════════
# Choosing the file
# ═══════════════════════════════════════════════════════════════════════════
#
# Native first, tkinter last, and that order is not about looks. The three
# native dialogs are separate processes, so opening one from the Shell's worker
# thread touches nothing in this interpreter; tkinter builds a GUI toolkit
# inside it, which on macOS may only be done from the main thread. On macOS and
# Windows a native picker is always present, so the thread-unsafe backend is
# only ever reached on a Unix desktop with neither zenity nor kdialog — where
# it does work off the main thread.


def _run(argv: list[str]) -> tuple[int, str, str]:
    """Run a picker. Never raises; a missing binary is just a non-zero code."""
    try:
        proc = subprocess.run(argv, capture_output=True, text=True)
    except (OSError, ValueError) as exc:        # binary vanished between which() and here
        return 127, "", str(exc)
    return proc.returncode, proc.stdout.strip(), proc.stderr.strip()


def _osascript_argv() -> list[str]:
    # `of type {"public.image"}` filters by UTI rather than by extension, so a
    # correctly-typed file with an odd suffix is still offered.
    return [
        "osascript",
        "-e", f'set theFile to choose file with prompt "{PROMPT}" '
              'of type {"public.image"}',
        "-e", "POSIX path of theFile",
    ]


def _pick_osascript() -> Picked:
    code, out, err = _run(_osascript_argv())
    if code == 0 and out:
        return Picked(path=Path(out), picker="osascript")
    # -128 is Apple Events' "user cancelled", and it is the only way this exits
    # non-zero in normal use.
    if "canceled" in err.lower() or "-128" in err:
        return Picked(cancelled=True, picker="osascript")
    return Picked(error=err or "the macOS file dialog did not return a file",
                  picker="osascript")


def _powershell_script() -> str:
    images = ";".join(PATTERNS)
    return (
        "Add-Type -AssemblyName System.Windows.Forms; "
        "$d = New-Object System.Windows.Forms.OpenFileDialog; "
        f"$d.Title = '{PROMPT}'; "
        f"$d.Filter = 'Images|{images}|All files|*.*'; "
        "if ($d.ShowDialog() -eq [System.Windows.Forms.DialogResult]::OK) "
        "{ [Console]::Out.Write($d.FileName) }"
    )


def _powershell_argv(exe: str) -> list[str]:
    # -STA because OpenFileDialog is a single-threaded-apartment COM control and
    # returns immediately without it; -NoProfile so a user's profile script
    # cannot print into the path we are about to read off stdout.
    return [exe, "-NoProfile", "-STA", "-Command", _powershell_script()]


def _pick_powershell() -> Picked:
    exe = shutil.which("powershell") or shutil.which("pwsh")
    if not exe:
        return Picked(error="no PowerShell to open a file dialog with")
    code, out, err = _run(_powershell_argv(exe))
    if code == 0 and out:
        return Picked(path=Path(out), picker="powershell")
    if code == 0:
        return Picked(cancelled=True, picker="powershell")
    return Picked(error=err or "the Windows file dialog did not return a file",
                  picker="powershell")


def _zenity_argv() -> list[str]:
    return ["zenity", "--file-selection", f"--title={PROMPT}",
            "--file-filter=Images | " + " ".join(PATTERNS),
            "--file-filter=All files | *"]


def _kdialog_argv() -> list[str]:
    return ["kdialog", "--title", PROMPT,
            "--getopenfilename", str(Path.home()),
            "Images (" + " ".join(PATTERNS) + ")"]


def _pick_argv(argv: list[str], name: str) -> Picked:
    """zenity and kdialog share a protocol: path on stdout, non-zero on cancel."""
    code, out, err = _run(argv)
    if code == 0 and out:
        return Picked(path=Path(out.splitlines()[0]), picker=name)
    if code == 1:
        return Picked(cancelled=True, picker=name)
    return Picked(error=err or f"{name} did not return a file", picker=name)


def _pick_tkinter() -> Picked:
    """The portable fallback. Last because it runs INSIDE this interpreter."""
    try:
        import tkinter
        from tkinter import filedialog
    except ImportError:
        return Picked(error="tkinter is not installed", picker="tkinter")
    root = None
    try:
        root = tkinter.Tk()
        root.withdraw()
        # Without this the dialog opens behind the terminal window, which reads
        # as the command having done nothing at all.
        root.attributes("-topmost", True)
        chosen = filedialog.askopenfilename(
            title=PROMPT,
            filetypes=[("Images", " ".join(PATTERNS)), ("All files", "*")])
    except Exception as exc:            # noqa: BLE001 — no display, no Tcl, wrong thread
        return Picked(error=f"could not open the tkinter dialog ({type(exc).__name__})",
                      picker="tkinter")
    finally:
        if root is not None:
            try:
                root.destroy()
            except Exception:           # noqa: BLE001 — teardown is never worth raising over
                pass
    if not chosen:
        return Picked(cancelled=True, picker="tkinter")
    return Picked(path=Path(chosen), picker="tkinter")


def _has_display() -> bool:
    """Is there a desktop session to open a window on?

    On Unix this is the SSH case, and it is a normal way to run this project:
    no DISPLAY means no dialog, and saying so beats hanging on a picker that
    cannot draw. macOS and Windows always have a session when they have a
    console, so the question does not arise there.
    """
    if sys.platform in ("darwin", "win32"):
        return True
    return bool(os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"))


def backends() -> list[tuple[str, object]]:
    """The pickers worth trying on this machine, best first."""
    if not _has_display():
        return []
    found: list[tuple[str, object]] = []
    if sys.platform == "darwin" and shutil.which("osascript"):
        found.append(("osascript", _pick_osascript))
    if sys.platform == "win32" and (shutil.which("powershell") or shutil.which("pwsh")):
        found.append(("powershell", _pick_powershell))
    if shutil.which("zenity"):
        found.append(("zenity", lambda: _pick_argv(_zenity_argv(), "zenity")))
    if shutil.which("kdialog"):
        found.append(("kdialog", lambda: _pick_argv(_kdialog_argv(), "kdialog")))
    found.append(("tkinter", _pick_tkinter))
    return found


def available() -> str | None:
    """The picker `pick_image()` would use, or None when there is no dialog."""
    found = backends()
    return found[0][0] if found else None


def pick_image() -> Picked:
    """Open a file dialog and return what the user chose. Never raises.

    Falls through to the next backend on an *error*, never on a cancel: a user
    who dismissed the dialog does not want a second one.
    """
    found = backends()
    if not found:
        return Picked(error="no file picker on this machine "
                            "(no desktop session to open a window on)")
    last = Picked()
    for name, fn in found:
        last = fn()
        if last.path is not None or last.cancelled:
            return last
    return last


# ═══════════════════════════════════════════════════════════════════════════
# Accepting the file
# ═══════════════════════════════════════════════════════════════════════════

def clean_path(text: str) -> Path:
    """A path as a human actually supplies one.

    Dragging a file into a terminal is the fastest way to answer `/image
    <path>`, and every terminal quotes or escapes it differently: macOS
    Terminal escapes the spaces, iTerm and most Linux terminals wrap the whole
    thing in single quotes. Both arrive here, and a literal `'` in a filename
    is what `Path` would otherwise go looking for.
    """
    text = text.strip()
    for quote in ("'", '"'):
        if len(text) >= 2 and text.startswith(quote) and text.endswith(quote):
            text = text[1:-1]
            break
    else:
        text = text.replace("\\ ", " ")
    return Path(text).expanduser()


def attach(src: str | Path, dest: Path) -> Attached:
    """Prove *src* is an image and put a model-ready copy at *dest*.

    Never raises: a bad file is a message to the user, not a dead shell.
    """
    path = clean_path(str(src))
    if not path.exists():
        return Attached(error=f"no such file: {path}")
    if not path.is_file():
        return Attached(error=f"not a file: {path}")
    try:
        with path.open("rb") as fh:
            head = fh.read(32)
    except OSError as exc:
        return Attached(error=f"could not read {path.name} ({exc.strerror or exc})")
    if llm.image_mime(head) is None:
        return Attached(error=f"{path.name} is not an image "
                              f"(png, jpeg, gif, webp or bmp)")

    try:
        from PIL import Image
    except ImportError:
        # The file is still usable — llm.image_data_url reads its real type —
        # it just goes to the model at whatever size it happens to be.
        return Attached(path=path, source=path.name,
                        note="not downscaled (pip install pillow)")

    try:
        with Image.open(path) as img:
            img.load()                  # decodes: this is the real check
            img = img.convert("RGB")
            img.thumbnail((IMAGE_MAX_EDGE, IMAGE_MAX_EDGE))
            width, height = img.size
            dest.parent.mkdir(parents=True, exist_ok=True)
            img.save(dest, format="PNG")
    except Exception as exc:            # noqa: BLE001 — a bad image is a message
        return Attached(error=f"could not read {path.name} as an image "
                              f"({type(exc).__name__})")
    return Attached(path=dest, source=path.name, note=f"{width}×{height}",
                    normalised=True)
