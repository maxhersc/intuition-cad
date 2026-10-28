"""Export: the part as a STEP, STL or 3MF file (MAX-61).

Three layers, each driven here:

* `llm.export_part`, the bridge function, routed by `backend.is_kernel()`.
  On Fusion it refuses and sends nothing, since Fusion is frozen and gets no
  export template. On the kernel it asks `handle_export` to write into a
  hidden folder beside the target and moves the file into place whole.
* `exports.export`, the one decision both front ends ask: the file's name
  and folder, and every refusal. The one that matters most is a kernel
  holding ANOTHER design's part. One bridge serves every design in the app's
  sidebar, so writing whatever the kernel holds under this design's name
  would be a wrong file with the right name.
* The terminal's `/export` (`tui.run_export`, both shells) and the bridge's
  `export` command, which the Mac app's File > Export sends.

Everything above the last section fakes the kernel at `kernel_client.shared`,
as `test_backend` does, so it runs on a machine with neither CAD. The last
section is a real round trip: a body built in the real kernel, exported to all
three formats through `exports.export`, and each file read back. It SKIPs when
no kernel is installed.
"""
import inspect
import os
import shutil
import struct
import tempfile
from pathlib import Path

from _harness import check, report, section

import exports
import kernel_client
import llm
import pipeline
import session as design_session
import tui

SAVED = os.environ.pop("AI_CAD_BACKEND", None)
WORK = Path(tempfile.mkdtemp(prefix="athena-export-test-"))

#: A state with one body, and the snapshot a session took of it.
MUG_STATE = {"bodies": [{"name": "Mug", "volume_cm3": 120.0}],
             "parameters": [], "timeline": [{}, {}], "sketches": []}
OTHER_STATE = {"bodies": [{"name": "Bracket", "volume_cm3": 8.0}],
               "parameters": [], "timeline": [{}], "sketches": []}


class on_kernel:
    def __enter__(self):
        os.environ["AI_CAD_BACKEND"] = "kernel"

    def __exit__(self, *exc):
        os.environ.pop("AI_CAD_BACKEND", None)


class FakeKernel:
    """The kernel process: answers get_state, and writes the file it is asked
    to export, the way `handle_export` does, or refuses as it would."""

    def __init__(self, state=None, refuse=None):
        self.requests = []
        self.state = MUG_STATE if state is None else state
        self.refuse = refuse

    def start(self):
        return {"ready": True}

    def request(self, kind, *, timeout=90.0, poll=None, **fields):
        self.requests.append((kind, fields))
        if kind == "export":
            if self.refuse:
                return {"status": "failure", "stdout": "", "state": {},
                        "error": f"KernelError: {self.refuse}"}
            Path(fields["path"]).write_bytes(b"solid " + kind.encode() * 40)
            return {"status": "success", "stdout": fields["path"], "error": None,
                    "state": {}, "render_updated": False,
                    "bytes": Path(fields["path"]).stat().st_size}
        return {"status": "success", "stdout": "", "error": None,
                "state": self.state, "render_updated": False}

    def kinds(self):
        return [k for k, _ in self.requests]


def with_fake(fake):
    kernel_client.shared = lambda: fake
    return fake


REAL_SHARED = kernel_client.shared


def mug_session(sid="mug-session"):
    sess = design_session.DesignSession(id=sid, brief="design a coffee mug",
                                        requirements={"part": "coffee mug"})
    sess.snapshot = design_session.snapshot(MUG_STATE)
    return sess


def folder(name):
    path = WORK / name
    path.mkdir()
    return path


# ═════════════════════════════════════════════════════════════════════════════
section("The bridge function: Fusion refuses, and sends nothing")

sent = []
real_send = llm.send_request_to_fusion
llm.send_request_to_fusion = lambda *a, **k: sent.append((a, k)) or {}
try:
    llm.export_part(WORK / "x.step")
    refusal = None
except llm.PipelineError as exc:
    refusal = str(exc)
llm.send_request_to_fusion = real_send
check("on Fusion an export is refused", refusal is not None)
check("with the plain message: it needs Athena's own CAD",
      refusal == llm.EXPORT_NEEDS_KERNEL
      and "Athena's own CAD" in (refusal or ""), refusal)
