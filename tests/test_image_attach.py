"""`/image` — the reference photo, from the file dialog to the pipeline.

The feature exists because the wiring did not: `run_pipeline` has taken a
`reference_image` since the reference photo landed, `llm.REFERENCE_PATH` named
the file it belongs in, and `handle_input` called `run_pipeline(brief)` with no
photo at all. So the checks here are weighted towards the ends of that path —
that a picked file really reaches `run_pipeline`, and that what reaches the
model is labelled as what it actually is.

Three cases are regressions in waiting rather than reported ones, and are
called out where they appear:

  * the vision call hardcoded `data:image/png;base64,` for every image. It was
    right only because every image reaching it was written by the add-in or by
    Pillow. A user picking a phone photo is the first JPEG it ever sees.
  * `Attached.path` is normally the normalised copy at REFERENCE_PATH, so a UI
    reporting `path.name` says "attached reference_photo.png" whatever the user
    picked.
  * a run started while the dialog is open reads the attachment before the user
    has finished choosing, and starts without the photo they were attaching —
    silently, because nothing downstream can tell a photo that was never
    attached from one that arrived a second late.

The dialog itself cannot be opened here (there is no display, and a modal
window has nobody to dismiss it), so the backends are checked as *data* — the
argv each one builds, and which of them this machine would reach for. That is
the same bargain `test_contracts` makes for the add-in: the parts that can only
be proved by running are proved by `fusion_selftest.py`, and everything that is
a fact about the source is checked here.
"""

import inspect
import io
import tempfile
import textwrap
from pathlib import Path

from _harness import check, report, section

import filepicker
import llm
import pipeline
import tui

try:
    from PIL import Image
except ImportError:                     # Pillow is optional everywhere else too
    Image = None

TMP = Path(tempfile.mkdtemp(prefix="nurbs-image-"))


def write_image(name: str, size=(120, 90), fmt=None) -> Path:
    """A real encoded image on disk, or a hand-built PNG when Pillow is absent."""
    path = TMP / name
    if Image is not None:
        Image.new("RGB", size, (180, 40, 40)).save(path, format=fmt)
        return path
    # 1x1 PNG. Enough for the sniffing and rejection checks, which is all that
    # runs without Pillow.
    path.write_bytes(
        b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
        b"\x08\x06\x00\x00\x00\x1f\x15\xc4\x89\x00\x00\x00\nIDATx\x9cc\x00"
        b"\x01\x00\x00\x05\x00\x01\r\n-\xb4\x00\x00\x00\x00IEND\xaeB`\x82")
    return path


# ═══════════════════════════════════════════════════════════════════════════
section("what reaches the model is labelled as what it IS")
# ═══════════════════════════════════════════════════════════════════════════
# The bug this replaces was invisible for as long as no user could attach a
# photo: everything the vision path had ever seen was PNG.

check("a PNG's magic bytes read as PNG",
      llm.image_mime(b"\x89PNG\r\n\x1a\n\x00\x00") == "image/png")
check("  a JPEG's read as JPEG, NOT as png",
      llm.image_mime(b"\xff\xd8\xff\xe0\x00\x10JFIF") == "image/jpeg")
check("  a GIF reads as GIF", llm.image_mime(b"GIF89a\x01\x00") == "image/gif")
check("  a BMP reads as BMP", llm.image_mime(b"BM\x36\x00") == "image/bmp")
check("  a WEBP needs BOTH reads — RIFF alone is also a WAV",
      llm.image_mime(b"RIFF\x24\x08\x00\x00WEBPVP8 ") == "image/webp"
      and llm.image_mime(b"RIFF\x24\x08\x00\x00WAVEfmt ") is None)
check("  anything else is not an image", llm.image_mime(b"# a python file") is None)
check("  and neither is an empty read", llm.image_mime(b"") is None)

if Image is not None:
    jpeg = write_image("phone.jpg", fmt="JPEG")
    url = llm.image_data_url(jpeg)
    check("a JPEG becomes a data URL that SAYS jpeg",
          url.startswith("data:image/jpeg;base64,"), url[:40])
    check("  a PNG says png",
          llm.image_data_url(write_image("render.png")).startswith(
              "data:image/png;base64,"))
notimage = TMP / "brief.txt"
notimage.write_text("design a standard coffee mug")
check("  a file that is not an image gets no URL at all",
      llm.image_data_url(notimage) is None)
check("  ...and neither does a path that does not exist",
      llm.image_data_url(TMP / "nope.png") is None)

vision = inspect.getsource(pipeline.call_vision_model)
# Asserted on the STRING LITERALS the function contains, not on its text: the
# comment recording why the hardcoded type was wrong quotes the old prefix, and
# a substring check over the source is satisfied by that comment alone — it
# passes with the bug put straight back.
import ast as _ast
literals = [n.value for n in _ast.walk(_ast.parse(textwrap.dedent(vision)))
            if isinstance(n, _ast.Constant) and isinstance(n.value, str)]
check("the vision call takes its media type from the bytes",
      "image_data_url" in vision
      and not any("data:image" in s for s in literals),
      f"{[s for s in literals if 'data:' in s]}")
check("  and a file it cannot identify degrades to the text-only review "
      "rather than sending a broken URL",
      "if data_url:" in vision)


# ═══════════════════════════════════════════════════════════════════════════
section("a file is proved to be an image, not believed")
# ═══════════════════════════════════════════════════════════════════════════
dest = TMP / "ref.png"

bad = filepicker.attach(notimage, dest)
check("a text file with a brief in it is refused",
      bad.path is None and "not an image" in bad.error, bad.error)
missing = filepicker.attach(TMP / "nope.png", dest)
check("  a missing file is refused by name", missing.path is None
      and "no such file" in missing.error, missing.error)
adir = filepicker.attach(TMP, dest)
check("  a directory is refused", adir.path is None and "not a file" in adir.error,
      adir.error)
mislabelled = TMP / "photo.png"         # a .png that is really a text file
mislabelled.write_text("not a png")
check("  a suffix is a CLAIM — a text file named .png is still refused",
      filepicker.attach(mislabelled, dest).path is None)

if Image is not None:
    section("a real photo is normalised down to what a prompt can carry")
    huge = write_image("huge.jpg", size=(4000, 3000), fmt="JPEG")
    ok = filepicker.attach(huge, dest)
    check("a 4000x3000 phone photo is accepted", ok.path is not None, ok.error)
    check("  and downscaled to IMAGE_MAX_EDGE, the size the fetched photo uses",
          max(Image.open(ok.path).size) == filepicker.IMAGE_MAX_EDGE,
          f"{Image.open(ok.path).size}")
    check("  the copy is written where llm says the user's photo lives",
          ok.path == dest and ok.normalised)
    check("  the note says the size it ended up",
          ok.note == "1024×768", ok.note)
    # `path` is the normalised copy; a UI reporting path.name would say
    # "attached reference_photo.png" for every photo anyone ever picks.
    check("  and it remembers the name the USER picked, not the copy's",
          ok.source == "huge.jpg", ok.source)
    check("  the normalised copy is a PNG, which is what its name claims",
          llm.image_mime(ok.path.read_bytes()[:32]) == "image/png")
    small = filepicker.attach(write_image("small.png", size=(64, 48)), dest)
    check("  a photo already small enough is left at its own size",
          small.note == "64×48", small.note)


# ═══════════════════════════════════════════════════════════════════════════
section("without Pillow the file is passed through, not refused")
# ═══════════════════════════════════════════════════════════════════════════
# Driven with the import blocked rather than left to a machine that happens not
# to have Pillow: this is the branch that makes the picker an enhancement, and
# on the developer machines it degrades for it never runs.
import builtins as _builtins

_real_import = _builtins.__import__