check("and nothing was sent to Fusion: there is no template to run", sent == [],
      sent)
check("nor written to the target folder", list(WORK.iterdir()) == [])

# ═════════════════════════════════════════════════════════════════════════════
section("The bridge function on the kernel: written beside, moved into place")

with on_kernel():
    fake = with_fake(FakeKernel())
    out = folder("bridge")
    reply = llm.export_part(out / "Mug.step")
    kind, fields = fake.requests[-1]
    asked = Path(fields.get("path", ""))
    check("the kernel is asked to export", kind == "export", fake.kinds())
    check("into a hidden folder beside the target, under the target's own name "
          "(a STEP records its file name)",
          asked.name == "Mug.step" and asked.parent.parent == out.resolve()
          and asked.parent.name.startswith("."), asked)
    check("the file ends up at the target", (out / "Mug.step").is_file())
    check("and the hidden folder is gone", sorted(p.name for p in out.iterdir())
          == ["Mug.step"], sorted(p.name for p in out.iterdir()))
    check("the reply names the absolute path and its size",
          reply["path"] == str((out / "Mug.step").resolve())
          and reply["bytes"] == (out / "Mug.step").stat().st_size, reply)
    check("no bodies are named unless asked: the whole part is exported",
          "bodies" not in fields, fields)
    llm.export_part(out / "Mug.stl", bodies=["Mug"])
    check("named bodies are passed through", fake.requests[-1][1].get("bodies")
          == ["Mug"], fake.requests[-1][1])

    (out / "Mug.3mf").write_bytes(b"an earlier export")
    with_fake(FakeKernel(refuse="there is nothing to export"))
    try:
        llm.export_part(out / "Mug.3mf")
        error = None
    except llm.PipelineError as exc:
        error = str(exc)
    check("a kernel refusal is a PipelineError a user can read",
          error == "The part could not be exported: there is nothing to export",
          error)
    check("a failed export leaves an earlier file untouched",
          (out / "Mug.3mf").read_bytes() == b"an earlier export")
    check("and leaves no hidden folder behind",
          not [p for p in out.iterdir() if p.name.startswith(".")])

    fake = with_fake(FakeKernel())
    for target, words in ((out / "Mug.obj", "use .step, .stl or .3mf"),
                          (out / "Mug", "use .step, .stl or .3mf"),
                          (WORK / "no such folder" / "Mug.step", "does not exist")):
        try:
            llm.export_part(target)
            error = ""
        except llm.PipelineError as exc:
            error = str(exc)
        check(f"refused before the kernel is asked: {target.name}",
              words in error and fake.requests == [], (error, fake.kinds()))

# ═════════════════════════════════════════════════════════════════════════════
section("Names and formats")

check("a bare export is STEP", exports.resolve("") == "step"
      and exports.resolve(None) == "step")
for word, fmt in (("STEP", "step"), ("stp", "step"), (".stl", "stl"),
                  ("3MF", "3mf"), (" stl ", "stl")):
    check(f"{word!r} is {fmt}", exports.resolve(word) == fmt, exports.resolve(word))
for word in ("obj", "iges", "fcstd", "step2"):
    check(f"{word!r} is not a format", exports.resolve(word) is None)
check("the file is named after the design", exports.filename("Mug", "step")
      == "Mug.step")
check("a slash cannot make a folder of the name",
      exports.filename("M3/M4 bracket", "stl") == "M3-M4 bracket.stl")
check("a very long name is cut so the file system accepts it",
      len(exports.filename("A very long part name " * 20, "step").encode()) <= 255)
check("a long name of wide characters is cut by bytes too",
      len(exports.filename("設計" * 100, "step").encode()) <= 255)
check("a name of nothing is Untitled", exports.filename(" . ", "3mf")
      == "Untitled.3mf")
check("the terminal names a design after the part its spec names, as the app does",
      exports.design_name(mug_session()) == "Coffee mug")
check("else after its brief", exports.design_name(
      design_session.DesignSession(id="b", brief="a wall hook!")) == "A wall hook")
check("else Untitled", exports.design_name(design_session.DesignSession(id="c"))
      == "Untitled" and exports.design_name(None) == "Untitled")