def _no_pillow(name, *args, **kwargs):
    if name == "PIL" or name.startswith("PIL."):
        raise ImportError("blocked by the test")
    return _real_import(name, *args, **kwargs)


plain_png = write_image("plain.png")
_builtins.__import__ = _no_pillow
try:
    degraded = filepicker.attach(plain_png, dest)
    still_bad = filepicker.attach(notimage, dest)
finally:
    _builtins.__import__ = _real_import

check("a photo is still attached with no Pillow to re-encode it",
      degraded.path is not None and not degraded.error, degraded.error)
check("  the ORIGINAL file is used, since there is nothing to normalise with",
      degraded.path == plain_png and not degraded.normalised, f"{degraded.path}")
check("  and the note says so rather than claiming a size it did not set",
      "pillow" in degraded.note.lower(), degraded.note)
# The magic-byte read is the whole proof here — Pillow's decode is what catches
# this when Pillow is present, and there is no Pillow on this path.
check("  a text file is STILL refused, on the magic bytes alone",
      still_bad.path is None and "not an image" in still_bad.error,
      still_bad.error)
check("  what it hands over is labelled correctly anyway",
      (llm.image_data_url(degraded.path) or "").startswith("data:image/png"))


section("paths arrive the way humans supply them")
# ═══════════════════════════════════════════════════════════════════════════
# Dragging a file into a terminal is the fastest way to answer `/image <path>`,
# and every terminal quotes or escapes it differently.
check("a single-quoted path is unwrapped",
      filepicker.clean_path("'/tmp/my photo.png'") == Path("/tmp/my photo.png"))
check("  a double-quoted one too",
      filepicker.clean_path('"/tmp/my photo.png"') == Path("/tmp/my photo.png"))
check("  a backslash-escaped space is unescaped",
      filepicker.clean_path("/tmp/my\\ photo.png") == Path("/tmp/my photo.png"))
check("  ...but NOT inside quotes, where the backslash is part of the name",
      filepicker.clean_path("'/tmp/a\\ b.png'") == Path("/tmp/a\\ b.png"))
check("  surrounding whitespace goes", filepicker.clean_path("  /tmp/a.png \t")
      == Path("/tmp/a.png"))
check("  ~ expands, since that is how anyone writes a home path",
      not str(filepicker.clean_path("~/photo.png")).startswith("~"))


# ═══════════════════════════════════════════════════════════════════════════
section("the dialog is an enhancement — never a dependency")
# ═══════════════════════════════════════════════════════════════════════════
src = inspect.getsource(filepicker)
check("no display means no picker, rather than a hang on a window "
      "that cannot draw",
      filepicker.backends() == [] if not filepicker._has_display() else True)
check("  a Unix session is judged by DISPLAY/WAYLAND_DISPLAY",
      "WAYLAND_DISPLAY" in src and "DISPLAY" in src)
check("  and macOS/Windows are not asked, since a console there has a session",
      'sys.platform in ("darwin", "win32")' in src)
check("available() names the backend rather than answering yes/no",
      filepicker.available() is None
      or filepicker.available() in {n for n, _ in filepicker.backends()})

# tkinter builds a GUI toolkit inside THIS interpreter, which on macOS may only
# be done from the main thread — and the Shell opens the dialog on a worker.
# The native backends are separate processes, so the order is load-bearing.
names = ["osascript", "powershell", "zenity", "kdialog", "tkinter"]
order = [n for n in names if f'"{n}"' in src or f"'{n}'" in src]
check("tkinter is the LAST resort, not the first choice",
      src.index("_pick_tkinter") > src.index("_pick_osascript"))
check("  and the backend list ends with it wherever it is reachable",
      inspect.getsource(filepicker.backends).rstrip().endswith("return found")
      and 'found.append(("tkinter", _pick_tkinter))' in
      inspect.getsource(filepicker.backends))

# Every dialog is spelled out as argv, never as a shell string: a filename with
# a quote in it would otherwise be a command.
for argv, label in ((filepicker._osascript_argv(), "osascript"),
                    (filepicker._powershell_argv("powershell"), "powershell"),
                    (filepicker._zenity_argv(), "zenity"),
                    (filepicker._kdialog_argv(), "kdialog")):
    check(f"  {label} is invoked as an argv list, with no shell",
          isinstance(argv, list) and all(isinstance(a, str) for a in argv)
          and argv[0].startswith(label[:6]))
check("  nothing here runs a shell", "shell=True" not in src)
check("  the same prompt is used whichever backend answers",
      all(filepicker.PROMPT in " ".join(a) for a in
          (filepicker._osascript_argv(), filepicker._powershell_argv("powershell"),
           filepicker._zenity_argv(), filepicker._kdialog_argv())))
check("  PowerShell is -STA, or OpenFileDialog returns before the user has "
      "chosen anything", "-STA" in filepicker._powershell_argv("powershell"))
check("  ...and -NoProfile, so a user's profile cannot print into the path",
      "-NoProfile" in filepicker._powershell_argv("powershell"))


section("a cancel is a cancel, and an error falls through to the next backend")


def fake_backends(monkey):
    filepicker.backends = monkey


real_backends = filepicker.backends
try:
    tried = []

    def one(name, result):
        def go():
            tried.append(name)
            return result
        return go

    fake_backends(lambda: [("a", one("a", filepicker.Picked(error="no display"))),
                           ("b", one("b", filepicker.Picked(path=Path("/tmp/x.png"))))])
    got = filepicker.pick_image()
    check("a backend that ERRORS falls through to the next one",
          tried == ["a", "b"] and got.path == Path("/tmp/x.png"), f"{tried}")

    tried.clear()
    fake_backends(lambda: [("a", one("a", filepicker.Picked(cancelled=True))),
                           ("b", one("b", filepicker.Picked(path=Path("/tmp/x.png"))))])
    got = filepicker.pick_image()
    check("  a backend the user CANCELLED does not open a second dialog",
          tried == ["a"] and got.cancelled and got.path is None, f"{tried}")

    tried.clear()
    fake_backends(lambda: [])
    got = filepicker.pick_image()
    check("  no backends at all is an error, not an exception",
          got.path is None and "no file picker" in got.error, got.error)
finally:
    filepicker.backends = real_backends


# ═══════════════════════════════════════════════════════════════════════════
section("the command attaches, detaches, and says which photo")
# ═══════════════════════════════════════════════════════════════════════════


def rendered(text) -> str:
    from rich.console import Console
    buf = io.StringIO()
    Console(file=buf, width=100, force_terminal=False, no_color=True).print(text)
    return buf.getvalue()


check("/image is in the command table the completer reads from",
      "/image" in tui.COMMANDS and "picker" in tui.COMMANDS["/image"],
      f"{tui.COMMANDS}")
# It was handled in _command and documented in README's table and missing from
# COMMANDS, so the menu never offered it.
check("  and /help is not offered to users", "/help" not in tui.COMMANDS)

if Image is not None:
    att = tui.Attachment()
    out = rendered(tui.attach_image(str(write_image("mug.png")), att))
    check("a typed path attaches without opening any dialog",
          att.path is not None and att.path.exists(), out)
    check("  the line names the file the user picked",
          "mug.png" in out and "reference_photo" not in out, out)
    check("  and says what it will be used for",
          "reference photo" in out and "/image clear" in out, out)

    for word in sorted(tui.CLEAR_WORDS):
        att2 = tui.Attachment()
        att2.path = Path("/tmp/x.png")
        tui.attach_image(word, att2)
        check(f"  /image {word} detaches", att2.path is None)
    out = rendered(tui.attach_image("clear", tui.Attachment()))
    check("  clearing nothing says so rather than pretending",
          "no reference photo" in out, out)

    bad_out = rendered(tui.attach_image(str(notimage), tui.Attachment()))
    check("  a bad file reports why and attaches nothing",
          "not an image" in bad_out, bad_out)