# ═════════════════════════════════════════════════════════════════════════════
section("exports.export: where the file goes, and every refusal")

out = folder("project")
fake = with_fake(FakeKernel())
result = exports.export("step", sess=mug_session(), folder=out, name="Mug")
check("on Fusion it is refused with the same message", not result.ok
      and result.message == llm.EXPORT_NEEDS_KERNEL, result)
check("and the kernel is not asked anything", fake.requests == [], fake.kinds())

with on_kernel():
    result = exports.export("step", sess=mug_session(), folder=out, name="Mug",
                            running=True)
    check("mid-run it is refused: the part is half built",
          not result.ok and "half built" in result.message, result)
    result = exports.export("obj", sess=mug_session(), folder=out)
    check("a format it does not write is refused by name",
          not result.ok and "'obj'" in result.message, result)
    check("neither refusal asked the kernel anything", fake.requests == [],
          fake.kinds())

    result = exports.export("stl", sess=mug_session(), folder=out, name="Mug")
    check("in a project it is written there, named after the design",
          result.ok and result.path == str((out / "Mug.stl").resolve())
          and (out / "Mug.stl").is_file(), result)
    check("and the message says what went where",
          result.message == f"Exported Mug.stl to {out.resolve()}.", result.message)
    check("the part was read before anything was written",
          fake.kinds() == ["get_state", "export"], fake.kinds())

    result = exports.export("step", sess=mug_session(), folder=out)
    check("with no name sent, the session's own names it",
          result.ok and Path(result.path).name == "Coffee mug.step", result)

    elsewhere = folder("save panel")
    for asked, written in (("Mug v1.2", "Mug v1.2.3mf"), ("Mug.3mf", "Mug.3mf"),
                           ("Mug.step", "Mug.step.3mf")):
        result = exports.export("3mf", sess=mug_session(), path=elsewhere / asked)
        check(f"a chosen path {asked!r} is written as {written!r}",
              result.ok and Path(result.path).name == written, result)

    cwd = os.getcwd()
    here = folder("cwd")
    os.chdir(here)
    try:
        result = exports.export("", sess=mug_session(), name="Mug")
    finally:
        os.chdir(cwd)
    check("with no project it is written in the working directory",
          result.ok and Path(result.path) == (here / "Mug.step").resolve(), result)

    gone = exports.export("step", sess=mug_session(), folder=WORK / "deleted")
    check("a project folder that is gone is said, not written around",
          not gone.ok and "no longer exists" in gone.message, gone)

    fake = with_fake(FakeKernel(state=OTHER_STATE))
    result = exports.export("step", sess=mug_session(), folder=out, name="Mug")
    check("a kernel holding another design's part is refused",
          not result.ok and "another design's part" in result.message, result)
    check("and nothing is exported under this design's name",
          fake.kinds() == ["get_state"], fake.kinds())

    with_fake(FakeKernel(state={"bodies": [], "parameters": [], "timeline": []}))
    result = exports.export("step", sess=mug_session(), folder=out, name="Mug")
    check("an empty kernel, as after the app restarts, is said as empty",
          not result.ok and "holds no part right now" in result.message, result)

    fake = with_fake(FakeKernel())
    unbuilt = design_session.DesignSession(id="new", brief="a mug")
    result = exports.export("step", sess=unbuilt, folder=out)
    check("a design nothing was built for is refused, even with a part in "
          "the kernel", not result.ok and "Nothing has been built" in result.message
          and fake.kinds() == ["get_state"], (result, fake.kinds()))

    fake = with_fake(FakeKernel(refuse="there is nothing to export"))
    result = exports.export("step", sess=mug_session(), folder=out, name="Mug")
    check("a kernel refusal comes back as a result, not an exception",
          not result.ok and result.message.endswith("there is nothing to export"),
          result)

# ═════════════════════════════════════════════════════════════════════════════
section("The terminal's /export")


def said(text):
    return text.plain.strip()


check("/export is offered in the terminal", "/export" in tui.COMMANDS
      and "/export stl" in tui.COMMANDS["/export"], tui.COMMANDS.get("/export"))