check("every dialog failure still offers the typed path",
      "/image ~/photo.jpg" in rendered(tui.no_picker_line("no file picker here")))


# ═══════════════════════════════════════════════════════════════════════════
section("the picked photo actually reaches run_pipeline")
# ═══════════════════════════════════════════════════════════════════════════
# The end of the wire, and the whole reason for the feature: this parameter
# existed and nothing ever passed it.

seen: dict = {}
real_lead, real_run = pipeline.lead_turn, pipeline.run_pipeline
try:
    # The lead choosing a new design goes through run_pipeline with the photo.
    def _lead_starts(text, hist, sess, ref=None):
        return pipeline.LeadResult("run", pipeline.run_pipeline(text, ref, session=sess),
                                   tool="start_design")
    pipeline.lead_turn = _lead_starts
    pipeline.run_pipeline = lambda brief, ref=None, session=None: seen.update(
        brief=brief, ref=ref) or "built it"

    pipeline.handle_input("a mug like this", [], reference_image=Path("/tmp/p.png"))
    check("handle_input forwards the attached photo to run_pipeline",
          seen.get("ref") == Path("/tmp/p.png"), f"{seen}")

    seen.clear()
    pipeline.handle_input("a mug", [])
    check("  and passes None when nothing is attached, as it always did",
          seen.get("ref") is None, f"{seen}")

    seen.clear()
    pipeline.lead_turn = lambda text, hist, sess, ref=None: pipeline.LeadResult(
        "chat", "hello", tool="chat")
    reply = pipeline.handle_input("hi", [], reference_image=Path("/tmp/p.png"))
    check("  a chat turn is still chat — an attachment does not force a build",
          reply == "hello" and not seen, f"{seen}")

    seen.clear()
    got = {}
    pipeline.lead_turn = lambda text, hist, sess, ref=None: got.update(ref=ref) \
        or pipeline.LeadResult("chat", "ok", tool="chat")
    pipeline.handle_input("rebuild it", [], reference_image=Path("/tmp/p.png"))
    check("  and the lead is handed the photo, for whichever run it starts",
          got.get("ref") == Path("/tmp/p.png"), f"{got}")
finally:
    pipeline.lead_turn, pipeline.run_pipeline = real_lead, real_run

sig = inspect.signature(pipeline.handle_input)
check("the parameter is optional, so every existing caller is unchanged",
      sig.parameters["reference_image"].default is None)

shell_src = inspect.getsource(tui.Shell._run)
check("the shell hands its attachment to the pipeline on every run",
      "reference_image=self.attachment.path" in shell_src)
plain_src = inspect.getsource(tui._plain_main)
check("  and so does the line-based fallback",
      "reference_image=attachment.path" in plain_src)


section("a run cannot start out from under an open picker")
# Otherwise the run reads `attachment.path` before the user has chosen, and
# builds without the photo they were in the middle of attaching — with nothing
# downstream able to tell that from no photo at all.
submit_src = inspect.getsource(tui.Shell.submit)
check("submit refuses while the dialog is open", "self.picking" in submit_src)
check("  and the picker runs off the UI thread, so the layout keeps redrawing",
      "threading.Thread" in inspect.getsource(tui.Shell._image))
check("  the flag is cleared even when the dialog raises",
      "finally:" in inspect.getsource(tui.Shell._open_picker)
      and "self.picking = False" in inspect.getsource(tui.Shell._open_picker))
check("  a second /image while one is open does not open two dialogs",
      "already open" in inspect.getsource(tui.Shell._image))


# Two floors, because a third of this module is about a photo being decoded and
# downscaled and there is nothing to decode it with when Pillow is absent —
# which is a supported configuration here, not a broken one. A single floor
# would either be unreachable without Pillow or too low to catch a collapsed
# section with it. Both are set just under the real count, per _harness.report.
raise SystemExit(report(min_checks=72 if Image is not None else 54))