fake = with_fake(FakeKernel())
check("on Fusion it says why nothing was written",
      said(tui.run_export(" stl", False, mug_session()))
      == "not exported — " + llm.EXPORT_NEEDS_KERNEL)

with on_kernel():
    cwd = os.getcwd()
    term = folder("terminal")
    os.chdir(term)
    try:
        line = said(tui.run_export(" stl", False, mug_session()))
        check("on the kernel it writes the design's file where the user is",
              (term / "Coffee mug.stl").is_file()
              and line == f"Exported Coffee mug.stl to {term.resolve()}.", line)
        line = said(tui.run_export("", False, mug_session()))
        check("a bare /export writes STEP", (term / "Coffee mug.step").is_file(),
              line)
        check("mid-run it is refused", said(tui.run_export("", True, mug_session()))
              .startswith("not exported — Wait for the run"))

        class _Idle:
            running = False

        pipeline._sessions[pipeline._PROCESS_SESSION] = mug_session(
            pipeline._PROCESS_SESSION)
        (term / "Coffee mug.3mf").unlink(missing_ok=True)
        keep_going = tui.run_command("/export 3mf", _Idle(), pipeline=pipeline)
        check("the line-based shell runs it, with the conversation's design",
              keep_going is True and (term / "Coffee mug.3mf").is_file(),
              sorted(p.name for p in term.iterdir()))
    finally:
        os.chdir(cwd)
        pipeline._sessions.pop(pipeline._PROCESS_SESSION, None)

shell_src = inspect.getsource(tui.Shell._command)
check("and the full-screen shell runs it too, with its own pipeline's session",
      '"/export"' in shell_src and "run_export(" in shell_src
      and "self.pipeline.get_session()" in shell_src)
check("the line-based shell is handed the pipeline",
      "run_command(text, renderer, attachment, keeper, pipeline)"
      in inspect.getsource(tui._plain_main))

# ═════════════════════════════════════════════════════════════════════════════
section("The Mac app's export command")

import gui_bridge  # noqa: E402 — claims stdout; every check above has printed

events = []
bridge = gui_bridge.Bridge()
bridge.send = lambda kind, **data: events.append({"kind": kind, **data})
app_dir = folder("app project")
pipeline._sessions["APP-1"] = mug_session("APP-1")

fake = with_fake(FakeKernel())
bridge.handle({"cmd": "export", "session": "APP-1", "format": "step",
               "name": "Mug", "project": str(app_dir)})
ev = events[-1] if events else {}
check("on Fusion the app is answered with a refusal",
      ev.get("kind") == "exported" and ev.get("ok") is False
      and ev.get("message") == llm.EXPORT_NEEDS_KERNEL and ev.get("path") is None,
      ev)
check("stamped with the design it is about", ev.get("session") == "APP-1")

with on_kernel():
    bridge.handle({"cmd": "export", "session": "APP-1", "format": "3mf",
                   "name": "Mug", "project": str(app_dir)})
    ev = events[-1]
    check("on the kernel the part is written beside the design in its project",
          ev.get("ok") is True and ev.get("path") == str((app_dir / "Mug.3mf").resolve())
          and (app_dir / "Mug.3mf").is_file(), ev)
    check("and the event names the format and the size",
          ev.get("format") == "3mf" and ev.get("bytes") > 0, ev)

    panel = folder("app save panel")
    bridge.handle({"cmd": "export", "session": "APP-1", "format": "stl",
                   "name": "Mug", "project": None,
                   "path": str(panel / "Mine.stl")})
    check("a path from the save panel is written there",
          events[-1].get("ok") is True and (panel / "Mine.stl").is_file(),
          events[-1])

    fake = with_fake(FakeKernel(state=OTHER_STATE))
    bridge.handle({"cmd": "export", "session": "APP-1", "format": "step",
                   "name": "Mug", "project": str(app_dir)})
    check("the session the app names is the one checked against the kernel",
          events[-1].get("ok") is False
          and "another design's part" in events[-1].get("message", ""),
          events[-1])

    bridge.worker = object()
    with_fake(FakeKernel())
    bridge.handle({"cmd": "export", "session": "APP-1", "format": "step",
                   "name": "Mug", "project": str(app_dir)})
    check("mid-run the app is refused", events[-1].get("ok") is False
          and "half built" in events[-1].get("message", ""), events[-1])
    bridge.worker = None
pipeline._sessions.pop("APP-1", None)
check("the command is documented in the bridge's protocol list",
      '{"cmd": "export"' in gui_bridge.__doc__ and "`exported`" in gui_bridge.__doc__)

kernel_client.shared = REAL_SHARED

# ═════════════════════════════════════════════════════════════════════════════
section("A real round trip: built in the kernel, exported, read back")

if kernel_client.find_kernel() is None:
    print("SKIP  no CAD kernel installed: the round trip is not driven")
    shutil.rmtree(WORK, ignore_errors=True)
    raise SystemExit(report(min_checks=68))

import _kernel_harness as H  # noqa: E402 — starts a kernel of its own

kernel_client.shared = lambda: H.K
try:
    with on_kernel():
        # The part is built in the design the session below is about: an
        # export names its design, so it is that design's part that is written.
        H.K.request("new_document", design="real")
        built = H.ok("ops.extrude_rectangle(body_name='Plate', length_mm=40.0, "
                     "width_mm=30.0, height_mm=5.0)", design="real")["state"]
        sess = design_session.DesignSession(id="real", brief="a plate")
        sess.snapshot = design_session.snapshot(built)
        real = folder("real")
        results = {fmt: exports.export(fmt, sess=sess, folder=real, name="Plate")
                   for fmt in exports.FORMATS}
        for fmt, result in results.items():
            check(f"the real kernel writes {fmt}",
                  result.ok and Path(result.path).stat().st_size > 500, result)

        def read_back(code):
            reply = H.run(code)
            return reply.get("stdout", "").strip() if reply["status"] == "success" \
                else "failed: " + str(reply.get("error"))

        step = read_back(f"import Part\ns = Part.read({str(real / 'Plate.step')!r})\n"
                         "print(len(s.Solids), round(s.Volume, 1))")
        check("the STEP reads back as one solid of 40 x 30 x 5 mm", step == "1 6000.0",
              step)
        mf = read_back(f"import Mesh\nm = Mesh.Mesh({str(real / 'Plate.3mf')!r})\n"
                       "print(m.CountFacets, round(m.Volume, 1), m.isSolid())")
        check("the 3MF reads back as a closed mesh of the same volume",
              mf == "12 6000.0 True", mf)
        stl = (real / "Plate.stl").read_bytes()
        count = struct.unpack("<I", stl[80:84])[0] if len(stl) >= 84 else -1
        check("the STL is binary with a sane triangle count: a box is 12",
              count == 12 and len(stl) == 84 + 50 * count, (count, len(stl)))
        check("the export left only the three files in the folder",
              sorted(p.name for p in real.iterdir())
              == ["Plate.3mf", "Plate.step", "Plate.stl"],
              sorted(p.name for p in real.iterdir()))

        # Another design is built and is now the one the kernel used last.
        H.K.request("new_document", design="other")
        H.ok("ops.extrude_rectangle(body_name='Other', length_mm=5.0, "
             "width_mm=5.0, height_mm=5.0)", design="other")
        again = folder("again")
        result = exports.export("step", sess=sess, folder=again, name="Plate")
        check("another design built since does not stop this one's export",
              result.ok and (again / "Plate.step").exists(), result)
        stepped = read_back(
            f"import Part\ns = Part.read({str(again / 'Plate.step')!r})\n"
            "print(len(s.Solids), round(s.Volume, 1))")
        check("  ...and it is this design's part that was written, not the "
              "other's", stepped == "1 6000.0", stepped)
        lost = design_session.DesignSession(id="never-held", brief="a plate")
        lost.snapshot = design_session.snapshot(built)
        result = exports.export("step", sess=lost, folder=real, name="Plate")
        check("a design the kernel does not hold is refused, not exported "
              "from another's part",
              not result.ok and "holds no part right now" in result.message,
              result)
finally:
    kernel_client.shared = REAL_SHARED
    H.K.stop()
    shutil.rmtree(WORK, ignore_errors=True)
    if SAVED is not None:
        os.environ["AI_CAD_BACKEND"] = SAVED

raise SystemExit(report(min_checks=77))
